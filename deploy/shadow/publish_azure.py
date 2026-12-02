"""
Publish this VM's alerts + shadow trades to the state repo, branch `azure`, file azure/latest.json (read by the app's VM tab).
No-op unless AZURE_PUBLISH_TOKEN is set (a token that can WRITE to the state repo; created by the owner, kept in .env).
Only reads local files written by shadow_runner.py; never touches the live `state` branch. Never raises.
  python deploy/shadow/publish_azure.py
"""
import base64, hashlib, json, os, re, sys, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
HOME = Path(os.environ.get("SHADOW_HOME") or (Path.home() / "scanner_shadow"))
REPO = os.environ.get("AZURE_PUBLISH_REPO") or os.environ.get("STATE_REPO") or "kothasanketh93-afk/options-scanner-state"
BRANCH, PATH = "azure", "azure/latest.json"
KEEP = ("strategy", "symbol", "direction", "strike", "expiry", "moneyness", "status", "alert_time", "alert_premium", "entry_price",
        "stop_loss", "target_1", "target_2", "last_price", "net_result_pct", "exit_price", "engine", "trade_id",
        # v3 (2026-12-02): real entry time/price, high/low between entry and exit, hit times, setup version
        "actual_entry_time", "tracked_entry_price", "highest_since_entry", "lowest_since_entry", "max_favorable_pct", "max_adverse_pct",
        "t1_hit_time", "t2_hit_time", "sl_hit_time", "final_status", "setup_version")


def _load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def trades_of(state):
    out = []
    for k, v in (state or {}).items():
        if k.endswith("trades") and isinstance(v, dict):
            for tid, t in v.items():
                if isinstance(t, dict):
                    r = {f: t.get(f) for f in KEEP if t.get(f) is not None}
                    r.setdefault("trade_id", tid)
                    r["src"] = k
                    out.append(r)
    out.sort(key=lambda r: str(r.get("alert_time", "")), reverse=True)
    return out[:400]


def alerts_of(day, market):
    p = HOME / "outbox" / f"{day}.jsonl"
    seen, out = set(), []
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if r.get("market") != market or not str(r.get("kind", "")).startswith(("telegram.send", "telegram.push")):
                continue
            text = re.sub(r"<[^>]+>", "", str(r.get("text", ""))).strip()
            if not text or (r.get("t", "")[:16], text) in seen:
                continue
            seen.add((r.get("t", "")[:16], text))
            out.append({"t": r.get("t"), "text": text[:600]})
    except Exception:  # noqa: BLE001
        pass
    return out[-200:][::-1]


def last_runs(day):
    res = {}
    try:
        for line in (HOME / "runs" / f"{day}.jsonl").read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            res[r["market"]] = {k: r.get(k) for k in ("start", "rc", "error", "duration_s")}
    except Exception:  # noqa: BLE001
        pass
    return res


def build(day):
    cl = HOME / "state_branch"
    return {"date": day, "updated": datetime.now(IST).isoformat(timespec="seconds"), "runs": last_runs(day),
            "nse": {"alerts": alerts_of(day, "nse"), "trades": trades_of(_load(cl / "state" / f"{day}.json"))},
            "mcx": {"alerts": alerts_of(day, "mcx"), "trades": trades_of(_load(cl / "mcx" / "state" / f"{day}.json"))}}


def api(method, path, token, body=None):
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "azure-publish"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")


def main():
    token = os.environ.get("AZURE_PUBLISH_TOKEN", "").strip()
    if not token:
        print("publish_azure: AZURE_PUBLISH_TOKEN not set, skipped")
        return 0
    day = datetime.now(IST).strftime("%Y-%m-%d")
    payload = json.dumps(build(day), separators=(",", ":"), default=str)
    stable = re.sub(r'"updated":"[^"]*",', "", payload)
    h = hashlib.sha1(stable.encode()).hexdigest()
    mark = HOME / "azure_last.txt"
    if mark.exists() and mark.read_text().strip() == h:
        print("publish_azure: unchanged")
        return 0
    try:
        try:
            api("GET", f"branches/{BRANCH}", token)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            sha = api("GET", "branches/state", token)["commit"]["sha"]
            api("POST", "git/refs", token, {"ref": f"refs/heads/{BRANCH}", "sha": sha})
        for path in (PATH, f"azure/days/{day}.json"):      # latest.json (app) + a per-day file so history is kept
            sha = None
            try:
                sha = api("GET", f"contents/{path}?ref={BRANCH}", token).get("sha")
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
            body = {"message": f"azure shadow {day} {datetime.now(IST):%H:%M}", "branch": BRANCH, "content": base64.b64encode(payload.encode()).decode()}
            if sha:
                body["sha"] = sha
            api("PUT", f"contents/{path}", token, body)
        mark.write_text(h)
        print("publish_azure: published", len(payload), "bytes")
    except Exception as e:  # noqa: BLE001
        print("publish_azure failed:", type(e).__name__, str(e)[:200])
    return 0


if __name__ == "__main__":
    sys.exit(main())
