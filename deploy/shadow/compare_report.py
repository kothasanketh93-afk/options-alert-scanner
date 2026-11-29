"""
Compare the shadow (laptop/server) day with the live GitHub day.

  python deploy/shadow/compare_report.py [YYYY-MM-DD]      (default: today IST)

Reads:  shadow state  <SHADOW_HOME>/state_branch/{state,mcx/state}/DATE.json   (written by shadow_runner.py)
        live state    fresh read-only clone of the private state repo (STATE_REPO + STATE_REPO_TOKEN in .env)
Writes: <SHADOW_HOME>/reports/DATE.md  and prints it.  Read-only for the live system.

Signal match = same (market, symbol, direction, strategy) with alert times within 5 minutes.
Gate used for the cutover decision: match >= 99% on 5 consecutive days.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
IST = timezone(timedelta(hours=5, minutes=30))
HOME = Path(os.environ.get("SHADOW_HOME") or (Path.home() / "scanner_shadow"))


def load_dotenv():
    p = REPO / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def refresh_live_clone() -> Path:
    d = HOME / "live_state"
    repo = os.environ.get("STATE_REPO", "").strip()
    tok = os.environ.get("STATE_REPO_TOKEN", "").strip()
    if not repo or not tok:
        sys.exit("STATE_REPO and STATE_REPO_TOKEN must be set in .env")
    url = f"https://x-access-token:{tok}@github.com/{repo}.git"
    if (d / ".git").exists():
        subprocess.run(["git", "fetch", "--depth", "1", "origin", "state"], cwd=d, capture_output=True)
        subprocess.run(["git", "reset", "--hard", "origin/state"], cwd=d, capture_output=True)
    else:
        subprocess.run(["git", "clone", "--depth", "1", "--branch", "state", "--single-branch", url, str(d)],
                       check=True, capture_output=True)
    return d


def trades_of(path: Path, market: str) -> list:
    if not path.exists():
        return []
    st = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for key, val in st.items():
        if isinstance(val, dict) and "trades" in key and val and all(isinstance(v, dict) for v in val.values()):
            for tid, t in val.items():
                if "symbol" in t and "alert_time" in t:
                    out.append({"market": market, "bucket": key, "id": tid, "symbol": t["symbol"],
                                "dir": t.get("direction"), "strat": t.get("strategy"),
                                "time": datetime.fromisoformat(str(t["alert_time"])),
                                "status": t.get("status"), "sl": t.get("stop_loss"), "t1": t.get("target_1")})
    return out


def match(live: list, shadow: list):
    used, pairs, only_live = set(), [], []
    for a in live:
        hit = None
        for i, b in enumerate(shadow):
            if i in used or (a["market"], a["bucket"], a["symbol"], a["dir"], a["strat"]) != (b["market"], b["bucket"], b["symbol"], b["dir"], b["strat"]):
                continue
            if abs((a["time"] - b["time"]).total_seconds()) <= 300:
                hit = i
                break
        if hit is None:
            only_live.append(a)
        else:
            used.add(hit)
            pairs.append((a, shadow[hit]))
    only_shadow = [b for i, b in enumerate(shadow) if i not in used]
    return pairs, only_live, only_shadow


def runs_summary(date: str) -> dict:
    p = HOME / "runs" / f"{date}.jsonl"
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []
    out = {}
    for m in ("nse", "mcx"):
        r = [x for x in rows if x["market"] == m]
        if not r:
            continue
        d = sorted(x["duration_s"] for x in r)
        out[m] = {"runs": len(r), "failed": sum(1 for x in r if x["rc"] != 0), "http403": sum(x["http403"] for x in r),
                  "errors": sum(1 for x in r if x["error"]),
                  "delay_avg": round(sum(x["delay_s"] for x in r) / len(r), 1), "delay_max": max(x["delay_s"] for x in r),
                  "dur_avg": round(sum(d) / len(d), 1), "dur_p95": d[int(len(d) * 0.95) - 1 if len(d) > 1 else 0]}
    return out


def main():
    load_dotenv()
    date = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1][:2] == "20" else datetime.now(IST).strftime("%Y-%m-%d")
    which = sys.argv[2].lower() if len(sys.argv) > 2 else "all"          # nse | mcx | all
    live_dir = refresh_live_clone()
    sh = HOME / "state_branch"
    lines = [f"# Shadow vs GitHub: {date}", ""]
    tot_match = tot = 0
    for market, rel in (("NSE", f"state/{date}.json"), ("MCX", f"mcx/state/{date}.json")):
        if which != "all" and which.upper() != market:
            continue
        live, shadow = trades_of(live_dir / rel, market), trades_of(sh / rel, market)
        pairs, ol, os_ = match(live, shadow)
        same_status = sum(1 for a, b in pairs if a["status"] == b["status"])
        n = len(pairs) + len(ol) + len(os_)
        tot_match += len(pairs)
        tot += n
        pct = f"{100 * len(pairs) / n:.1f}%" if n else "n/a"
        lines += [f"## {market}", f"- live signals: {len(live)}, shadow signals: {len(shadow)}",
                  f"- matched: {len(pairs)} ({pct}); same outcome status: {same_status}/{len(pairs)}",
                  f"- only on GitHub: {len(ol)}  |  only on shadow: {len(os_)}"]
        for t in ol:
            lines.append(f"  - GitHub only: {t['symbol']} {t['dir']} {t['strat']} {t['time']:%H:%M} {t['status']}")
        for t in os_:
            lines.append(f"  - Shadow only: {t['symbol']} {t['dir']} {t['strat']} {t['time']:%H:%M} {t['status']}")
        for a, b in pairs:
            if a["status"] != b["status"]:
                lines.append(f"  - status differs: {a['symbol']} {a['strat']} {a['time']:%H:%M}: GitHub {a['status']} vs shadow {b['status']}")
        lines.append("")
    lines += ["## Shadow run health"]
    rs = runs_summary(date)
    if not rs:
        lines.append("- no shadow runs recorded for this date")
    for m, r in rs.items():
        lines.append(f"- {m.upper()}: {r['runs']} runs, failed {r['failed']}, 403 lines {r['http403']}, "
                     f"start delay avg {r['delay_avg']}s / max {r['delay_max']}s, duration avg {r['dur_avg']}s / p95 {r['dur_p95']}s")
    lines += ["", f"**Overall signal match: {tot_match}/{tot}**" + (f" = {100 * tot_match / tot:.1f}%" if tot else " (no signals today)"),
              "Gate: >= 99% for 5 consecutive days before any cutover."]
    runs_txt = "; ".join(f"{m.upper()} runs {r['runs']} fail {r['failed']} 403 {r['http403']} avg {r['dur_avg']}s" for m, r in rs.items()) or "no shadow runs"
    summary = f"{which.upper()} {date}: match {tot_match}/{tot}" + (f" ({100 * tot_match / tot:.0f}%)" if tot else "") + f" | {runs_txt}"
    (HOME / "reports").mkdir(parents=True, exist_ok=True)
    (HOME / "reports" / f"{date}.summary.txt").write_text(summary, encoding="utf-8")
    text = "\n".join(lines)
    out = HOME / "reports" / f"{date}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print("SUMMARY: " + summary)


if __name__ == "__main__":
    main()
