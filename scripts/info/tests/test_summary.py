import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import info_summary as S  # noqa: E402

NSE = {"timestamp": "11-Dec-2026 15:30:00", "advances": 30, "declines": 20, "data": [
    {"index": "NIFTY 50", "last": 25921.8, "variation": 202.35, "percentChange": 0.79, "previousClose": 25719.45},
    {"index": "NIFTY BANK", "last": 64552.9, "variation": 683.35, "percentChange": 1.07, "previousClose": 63869.55},
    {"index": "INDIA VIX", "last": 14.85, "variation": 0.33, "percentChange": 2.23, "previousClose": 14.52}]}
UP = {"data": {"BSE_INDEX:SENSEX": {"last_price": 84605.19, "net_change": 765.42}, "NSE_INDEX:Nifty 50": {"last_price": 25921.8, "net_change": 202.35}}}
LA = {"NIFTY": {"data": [{"symbol": "AXISBANK", "ltp": 1200, "perChange": 3.05}, {"symbol": "TMPV", "ltp": 400, "perChange": 3.35}, {"symbol": "INFY", "ltp": 1500, "perChange": -1.95}]}}


def test_indices_and_upstox_fallback():
    idx, adv, dec, stamp = S.indices_from_nse(NSE)
    assert idx["Nifty 50"]["pct"] == 0.79 and adv == 30 and stamp.startswith("11-Dec")
    up = S.indices_from_upstox(UP)
    assert up["Sensex"]["last"] == 84605.19 and abs(up["Sensex"]["pct"] - 0.91) < 0.01


def test_movers_sorted():
    assert [m["symbol"] for m in S.movers(LA, "gainers")][:2] == ["TMPV", "AXISBANK"]
    assert [m["symbol"] for m in S.movers(LA, "losers")][0] == "INFY"


def test_text():
    idx, *_ = S.indices_from_nse(NSE)
    doc = {"date": "2026-12-11", "indices": list(idx.values()), "gainers": S.movers(LA, "gainers"), "losers": S.movers(LA, "losers")}
    t, b = S.text(doc)
    assert t == "Market close · Fri 11 Dec" and "Nifty 50 25,921.80 (+0.79%)" in b and "Top gainers: TMPV +3.4%" in b
