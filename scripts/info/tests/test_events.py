import os, sys
from datetime import date
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import info_events as E  # noqa: E402
import common as C  # noqa: E402

CAL = [{"symbol": "TCS", "company": "Tata Consultancy", "purpose": "Financial Results", "bm_desc": "Financial Results", "date": "14-Dec-2026"},
       {"symbol": "ABC", "company": "Abc Ltd", "purpose": "Fund Raising", "bm_desc": "To consider Fund Raising", "date": "14-Dec-2026"}]
BM = [{"bm_symbol": "TCS", "bm_date": "14-Dec-2026", "bm_purpose": "Financial Results/Dividend", "bm_desc": "Board to consider results and dividend", "sm_name": "Tata Consultancy"}]
CA = [{"symbol": "PATANJALI", "comp": "Patanjali Foods Limited", "subject": "Interim Dividend - Rs 1.25 Per Share", "exDate": "14-Dec-2026", "recDate": "15-Dec-2026", "series": "EQ"},
      {"symbol": "883GS2041", "comp": "GOVERNMENT OF INDIA", "subject": "Interest Payment", "exDate": "14-Dec-2026", "recDate": "14-Dec-2026", "series": "GS"}]


def test_merge_dedups_and_flags_results():
    m = E.merge_company_events(CAL, BM, frozenset({"TCS"}))
    rows = m[date(2026, 12, 14)]
    assert [r["symbol"] for r in rows] == ["TCS", "ABC"]            # F&O + results first
    assert rows[0]["results"] and rows[0]["fno"] and not rows[1]["results"]


def test_actions_skip_gsec_and_split_ex_record():
    a = E.parse_actions(CA, frozenset())
    assert [x["symbol"] for x in a[date(2026, 12, 14)]] == ["PATANJALI"]
    assert a[date(2026, 12, 15)][0]["type"] == "record"


def test_trading_days_and_next():
    hol = {date(2026, 12, 25)}
    assert C.next_trading_day(date(2026, 12, 11), hol) == date(2026, 12, 14)      # Friday -> Monday
    assert C.next_trading_day(date(2026, 12, 24), hol) == date(2026, 12, 28)      # holiday Fri 25, weekend
    assert not C.is_trading_day(date(2026, 12, 25), hol) and C.is_trading_day(date(2026, 12, 24), hol)


def test_expiry_monthly_flag():
    e = E.expiries_by_day({"NIFTY": [date(2026, 12, 15), date(2026, 12, 22), date(2026, 12, 29)]})
    assert e[date(2026, 12, 29)][0]["monthly"] and not e[date(2026, 12, 15)][0]["monthly"]


def test_summary_text_watchlist_first():
    day = {"date": "2026-12-14", "weekday": "Mon", "results": E.merge_company_events(CAL, BM, frozenset({"TCS"}))[date(2026, 12, 14)][:1],
           "boards": [], "actions": E.parse_actions(CA)[date(2026, 12, 14)], "expiry": [{"name": "NIFTY", "monthly": False}],
           "macro": [{"title": "RBI policy decision", "kind": "rbi", "note": ""}]}
    t, b = E.summary_text(day, frozenset({"TCS"}))
    assert b.startswith("★ Your watchlist: TCS results") and "RBI policy decision" in b and "Nifty weekly expiry" in b and "Ex-date: PATANJALI" in b
    t2, b2 = E.summary_text(day)
    assert not b2.startswith("★")


def test_macro_range(tmp_path):
    p = tmp_path / "m.json"
    p.write_text('{"events":[{"date":"2027-02-03","end_date":"2027-02-05","title":"MPC","kind":"rbi"}]}')
    m = E.macro_events(str(p))
    assert sorted(m) == [date(2027, 2, 3), date(2027, 2, 4), date(2027, 2, 5)]
