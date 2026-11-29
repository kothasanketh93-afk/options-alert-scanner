"""
Data quality report for files made by download_expired.py (read-only).
  python3 deploy/backtest/quality_report.py --underlying NIFTY [--dir ~/scanner_shadow/hist]
Checks per contract file: candles/day (full NSE session = 375 one-minute bars), days present, price<=0, high<low,
close outside high/low, big 1-min jumps (>40%), large time gaps (>5 min inside a day), files with 0 rows.
Prints a summary; writes <dir>/<UNDERLYING>_quality.csv (one row per contract file).
"""
import argparse, csv, gzip, os, sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path


def minutes(ts):
    return int(ts[11:13]) * 60 + int(ts[14:16])


def check(path):
    days = defaultdict(list)
    bad_price = bad_hl = bad_close = jumps = gaps = 0
    prev_c = None
    try:
        with gzip.open(path, "rt") as f:
            for r in csv.DictReader(f):
                o, h, l, c = (float(r[k]) for k in ("open", "high", "low", "close"))
                days[r["ts"][:10]].append((minutes(r["ts"]), c))
                if min(o, h, l, c) <= 0:
                    bad_price += 1
                if h < l:
                    bad_hl += 1
                if not (l - 1e-9 <= c <= h + 1e-9):
                    bad_close += 1
                if prev_c and prev_c > 0 and abs(c / prev_c - 1) > 0.4:
                    jumps += 1
                prev_c = c
    except Exception as e:
        return {"error": str(e)}
    full = 0
    for d, rows in days.items():
        rows.sort()
        if len(rows) >= 370:
            full += 1
        gaps += sum(1 for a, b in zip(rows, rows[1:]) if b[0] - a[0] > 5)
    n = sum(len(v) for v in days.values())
    return {"rows": n, "days": len(days), "full_days": full, "bad_price": bad_price, "bad_hl": bad_hl,
            "bad_close": bad_close, "jumps": jumps, "gaps": gaps}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--underlying", required=True)
    p.add_argument("--dir", default=str(Path(os.environ.get("SHADOW_HOME") or Path.home() / "scanner_shadow") / "hist"))
    a = p.parse_args()
    root = Path(a.dir) / a.underlying
    files = sorted(root.rglob("*.csv.gz"))
    if not files:
        sys.exit(f"no files under {root}")
    out = Path(a.dir) / f"{a.underlying}_quality.csv"
    tot = defaultdict(int)
    zero = err = 0
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["expiry", "file", "rows", "days", "full_days", "bad_price", "bad_hl", "bad_close", "jumps", "gaps"])
        for fp in files:
            r = check(fp)
            if "error" in r:
                err += 1
                w.writerow([fp.parent.name, fp.name, "ERROR " + r["error"]])
                continue
            if r["rows"] == 0:
                zero += 1
            for k, v in r.items():
                tot[k] += v
            w.writerow([fp.parent.name, fp.name] + [r[k] for k in ("rows", "days", "full_days", "bad_price", "bad_hl", "bad_close", "jumps", "gaps")])
    ex = sorted({fp.parent.name for fp in files})
    print(f"{a.underlying}: {len(files)} files, {len(ex)} expiries ({ex[0]} .. {ex[-1]}), unreadable {err}, zero-row {zero}")
    print(f"rows {tot['rows']:,} | contract-days {tot['days']:,} | full-session days {tot['full_days']:,} ({100*tot['full_days']/max(1,tot['days']):.0f}%)")
    print(f"price<=0 rows {tot['bad_price']} | high<low {tot['bad_hl']} | close outside H/L {tot['bad_close']} | >40% 1-min jumps {tot['jumps']} | gaps>5min {tot['gaps']}")
    print(f"per-file detail: {out}")


if __name__ == "__main__":
    main()
