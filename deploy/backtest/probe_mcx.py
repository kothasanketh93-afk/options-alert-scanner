"""
Probe: does Upstox's Expired Instruments API return anything for MCX (CRUDEOIL, NATURALGAS, GOLD, SILVER)? Read-only, ~15 calls.
  set -a; . ./.env; set +a; python3 deploy/backtest/probe_mcx.py
"""
import gzip, io, json, os, sys, urllib.parse as up
from pathlib import Path
import requests

sys.path.insert(0, str(Path(__file__).parent))
from download_expired import Api, BASE  # noqa: E402

NAMES = ["CRUDEOIL", "NATURALGAS", "GOLD", "SILVER"]
tok = os.environ.get("UPSTOX_ACCESS_TOKEN", "")
if not tok:
    sys.exit("UPSTOX_ACCESS_TOKEN not set")
api = Api(tok, 1.0)
r = requests.get("https://assets.upstox.com/market-quote/instruments/exchange/MCX.json.gz", timeout=60)
print("MCX instrument file HTTP", r.status_code, len(r.content))
ins = json.loads(gzip.decompress(r.content)) if r.status_code == 200 else []
for n in NAMES:
    futs = sorted((i for i in ins if i.get("name") == n and i.get("instrument_type") == "FUT"), key=lambda i: i.get("expiry", 0))
    opts = [i for i in ins if i.get("name") == n and i.get("instrument_type") in ("CE", "PE")]
    print(f"\n{n}: {len(futs)} live futures, {len(opts)} live options")
    if not futs:
        continue
    f = futs[0]
    keys = {"future": f["instrument_key"], "underlying_key": f.get("underlying_key") or ""}
    for label, k in keys.items():
        if not k:
            continue
        s, j = api.get(f"{BASE}/expired-instruments/expiries", {"instrument_key": k})
        d = j.get("data", []) if isinstance(j, dict) else []
        print(f"  expiries via {label} {k}: HTTP {s}, {len(d)} dates {d[:2]}..{d[-2:] if d else ''}" + ("" if s == 200 else f"  {str(j)[:160]}"))
        if s == 200 and d:
            e = d[-1]
            s2, j2 = api.get(f"{BASE}/expired-instruments/option/contract", {"instrument_key": k, "expiry_date": e})
            c = j2.get("data", []) if s2 == 200 else []
            print(f"  option contracts for {e}: HTTP {s2}, {len(c)}" + (f", e.g. {c[0].get('trading_symbol')}" if c else f" {str(j2)[:160]}"))
            s3, j3 = api.get(f"{BASE}/expired-instruments/future/contract", {"instrument_key": k, "expiry_date": e})
            c3 = j3.get("data", []) if s3 == 200 else []
            print(f"  future contracts for {e}: HTTP {s3}, {len(c3)}")
