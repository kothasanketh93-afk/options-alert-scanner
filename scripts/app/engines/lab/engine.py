"""Lab strategies (paper only, VM only). Same option selection, liquidity gate, levels and tracker as the fib_pivot engine,
so results are directly comparable with the scanner's own strategies.

lab_supertrend_adx : Supertrend(10, 3) flips on 5-minute index candles, only when ADX(14) > LAB_ADX_MIN.
                     Flip up -> CE, flip down -> PE (we BUY the option; the public repo sold the opposite leg).
lab_cpr_vwap       : fresh 5-minute close beyond the Central Pivot Range from the previous day (above TC -> CE, below BC -> PE),
                     confirmed by close vs VWAP and EMA9 on the same side and ADX(14) > LAB_ADX_MIN.
                     (Trend-following reading of the 'CPR + VWAP + EMA9 + ADX' idea; the public repo uses it for mean reversion.)
lab_donchian       : zerobha 'Donchian' channel breakout, 5-minute index candles: close beyond the highest high / lowest low of the previous 30
                     bars (current bar excluded) by a small buffer, bar range >= 1.0 x ATR(9) ("ignition"), ATR >= 0.03% of price,
                     entry window 09:30-14:31. Only the signal is copied; exits use the scanner's own SL/T1/T2 (the repo trails 3 x ATR).
lab_orb_filtered   : zerobha 'ORB' filters on the 09:15-09:30 range: first fresh 5m close outside the range until 10:30, bullish/bearish
                     candle with body >= 60%, close vs VWAP, RSI(9) > 50 (CE) / < 40 (PE), ADX(9) >= 20 and rising, range between
                     1.0 and 3.0 x ATR(14), distance from VWAP <= 1.5 x ATR, gap <= 3% and not against a gap larger than 1.5%.
                     Index candles have no volume, so the repo's volume filters are skipped. One trade per day per index.
lab_donchian       : (idea from the public 'zerobha' repo) 5-minute close beyond the 30-bar high/low channel (channel excludes the
                     bar itself and carries over from the previous session), fresh cross only, 09:30-15:00. Buy CE / PE.
lab_orb_filtered   : (idea from the same repo's ORB) 09:15-09:30 range; first close beyond it with a bullish/bearish candle, close
                     strength >= 0.6, ADX(9) >= 20 and rising, RSI(9) > 50 (CE) or < 40 (PE), range 1-3 x ATR, gap filter (skip |gap| > 3%,
                     skip trades against a gap > 1.5%), entry until 10:30, VWAP side when the index carries volume. One trade a day.
                     Volume filters are skipped because index candles carry no volume; the stock-oriented original uses them.
Not copies: only the rule outline was taken from those repos, thresholds are their documented defaults where stated.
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


def compute_rsi(closes, period=9):
    if len(closes) < period + 2:
        return None
    gains = losses = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0); losses += max(-d, 0)
    ag, al = gains / period, losses / period
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (period - 1) + max(d, 0)) / period
        al = (al * (period - 1) + max(-d, 0)) / period
    return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)


def _hhmm(c):
    ts = str(c.get("timestamp"))
    return int(ts[11:13]) * 60 + int(ts[14:16])


def _same_day(candles):
    d = str(candles[-1].get("timestamp"))[:10]
    return [c for c in candles if str(c.get("timestamp"))[:10] == d]


def _cpr(prev):
    p = (prev["high"] + prev["low"] + prev["close"]) / 3
    bc = (prev["high"] + prev["low"]) / 2
    tc = 2 * p - bc
    return {"p": p, "tc": max(tc, bc), "bc": min(tc, bc)}



def compute_rsi(closes, period=9):
    if len(closes) < period + 2:
        return None
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    ag, al = sum(gains[:period]) / period, sum(losses[:period]) / period
    for g, l in zip(gains[period:], losses[period:]):
        ag, al = (ag * (period - 1) + g) / period, (al * (period - 1) + l) / period
    return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)


def _hhmm(c):
    s = str(c.get("timestamp"))
    return int(s[11:13]) * 60 + int(s[14:16])


def _signal_donchian(candles, direction, lookback=30):
    if len(candles) < lookback + 3 or not 9 * 60 + 30 <= _hhmm(candles[-1]) <= 15 * 60:
        return None
    ch = candles[-lookback - 1:-1]
    prev_ch = candles[-lookback - 2:-2]
    hi, lo = max(c["high"] for c in ch), min(c["low"] for c in ch)
    phi, plo = max(c["high"] for c in prev_ch), min(c["low"] for c in prev_ch)
    last, prev = candles[-1]["close"], candles[-2]["close"]
    if direction == "CE" and last > hi and prev <= phi:
        return {"level_name": "DONCHIAN_HIGH", "level_value": round(hi, 2)}
    if direction == "PE" and last < lo and prev >= plo:
        return {"level_name": "DONCHIAN_LOW", "level_value": round(lo, 2)}
    return None


def _signal_orb(candles, direction, daily):
    day = str(candles[-1].get("timestamp"))[:10]
    today = [c for c in candles if str(c.get("timestamp"))[:10] == day]
    if len(today) < 5 or not 9 * 60 + 30 <= _hhmm(today[-1]) <= 10 * 60 + 30 or not daily:
        return None
    orc = today[:3]
    if _hhmm(orc[0]) != 9 * 60 + 15:
        return None
    rh, rl = max(c["high"] for c in orc), min(c["low"] for c in orc)
    atr = compute_atr(candles)
    if not atr or not (1.0 * atr <= rh - rl <= 3.0 * atr):
        return None
    gap = (today[0]["open"] - daily[-1]["close"]) / daily[-1]["close"] * 100
    if abs(gap) > 3.0 or (direction == "CE" and gap < -1.5) or (direction == "PE" and gap > 1.5):
        return None
    c, p = today[-1], today[-2]
    closes = [x["close"] for x in candles]
    adx9, adx9_prev = compute_adx(candles, 9), compute_adx(candles[:-1], 9)
    rsi = compute_rsi(closes, 9)
    if adx9 is None or adx9_prev is None or rsi is None or adx9 < LAB_ADX_MIN or adx9 <= adx9_prev:
        return None
    rng = c["high"] - c["low"]
    if rng <= 0:
        return None
    vwap = compute_vwap(candles[-len(today):]) if all(x.get("volume") for x in today) else None
    if direction == "CE":
        ok = (c["close"] > rh >= p["close"] and c["close"] > c["open"] and rsi > 50
              and (c["close"] - c["low"]) / rng >= 0.6 and (vwap is None or c["close"] > vwap))
        lvl = ("ORB_HIGH", rh)
    else:
        ok = (c["close"] < rl <= p["close"] and c["close"] < c["open"] and rsi < 40
              and (c["high"] - c["close"]) / rng >= 0.6 and (vwap is None or c["close"] < vwap))
        lvl = ("ORB_LOW", rl)
    if not ok:
        return None
    return {"adx": round(adx9, 1), "rsi": round(rsi, 1), "gap_pct": round(gap, 2), "level_name": lvl[0], "level_value": round(lvl[1], 2)}


def _signal(strategy, direction, candles, daily):
    if strategy == "lab_donchian":
        return _signal_donchian(candles, direction)
    if strategy == "lab_orb_filtered":
        return _signal_orb(candles, direction, daily)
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
    if strategy == "lab_donchian":
        n = len(candles)
        if n < 32 or not 9 * 60 + 30 <= _hhmm(candles[-1]) <= 14 * 60 + 31:
            return None
        last = candles[-1]
        win = candles[-31:-1]
        hi, lo = max(c["high"] for c in win), min(c["low"] for c in win)
        atr = compute_atr(candles[-10:], 9)
        if not atr or last["close"] <= 0 or atr / last["close"] * 100 < 0.03:
            return None
        if last["high"] - last["low"] < atr:
            return None
        buf = last["close"] * 0.00008
        if direction == "CE" and last["close"] > hi + buf:
            return {"level_name": "DONCHIAN_HIGH", "level_value": round(hi, 2), "atr": round(atr, 2)}
        if direction == "PE" and last["close"] < lo - buf:
            return {"level_name": "DONCHIAN_LOW", "level_value": round(lo, 2), "atr": round(atr, 2)}
        return None
    if strategy == "lab_orb_filtered":
        day = _same_day(candles)
        if len(day) < 5 or not daily:
            return None
        last, prev = day[-1], day[-2]
        t = _hhmm(last)
        if not 9 * 60 + 30 <= t <= 10 * 60 + 30:
            return None
        rng = [c for c in day if _hhmm(c) < 9 * 60 + 30]
        if len(rng) < 3:
            return None
        rh, rl = max(c["high"] for c in rng), min(c["low"] for c in rng)
        atr = compute_atr(candles, 14)
        adx_now, adx_prev = compute_adx(candles, 9), compute_adx(candles[:-1], 9)
        rsi = compute_rsi([c["close"] for c in candles], 9)
        vwap = compute_vwap(candles)
        if None in (atr, adx_now, adx_prev, rsi) or not atr:
            return None
        if adx_now < 20 or adx_now <= adx_prev or not rl < rh:
            return None
        if not 1.0 * atr <= rh - rl <= 3.0 * atr:
            return None
        pc = daily[-1]["close"]
        gap = (day[0]["open"] - pc) / pc * 100
        if abs(gap) > 3.0:
            return None
        if vwap is not None and abs(last["close"] - vwap) > 1.5 * atr:
            return None
        body = (last["close"] - last["low"]) / (last["high"] - last["low"]) if last["high"] > last["low"] else 0.5
        if direction == "CE" and last["close"] > rh >= prev["close"] and last["close"] > last["open"] and body >= 0.6 \
                and rsi > 50 and gap >= -1.5 and (vwap is None or last["close"] > vwap):
            return {"level_name": "ORB_HIGH", "level_value": round(rh, 2), "adx": round(adx_now, 1), "rsi": round(rsi, 1)}
        if direction == "PE" and last["close"] < rl <= prev["close"] and last["close"] < last["open"] and (1 - body) >= 0.6 \
                and rsi < 40 and gap <= 1.5 and (vwap is None or last["close"] < vwap):
            return {"level_name": "ORB_LOW", "level_value": round(rl, 2), "adx": round(adx_now, 1), "rsi": round(rsi, 1)}
        return None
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
    reasons = {"signal": f"{strategy} {sig['level_name']} ADX {sig.get('adx', '-')}", "risk_reward": f"1:{rr:.1f}"}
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


STRATEGIES = ("lab_supertrend_adx", "lab_cpr_vwap", "lab_donchian", "lab_orb_filtered")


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
