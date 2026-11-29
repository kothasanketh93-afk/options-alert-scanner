from app.engines.sweep_reversal import index_v2, engine


def mk(rows):
    return [{"timestamp": f"2026-11-27T{9 + (15 + 5 * i) // 60:02d}:{(15 + 5 * i) % 60:02d}:00+05:30", "open": o, "high": h, "low": l, "close": c}
            for i, (o, h, l, c) in enumerate(rows)]


def test_registry_names_and_only_candidate_enabled():
    names = index_v2.all_names()
    assert "SENSEX_level_break_v2" in names and len(names) == len(set(names)) == 16
    on = [(i, f) for i, fam in index_v2.REGISTRY.items() for f, c in fam.items() if c["enabled"]]
    assert on == [("SENSEX", "level_break")]


def test_other_index_disabled_returns_nothing():
    today = mk([(100, 101, 99, 100)] * 12)
    assert index_v2.detect_index_v2("NIFTY", today, {"high": 101, "low": 99, "close": 100}, 1.0, 600) == []


def test_old_failing_detectors_removed_from_engine():
    src = open(engine.__file__).read()
    for gone in ('"bos"', '"order_block"', '"ema_cross"', '("sweep", signals.detect_sweep)'):
        assert gone not in src
