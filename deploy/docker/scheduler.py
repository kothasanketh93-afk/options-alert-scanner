"""In-container scheduler: every 5 minutes on weekdays, runs the shadow runner inside the market windows (IST).
NSE 09:17-15:32, MCX 17:00-23:30. One run at a time; a run that overruns 10 minutes is killed."""
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
WINDOWS = {"nse": ((9, 17), (15, 32)), "mcx": ((17, 0), (23, 30))}
RUNNER = Path(__file__).resolve().parents[1] / "shadow" / "shadow_runner.py"
HEALTH = Path("/data/health.txt")
INTERVAL = max(1, int(os.environ.get("SHADOW_INTERVAL_MIN", "5")))   # minutes between runs (.env: SHADOW_INTERVAL_MIN=2)


def due(now):
    if now.weekday() > 4:
        return []
    t = (now.hour, now.minute)
    return [m for m, (a, b) in WINDOWS.items() if a <= t <= b]


last_slot = None
while True:
    now = datetime.now(IST)
    slot = now.replace(second=0, microsecond=0) - timedelta(minutes=now.minute % INTERVAL)
    HEALTH.parent.mkdir(parents=True, exist_ok=True)
    HEALTH.write_text(now.isoformat())
    if slot != last_slot:
        last_slot = slot
        for m in due(slot):
            try:
                subprocess.run([sys.executable, str(RUNNER), m], timeout=600)
            except subprocess.TimeoutExpired:
                print(f"{m} run killed after 10 min", flush=True)
    time.sleep(10)
