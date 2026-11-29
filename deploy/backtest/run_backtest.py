"""
Run the existing research/nifty15 option-premium backtest (S1..S10) on the downloaded expired-option data. Read-only; touches nothing live.
  pip3 install --break-system-packages pandas numpy      (matplotlib optional)
  python3 deploy/backtest/run_backtest.py [--hist DIR] [--out DIR] [--strategies S2,S3]
Rules are the FROZEN rules in research/nifty15 (+15/-10 points, 1 trade/day/strategy, assumed slippage/charges in config.json).
No parameter is tuned here. Output: trades.csv, skipped.csv, summary.csv and a printed table split DEV 60% / VALID 20% / OOS 20% (by date).
"""
import argparse, os, sys, types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "research" / "nifty15"))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--hist"); p.add_argument("--out", default="bt_out"); p.add_argument("--strategies", help="comma list of ids like S2,S3 (default all)")
    a = p.parse_args()
    if a.hist:
        os.environ["BT_HIST"] = a.hist
    try:
        import matplotlib  # noqa: F401
    except ImportError:                                   # report.py imports it for charts only
        for m in ("matplotlib", "matplotlib.pyplot"):
            sys.modules[m] = types.ModuleType(m)
        sys.modules["matplotlib"].use = lambda *x, **k: None
    import bt_data
    sys.modules["data"] = bt_data
    import pandas as pd
    import engine, report
    from strategies import STRATS

    def pick_contract(opt, expiries, day, spot, d, sel):          # same as engine's, step from bt_data
        exp = next((e for e in expiries if e >= day), None)
        if exp is None: return None
        atm = round(spot/bt_data.STEP)*bt_data.STEP
        strike = atm if sel == "ATM" else (atm-bt_data.STEP if d == 1 else atm+bt_data.STEP)
        ser = opt.get((exp, float(strike), "CE" if d == 1 else "PE"))
        return None if ser is None else (exp, strike, ser)
    engine.pick_contract = pick_contract

    spot = bt_data.load_spot(); fut = bt_data.load_futures(); sec = bt_data.load_sectors(); opt = bt_data.load_options()
    days = sorted(spot.date.unique())
    print(f"spot sessions {len(days)} ({days[0]}..{days[-1]}) | futures sessions {fut.date.nunique() if len(fut) else 0} | sectors {len(sec)} | option series {len(opt)}", flush=True)
    if not len(fut):
        print("WARNING: no futures data -> VWAP-based strategies (S1, S6, regime filter) will not fire. Run download_spot.py --only futures.", flush=True)
    strat = STRATS
    if a.strategies:
        want = tuple(x.strip() for x in a.strategies.split(","))
        strat = {k: v for k, v in STRATS.items() if k.startswith(want)}
    ctxs = engine.build_contexts(spot, fut, sec)
    T, sk = engine.run(spot, fut, sec, opt, ctxs, strat)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    sk.to_csv(out / "skipped.csv", index=False)
    if not len(T):
        print("no trades produced"); print(sk.groupby("reason").size().to_string() if len(sk) else ""); return
    T = report.assign_split(T, sorted(ctxs))
    T.to_csv(out / "trades.csv", index=False)
    S = report.summary_table(T); S.to_csv(out / "summary.csv", index=False)
    v = S[(S.sel == "ATM")]
    cols = ["strategy", "regime_filter", "period", "trades", "target_hit_rate", "expectancy", "net_pnl", "profit_factor", "t_stat"]
    pd.set_option("display.width", 220); pd.set_option("display.max_rows", 500)
    print(v[[c for c in cols if c in v.columns]].to_string(index=False))
    print("\nskipped reasons:\n" + (sk.groupby("reason").size().to_string() if len(sk) else "none"))
    print(f"\nfiles in {out}/ : trades.csv summary.csv skipped.csv")


if __name__ == "__main__":
    main()
