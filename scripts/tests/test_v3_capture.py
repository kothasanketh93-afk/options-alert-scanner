import gzip, json
from datetime import datetime, timezone, timedelta

import candle_archive
from trade_record import new_trade_record

IST = timezone(timedelta(hours=5, minutes=30))


def _setup(**kw):
    s = {"symbol": "NIFTY", "direction": "PE", "moneyness": "ATM", "instrument_key": "k", "strike": 25000, "expiry": "2026-12-08",
         "spot_price": 25000, "alert_premium": 100, "entry_low": 99, "entry_high": 101, "stop_loss": 90, "target_1": 115,
         "target_2": 125, "session": "x", "grade": "S", "trade_score": 50, "probability_pct": None, "confidence_score": 5,
         "risk_score": 5, "reward_score": 5, "expected_rr": "1:2", "factor_checklist": [], "confidence_stars": "", "confidence_label": "",
         "risk_rating": "", "risk_label": "", "expected_holding_minutes": (10, 20), "why_reasons": []}
    s.update(kw)
    return s


def test_ctx_captured_with_days_to_expiry():
    t = new_trade_record(_setup(delta=0.5, atr=40.0, pivot_level_name="S1"), "id1", datetime(2026, 12, 2, 10, 0, tzinfo=IST), "T1")
    assert t["ctx"]["delta"] == 0.5 and t["ctx"]["atr"] == 40.0 and t["ctx"]["pivot_level_name"] == "S1"
    assert t["ctx"]["days_to_expiry"] == 6


def test_no_ctx_when_engine_gave_nothing():
    s = _setup(); s["expiry"] = ""
    assert "ctx" not in new_trade_record(s, "id2", datetime(2026, 12, 2, 10, 0, tzinfo=IST), "T2")


def test_underlying_archive_roundtrip(tmp_path):
    candle_archive._UBUF.clear()
    candle_archive.record_underlying("NSE_INDEX|Nifty 50", "5minute",
                                     [{"timestamp": "2026-12-02T09:15:00+05:30", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10}])
    p = tmp_path / "u.json.gz"
    assert candle_archive.flush_underlying(p) == 1
    assert json.loads(gzip.open(p, "rt").read())["NSE_INDEX|Nifty 50|5minute"]["09:15"] == [1, 2, 0.5, 1.5, 10]
