"""
Download expired NIFTY / BANKNIFTY option candles from Upstox (Plus plan: Expired Instruments API) for offline backtesting.

  python deploy/backtest/download_expired.py --underlying NIFTY --months 12 --strikes 10
  python deploy/backtest/download_expired.py --underlying BANKNIFTY --months 12 --strikes 10

* Read-only: only GET calls to Upstox; writes files under <OUT> (default $SHADOW_HOME/hist or ~/scanner_hist). No GitHub / R2 / state writes.
* Safe for the live system: refuses to run Mon-Fri 08:55-16:00 IST unless --force (Upstox is the live NSE data source; a big download
  could trip the rate limit and hurt the live scan and the shadow). Throttled to --rate requests/second, backs off on HTTP 429.
* Resumable: a contract whose file already exists is skipped, so you can stop it (Ctrl+C) and run it again.
* Files: <OUT>/<UNDERLYING>/<expiry>/<trading_symbol>.csv.gz  with columns ts,open,high,low,close,volume,oi  (+ contracts.json per expiry).
* Strikes: for each expiry, +/- N strikes around the index close of the middle day of that contract's trading window.
Needs env UPSTOX_ACCESS_TOKEN (the Plus-enabled token).
"""
import argparse
import csv
import gzip
import json
import os
import sys
import time
import urllib.parse as up
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

IST = timezone(timedelta(hours=5, minutes=30))
INDEX = {"NIFTY": ("NSE_INDEX|Nifty 50", 50), "BANKNIFTY": ("NSE_INDEX|Nifty Bank", 100),
         "MIDCPNIFTY": ("NSE_INDEX|NIFTY MID SELECT", 25), "SENSEX": ("BSE_INDEX|SENSEX", 100),
         "FINNIFTY": ("NSE_INDEX|Nifty Fin Service", 50)}  # last two: instrument keys unverified
BASE = "https://api.upstox.com/v2"
WINDOW_DAYS = 6          # a weekly contract trades about a week before expiry


class Api:
    def __init__(self, token, rate):
        self.h = {"Authorization": "Bearer " + token, "Accept": "application/json"}
        self.gap = 1.0 / max(0.2, rate)
        self.last = 0.0
        self.calls = 0

    def get(self, url, params=None):
        for attempt in range(6):
            wait = self.gap - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            self.calls += 1
            try:
                r = requests.get(url, headers=self.h, params=params, timeout=30)
            except requests.RequestException as e:
                print(f"    network error ({type(e).__name__}), retry {attempt + 1}/6", flush=True)
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code == 429:
                print(f"    HTTP 429 rate limit, waiting {10 * (attempt + 1)}s (retry {attempt + 1}/6)", flush=True)
                time.sleep(10 * (attempt + 1))
                continue
            if r.status_code in (401, 403):
                sys.exit(f"HTTP {r.status_code}: token rejected/expired - stop and refresh UPSTOX_ACCESS_TOKEN")
            try:
                return r.status_code, r.json()
            except ValueError:
                return r.status_code, {}
        return 0, {}


def daily_closes(api, key, start, end):
    s, j = api.get(f"{BASE}/historical-candle/{up.quote(key, safe='')}/day/{end}/{start}")
    out = {}
    for c in (j.get("data", {}).get("candles", []) if s == 200 else []):
        out[c[0][:10]] = float(c[4])
    return out


def pick_spot(closes, mid_day):
    """Index close on the trading day nearest (<=) mid_day; falls back to the nearest later one."""
    days = sorted(closes)
    prior = [d for d in days if d <= mid_day]
    if prior:
        return closes[prior[-1]]
    later = [d for d in days if d > mid_day]
    return closes[later[0]] if later else None


def choose_contracts(contracts, spot, step, n):
    lo, hi = spot - n * step, spot + n * step
    return [c for c in contracts if c.get("instrument_type") in ("CE", "PE") and lo <= float(c["strike_price"]) <= hi]


def fetch_candles(api, key, interval, frm, to):
    url = f"{BASE}/expired-instruments/historical-candle/{up.quote(key, safe='')}/{interval}/{to}/{frm}"
    s, j = api.get(url)
    if s == 200:
        return j.get("data", {}).get("candles", [])
    # fall back to one request per day (some intervals limit the range)
    rows = []
    d0, d1 = date.fromisoformat(frm), date.fromisoformat(to)
    d = d0
    while d <= d1:
        s, j = api.get(f"{BASE}/expired-instruments/historical-candle/{up.quote(key, safe='')}/{interval}/{d}/{d}")
        if s == 200:
            rows += j.get("data", {}).get("candles", [])
        d += timedelta(days=1)
    return rows


def save(path, candles):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts", "open", "high", "low", "close", "volume", "oi"])
        for c in sorted(candles, key=lambda x: x[0]):
            w.writerow(c[:7])


def market_hours(now):
    return now.weekday() < 5 and (8, 55) <= (now.hour, now.minute) < (16, 0)


def run(args, api=None):
    now = datetime.now(IST)
    if market_hours(now) and not args.force:
        sys.exit("Refusing to run in Mon-Fri market hours (08:55-16:00 IST): it shares the live Upstox rate limit. Use --force to override.")
    token = os.environ.get("UPSTOX_ACCESS_TOKEN", "")
    if api is None:
        if not token:
            sys.exit("UPSTOX_ACCESS_TOKEN not set")
        api = Api(token, args.rate)
    key, step = INDEX[args.underlying]
    out = Path(args.out) / args.underlying
    s, j = api.get(f"{BASE}/expired-instruments/expiries", {"instrument_key": key})
    if s != 200:
        sys.exit(f"expiries failed: HTTP {s} {str(j)[:200]}")
    cutoff = (date.today() - timedelta(days=int(args.months * 30.5))).isoformat()
    expiries = sorted(e for e in j.get("data", []) if e >= cutoff)
    print(f"{args.underlying}: {len(expiries)} expiries since {cutoff}", flush=True)
    if not expiries:
        return
    first = (date.fromisoformat(expiries[0]) - timedelta(days=WINDOW_DAYS + 5)).isoformat()
    closes = daily_closes(api, key, first, expiries[-1])
    if not closes:
        sys.exit("could not read index daily closes")
    done = skipped = empty = 0
    t0 = time.time()
    for i, e in enumerate(expiries, 1):
        d_e = date.fromisoformat(e)
        frm = (d_e - timedelta(days=WINDOW_DAYS)).isoformat()
        mid = (d_e - timedelta(days=WINDOW_DAYS // 2)).isoformat()
        spot = pick_spot(closes, mid)
        if spot is None:
            print(f"  {e}: no index close, skipped", flush=True)
            continue
        cfile = out / e / "contracts.json"
        if cfile.exists():
            contracts = json.loads(cfile.read_text())
        else:
            s, j = api.get(f"{BASE}/expired-instruments/option/contract", {"instrument_key": key, "expiry_date": e})
            contracts = choose_contracts(j.get("data", []) if s == 200 else [], spot, step, args.strikes)
            cfile.parent.mkdir(parents=True, exist_ok=True)
            cfile.write_text(json.dumps(contracts))
        n_new = 0
        for c in contracts:
            f = out / e / (c["trading_symbol"].replace(" ", "_") + ".csv.gz")
            if f.exists():
                skipped += 1
                continue
            candles = fetch_candles(api, c["instrument_key"], args.interval, frm, e)
            if not candles:
                empty += 1
            save(f, candles)
            done += 1
            n_new += 1
        print(f"  [{i}/{len(expiries)}] {e} spot~{spot:.0f} contracts {len(contracts)} new {n_new} | calls {api.calls} | {time.time() - t0:.0f}s", flush=True)
    print(f"finished: downloaded {done}, already had {skipped}, empty {empty}, API calls {api.calls}", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--underlying", choices=sorted(INDEX), required=True)
    p.add_argument("--months", type=float, default=12)
    p.add_argument("--strikes", type=int, default=10, help="+/- this many strikes around the index close")
    p.add_argument("--interval", default="1minute")
    p.add_argument("--rate", type=float, default=3.0, help="max requests per second")
    p.add_argument("--out", default=str(Path(os.environ.get("SHADOW_HOME") or (Path.home() / "scanner_shadow")) / "hist"))
    p.add_argument("--force", action="store_true")
    run(p.parse_args())


if __name__ == "__main__":
    main()
