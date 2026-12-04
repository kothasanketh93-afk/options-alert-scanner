"""Lab strategies (paper only, VM only). Same option selection, liquidity gate, levels and tracker as the fib_pivot engine,
so results are directly comparable with the scanner's own strategies.

lab_supertrend_adx : Supertrend(10, 3) flips on 5-minute index candles, only when ADX(14) > LAB_ADX_MIN.
                     Flip up -> CE, flip down -> PE (we BUY the option; the public repo sold the opposite leg).
lab_cpr_vwap       : fresh 5-minute close beyond the Central Pivot Range from the previous day (above TC -> CE, below BC -> PE),
                     confirmed by close vs VWAP and EMA9 on the same side and ADX(14) > LAB_ADX_MIN.
                     (Trend-following reading of the 'CPR + VWAP + EMA9 + ADX' idea; the public repo uses it for mean reversion.)
"""
import market_data
from logging_setup import get_logger
from config import LAB_SYMBOLS, FIB_PIVOT_MIN_RR, LAB_ADX_MIN
from indicators import compute_ema, compute_atr, compute_vwap
from option_chain import resolve_underlying_key, get_atm_strike, current_expiry, _extract_leg
from filters import liquidity_ok
from levels import dynamic_trade_levels, estimated_holding_minutes
from scanner import current_session

_log = get_logger("lab")
INTERVAL = "5minute"
FETCH = 60


def compute_adx(candles, period=14):
    """Wilder ADX. None when there are not enough candles."""
    n = len(candles)
    if n < period * 2 + 1:
        return None
    tr, pdm, mdm = [], [], []
    for i in range(1, n):
        h, l, pc = candles[i]["high"], candles[i]["low"], candles[i - 1]["close"]
        up, dn = h - candles[i - 1]["high"], candles[i - 1]["low"] - l
        pdm.append(up if up > dn and up > 0 else 0.0)
        mdm.append(dn if dn > up and dn > 0 else 0.0)
        tr.append(max(h - l, abs(h - pc), abs(l - pc)))
    def smooth(v):
        s = sum(v[:period]); out = [s]
        for x in v[period:]:
            s = s - s / period + x; out.append(s)
        return out
    st, sp, sm = smooth(tr), smooth(pdm), smooth(mdm)
    dx = []
    for a, b, c in zip(st, sp, sm):
        if a <= 0:
            dx.append(0.0); continue
        pi, mi = 100 * b / a, 100 * c / a
        dx.append(100 * abs(pi - mi) / (pi + mi) if pi + mi else 0.0)
    adx = sum(dx[:period]) / period
    for x in dx[period:]:
        adx = (adx * (period - 1) + x) / period
    return adx


def supertrend_dirs(candles, period=10, mult=3.0):
    """List of +1/-1 per candle (None before warmup). Standard Supertrend with Wilder-style ATR (simple mean TR here)."""
    n = len(candles)
    out = [None] * n
    if n < period + 2:
        return out
    trs = [candles[0]["high"] - candles[0]["low"]]
    for i in range(1, n):
        h, l, pc = candles[i]["high"], candles[i]["low"], candles[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    fub = flb = None
    direction = 1
    for i in range(period, n):
        atr = sum(trs[i - period + 1:i + 1]) / period
        hl2 = (candles[i]["high"] + candles[i]["low"]) / 2
        ub, lb = hl2 + mult * atr, hl2 - mult * atr
        pc = candles[i - 1]["close"]
        if fub is None:
            fub, flb = ub, lb
        else:
            fub = ub if (ub < fub or pc > fub) else fub
            flb = lb if (lb > flb or pc < flb) else flb
        c = candles[i]["close"]
        if direction == 1 and c < flb:
            direction = -1
        elif direction == -1 and c > fub:
            direction = 1
        out[i] = direction
    return out


def _cpr(prev):
    p = (prev["high"] + prev["low"] + prev["close"]) / 3
    bc = (prev["high"] + prev["low"]) / 2
    tc = 2 * p - bc
    return {"p": p, "tc": max(tc, bc), "bc": min(tc, bc)}


def _signal(strategy, direction, candles, daily):
    closes = [c["close"] for c in candles]
    if strategy == "lab_supertrend_adx":
        dirs = supertrend_dirs(candles)
        if dirs[-1] is None or dirs[-2] is None or dirs[-1] == dirs[-2]:
            return None
        if (dirs[-1] == 1) != (direction == "CE"):
            return None
        adx = compute_adx(candles)
        if adx is None or adx < LAB_ADX_MIN:
            return None
        return {"adx": round(adx, 1), "level_name": "SUPERTREND_FLIP", "level_value": round(candles[-1]["close"], 2)}
    if not daily:
        return None
    cpr = _cpr(daily[-1])
    ema9 = compute_ema(closes, 9)
    vwap = compute_vwap(candles)
    adx = compute_adx(candles)
    if ema9 is None or vwap is None or adx is None or adx < LAB_ADX_MIN:
        return None
    last, prev = candles[-1]["close"], candles[-2]["close"]
    if direction == "CE" and prev <= cpr["tc"] < last and last > vwap and last > ema9:
        lvl = ("CPR_TC", cpr["tc"])
    elif direction == "PE" and prev >= cpr["bc"] > last and last < vwap and last < ema9:
        lvl = ("CPR_BC", cpr["bc"])
    else:
        return None
    return {"adx": round(adx, 1), "level_name": lvl[0], "level_value": round(lvl[1], 2), "vwap": round(vwap, 2),
            "cpr_width_pct": round(100 * (cpr["tc"] - cpr["bc"]) / cpr["p"], 3)}


def _setup(strategy, symbol, direction, session, sig, candles, underlying_key):
    atr = compute_atr(candles)
    ema9 = compute_ema([c["close"] for c in candles], 9)
    if not atr or atr <= 0:
        return None
    strike, spot = get_atm_strike(symbol)
    expiry = current_expiry(symbol)
    chain = market_data.get_option_chain(underlying_key, expiry)
    leg = _extract_leg(chain, strike, direction)
    if leg is None:
        return None
    premium, delta = leg["ltp"], leg["delta"]
    if premium is None or not delta:
        return None
    if not liquidity_ok(leg["oi"], leg["volume"], leg["bid"], leg["ask"], premium, symbol):
        return None
    lv = dynamic_trade_levels(premium, atr, delta, direction, spot, None)
    sl_d = premium - lv["stop_loss"]
    rr = (lv["target_1"] - premium) / sl_d if sl_d > 0 else 0.0
    if rr < FIB_PIVOT_MIN_RR:
        return None
    hold = estimated_holding_minutes(atr, abs((lv["target_1"] - premium) / delta))
    reasons = {"signal": f"{strategy} {sig['level_name']} ADX {sig['adx']}", "risk_reward": f"1:{rr:.1f}"}
    return {
        "strategy": strategy, "symbol": symbol, "direction": direction, "moneyness": "ATM",
        "instrument_key": leg["instrument_key"], "strike": strike, "expiry": expiry,
        "spot_price": spot, "alert_premium": premium, "delta": delta,
        "entry_low": lv["entry_low"], "entry_high": lv["entry_high"], "stop_loss": lv["stop_loss"],
        "target_1": lv["target_1"], "target_2": lv["target_2"],
        "grade": "Shadow", "trade_score": 0, "probability_pct": None, "probability_label": "Shadow",
        "score_breakdown": [f"{k.title()}: {v}" for k, v in reasons.items()],
        "confidence_score": 0, "risk_score": 0, "reward_score": 0, "expected_rr": f"1:{rr:.1f}",
        "factor_checklist": [f"✓ {v}" for v in reasons.values()], "confidence_stars": "☆☆☆☆☆", "confidence_label": "Shadow",
        "risk_rating": "🟡", "risk_label": "Lab", "expected_holding_minutes": hold,
        "why_reasons": [f"✓ {v}" for v in reasons.values()], "session": session, "alternatives": [],
        "pivot_level_name": sig["level_name"], "pivot_level_value": sig["level_value"],
        "ema9": round(ema9, 2) if ema9 else None, "atr": round(atr, 2), "lab_signal": sig,
        "signal_ts": str(candles[-1].get("timestamp")),
    }


STRATEGIES = ("lab_supertrend_adx", "lab_cpr_vwap")


def detect_all_lab_setups():
    """Underlying candles are fetched once per symbol; the option chain only when a signal fires."""
    session = current_session()
    if session is None:
        return []
    out = []
    for symbol in LAB_SYMBOLS:
        try:
            key = resolve_underlying_key(symbol)
            if not key:
                continue
            today = market_data.get_recent_underlying_candles(key, INTERVAL, FETCH)
            candles, _ = market_data.get_atr_warmup_candles(key, INTERVAL, today, min_candles=FETCH)
            if len(candles) < 35:
                continue
            daily = market_data.get_recent_daily_candles(key, 5)
            for strategy in STRATEGIES:
                for direction in ("CE", "PE"):
                    sig = _signal(strategy, direction, candles, daily)
                    if not sig:
                        continue
                    s = _setup(strategy, symbol, direction, session, sig, candles, key)
                    if s:
                        out.append(s)
        except Exception as exc:  # noqa: BLE001
            _log.error("LAB_SYMBOL_FAILED %s: %s: %s", symbol, type(exc).__name__, exc)
    return out
