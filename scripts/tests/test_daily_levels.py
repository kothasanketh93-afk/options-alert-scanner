from datetime import datetime
import daily_levels as dl


def bars(n=25, base=100.0):
    return [{"timestamp": f"2026-12-{i + 1:02d}T00:00:00+05:30", "open": base, "high": base + 10 + i, "low": base - 10, "close": base + 2} for i in range(n)]


def test_compute_classic_levels():
    b = bars(25)
    lv = dl.compute("NIFTY", b, "2026-12-26")          # last bar before = 12-25 (i=24): high 134, low 90, close 102
    assert lv["asof"] == "2026-12-25" and lv["pdh"] == 134 and lv["pdl"] == 90 and lv["close"] == 102
    p = (134 + 90 + 102) / 3
    assert lv["p"] == round(p, 2) and lv["r1"] == round(2 * p - 90, 2) and lv["s1"] == round(2 * p - 134, 2)
    assert lv["s1"] < lv["p"] < lv["r1"] < lv["r2"] < lv["r3"] and lv["s3"] < lv["s2"] < lv["s1"]
    assert lv["cpr_lo"] <= lv["cpr_hi"] and lv["rnd_dn"] == 100 and lv["rnd_up"] == 200
    assert lv["wk_h"] == 134 and lv["m_l"] == 90


def test_compute_needs_history_and_excludes_today():
    assert dl.compute("NIFTY", bars(3), "2026-12-30") is None
    assert dl.compute("NIFTY", bars(25), "2026-12-25")["asof"] == "2026-12-24"   # bar dated before_date is excluded


def test_run_step_once_per_day_and_next_after_close():
    st, calls = {}, []
    fn = lambda k, n: calls.append(k) or bars(25)
    pre = datetime(2026, 12, 28, 9, 30)
    assert dl.run_step(st, pre, fn, lambda s: s) == 1 and set(st["levels"]["by"]) == set(dl.SYMBOLS) and "levels_next" not in st
    assert dl.run_step(st, pre, fn, lambda s: s) == 0                                  # already done
    post = datetime(2026, 12, 28, 15, 40)
    assert dl.run_step(st, post, fn, lambda s: s) == 1 and st["levels_next"]["for_date"] == "2026-12-28"
    bad = {}
    assert dl.run_step(bad, pre, lambda k, n: 1 / 0, lambda s: s) == 0 and bad == {}   # failures never raise


def test_stock_levels_compact_and_capped():
    st = {}
    syms = [f"S{i}" for i in range(80)] + ["S1"]           # duplicate + over the cap
    dl.run_step(st, datetime(2026, 12, 28, 9, 30), lambda k, n: bars(25), lambda s: s, stocks=syms)
    sk = st["levels"]["stocks"]
    assert len(sk) == dl.STOCK_CAP and set(sk["S0"]) == set(dl.STOCK_FIELDS) and sk["S0"]["pdh"] == 134
