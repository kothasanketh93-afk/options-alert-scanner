"""
Download the NON-option data the existing research engine (research/nifty15) needs, from Upstox (read-only, off-market only):
  * index spot candles (1-minute, monthly chunks) -> aggregated to 5-minute -> <hist>/_spot/<NAME>_5m.csv.gz
  * sector indexes (Bank, IT, Energy, FMCG, Auto) the same way (S7 uses them)
  * NIFTY expired FUTURES 5-minute candles (volume -> futures VWAP, needed by S1/S6/regime filter) -> <hist>/_fut/NIFTYFUT_<expiry>.csv.gz
Resumable (existing files are kept), throttled, same 30-min budget as download_expired.py, refuses market hours without --force.
  python3 deploy/backtest/download_spot.py --months 24 [--rate 1]
"""
import argparse, csv, gzip, os, sys, time
import urllib.parse as up
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from download_expired import Api, BASE, IST, market_hours  # noqa: E402

SPOT = {"NIFTY": "NSE_INDEX|Nifty 50", "BANKNIFTY": "NSE_INDEX|Nifty Bank", "SENSEX": "BSE_INDEX|SENSEX",
        "MIDCPNIFTY": "NSE_INDEX|NIFTY MID SELECT", "FINNIFTY": "NSE_INDEX|Nifty Fin Service"}
SECTORS = {"Nifty_Bank": "NSE_INDEX|Nifty Bank", "Nifty_IT": "NSE_INDEX|Nifty IT", "Nifty_Energy": "NSE_INDEX|Nifty Energy",
           "Nifty_FMCG": "NSE_INDEX|Nifty FMCG", "Nifty_Auto": "NSE_INDEX|Nifty Auto"}
NIFTY_KEY = "NSE_INDEX|Nifty 50"


def month_chunks(start, end):
    d = start.replace(day=1)
    while d <= end:
        nxt = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
        yield max(d, start), min(nxt - timedelta(days=1), end)
        d = nxt


def to_5m(rows):
    """rows: [ts, o, h, l, c, v, oi] 1-minute, any order -> 5-minute bars keyed by bar start."""
    bars = {}
    for r in sorted(rows, key=lambda x: x[0]):
        ts = r[0]
        m = int(ts[14:16]) // 5 * 5
        k = ts[:14] + f"{m:02d}:00" + ts[19:]
        o, h, l, c, v = float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5] or 0)
        b = bars.get(k)
        if b is None:
            bars[k] = [k, o, h, l, c, v]
        else:
            b[2], b[3], b[4], b[5] = max(b[2], h), min(b[3], l), c, b[5] + v
    return [bars[k] for k in sorted(bars)]


def save(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def fetch_spot(api, key, start, end):
    rows = []
    for a, b in month_chunks(start, end):
        s, j = api.get(f"{BASE}/historical-candle/{up.quote(key, safe='')}/1minute/{b}/{a}")
        if s == 200:
            rows += j.get("data", {}).get("candles", [])
        else:
            print(f"    {key} {a}..{b}: HTTP {s}", flush=True)
    return rows


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--months", type=float, default=24)
    p.add_argument("--rate", type=float, default=1.0)
    p.add_argument("--out", default=str(Path(os.environ.get("SHADOW_HOME") or Path.home() / "scanner_shadow") / "hist"))
    p.add_argument("--only", choices=["spot", "sectors", "futures"], help="run just one part")
    p.add_argument("--force", action="store_true")
    a = p.parse_args()
    if market_hours(datetime.now(IST)) and not a.force:
        sys.exit("Refusing to run in Mon-Fri market hours (08:55-16:00 IST). Use --force to override.")
    tok = os.environ.get("UPSTOX_ACCESS_TOKEN", "")
    if not tok:
        sys.exit("UPSTOX_ACCESS_TOKEN not set")
    api = Api(tok, a.rate)
    out = Path(a.out)
    end = date.today()
    start = end - timedelta(days=int(a.months * 30.5) + 45)   # extra lead-in for indicators / prior-day levels
    hdr = ["timestamp", "open", "high", "low", "close", "volume"]
    todo = {}
    if a.only in (None, "spot"):
        todo.update(SPOT)
    if a.only in (None, "sectors"):
        todo.update(SECTORS)
    for name, key in todo.items():
        f = out / "_spot" / f"{name}_5m.csv.gz"
        if f.exists():
            print(f"{name}: exists, skipped", flush=True)
            continue
        rows = fetch_spot(api, key, start, end)
        save(f, hdr, to_5m(rows))
        print(f"{name}: {len(rows)} 1-min rows -> {len(to_5m(rows))} 5-min bars | calls {api.calls}", flush=True)
    if a.only in (None, "futures"):
        s, j = api.get(f"{BASE}/expired-instruments/expiries", {"instrument_key": NIFTY_KEY})
        exps = sorted(e for e in (j.get("data", []) if s == 200 else []) if e >= (end - timedelta(days=int(a.months * 30.5))).isoformat())
        monthly = {}
        for e in exps:                       # monthly futures expire on the last option expiry of the month
            monthly[e[:7]] = e
        for e in sorted(monthly.values()):
            f = out / "_fut" / f"NIFTYFUT_{e}.csv.gz"
            if f.exists():
                continue
            s, j = api.get(f"{BASE}/expired-instruments/future/contract", {"instrument_key": NIFTY_KEY, "expiry_date": e})
            cons = j.get("data", []) if s == 200 else []
            if not cons:
                print(f"  futures {e}: no contract (HTTP {s})", flush=True)
                continue
            k = cons[0]["instrument_key"]
            d1 = date.fromisoformat(e)
            rows = []
            for x, y in month_chunks(d1 - timedelta(days=40), d1):
                s, j = api.get(f"{BASE}/expired-instruments/historical-candle/{up.quote(k, safe='')}/5minute/{y}/{x}")
                rows += j.get("data", {}).get("candles", []) if s == 200 else []
            save(f, hdr, [[r[0], r[1], r[2], r[3], r[4], r[5]] for r in sorted(rows, key=lambda r: r[0])])
            print(f"  futures {e}: {len(rows)} 5-min bars | calls {api.calls}", flush=True)
    print(f"finished: API calls {api.calls}", flush=True)


if __name__ == "__main__":
    main()
