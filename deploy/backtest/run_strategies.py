"""
Historical backtest of the SHADOW strategies (RFP, fib_pivot family, orb15, pivot_break, pdhl_retest, vwap_scalp) on the downloaded
expired-option data. Uses the strategies' own signal functions from scripts/ UNCHANGED (rfp.py, app/engines/fib_pivot/*, app/engines/orb_pivot/signals.py).
Read-only; nothing live is touched.   python3 deploy/backtest/run_strategies.py [--hist DIR] [--out DIR] [--only rfp,fib_pivot]

Simulation (stated assumptions - the live engines also use chain data we do not have):
  * signal on a completed 5m (fib_pivot base/ema20/retest/itm1/4d: 15m) candle; entry = option 1-minute OPEN of the next bar + assumed slippage
  * strike: ATM of the signal candle's close (ITM1 variant: one step in the money); nearest expiry, expiry day skipped (live engines reject it)
  * stop / targets: levels.dynamic_trade_levels (rfp, fib) or orb_pivot.option_levels (orb15 1.5xATR, pivot_break 2.0, pdhl 1.5, vwap_scalp 0.6/0.5) with the SAME ATR
    rules; delta ASSUMED 0.5 (ATM) / 0.6 (ITM1) because no historical greeks; fib 'next level beyond' target cap not applied
  * exits on option 1-minute candles, stop checked before target in the same minute, flat at 15:15; two exit models: T1 (full exit at target 1) and T2 (hold to target 2)
  * max 2 trades per strategy/symbol/day (vwap_scalp 4), one open at a time per strategy/symbol; costs = research/nifty15/config.json (assumed)
  * symbols as in the live config: fib/RFP/pdhl NIFTY,BANKNIFTY,SENSEX,MIDCPNIFTY ; orb15/pivot_break/vwap_scalp NIFTY,BANKNIFTY
"""
import argparse, glob, json, os, sys
from pathlib import Path
import numpy as np, pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
CFG = json.load(open(ROOT / "research" / "nifty15" / "config.json"))
HIST = Path(os.environ.get("BT_HIST") or (Path(os.environ.get("SHADOW_HOME") or Path.home() / "scanner_shadow") / "hist"))
STEP = {"NIFTY": 50, "BANKNIFTY": 100, "SENSEX": 100, "MIDCPNIFTY": 25, "FINNIFTY": 50}
DELTA = {"ATM": 0.5, "ITM1": 0.6}
SL_CFG, CH = CFG["slippage"], CFG["charges"]


def slip(p): return max(SL_CFG["min_points"], SL_CFG["pct_of_price"] / 100 * p)


def charges(buy, sell, date):
    brok = 2 * CH["brokerage_per_order"]
    stt = sell * (CH["stt_sell_pct_from_2026_04_01"] if date >= "2026-04-01" else CH["stt_sell_pct_before_2026_04_01"]) / 100
    txn = (buy + sell) * CH["nse_txn_pct"] / 100; sebi = (buy + sell) * CH["sebi_pct"] / 100
    return brok + stt + txn + sebi + buy * CH["stamp_buy_pct"] / 100 + CH["gst_pct"] / 100 * (brok + txn + sebi)


def mins(ts): return int(ts[11:13]) * 60 + int(ts[14:16])


def load_candles(idx):
    f = HIST / "_spot" / f"{idx}_5m.csv.gz"
    if not f.exists():
        return {}
    d = pd.read_csv(f)
    by = {}
    for r in d.itertuples(index=False):
        by.setdefault(r.timestamp[:10], []).append({"timestamp": r.timestamp[:19], "open": float(r.open), "high": float(r.high),
                                                      "low": float(r.low), "close": float(r.close), "volume": float(r.volume or 0)})
    return {k: v for k, v in by.items() if len(v) >= 60}


def to15(c5):
    out, cur = [], None
    for c in c5:
        m = mins(c["timestamp"]) // 15 * 15
        key = c["timestamp"][:11] + f"{m // 60:02d}:{m % 60:02d}:00"
        if cur is None or cur["timestamp"] != key:
            cur = dict(c, timestamp=key); out.append(cur)
        else:
            cur["high"] = max(cur["high"], c["high"]); cur["low"] = min(cur["low"], c["low"]); cur["close"] = c["close"]; cur["volume"] += c["volume"]
    return out


def load_options(idx):
    opt = {}
    for cf in sorted(glob.glob(str(HIST / idx / "*" / "contracts.json"))):
        d = Path(cf).parent
        for c in json.load(open(cf)):
            f = d / (c["trading_symbol"].replace(" ", "_") + ".csv.gz")
            if not f.exists():
                continue
            o = pd.read_csv(f)
            if not len(o):
                continue
            o["ts"] = o.ts.str[:19]
            o["lot"] = int(c.get("lot_size") or 1)
            opt[(d.name, float(c["strike_price"]), c["instrument_type"])] = o.drop_duplicates("ts").set_index("ts")[["open", "high", "low", "close", "volume", "lot"]]
    return opt


def simulate(ser, ts_entry, day, direction, levels, tail_ts=None):
    """returns dict with outcomes under exit models T1 / T2 or None."""
    if ts_entry not in ser.index:
        return None
    e = ser.loc[ts_entry]
    if e.volume <= 0:
        return None
    entry = e.open + slip(e.open); lot = int(e.lot)
    sl, t1, t2 = levels["stop_loss"], levels["target_1"], levels["target_2"]
    # levels were computed on the signal-time premium; rescale to the actual entry fill
    base = levels["_premium"]; k = entry / base if base else 1
    sl, t1, t2 = sl * k, t1 * k, t2 * k
    res = {}
    after = ser.loc[ts_entry:]
    for model, tgt in (("T1", t1), ("T2", t2)):
        px = kind = None
        first = True
        for ts, r in after.iterrows():
            if r.low <= sl or (not first and r.open <= sl):
                px, kind = (min(r.open, sl) if not first else sl) - slip(sl), "SL"; break
            if r.high >= tgt:
                px, kind = tgt - slip(tgt), "TARGET"; break
            if mins(ts) >= 915:
                px, kind = r.close - slip(r.close), "EOD"; break
            first = False
        if px is None:
            return None
        net = (px - entry) * lot - charges(entry * lot, px * lot, day)
        res[model] = (kind, net, net / (entry * lot) * 100)
    return dict(entry=round(entry, 2), lot=lot, sl=round(sl, 2), t1=round(t1, 2), t2=round(t2, 2), res=res)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--hist"); p.add_argument("--out", default="bt_strat_out"); p.add_argument("--only", help="comma list: rfp,fib_pivot,orb15,pivot_break,pdhl_retest,vwap_scalp")
    p.add_argument("--index", help="comma list to limit indexes")
    p.add_argument("--cuts", help="DEV|VALID|OOS boundaries as DATE1,DATE2 (default: 60%%/80%% of trade dates)")
    a = p.parse_args()
    global HIST
    if a.hist:
        HIST = Path(a.hist)
    import rfp as rfp_mod
    from indicators import compute_atr, compute_ema
    from levels import dynamic_trade_levels
    from app.engines.fib_pivot import pivot_calc, close_confirmation as cc
    import importlib.util                       # load orb_pivot/signals.py by path: the package __init__ pulls in the broker stack (pyotp, credentials)
    _sp = importlib.util.spec_from_file_location("orb_signals", ROOT / "scripts" / "app" / "engines" / "orb_pivot" / "signals.py")
    orb = importlib.util.module_from_spec(_sp); _sp.loader.exec_module(orb)
    FIB = {"fib_pivot": {}, "fib_pivot_ema20": {"ema": 20}, "fib_pivot_5m": {"interval": 5}, "fib_pivot_retest": {"mode": "retest"},
           "fib_pivot_itm1": {"moneyness": "ITM1"}, "fib_pivot_4d": {"pivot_days": 4}}
    # V2 strategies (pre-registered, see docs/STRATEGY_V2_PREREGISTRATION.md): same signal code + day-regime gate (+ confluence), fixed before any V2 result was seen
    V2 = {"fib_pivot_trend_retest": {"mode": "retest", "regime": True, "window": (9 * 60 + 45, 13 * 60 + 30)},
          "fib_pivot_confluence": {"pivot_days": 4, "regime": True, "confluence": True, "window": (9 * 60 + 45, 13 * 60 + 30)}}
    old = {"rfp", "fib_pivot", "orb15", "pivot_break", "pdhl_retest", "vwap_scalp"}
    want = set(a.only.split(",")) if a.only else old
    fib_sel = {k: v for k, v in {**FIB, **V2}.items() if (k in want) or (k in FIB and "fib_pivot" in want and k not in V2)}
    rows = []
    indexes = a.index.split(",") if a.index else ["NIFTY", "BANKNIFTY", "SENSEX", "MIDCPNIFTY"]
    for idx in indexes:
        c5 = load_candles(idx)
        if not c5:
            print(f"{idx}: no spot file, skipped"); continue
        opt = load_options(idx)
        if not opt:
            print(f"{idx}: no option files, skipped"); continue
        expiries = sorted({k[0] for k in opt})
        days = sorted(c5)
        c15 = {d: to15(c5[d]) for d in days}
        daily = {d: (max(c["high"] for c in c5[d]), min(c["low"] for c in c5[d]), c5[d][-1]["close"]) for d in days}
        print(f"{idx}: {len(days)} sessions {days[0]}..{days[-1]} | option series {len(opt)}", flush=True)
        for di, day in enumerate(days):
            if di < 5:
                continue
            exp = next((e for e in expiries if e >= day), None)
            if exp is None or exp == day:
                continue
            prevs = days[max(0, di - 6):di]
            pH, pL, pC = daily[prevs[-1]]
            today5, today15 = c5[day], c15[day]
            tail5 = [c for d in prevs[-3:] for c in c5[d]]; tail15 = [c for d in prevs[-5:] for c in c15[d]]
            open_until = {}; count = {}

            def trade(strat, i, sig, interval, ent_candles, sel, mode_levels, sym_cap=2):
                key = (strat, idx)
                if count.get((key, day), 0) >= sym_cap:
                    return
                bar_min = 15 if interval == 15 else 5
                if ent_candles[i]["timestamp"] <= open_until.get(key, ""):
                    return
                t_entry = mins(ent_candles[i]["timestamp"]) + bar_min
                ts_entry = f"{day}T{t_entry // 60:02d}:{t_entry % 60:02d}:00"
                if t_entry >= 915:
                    return
                spot = ent_candles[i]["close"]; atm = round(spot / STEP[idx]) * STEP[idx]
                direction = sig["direction"]
                strike = atm if sel == "ATM" else (atm - STEP[idx] if direction == "CE" else atm + STEP[idx])
                ser = opt.get((exp, float(strike), direction))
                if ser is None or ts_entry not in ser.index:
                    return
                prem = float(ser.loc[ts_entry].open)
                atr = compute_atr(ent_candles[: i + 1])
                if not atr or prem <= 0:
                    return
                lv = mode_levels(prem, atr, DELTA[sel], direction, spot, sig)
                lv["_premium"] = prem
                r = simulate(ser, ts_entry, day, direction, lv)
                if r is None:
                    return
                count[(key, day)] = count.get((key, day), 0) + 1
                exit_ts = ts_entry  # block overlapping trades until the T1-model exit is unknown -> block 30 minutes
                open_until[key] = f"{day}T{min(t_entry + 30, 914) // 60:02d}:{min(t_entry + 30, 914) % 60:02d}:00"
                for model, (kind, net, pct) in r["res"].items():
                    rows.append(dict(strategy=strat, index=idx, date=day, direction=direction, model=model, kind=kind,
                                     net=round(net, 1), pct=round(pct, 2), entry=r["entry"], lot=r["lot"], level=sig.get("level_name", "")))

            dyn = lambda prem, atr, dl, d, spot, sig: dynamic_trade_levels(prem, atr, dl, d, spot, None)
            if "rfp" in want and idx in rfp_mod.NSE_SYMBOLS:
                for i in range(rfp_mod.MIN_CANDLES_FOR_REGIME, len(today5)):
                    if not (rfp_mod.PARAMS[idx]["window"][0] <= mins(today5[i]["timestamp"]) <= rfp_mod.PARAMS[idx]["window"][1]):
                        continue
                    t = today5[: i + 1]; allc = (tail5 + t)[-80:]
                    atr = compute_atr(allc)
                    sig = rfp_mod.detect(idx, t, allc, atr) if atr else None
                    if sig:
                        trade("rfp", i, sig, 5, today5, "ATM", dyn)
            ts5 = {c["timestamp"]: j for j, c in enumerate(today5)}

            def regime_gate(direction, end_ts5):
                """RFP day-regime vote using 5m candles up to end_ts5 (inclusive); CE needs UP, PE needs DOWN (and the instrument's pe_min_score)."""
                j = ts5.get(end_ts5)
                if j is None or j + 1 < rfp_mod.MIN_CANDLES_FOR_REGIME:
                    return False
                t5 = today5[: j + 1]; atr5 = compute_atr((tail5 + t5)[-80:])
                if not atr5:
                    return False
                rg = rfp_mod.regime(t5, atr5)
                if direction == "CE":
                    return rg["regime"] == "UP"
                return rg["regime"] == "DOWN" and abs(rg["score"]) >= rfp_mod.PARAMS.get(idx, {"pe_min_score": 3})["pe_min_score"]

            if "vwap_trend_pullback" in want and idx in rfp_mod.NSE_SYMBOLS:
                w0, w1 = 9 * 60 + 45, 14 * 60
                for i in range(orb.SCALP_MIN_CANDLES, len(today5)):
                    if not (w0 <= mins(today5[i]["timestamp"]) <= w1):
                        continue
                    sig = orb.detect_vwap_scalp(today5[: i + 1], (w0, w1))
                    if sig and regime_gate(sig["direction"], today5[i]["timestamp"]):
                        trade("vwap_trend_pullback", i, sig, 5, today5, "ATM", dyn, 2)
            if fib_sel:
                prevd = [daily[d] for d in prevs]
                for name, v in fib_sel.items():
                    iv = v.get("interval", 15); ema_p = v.get("ema", 9); mode = v.get("mode", "cross"); mny = v.get("moneyness", "ATM")
                    pd_n = v.get("pivot_days", 1)
                    cs_today, cs_tail = (today5, tail5) if iv == 5 else (today15, tail15)
                    pv_sets = [pivot_calc.compute_fibonacci_pivots(*prevd[-1 - k]) for k in range(pd_n)]
                    w0, w1 = v.get("window", (9 * 60 + 30, 14 * 60 + 30))
                    for i in range(1, len(cs_today)):
                        m = mins(cs_today[i]["timestamp"])
                        if m < w0 or m > w1:
                            continue
                        allc = (cs_tail + cs_today[: i + 1])[-(60 if iv == 5 else 30):]
                        if len(allc) < max(ema_p, 14) + 2:
                            continue
                        closes = [c["close"] for c in allc]; ema = compute_ema(closes, ema_p); atr = compute_atr(allc)
                        if ema is None or not atr:
                            continue
                        for direction in ("CE", "PE"):
                            last = allc[-1]["close"]
                            if (direction == "CE" and not last > ema) or (direction == "PE" and not last < ema):
                                continue
                            if pd_n > 1:
                                cf = cc.detect_close_confirmation_multi(allc, pv_sets, direction)
                            elif mode == "retest":
                                cf = cc.detect_retest(allc, pv_sets[0], direction, atr)
                            else:
                                cf = cc.detect_close_confirmation(allc, pv_sets[0], direction)
                            if cf.get("confirmed"):
                                if v.get("confluence"):      # >=1 other level (any day's pivot set, same side) within 0.25 ATR of the crossed level
                                    near = sum(1 for x in cf.get("pool", []) if 0 < abs(x - cf["level_value"]) <= 0.25 * atr) + sum(1 for x in cf.get("pool", []) if x == cf["level_value"]) - 1
                                    if near < 1:
                                        continue
                                if v.get("regime"):
                                    b = mins(cs_today[i]["timestamp"]) + (15 if iv == 15 else 5) - 5
                                    if not regime_gate(direction, f"{day}T{b // 60:02d}:{b % 60:02d}:00"):
                                        continue
                                sig = {"direction": direction, "level_name": cf["level_name"]}
                                trade(name, i, sig, iv, cs_today, mny, dyn)
            if "orb15" in want and idx in ("NIFTY", "BANKNIFTY"):
                seen = False
                for i in range(orb.OR_CANDLES + 1, len(today5)):
                    sig = orb.detect_orb15(today5[: i + 1], pC)
                    if sig and sig["signal_index"] == i and not seen:
                        seen = True
                        trade("orb15", i, sig, 5, today5, "ATM", lambda pr, at, dl, d, sp, sg: orb.option_levels(pr, dl, at, 1.5), 1)
            if "pivot_break" in want and idx in ("NIFTY", "BANKNIFTY"):
                seen = False
                for i in range(4, len(today5)):
                    sig = orb.detect_pivot_break(today5[: i + 1], pH, pL, pC)
                    if sig and sig["signal_index"] == i and not seen:
                        seen = True
                        trade("pivot_break", i, sig, 5, today5, "ATM", lambda pr, at, dl, d, sp, sg: orb.option_levels(pr, dl, at, 2.0), 1)
            if "pdhl_retest" in want:
                seen = False
                for i in range(8, len(today5)):
                    if mins(today5[i]["timestamp"]) > orb.PDHL_LAST_SIGNAL_MINS:
                        break
                    sig = orb.detect_pdhl_retest(today5[: i + 1], pH, pL)
                    if sig and not seen:
                        seen = True
                        trade("pdhl_retest", i, sig, 5, today5, "ATM", lambda pr, at, dl, d, sp, sg: orb.option_levels(pr, dl, at, 1.5), 1)
            if "vwap_scalp" in want and idx in ("NIFTY", "BANKNIFTY"):
                for i in range(orb.SCALP_MIN_CANDLES, len(today5)):
                    sig = orb.detect_vwap_scalp(today5[: i + 1])
                    if sig:
                        trade("vwap_scalp", i, sig, 5, today5, "ATM", lambda pr, at, dl, d, sp, sg: orb.option_levels(pr, dl, at, 0.6, 0.5), 4)
            if di % 60 == 0:
                print(f"  {idx} {day} trades so far {len(rows) // 2}", flush=True)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    T = pd.DataFrame(rows)
    if not len(T):
        print("no trades"); return
    T.to_csv(out / "strategy_trades.csv", index=False)
    alld = sorted(T.date.unique()); n = len(alld); cut1, cut2 = alld[int(n * 0.6)], alld[int(n * 0.8)]
    if a.cuts:
        cut1, cut2 = a.cuts.split(",")
    T["period"] = np.where(T.date < cut1, "DEV", np.where(T.date < cut2, "VALID", "OOS"))
    rng = np.random.default_rng(7)

    def agg(t):
        if not len(t):
            return None
        wins = (t.net > 0).mean() * 100
        bs = []
        dl = [g.pct.values for _, g in t.groupby("date")]
        for _ in range(2000):
            v = np.concatenate([dl[i] for i in rng.integers(0, len(dl), len(dl))]); bs.append(v.mean())
        return dict(n=len(t), days=t.date.nunique(), win=round(wins, 1), net_pct=round(t.pct.mean(), 2), ci_lo=round(np.percentile(bs, 5), 2),
                    ci_hi=round(np.percentile(bs, 95), 2), net_rs=round(t.net.mean()), pf=round(t[t.net > 0].net.sum() / max(abs(t[t.net <= 0].net.sum()), 1), 2))
    res = []
    for (s, m), t in T.groupby(["strategy", "model"]):
        for per in ("ALL", "DEV", "VALID", "OOS"):
            r = agg(t if per == "ALL" else t[t.period == per])
            if r: res.append(dict(strategy=s, model=m, period=per, **r))
    S = pd.DataFrame(res); S.to_csv(out / "strategy_summary.csv", index=False)
    byidx = []
    for (s, i_, m), t in T[T.model == "T1"].groupby(["strategy", "index", "model"]):
        r = agg(t)
        if r: byidx.append(dict(strategy=s, index=i_, **r))
    pd.DataFrame(byidx).to_csv(out / "strategy_by_index.csv", index=False)
    pd.set_option("display.width", 220); pd.set_option("display.max_rows", 500)
    print(f"\nperiods: DEV < {cut1} <= VALID < {cut2} <= OOS | model T1 = exit at target 1, T2 = hold to target 2 | pct = % of premium per trade, net of assumed costs")
    print(S[S.model == "T1"].drop(columns=["model"]).to_string(index=False))
    print("\nmodel T2, ALL periods:")
    print(S[(S.model == "T2") & (S.period == "ALL")].drop(columns=["model", "period"]).to_string(index=False))
    print("\nby index (T1, ALL):")
    print(pd.DataFrame(byidx).to_string(index=False))
    V2N = {"vwap_trend_pullback", "fib_pivot_trend_retest", "fib_pivot_confluence"}
    if V2N & set(T.strategy):
        print("\nPRE-REGISTERED ACCEPTANCE (V2): VALID+OOS (dates >= %s), model T1: n>=100, mean net %% > +3, 90%% CI low > 0, and OOS mean > 0" % cut1)
        for s_ in sorted(V2N & set(T.strategy)):
            t = T[(T.strategy == s_) & (T.model == "T1") & (T.period != "DEV")]
            r, ro = agg(t), agg(t[t.period == "OOS"])
            ok = bool(r and r["n"] >= 100 and r["net_pct"] > 3 and r["ci_lo"] > 0 and ro and ro["net_pct"] > 0)
            print(f"  {s_:26} VALID+OOS n={r['n'] if r else 0} net={r['net_pct'] if r else None}% CI[{r['ci_lo'] if r else None},{r['ci_hi'] if r else None}] OOS n={ro['n'] if ro else 0} net={ro['net_pct'] if ro else None}%  -> {'PASS' if ok else 'FAIL (drop, no re-tuning)'}")
    print(f"\nfiles in {out}/")


if __name__ == "__main__":
    main()
