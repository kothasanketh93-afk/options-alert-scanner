"""
Per-index strategy search with WALK-FORWARD discipline (no peeking), on the downloaded expired-option data. Read-only; nothing live is touched.
  python3 deploy/backtest/tune_per_index.py [--hist DIR] [--out DIR] [--index NIFTY,BANKNIFTY,SENSEX,MIDCPNIFTY]

For EACH index separately: 4 rule families x a SMALL structural grid (stop 1.0/1.5 ATR, target 1.5/2.5 ATR, morning/full-day window = 16 configs per family):
  trend_pullback  day-regime (RFP vote) + EMA9/21 pullback trigger                       (replaces the old ema_cross / ema_pb / vwap family)
  orb_gap         opening-range break in the direction of the gap (orb15 rule)           (orb15 / gap_orb)
  level_break     fresh close through R1/S1/PDH/PDL with the day regime aligned          (pivot_break / pdhl / fib cross)
  chop_fade       on CHOP days, reject-and-return after a break of the opening range     (replaces sweep / bos / order_block - the failing reversal family)
Protocol (fixed before any result): the index's sessions are split by date 60% DEV / 20% VALID / 20% OOS.
  1. per family pick the config with the best DEV mean net % (needs n>=40 on DEV)      <- the only place parameters are chosen
  2. the family winner must also be > 0 on VALID (n>=20); among those, the one with the best DEV+VALID mean is the index candidate
  3. OOS is looked at ONCE for that candidate. PASS = VALID+OOS n>=60, mean net > +2% of premium, 90% bootstrap CI low > 0, OOS mean > 0.
  PASS -> frozen as <INDEX>_<family>_v2 for a FORWARD December shadow (paper). FAIL -> "no edge found for this index"; nothing is re-tuned.
Costs/slippage/delta assumptions as in run_strategies.py. With 16 x 4 = 64 configs per index some DEV winners will be luck; VALID/OOS are the defence.
"""
import argparse, json, sys
from pathlib import Path
import numpy as np, pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parents[1] / "scripts"))
import run_strategies as rs  # noqa: E402

GRID = [(sm, tm, win) for sm in (1.0, 1.5) for tm in (1.5, 2.5) for win in ("morning", "full")]
WIN = {"morning": (570, 720), "full": (570, 840)}          # entry-signal minute-of-day range (09:30-12:00 / 09:30-14:00)
FAMILIES = ("trend_pullback", "orb_gap", "level_break", "chop_fade")


def series_arrays(opt):
    out = {}
    for k, o in opt.items():
        ts = o.index.values.astype(str)
        out[k] = dict(ts=ts, m=np.array([rs.mins(t) for t in ts]), o=o.open.values, h=o.high.values, l=o.low.values, c=o.close.values, v=o.volume.values, lot=int(o.lot.iloc[0]))
    return out


def sim(S, ts_entry, day, atr, sm, tm):
    p0 = int(np.searchsorted(S["ts"], ts_entry))
    if p0 >= len(S["ts"]) or S["ts"][p0] != ts_entry or S["v"][p0] <= 0:
        return None
    prem = float(S["o"][p0]); entry = prem + rs.slip(prem); lot = S["lot"]
    d = 0.5 * atr
    k = entry / prem
    sl = max(prem - d * sm, prem * 0.5) * k; tg = (prem + d * tm) * k
    end = p0 + int(np.argmax(S["m"][p0:] >= 915)) if (S["m"][p0:] >= 915).any() else len(S["ts"]) - 1
    lo, hi = S["l"][p0:end + 1], S["h"][p0:end + 1]
    i_sl = int(np.argmax(lo <= sl)) if (lo <= sl).any() else 10 ** 9
    i_tg = int(np.argmax(hi >= tg)) if (hi >= tg).any() else 10 ** 9
    if i_sl == 10 ** 9 and i_tg == 10 ** 9:
        px = S["c"][end] - rs.slip(S["c"][end])
    elif i_sl <= i_tg:
        px = (sl if i_sl == 0 else min(S["o"][p0 + i_sl], sl)) - rs.slip(sl)
    else:
        px = tg - rs.slip(tg)
    net = (px - entry) * lot - rs.charges(entry * lot, px * lot, day)
    return net, net / (entry * lot) * 100


def gen_signals(idx, c5, days, opt_exps, rfp_mod, orb, cc, pivot_calc, compute_atr):
    sigs = []
    for di, day in enumerate(days):
        if di < 6:
            continue
        exp = next((e for e in opt_exps if e >= day), None)
        if exp is None or exp == day:
            continue
        prevs = days[di - 6:di]
        pdays = [(max(c["high"] for c in c5[d]), min(c["low"] for c in c5[d]), c5[d][-1]["close"]) for d in prevs]
        pH, pL, pC = pdays[-1]
        today = c5[day]; tail = [c for d in prevs[-3:] for c in c5[d]]
        piv = orb.classic_pivots(pH, pL, pC)
        par = rfp_mod.PARAMS.get(idx, {"pe_min_score": 3})
        seen = {"orb_gap": False}
        for i in range(rfp_mod.MIN_CANDLES_FOR_REGIME, len(today)):
            m = rs.mins(today[i]["timestamp"])
            if m < 570 or m > 840:
                continue
            t = today[: i + 1]; allc = (tail + t)[-80:]
            atr = compute_atr(allc)
            if not atr:
                continue
            rg = rfp_mod.regime(t, atr)
            base = dict(day=day, i=i, atr=atr, spot=today[i]["close"], exp=exp, m=m)
            # trend_pullback
            if rg["regime"] in ("UP", "DOWN"):
                dr = "CE" if rg["regime"] == "UP" else "PE"
                if dr == "CE" or abs(rg["score"]) >= par["pe_min_score"]:
                    s = rfp_mod.base.detect_ema_pullback(allc, (570, 840), 9, 21, 24)
                    if s and s["direction"] == dr:
                        sigs.append(dict(base, family="trend_pullback", direction=dr))
            # orb_gap (first fresh break only)
            if not seen["orb_gap"]:
                s = orb.detect_orb15(t, pC)
                if s and s["signal_index"] == i:
                    seen["orb_gap"] = True
                    sigs.append(dict(base, family="orb_gap", direction=s["direction"]))
            # level_break: fresh close through R1/S1/PDH/PDL aligned with the regime
            if rg["regime"] in ("UP", "DOWN") and i >= 1:
                c, pc = t[-1]["close"], t[-2]["close"]
                up = any(pc <= lv < c for lv in (piv["R1"], pH))
                dn = any(pc >= lv > c for lv in (piv["S1"], pL))
                if up and rg["regime"] == "UP":
                    sigs.append(dict(base, family="level_break", direction="CE"))
                elif dn and rg["regime"] == "DOWN" and abs(rg["score"]) >= par["pe_min_score"]:
                    sigs.append(dict(base, family="level_break", direction="PE"))
            # chop_fade: CHOP day, previous candle closed beyond the opening range, this one rejects back inside
            if rg["regime"] == "CHOP" and i >= rfp_mod.OR_CANDLES + 1:
                orc = today[:rfp_mod.OR_CANDLES]
                hi_, lo_ = max(x["high"] for x in orc), min(x["low"] for x in orc)
                pv, cu = today[i - 1], today[i]
                if pv["close"] > hi_ and cu["close"] < hi_ and cu["close"] < cu["open"]:
                    sigs.append(dict(base, family="chop_fade", direction="PE"))
                elif pv["close"] < lo_ and cu["close"] > lo_ and cu["close"] > cu["open"]:
                    sigs.append(dict(base, family="chop_fade", direction="CE"))
    return sigs


def run_config(idx, sigs, arr, cfg):
    sm, tm, win = cfg; w0, w1 = WIN[win]
    rows = []; cnt = {}; busy = {}
    for s in sorted(sigs, key=lambda x: (x["day"], x["i"])):
        if not (w0 <= s["m"] <= w1):
            continue
        if cnt.get(s["day"], 0) >= 2 or s["m"] < busy.get(s["day"], 0):
            continue
        t_entry = s["m"] + 5
        if t_entry >= 885:
            continue
        step = rs.STEP[idx]; strike = round(s["spot"] / step) * step
        S = arr.get((s["exp"], float(strike), s["direction"]))
        if S is None:
            continue
        r = sim(S, f"{s['day']}T{t_entry // 60:02d}:{t_entry % 60:02d}:00", s["day"], s["atr"], sm, tm)
        if r is None:
            continue
        cnt[s["day"]] = cnt.get(s["day"], 0) + 1; busy[s["day"]] = s["m"] + 30
        rows.append((s["day"], r[0], r[1]))
    return pd.DataFrame(rows, columns=["date", "net", "pct"])


def stats(t, rng):
    if not len(t):
        return None
    dl = [g.pct.values for _, g in t.groupby("date")]
    bs = [np.concatenate([dl[i] for i in rng.integers(0, len(dl), len(dl))]).mean() for _ in range(1500)]
    return dict(n=len(t), days=t.date.nunique(), win=round((t.net > 0).mean() * 100, 1), pct=round(t.pct.mean(), 2), lo=round(np.percentile(bs, 5), 2),
                hi=round(np.percentile(bs, 95), 2), rs=round(t.net.mean()), pf=round(t[t.net > 0].net.sum() / max(abs(t[t.net <= 0].net.sum()), 1), 2))


def main():
    p = argparse.ArgumentParser(); p.add_argument("--hist"); p.add_argument("--out", default="bt_tune_out"); p.add_argument("--index", default="NIFTY,BANKNIFTY,SENSEX,MIDCPNIFTY")
    a = p.parse_args()
    if a.hist:
        rs.HIST = Path(a.hist)
    import rfp as rfp_mod
    from indicators import compute_atr
    from app.engines.fib_pivot import pivot_calc, close_confirmation as cc
    import importlib.util
    sp = importlib.util.spec_from_file_location("orb_signals", rs.ROOT / "scripts" / "app" / "engines" / "orb_pivot" / "signals.py")
    orb = importlib.util.module_from_spec(sp); sp.loader.exec_module(orb)
    rng = np.random.default_rng(11)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    allrows, verdicts = [], []
    for idx in a.index.split(","):
        c5 = rs.load_candles(idx); opt = rs.load_options(idx)
        if not c5 or not opt:
            print(f"{idx}: no data, skipped"); continue
        arr = series_arrays(opt); exps = sorted({k[0] for k in opt})
        # option coverage starts with the earliest option timestamp across series
        starts = [S["ts"][0][:10] for S in arr.values()]
        days = [d for d in sorted(c5) if d >= min(starts)]
        n = len(days); c1, c2 = days[int(n * 0.6)], days[int(n * 0.8)]
        print(f"{idx}: {n} sessions with option data {days[0]}..{days[-1]} | DEV < {c1} <= VALID < {c2} <= OOS", flush=True)
        sigs = gen_signals(idx, c5, days, exps, rfp_mod, orb, cc, pivot_calc, compute_atr)
        print(f"  raw signals: " + ", ".join(f"{f}={sum(1 for s in sigs if s['family'] == f)}" for f in FAMILIES), flush=True)
        winners = []
        for fam in FAMILIES:
            fs = [s for s in sigs if s["family"] == fam]
            best = None
            for cfg in GRID:
                T = run_config(idx, fs, arr, cfg)
                if not len(T):
                    continue
                per = {"DEV": T[T.date < c1], "VALID": T[(T.date >= c1) & (T.date < c2)], "OOS": T[T.date >= c2]}
                st = {k: stats(v, rng) for k, v in per.items()}
                for k, v in st.items():
                    if v:
                        allrows.append(dict(index=idx, family=fam, stop=cfg[0], target=cfg[1], window=cfg[2], period=k, **v))
                if st["DEV"] and st["DEV"]["n"] >= 40 and (best is None or st["DEV"]["pct"] > best[1]["DEV"]["pct"]):
                    best = (cfg, st, T)
            if best:
                winners.append((fam, best))
        # step 2: winners must be > 0 on VALID; candidate = best DEV+VALID mean
        cands = []
        for fam, (cfg, st, T) in winners:
            v = st["VALID"]
            print(f"  {fam:15} DEV-best cfg stop={cfg[0]} tgt={cfg[1]} {cfg[2]:7} | DEV n={st['DEV']['n']} {st['DEV']['pct']:+.2f}% | VALID n={v['n'] if v else 0} {v['pct'] if v else float('nan'):+.2f}%", flush=True)
            if v and v["n"] >= 20 and v["pct"] > 0:
                dv = T[T.date < c2]; cands.append((dv.pct.mean(), fam, cfg, T))
        if not cands:
            verdicts.append((idx, "-", "-", "no family/config survived DEV->VALID: NO EDGE FOUND (nothing re-tuned)")); continue
        _, fam, cfg, T = max(cands, key=lambda x: x[0])
        vo = T[T.date >= c1]; o = T[T.date >= c2]
        s_vo, s_o = stats(vo, rng), stats(o, rng)
        ok = bool(s_vo and s_vo["n"] >= 60 and s_vo["pct"] > 2 and s_vo["lo"] > 0 and s_o and s_o["pct"] > 0)
        verdicts.append((idx, fam, f"stop={cfg[0]} tgt={cfg[1]} {cfg[2]}", f"VALID+OOS n={s_vo['n'] if s_vo else 0} net={s_vo['pct'] if s_vo else None}% CI[{s_vo['lo'] if s_vo else None},{s_vo['hi'] if s_vo else None}] OOS n={s_o['n'] if s_o else 0} net={s_o['pct'] if s_o else None}% -> " + (f"PASS: freeze as {idx}_{fam}_v2 for FORWARD shadow" if ok else "FAIL: no edge found (nothing re-tuned)")))
    pd.DataFrame(allrows).to_csv(out / "tune_all_configs.csv", index=False)
    print("\n=== VERDICT PER INDEX (OOS looked at once, for the single DEV+VALID candidate) ===")
    for v in verdicts:
        print(f"{v[0]:11} {v[1]:15} {v[2]:26} {v[3]}")
    pd.DataFrame(verdicts, columns=["index", "family", "config", "verdict"]).to_csv(out / "tune_verdicts.csv", index=False)
    print(f"\nfiles in {out}/")


if __name__ == "__main__":
    main()
