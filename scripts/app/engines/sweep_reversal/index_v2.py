"""
Per-index V2 shadow strategies (2026-11-29). SHADOW ONLY, never Telegram. Names: <INDEX>_<family>_v2.
Rules mirror deploy/backtest/tune_per_index.py (same signal logic, evaluated on the latest 5m candle). Parameters are FROZEN
per index in REGISTRY; changing one index never touches another. A rule change = a new version suffix (_v3), never an edit.
Status: CANDIDATE = positive on DEV and VALID (small sample) -> forward paper only. RESEARCH = no edge shown; ENABLED from 2026-11-29 (user: capture data) purely to collect forward evidence
(set enabled=False to stop). Evidence: docs/PER_INDEX_TUNING_PREREGISTRATION.md, 2026-11-29 run.
Live shadow takes ONE trade per strategy+symbol per day (backtest allowed 2) - a known, documented difference.
"""
from __future__ import annotations

from . import signals as base

FAMILIES = ("trend_pullback", "orb_gap", "level_break", "chop_fade")
WINDOWS = {"morning": (9 * 60 + 30, 12 * 60), "full": (9 * 60 + 30, 14 * 60)}


def _cfg(status, stop, tgt, window, enabled):
    return {"status": status, "stop_atr": stop, "target_atr": tgt, "window": window, "enabled": enabled}


# stop/target = ATR multiples on the underlying, scaled by option delta (backtest: delta 0.5). DEV-best configs from the 2026-11-29 run.
REGISTRY = {
    "SENSEX": {"level_break": _cfg("CANDIDATE", 1.0, 2.5, "full", True),
               "trend_pullback": _cfg("RESEARCH", 1.5, 1.5, "full", True),
               "chop_fade": _cfg("RESEARCH", 1.5, 2.5, "full", True),
               "orb_gap": _cfg("RESEARCH", 1.5, 1.5, "full", True)},
    "NIFTY": {"orb_gap": _cfg("RESEARCH", 1.5, 1.5, "full", True),
              "trend_pullback": _cfg("RESEARCH", 1.5, 1.5, "morning", True),
              "level_break": _cfg("RESEARCH", 1.5, 2.5, "morning", True),
              "chop_fade": _cfg("RESEARCH", 1.5, 2.5, "morning", True)},
    "BANKNIFTY": {f: _cfg("RESEARCH", 1.5, 2.5, "full", True) for f in FAMILIES},      # too little data to tune (12 expiries)
    "MIDCPNIFTY": {f: _cfg("RESEARCH", 1.5, 2.5, "full", True) for f in FAMILIES},
}


def strategy_name(index, family):
    return f"{index}_{family}_v2"


def all_names():
    return [strategy_name(i, f) for i, fam in REGISTRY.items() for f in fam]


def _sig(direction, level_name, level_value, extreme, c, i):
    return {"direction": direction, "level_name": level_name, "level_value": round(level_value, 2), "signal_index": i,
            "extreme": round(extreme, 2), "signal_close": c["close"]}


def detect_family(family, symbol, today, prev, atr, rg):
    """today: 5m candles of today (ascending); prev: {'high','low','close'}; rg: rfp.regime dict. Returns a signal dict or None."""
    n = len(today)
    if n < 3:
        return None
    i, c = n - 1, today[-1]
    ph, pl, pc = prev["high"], prev["low"], prev["close"]
    regime = rg.get("regime")
    from app.engines.orb_pivot import signals as orbsig
    piv = orbsig.classic_pivots(ph, pl, pc)
    if family == "level_break":
        if regime not in ("UP", "DOWN") or n < 2:
            return None
        pcl = today[-2]["close"]
        if regime == "UP":
            for nm, lv in (("R1", piv["R1"]), ("PDH", ph)):
                if pcl <= lv < c["close"]:
                    return _sig("CE", nm, lv, min(x["low"] for x in today[-3:]), c, i)
        elif abs(rg.get("score", 0)) >= _pe_min(symbol):
            for nm, lv in (("S1", piv["S1"]), ("PDL", pl)):
                if pcl >= lv > c["close"]:
                    return _sig("PE", nm, lv, max(x["high"] for x in today[-3:]), c, i)
        return None
    if family == "trend_pullback":
        if regime not in ("UP", "DOWN"):
            return None
        d = "CE" if regime == "UP" else "PE"
        if d == "PE" and abs(rg.get("score", 0)) < _pe_min(symbol):
            return None
        s = base.detect_ema_pullback(today, (0, 1440), 9, 21, 24)
        return s if s and s["direction"] == d else None
    if family == "orb_gap":
        s = orbsig.detect_orb15(today, pc)
        return s if s and s.get("signal_index") == i else None
    if family == "chop_fade":
        import rfp
        k = rfp.OR_CANDLES
        if regime != "CHOP" or n < k + 2:
            return None
        orc = today[:k]
        hi, lo = max(x["high"] for x in orc), min(x["low"] for x in orc)
        pv = today[-2]
        if pv["close"] > hi and c["close"] < hi and c["close"] < c["open"]:
            return _sig("PE", "OR_HIGH", hi, max(pv["high"], c["high"]), c, i)
        if pv["close"] < lo and c["close"] > lo and c["close"] > c["open"]:
            return _sig("CE", "OR_LOW", lo, min(pv["low"], c["low"]), c, i)
    return None


def _pe_min(symbol):
    import rfp
    return rfp.PARAMS.get(symbol, {"pe_min_score": 3})["pe_min_score"]


def detect_index_v2(symbol, today, prev, atr, now_mins):
    """Yield (name, signal, cfg) for every ENABLED strategy of this index whose window contains now."""
    fams = REGISTRY.get(symbol)
    if not fams:
        return []
    import rfp
    rg = rfp.regime(today, atr)
    out = []
    for fam, cfg in fams.items():
        if not cfg["enabled"]:
            continue
        w0, w1 = WINDOWS[cfg["window"]]
        if not (w0 <= now_mins <= w1):
            continue
        sig = detect_family(fam, symbol, today, prev, atr, rg)
        if sig:
            out.append((strategy_name(symbol, fam), sig, cfg))
    return out
