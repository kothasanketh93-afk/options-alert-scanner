"""Daily support / resistance levels per index, from DAILY candles (the timeframe most traders and the fib_pivot engine use).
Information only: nothing here gates or scores a trade. Stored in state["levels"] (today, from sessions before today)
and state["levels_next"] (after the close: from today's finished session, for the next trading day)."""
from datetime import datetime

ROUND_STEP = {"NIFTY": 100, "BANKNIFTY": 500, "SENSEX": 500, "MIDCPNIFTY": 100}
SYMBOLS = ("NIFTY", "BANKNIFTY", "SENSEX", "MIDCPNIFTY")


def _r(x):
    return round(float(x), 2)


def compute(symbol: str, candles: list, before_date: str):
    """Levels from the daily candles dated < before_date (YYYY-MM-DD). None when there is not enough history."""
    bars = sorted((c for c in candles or [] if str(c.get("timestamp", ""))[:10] < before_date),
                  key=lambda c: str(c["timestamp"]))
    if len(bars) < 5:
        return None
    last = bars[-1]
    h, l, c = float(last["high"]), float(last["low"]), float(last["close"])
    p = (h + l + c) / 3
    bc = (h + l) / 2
    tc = 2 * p - bc
    wk, mo = bars[-5:], bars[-20:]
    step = ROUND_STEP.get(symbol, 100)
    below = int(c // step) * step
    return {"asof": str(last["timestamp"])[:10], "close": _r(c), "pdh": _r(h), "pdl": _r(l),
            "p": _r(p), "r1": _r(2 * p - l), "r2": _r(p + (h - l)), "r3": _r(h + 2 * (p - l)),
            "s1": _r(2 * p - h), "s2": _r(p - (h - l)), "s3": _r(l - 2 * (h - p)),
            "cpr_lo": _r(min(bc, tc)), "cpr_hi": _r(max(bc, tc)),
            "wk_h": _r(max(float(b["high"]) for b in wk)), "wk_l": _r(min(float(b["low"]) for b in wk)),
            "m_h": _r(max(float(b["high"]) for b in mo)), "m_l": _r(min(float(b["low"]) for b in mo)),
            "rnd_dn": below, "rnd_up": below + step}


STOCK_FIELDS = ("close", "pdh", "pdl", "p", "r1", "r2", "s1", "s2", "wk_h", "wk_l")
STOCK_CAP = 60                                   # keeps the state file and the daily-candle calls small


def run_step(state: dict, now: datetime, candles_fn, key_fn, log=None, close_hhmm=(15, 35), stocks=()) -> int:
    """Fill state["levels"] once per day and state["levels_next"] once after the close. Never raises."""
    today, done = now.strftime("%Y-%m-%d"), 0
    plan = [("levels", today)]
    if (now.hour, now.minute) >= close_hhmm:
        plan.append(("levels_next", "9999-12-31"))          # every bar up to and including today's
    for key, before in plan:
        if (state.get(key) or {}).get("for_date") == today:
            continue
        by = {}
        for sym in SYMBOLS:
            try:
                lv = compute(sym, candles_fn(key_fn(sym), 30), before)
                if lv:
                    by[sym] = lv
            except Exception as exc:
                if log:
                    log.warning("LEVELS %s %s failed: %s: %s", key, sym, type(exc).__name__, exc)
        st = {}
        for sym in list(dict.fromkeys(stocks))[:STOCK_CAP]:
            try:
                lv = compute(sym, candles_fn(key_fn(sym), 30), before)
                if lv:
                    st[sym] = {k: lv[k] for k in STOCK_FIELDS}
            except Exception:
                pass
        if by:
            state[key] = {"for_date": today, "by": by, "stocks": st}
            done += 1
    return done
