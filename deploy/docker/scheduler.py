"""In-container scheduler for the shadow runner (IST, weekdays).

* Runs shadow_runner.py every SHADOW_INTERVAL_MIN minutes inside the market windows (NSE 09:17-15:32, MCX 17:00-23:30).
* Failure watch: 3 failed runs in a row -> one app alert; a recovery notice when it works again.
* Daily reports: 15:45 (NSE) and 23:45 (full day) compare_report.py runs by itself and its summary line is pushed to the app.
* Archive: the day's files are packed into /data/archive/DATE.tar.gz (kept 45 days); old run logs are pruned (30 days).
* Optional dead-man switch: HEALTHCHECK_URL (e.g. a healthchecks.io ping URL) is pinged every 5 minutes, so you hear about it
  even if the whole VM is down (the container cannot alert about its own death).
App alerts only when SHADOW_APP_PUSH=1 (same switch as the runner).
"""
import json
import os
import subprocess
import sys
import tarfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
WINDOWS = {"nse": ((9, 17), (15, 32)), "mcx": ((17, 0), (23, 30))}
ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "deploy" / "shadow" / "shadow_runner.py"
REPORT = ROOT / "deploy" / "shadow" / "compare_report.py"
DATA = Path(os.environ.get("SHADOW_HOME", "/data"))
HEALTH = DATA / "health.txt"
INTERVAL = max(1, int(os.environ.get("SHADOW_INTERVAL_MIN", "5")))
TAG = os.environ.get("SHADOW_ALERT_TAG", "[AZ] ")
REPORTS = (("nse", (15, 45)), ("all", (23, 45)))


def due(now):
    if now.weekday() > 4:
        return []
    t = (now.hour, now.minute)
    return [m for m, (a, b) in WINDOWS.items() if a <= t <= b]


def notify(text):
    """App push via the scanner's own FCM code; never raises."""
    print("NOTIFY:", text, flush=True)
    if os.environ.get("SHADOW_APP_PUSH", "").strip() != "1":
        return
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        sys.path.insert(0, str(ROOT / "deploy" / "shadow"))
        import fcm_notify, shadow_fcm
        shadow_fcm.install(fcm_notify)
        fcm_notify.publish(TAG + text)
    except Exception as e:  # noqa: BLE001
        print("notify failed:", e, flush=True)


def ping_healthcheck():
    url = os.environ.get("HEALTHCHECK_URL", "").strip()
    if url:
        try:
            urllib.request.urlopen(url, timeout=10).read()
        except Exception as e:  # noqa: BLE001
            print("healthcheck ping failed:", e, flush=True)


def last_run_ok(market, date):
    p = DATA / "runs" / f"{date}.jsonl"
    try:
        rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        r = [x for x in rows if x["market"] == market][-1]
        return r["rc"] == 0, r.get("error")
    except Exception:  # noqa: BLE001
        return True, None


def run_report(kind, date):
    try:
        out = subprocess.run([sys.executable, str(REPORT), date, kind], capture_output=True, text=True, timeout=300).stdout
        line = next((l for l in out.splitlines() if l.startswith("SUMMARY:")), None)
        notify(line[8:].strip() if line else f"{kind} report ran, no summary (see /data/reports)")
    except Exception as e:  # noqa: BLE001
        notify(f"{kind} report failed: {type(e).__name__}")


def archive(date):
    files = [f"state_branch/state/{date}.json", f"state_branch/mcx/state/{date}.json", f"state_branch/scan_logs/{date}.jsonl",
             f"runs/{date}.jsonl", f"outbox/{date}.jsonl", f"reports/{date}.md", f"reports/{date}.summary.txt", f"run_{date}.log"]
    out = DATA / "archive" / f"{date}.tar.gz"
    out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out, "w:gz") as tf:
        for f in files:
            if (DATA / f).exists():
                tf.add(DATA / f, arcname=f)
    cut = time.time() - 45 * 86400
    for old in out.parent.glob("*.tar.gz"):
        if old.stat().st_mtime < cut:
            old.unlink()
    cut30 = time.time() - 30 * 86400
    for old in DATA.glob("run_*.log"):
        if old.stat().st_mtime < cut30:
            old.unlink()


def done_flags():
    p = DATA / "reports_done.txt"
    return set(p.read_text().split()) if p.exists() else set()


def mark_done(key):
    with open(DATA / "reports_done.txt", "a") as f:
        f.write(key + "\n")


streak = {"nse": 0, "mcx": 0}
last_slot = None
DATA.mkdir(parents=True, exist_ok=True)
while True:
    now = datetime.now(IST)
    date = now.strftime("%Y-%m-%d")
    HEALTH.write_text(now.isoformat())
    slot = now.replace(second=0, microsecond=0) - timedelta(minutes=now.minute % INTERVAL)
    if slot != last_slot:
        last_slot = slot
        if now.minute % 5 == 0:
            ping_healthcheck()
        for m in due(slot):
            try:
                subprocess.run([sys.executable, str(RUNNER), m], timeout=600)
            except subprocess.TimeoutExpired:
                print(f"{m} run killed after 10 min", flush=True)
                (DATA / "runs").mkdir(exist_ok=True)
                with open(DATA / "runs" / f"{date}.jsonl", "a") as f:
                    f.write(json.dumps({"market": m, "slot": slot.isoformat(), "start": now.isoformat(), "delay_s": 0, "duration_s": 600,
                                        "rc": 1, "error": "timeout 600s", "log_errors": 0, "log_warnings": 0, "http403": 0}) + "\n")
            try:   # optional: publish alerts/trades for the app's VM tab (no-op without AZURE_PUBLISH_TOKEN); never blocks the loop
                subprocess.run([sys.executable, str(ROOT / "deploy" / "shadow" / "publish_azure.py")], timeout=90)
            except Exception as e:  # noqa: BLE001
                print("publish_azure error:", e, flush=True)
            ok, err = last_run_ok(m, date)
            if ok:
                if streak[m] >= 3:
                    notify(f"{m.upper()} shadow runs recovered")
                streak[m] = 0
            else:
                streak[m] += 1
                if streak[m] == 3:
                    notify(f"{m.upper()} shadow: 3 runs failed in a row ({str(err)[:80]})")
    if now.weekday() <= 4:
        flags = done_flags()
        for kind, hm in REPORTS:
            key = f"{date}:{kind}"
            if (now.hour, now.minute) >= hm and (now.hour, now.minute) < (hm[0], hm[1] + 15) and key not in flags:
                mark_done(key)
                run_report(kind, date)
                archive(date)
    time.sleep(10)
