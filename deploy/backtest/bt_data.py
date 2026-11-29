"""
Data layer for research/nifty15 (engine.py, strategies.py, report.py) reading the files made by download_expired.py / download_spot.py
instead of the old /tmp paths. run_backtest.py registers this module as `data` before importing the engine. NIFTY only (engine assumes 50-pt strikes).
Layout under HIST: NIFTY/<expiry>/contracts.json + <symbol>.csv.gz ; _spot/NIFTY_5m.csv.gz ; _spot/Nifty_<Sector>_5m.csv.gz ; _fut/NIFTYFUT_<expiry>.csv.gz
"""
import glob, gzip, json, os
from pathlib import Path
import numpy as np, pandas as pd

HIST = Path(os.environ.get("BT_HIST") or (Path(os.environ.get("SHADOW_HOME") or Path.home() / "scanner_shadow") / "hist"))
CFG = json.load(open(Path(__file__).resolve().parents[2] / "research" / "nifty15" / "config.json"))
STEP = 50


def wilder(x, n): return pd.Series(x).ewm(alpha=1/n, adjust=False).mean().values


def _read(f):
    d = pd.read_csv(f)
    d["ts"] = d.timestamp.str[:19]; d["date"] = d.ts.str[:10]
    return d


def load_spot():
    df = _read(HIST / "_spot" / "NIFTY_5m.csv.gz")
    df["m"] = df.ts.str[11:13].astype(int)*60 + df.ts.str[14:16].astype(int)
    cnt = df.groupby("date").size(); df = df[df.date.isin(cnt[cnt >= 60].index)].reset_index(drop=True)
    pc = df.close.shift(1)
    tr = np.maximum.reduce([df.high-df.low, (df.high-pc).abs().fillna(0), (df.low-pc).abs().fillna(0)])
    df["atr"] = wilder(tr, 14)
    df["e9"] = df.close.ewm(span=9, adjust=False).mean(); df["e21"] = df.close.ewm(span=21, adjust=False).mean()
    up = df.high.diff().clip(lower=0).fillna(0).values; dn = (-df.low.diff()).clip(lower=0).fillna(0).values
    up, dn = np.where(up > dn, up, 0), np.where(dn > up, dn, 0)
    a = wilder(tr, 14)
    pdi, mdi = 100*wilder(up, 14)/np.maximum(a, 1e-9), 100*wilder(dn, 14)/np.maximum(a, 1e-9)
    df["adx"] = wilder(100*np.abs(pdi-mdi)/np.maximum(pdi+mdi, 1e-9), 14)
    days = sorted(df.date.unique())
    if len(days) > 12:                       # period = data range minus a 10-session lead-in; keeps the engine's own date filter consistent
        CFG["period"] = {"start": days[10], "end": days[-1]}
    return df


def load_futures():
    fr = {}
    for f in sorted(glob.glob(str(HIST / "_fut" / "NIFTYFUT_*.csv.gz"))):
        fr[os.path.basename(f)[9:-7]] = _read(f)
    if not fr:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume", "ts", "date", "contract"])
    exps = sorted(fr)
    out = []
    for day in sorted({x for d in fr.values() for x in d.date.unique()}):
        for pick in [e for e in exps if (pd.Timestamp(e) - pd.Timestamp(day)).days >= 3] + exps[-1:]:
            g = fr[pick][fr[pick].date == day]
            if len(g):
                out.append(g.assign(contract=pick)); break
    return pd.concat(out).drop_duplicates("ts").reset_index(drop=True)


def day_vwap(spot_day, fut):
    f = fut.set_index("ts")
    cv = cvv = 0.0; out = []
    for ts, c in zip(spot_day.ts, spot_day.close):
        if ts in f.index:
            r = f.loc[ts]; tp = (r.high+r.low+r.close)/3
            cv += tp*r.volume; cvv += r.volume
            vw = cv/cvv if cvv > 0 else r.close
            out.append(c - (r.close - vw))
        else:
            out.append(np.nan)
    return np.array(out)


def load_options():
    opt = {}
    for cf in sorted(glob.glob(str(HIST / "NIFTY" / "*" / "contracts.json"))):
        d = Path(cf).parent; exp = d.name
        for c in json.load(open(cf)):
            f = d / (c["trading_symbol"].replace(" ", "_") + ".csv.gz")
            if not f.exists():
                continue
            o = pd.read_csv(f)
            if not len(o):
                continue
            o["ts"] = o.ts.str[:19]
            o["lot_size"] = int(c.get("lot_size") or 75)
            opt[(exp, float(c["strike_price"]), c["instrument_type"])] = o.drop_duplicates("ts").set_index("ts")[["open", "high", "low", "close", "volume", "oi", "lot_size"]]
    return opt


def load_sectors():
    out = {}
    for f in glob.glob(str(HIST / "_spot" / "Nifty_*_5m.csv.gz")):
        n = os.path.basename(f)[:-10].replace("_", " ")
        out[n] = _read(f)
    return out
