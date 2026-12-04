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
