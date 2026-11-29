"""Checks .env names are filled (never prints values), packages import, and the scanner modules load."""
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NEED = ["ANGEL_CLIENT_CODE", "ANGEL_PIN", "ANGEL_API_KEY", "ANGEL_TOTP_SECRET", "UPSTOX_ACCESS_TOKEN", "STATE_REPO", "STATE_REPO_TOKEN"]
env = {}
p = REPO / ".env"
if p.exists():
    for line in p.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
bad = 0
for k in NEED:
    ok = bool(env.get(k) or os.environ.get(k))
    print(f"{'OK     ' if ok else 'MISSING'} {k}")
    bad += not ok
for mod in ("requests", "pyotp", "PIL", "google.auth"):
    try:
        __import__(mod)
        print(f"OK      import {mod}")
    except Exception as e:  # noqa: BLE001
        print(f"FAILED  import {mod}: {e}")
        bad += 1
sys.path.insert(0, str(REPO / "scripts"))
try:
    import main, mcx_main  # noqa: F401
    print("OK      scanner modules import")
except Exception as e:  # noqa: BLE001
    print(f"FAILED  scanner import: {type(e).__name__}: {e}")
    bad += 1
print("ALL GOOD" if not bad else f"{bad} problem(s) above")
sys.exit(1 if bad else 0)
