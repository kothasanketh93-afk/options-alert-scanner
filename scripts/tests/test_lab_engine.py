import config
from app.engines.lab import engine as lab


def _c(closes, spread=0.5):
    return [{"open": x, "high": x + spread, "low": x - spread, "close": x, "volume": 100, "timestamp": f"t{i}"} for i, x in enumerate(closes)]


def test_lab_is_off_by_default():
    assert config.LAB_ENGINES_ENABLED is False


def test_adx_high_in_trend_low_in_chop():
    up = _c([100 + i for i in range(80)])
    chop = _c([100 + (1 if i % 2 else -1) for i in range(80)])
    assert lab.compute_adx(up) > 40
    assert lab.compute_adx(chop) < 15
    assert lab.compute_adx(_c([1, 2, 3])) is None


def test_supertrend_flips_down_after_drop():
    cs = _c([100 + i * 0.5 for i in range(40)] + [120 - i * 3 for i in range(15)])
    d = lab.supertrend_dirs(cs)
    assert d[30] == 1 and d[-1] == -1


def test_signal_supertrend_needs_fresh_flip_and_adx(monkeypatch):
    cs = _c([100 + i * 0.5 for i in range(40)] + [120 - i * 3 for i in range(15)])
    d = lab.supertrend_dirs(cs)
    flip = max(i for i in range(1, len(d)) if d[i] is not None and d[i - 1] is not None and d[i] != d[i - 1])
    assert lab._signal("lab_supertrend_adx", "CE", cs[:flip + 1], None) is None  # flipped down, so CE is wrong
    monkeypatch.setattr(lab, "LAB_ADX_MIN", 0)
    assert lab._signal("lab_supertrend_adx", "PE", cs[:flip + 1], None)["level_name"] == "SUPERTREND_FLIP"
    assert lab._signal("lab_supertrend_adx", "PE", cs[:flip + 3], None) is None  # not fresh any more


def test_cpr_vwap_breakout_ce(monkeypatch):
    monkeypatch.setattr(lab, "LAB_ADX_MIN", 0)
    daily = [{"high": 102, "low": 98, "close": 100}]
    cs = _c([99 + i * 0.01 for i in range(60)], spread=0.2)
    cs[-2]["close"], cs[-1]["close"] = 99.8, 101.5
    cs[-1]["high"] = 101.7
    cpr = lab._cpr(daily[0])
    assert cpr["tc"] < 101.5 and cpr["bc"] <= cpr["tc"]
    s = lab._signal("lab_cpr_vwap", "CE", cs, daily)
    assert s and s["level_name"] == "CPR_TC"
    assert lab._signal("lab_cpr_vwap", "PE", cs, daily) is None


def _ts(i, day="2026-12-04"):
    m = 9 * 60 + 15 + 5 * i
    return f"{day}T{m // 60:02d}:{m % 60:02d}:00+05:30"


def _series(closes, day="2026-12-04", spread=0.3):
    return [{"open": x, "high": x + spread, "low": x - spread, "close": x, "volume": None, "timestamp": _ts(i, day)}
            for i, x in enumerate(closes)]


def test_rsi_bounds():
    assert lab.compute_rsi([100 + i for i in range(30)]) == 100.0
    assert lab.compute_rsi([100 - i for i in range(30)]) < 1
    assert lab.compute_rsi([1, 2]) is None


def test_donchian_fresh_breakout_only():
    flat = [100 + (0.2 if i % 2 else -0.2) for i in range(40)]
    cs = _series(flat + [102.0])
    s = lab._signal_donchian(cs, "CE")
    assert s and s["level_name"] == "DONCHIAN_HIGH"
    assert lab._signal_donchian(cs, "PE") is None
    cs2 = _series(flat + [102.0, 102.4])          # already broken out one bar ago: not fresh
    assert lab._signal_donchian(cs2, "CE") is None


def test_orb_long_breakout_and_each_filter(monkeypatch):
    cs = _series([100.0, 100.2, 100.1, 100.3, 101.2], spread=0.5)
    cs[-1].update(open=100.4, high=101.3, low=100.35)
    n = len(cs)
    monkeypatch.setattr(lab, "compute_atr", lambda c, period=14: 0.6)
    monkeypatch.setattr(lab, "compute_adx", lambda c, period=14: 30 if len(c) == n else 25)
    monkeypatch.setattr(lab, "compute_rsi", lambda c, period=9: 62.0)
    daily = [{"high": 101, "low": 99, "close": 100.0}]
    s1 = lab._signal_orb(cs, "CE", daily)
    assert s1 and s1["level_name"] == "ORB_HIGH"
    assert lab._signal_orb(cs, "PE", daily) is None
    assert lab._signal_orb(cs, "CE", None) is None
    monkeypatch.setattr(lab, "compute_rsi", lambda c, period=9: 45.0)
    assert lab._signal_orb(cs, "CE", daily) is None                       # RSI filter
    monkeypatch.setattr(lab, "compute_rsi", lambda c, period=9: 62.0)
    monkeypatch.setattr(lab, "compute_adx", lambda c, period=14: 30 if len(c) == n else 35)
    assert lab._signal_orb(cs, "CE", daily) is None                       # ADX not rising
    monkeypatch.setattr(lab, "compute_adx", lambda c, period=14: 30 if len(c) == n else 25)
    assert lab._signal_orb(cs, "CE", [{"high": 110, "low": 99, "close": 95.0}]) is None   # gap +5.3% > 3%
