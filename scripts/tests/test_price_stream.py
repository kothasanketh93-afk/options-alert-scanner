import json
import price_stream as ps


def test_parse_feeds_ltpc_and_full():
    by = {"NSE_INDEX|Nifty 50": "NIFTY", "MCX_FO|1": "CRUDEOIL", "BSE_INDEX|SENSEX": "SENSEX"}
    msg = {"type": "live_feed", "feeds": {
        "NSE_INDEX|Nifty 50": {"ltpc": {"ltp": 25000.5, "cp": 24900}},
        "MCX_FO|1": {"fullFeed": {"marketFF": {"ltpc": {"ltp": 5321}}}},
        "BSE_INDEX|SENSEX": {"fullFeed": {"indexFF": {"ltpc": {"ltp": 82000, "cp": 82100}}}},
        "OTHER|9": {"ltpc": {"ltp": 1}}}}
    r = ps.parse_feeds(msg, by)
    assert r["NIFTY"] == {"ltp": 25000.5, "prev": 24900.0, "chg": 0.4}
    assert r["CRUDEOIL"]["chg"] is None and r["SENSEX"]["chg"] == -0.12 and "OTHER" not in r
    assert ps.parse_feeds({}, by) == {} and ps.parse_feeds(None, by) == {}


def test_resolve_mcx_nearest_future():
    rows = [{"segment": "MCX_FO", "instrument_type": "FUT", "underlying_symbol": "CRUDEOIL", "expiry": 200, "instrument_key": "MCX_FO|b"},
            {"segment": "MCX_FO", "instrument_type": "FUT", "underlying_symbol": "CRUDEOIL", "expiry": 150, "instrument_key": "MCX_FO|a"},
            {"segment": "MCX_FO", "instrument_type": "FUT", "underlying_symbol": "CRUDEOIL", "expiry": 50, "instrument_key": "MCX_FO|old"},
            {"segment": "MCX_FO", "instrument_type": "OPTFUT", "underlying_symbol": "GOLD", "expiry": 150, "instrument_key": "MCX_FO|opt"}]
    assert ps.resolve_mcx(rows, 100) == {"CRUDEOIL": "MCX_FO|a"}


def test_write_snapshot(tmp_path):
    seen = []
    p = str(tmp_path / "p.json")
    ps.write_snapshot({"NIFTY": {"ltp": 1}}, p, seen.append)
    assert json.load(open(p))["p"]["NIFTY"]["ltp"] == 1 and seen == [p]


# ---- Practice mode: option chain / depth / bars ----
from datetime import datetime, timedelta, timezone

IST_ = timezone(timedelta(hours=5, minutes=30))


def _opt_rows():
    rows = []
    for exp in (1000, 2000):
        for strike in range(25800, 26201, 50):
            for t in ("CE", "PE"):
                rows.append({"instrument_key": f"NSE_FO|N{exp}{strike}{t}", "segment": "NSE_FO", "instrument_type": t,
                             "underlying_symbol": "NIFTY", "strike_price": float(strike), "expiry": exp, "lot_size": 65})
    rows.append({"instrument_key": "NSE_FO|X", "segment": "NSE_FO", "instrument_type": "FUT", "underlying_symbol": "NIFTY", "expiry": 1000})
    rows.append({"instrument_key": "NSE_FO|S", "segment": "NSE_FO", "instrument_type": "CE", "underlying_symbol": "RELIANCE", "strike_price": 1.0, "expiry": 1000})
    return rows


def test_filter_option_rows_keeps_only_practice_options():
    out = ps.filter_option_rows(_opt_rows())
    assert out and all(r["instrument_type"] in ("CE", "PE") and r["underlying_symbol"] == "NIFTY" for r in out)
    assert set(out[0]) == {"instrument_key", "segment", "instrument_type", "underlying_symbol", "strike_price", "expiry", "lot_size", "underlying_key"}


def test_resolve_options_nearest_expiry_atm_window():
    m = ps.resolve_options(ps.filter_option_rows(_opt_rows()), {"NIFTY": {"ltp": 26012}}, 500, width=2)
    n = m["NIFTY"]
    assert n["exp"] == 1000 and n["lot"] == 65 and n["step"] == 50 and n["center"] == 26000
    assert sorted(n["strikes"]) == [25900, 25950, 26000, 26050, 26100]
    assert n["strikes"][26000]["CE"].endswith("CE") and n["strikes"][26000]["PE"].endswith("PE")
    assert "BANKNIFTY" not in m                                   # no spot / no rows


def test_resolve_options_skips_expired_and_merges_previous():
    rows = ps.filter_option_rows(_opt_rows())
    first = ps.resolve_options(rows, {"NIFTY": {"ltp": 25850}}, 500, width=1)
    second = ps.resolve_options(rows, {"NIFTY": {"ltp": 26150}}, 500, width=1, prev=first)
    assert 25850 in second["NIFTY"]["strikes"] and 26150 in second["NIFTY"]["strikes"]      # earlier strikes kept for open positions
    after_expiry = ps.resolve_options(rows, {"NIFTY": {"ltp": 26000}}, 1500, width=1)
    assert after_expiry["NIFTY"]["exp"] == 2000                    # first expiry is over -> next one
    assert ps.resolve_options(rows, {"NIFTY": {"ltp": 26000}}, 5000) == {}


def test_needs_recenter():
    rows = ps.filter_option_rows(_opt_rows())
    meta = ps.resolve_options(rows, {"NIFTY": {"ltp": 26000}}, 500, width=3)
    assert ps.needs_recenter(meta, {"NIFTY": {"ltp": 26040}}) is False
    assert ps.needs_recenter(meta, {"NIFTY": {"ltp": 26120}}) is True        # >= 2 steps from centre
    assert ps.needs_recenter({}, {"NIFTY": {"ltp": 26000}}) is True          # no chain yet
    assert ps.needs_recenter({}, {}) is False                                # no spot -> nothing to do


def test_option_keys_cap():
    meta = {"NIFTY": {"strikes": {float(s): {"CE": f"c{s}", "PE": f"p{s}"} for s in range(1000)}}}
    assert len(ps.option_keys(meta)) == ps.OPT_MAX_KEYS


def test_parse_option_feed_depth_bid_ask():
    msg = {"feeds": {"NSE_FO|1": {"fullFeed": {"marketFF": {
        "ltpc": {"ltp": 101.5}, "oi": "5000", "vtt": "12000",
        "marketLevel": {"bidAskQuote": [{"bidQ": "65", "bidP": 101.0, "askQ": "130", "askP": 102.0},
                                       {"bidQ": "200", "bidP": 100.5, "askQ": "300", "askP": 102.5}]}}}},
        "NSE_FO|2": {"ltpc": {"ltp": 5}}, "OTHER|9": {"ltpc": {"ltp": 1}}}}
    r = ps.parse_option_feed(msg, {"NSE_FO|1": 1, "NSE_FO|2": 2})
    assert r["NSE_FO|1"]["b"] == 101.0 and r["NSE_FO|1"]["a"] == 102.0 and r["NSE_FO|1"]["oi"] == 5000
    assert r["NSE_FO|1"]["d"][1] == [100.5, 200, 102.5, 300]
    assert r["NSE_FO|2"] == {"l": 5.0, "d": []} and "OTHER|9" not in r      # no depth -> no bid/ask, never invented
    assert ps.parse_option_feed(None, {}) == {}


def test_bar_book_minutes_and_trim():
    b = ps.BarBook(keep=3)
    for ts, p in ((60, 10), (65, 12), (70, 9), (120, 11), (180, 13), (240, 14), (300, 15)):
        b.update("k", p, ts)
    assert b.bars["k"][-1] == [5, 15, 15, 15] and len(b.bars["k"]) == 3
    b2 = ps.BarBook()
    for ts, p in ((60, 10), (65, 12), (70, 9)):
        b2.update("k", p, ts)
    assert b2.bars["k"] == [[1, 9, 12, 9]]                                    # [minute, low, high, close]
    doc = b2.to_doc(datetime(2026, 12, 7, 10, 0, tzinfo=IST_))
    assert doc["b"]["k"][0][1:] == [9, 12, 9]


def test_build_options_doc():
    meta = {"NIFTY": {"exp": int(datetime(2026, 12, 8, tzinfo=IST_).timestamp() * 1000), "lot": 65, "step": 50, "center": 26000,
                      "strikes": {26000.0: {"CE": "k1", "PE": "k2"}, 26050.0: {"CE": "k3", "PE": "k4"}}}}
    doc = ps.build_options_doc(meta, {"k1": {"l": 100, "d": []}, "k2": {"l": 90, "d": []}}, {"NIFTY": {"ltp": 26010}},
                               datetime(2026, 12, 7, 10, 0, tzinfo=IST_))
    n = doc["u"]["NIFTY"]
    assert n["exp"] == "2026-12-08" and n["lot"] == 65 and n["spot"] == 26010
    assert list(n["s"]) == ["26000"] and n["s"]["26000"]["CE"]["k"] == "k1"      # strikes without quotes are left out


def test_async_upload_never_overlaps_same_file(monkeypatch):
    import threading, time as _t
    calls, gate = [], threading.Event()

    def slow(path):
        calls.append(path)
        gate.wait(2)
    monkeypatch.setattr(ps, "r2_upload", slow)
    ps._UPLOADING.clear()
    ps.r2_upload_async("/tmp/a.json"); ps.r2_upload_async("/tmp/a.json"); ps.r2_upload_async("/tmp/b.json")
    _t.sleep(0.2)
    assert sorted(calls) == ["/tmp/a.json", "/tmp/b.json"]         # second a.json skipped while the first is still uploading
    gate.set(); _t.sleep(0.2)
    assert not ps._UPLOADING


def test_mcx_option_chain_uses_option_underlying_future():
    rows = [{"underlying_symbol": "CRUDEOIL", "segment": "MCX_FO", "instrument_type": t, "strike_price": k, "expiry": 2_000_000_000_000,
             "instrument_key": f"MCX_FO|{t}{k}", "lot_size": 100, "underlying_key": "MCX_FO|9"}
            for k in range(5000, 5600, 50) for t in ("CE", "PE")]
    rows = ps.filter_option_rows(rows)
    assert len(rows) == 24
    assert ps.mcx_underlying_keys(rows, 0) == {"~CRUDEOIL": "MCX_FO|9"}
    spots = {"CRUDEOIL": {"ltp": 5000.0}, "~CRUDEOIL": {"ltp": 5321.0}}   # strip future vs the option's own future
    meta = ps.resolve_options(rows, spots, 0)
    assert meta["CRUDEOIL"]["center"] == 5300.0 and meta["CRUDEOIL"]["lot"] == 100
    doc = ps.build_options_doc(meta, {}, spots, __import__("datetime").datetime.now(ps.IST))
    assert doc["u"] == {}
