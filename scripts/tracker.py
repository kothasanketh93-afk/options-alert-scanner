"""
tracker.py
----------
Processes 1-minute option candles chronologically against each open
trade's rules, per the required lifecycle:

  WAITING_ENTRY -> ACTIVE -> T1_HIT -> T2_HIT
  WAITING_ENTRY -> ACTIVE -> SL_HIT
  WAITING_ENTRY -> NOT_ENTERED   (entry zone never touched; or setup cancelled: stop level
                                   traded first, T1 already reached, or entry window expired)
  ACTIVE -> EOD_CLOSED           (neither SL nor target reached by close)
  * -> AMBIGUOUS                 (SL and target both touched in one
                                   candle with no way to order them)

This module is intentionally decoupled from the Upstox client: it takes
a list of already-fetched candle dicts and a market-close cutoff, and
returns events to notify + the mutated trade dict. main.py wires in the
actual API calls.

Candle dict shape expected:
{
  "timestamp": "2026-07-13T09:43:00+05:30",
  "open": 120.1, "high": 122.4, "low": 119.8, "close": 121.9
}
"""

from datetime import datetime, timezone, timedelta

from config import SETUP_VERSION, ENTRY_VALID_MIN, ENTRY_CANCEL_ON_SL_BREACH, ENTRY_CANCEL_ON_T1_MISSED, MARKET_CLOSE_HHMM, TRAILING_STOP_ENABLED, TRAILING_STOP_TRIGGER_PCT, TRAILING_STOP_LOCK_PCT

IST = timezone(timedelta(hours=5, minutes=30))


def _parse_ts(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt


def _pct_move(entry_price: float, price: float) -> float:
    if entry_price == 0:
        return 0.0
    return round((price - entry_price) / entry_price * 100, 2)


def _is_after_market_close(dt: datetime, close_hhmm=None) -> bool:
    """close_hhmm: per-trade override (MCX trades carry market_close_hhmm); default = NSE close."""
    return (dt.hour, dt.minute) >= tuple(close_hhmm or MARKET_CLOSE_HHMM)


def _maybe_apply_trailing_stop(trade: dict, ts: datetime) -> dict:
    """
    2026-07-31: raises trade["stop_loss"] ONCE, to lock in
    TRAILING_STOP_LOCK_PCT, the first time trade["max_favorable_pct"]
    (as confirmed by a PRIOR candle -- see call sites, this runs BEFORE
    the current candle's high is folded into max_favorable_pct) reaches
    TRAILING_STOP_TRIGGER_PCT. Returns a TRAILING_SL_ADJUSTED event dict
    or None. No-op (returns None) if disabled, already applied for this
    trade, or the trigger hasn't been reached yet.

    Safety invariants:
      - Only ever RAISES stop_loss (new_sl > current sl), never lowers it.
      - Applies at most once per trade (trade["_trailing_stop_applied"]).
      - Never touches status/final_status/events beyond the one it returns
        -- SL/T1/T2 evaluation using the (possibly just-raised) sl still
        happens exactly where it already did, right after this call.
    """
    if trade.get("_trailing_stop_applied"):
        return None
    # Per-trade break-even trigger (RFP shadow strategy, 2026-11-26): trade["be_trigger_pct"] overrides the global switch.
    trigger = trade.get("be_trigger_pct")
    lock_pct = trade.get("be_lock_pct", 0.0) if trigger is not None else TRAILING_STOP_LOCK_PCT
    if trigger is None:
        if not TRAILING_STOP_ENABLED:
            return None
        trigger = TRAILING_STOP_TRIGGER_PCT
    if trade.get("max_favorable_pct", 0.0) < trigger:
        return None

    entry_price = trade["tracked_entry_price"]
    new_sl = round(entry_price * (1 + lock_pct / 100), 2)
    if new_sl <= trade["stop_loss"]:
        return None  # entry-relative lock is already below/at the existing SL -- nothing to raise

    trade["stop_loss"] = new_sl
    trade["_trailing_stop_applied"] = True
    trade["trailing_stop_moved_to"] = new_sl
    trade["trailing_stop_moved_at"] = ts.isoformat()
    return {"type": "TRAILING_SL_ADJUSTED", "trade": trade, "new_sl": new_sl}


def _pending_cancel_reason(trade: dict, ts: datetime, high: float, low: float):
    """Why a still-unfilled setup must be cancelled on this candle, else None.

    A real limit order is not left working all day: once the stop level has traded
    the thesis is broken, once T1 has traded the move is gone, and after the entry
    window the setup is stale. Only called for candles that did NOT touch the zone.
    """
    if ENTRY_CANCEL_ON_SL_BREACH and trade.get("stop_loss") is not None and low <= trade["stop_loss"]:
        return "SL_BREACHED_BEFORE_ENTRY"
    if ENTRY_CANCEL_ON_T1_MISSED and trade.get("target_1") is not None and high >= trade["target_1"]:
        return "T1_REACHED_BEFORE_ENTRY"
    valid_min = trade.get("entry_valid_min", ENTRY_VALID_MIN)
    if valid_min and trade.get("alert_time"):
        try:
            if ts >= _parse_ts(trade["alert_time"]) + timedelta(minutes=valid_min):
                return "ENTRY_WINDOW_EXPIRED"
        except ValueError:
            pass
    return None


def process_trade_candles(trade: dict, candles: list) -> list:
    """
    Mutates `trade` in place, advancing it through candles in
    chronological order. Returns a list of event dicts to notify on,
    e.g. [{"type": "ENTRY_ACTIVATED", ...}, {"type": "T1_HIT", ...}]

    Caller is responsible for:
      - only passing candles strictly after trade["last_processed_ts"]
      - sorting candles ascending by timestamp before calling
      - calling this once per trade per run
    """
    events = []
    try:
        import candle_archive
        candle_archive.record(trade.get("instrument_key"), candles)
    except Exception:
        pass

    for candle in candles:
        ts = _parse_ts(candle["timestamp"])
        o, h, l, c = candle["open"], candle["high"], candle["low"], candle["close"]
        trade["last_price"] = c        # latest traded close: lets the intraday P&L snapshot mark open trades to market

        if trade["status"] == "WAITING_ENTRY":
            entry_low, entry_high = trade["entry_low"], trade["entry_high"]
            touched_entry = (l <= entry_high) and (h >= entry_low)

            if touched_entry:
                # Use the candle's close as the reference entry price
                # (a simple, defensible choice — avoids assuming intra-
                # candle fill price we can't actually observe with OHLC).
                # v3 (2026-12-02): a resting limit buy at the top of the entry zone fills at min(open, entry_high),
                # not at the candle's close (the close can be far beyond the zone after a fast move, which put some
                # entries at or below the stop). A fill at/below the stop is not a trade: cancel it.
                entry_price = min(o, entry_high)
                if trade.get("stop_loss") is not None and entry_price <= trade["stop_loss"]:
                    trade["status"] = "NOT_ENTERED"
                    trade["not_entered_reason"] = "GAPPED_THROUGH_SL"
                    trade["last_processed_ts"] = candle["timestamp"]
                    events.append({"type": "NOT_ENTERED", "trade": trade})
                    continue
                trade["setup_version"] = SETUP_VERSION
                trade["fill_model"] = "limit_open_or_zone_high"
                trade["status"] = "ACTIVE"
                trade["actual_entry_time"] = ts.isoformat()
                trade["tracked_entry_price"] = entry_price
                trade["highest_since_entry"] = entry_price
                trade["lowest_since_entry"] = entry_price
                trade["max_favorable_pct"] = 0.0
                trade["max_adverse_pct"] = 0.0
                events.append({
                    "type": "ENTRY_ACTIVATED",
                    "trade": trade,
                    "candle_ts": ts.isoformat(),
                })
                # fall through: same candle can also move toward T1/SL,
                # but we conservatively wait for the *next* candle to
                # evaluate T1/SL so entry isn't judged on the same bar
                # it triggered on. This avoids a second ambiguity source.
                trade["last_processed_ts"] = candle["timestamp"]
                continue

            else:
                # Diagnostic trail (why-not-entered audits): OHLC of the first candles seen while waiting.
                seen = trade.setdefault("waiting_candles", [])
                if len(seen) < 25:
                    seen.append([candle["timestamp"][11:16], o, h, l, c])
                reason = _pending_cancel_reason(trade, ts, h, l)
                if reason is None and _is_after_market_close(ts, trade.get("market_close_hhmm")):
                    reason = "NEVER_TOUCHED"
                if reason:
                    trade["status"] = "NOT_ENTERED"
                    trade["not_entered_reason"] = reason
                    events.append({"type": "NOT_ENTERED", "trade": trade})

            trade["last_processed_ts"] = candle["timestamp"]
            continue

        if trade["status"] == "ACTIVE":
            trailing_event = _maybe_apply_trailing_stop(trade, ts)
            if trailing_event:
                events.append(trailing_event)

            entry_price = trade["tracked_entry_price"]
            trade["highest_since_entry"] = max(trade["highest_since_entry"], h)
            trade["lowest_since_entry"] = min(trade["lowest_since_entry"], l)
            trade["max_favorable_pct"] = max(
                trade["max_favorable_pct"], _pct_move(entry_price, trade["highest_since_entry"])
            )
            trade["max_adverse_pct"] = min(
                trade["max_adverse_pct"], _pct_move(entry_price, trade["lowest_since_entry"])
            )

            sl = trade["stop_loss"]
            t1 = trade["target_1"]
            t2 = trade["target_2"]

            hit_sl = l <= sl
            hit_t1 = h >= t1 and not trade["t1_hit"]
            hit_t2 = h >= t2

            # --- Ambiguity check: both SL and (T1 or T2) touched in
            # the same candle, with no way to determine order from OHLC.
            if hit_sl and (hit_t1 or hit_t2):
                trade["status"] = "AMBIGUOUS"
                trade["final_status"] = "AMBIGUOUS"
                events.append({
                    "type": "AMBIGUOUS",
                    "trade": trade,
                    "candle": candle,
                })
                trade["last_processed_ts"] = candle["timestamp"]
                continue

            if hit_t1 and not trade["t1_hit"]:
                trade["t1_hit"] = True
                trade["t1_hit_time"] = ts.isoformat()
                trade["status"] = "T1_HIT"
                events.append({"type": "T1_HIT", "trade": trade})
                # keep tracking for T2 — do not `continue` out of ACTIVE-like
                # processing; status label T1_HIT is informational, tracking
                # continues below on subsequent candles.

            if hit_t2:
                trade["t2_hit"] = True
                trade["t2_hit_time"] = ts.isoformat()
                trade["exit_candle_open"] = o       # gap audit: a candle opening beyond the level fills at its open, not the level
                trade["status"] = "T2_HIT"
                trade["final_status"] = "T2_HIT"
                events.append({"type": "T2_HIT", "trade": trade})
                trade["last_processed_ts"] = candle["timestamp"]
                continue

            if hit_sl:
                trade["sl_hit_time"] = ts.isoformat()
                trade["exit_candle_open"] = o
                trade["status"] = "SL_HIT"
                # 2026-07-31: a trailing-stop exit locked in profit (SL was
                # raised above entry), not a genuine loss like an untouched
                # original SL -- keep it distinct so Replay Analytics /
                # Daily Scanner Summary don't count it as a plain loss.
                if trade.get("_trailing_stop_applied"):
                    trade["final_status"] = "TRAILING_SL_HIT"
                else:
                    trade["final_status"] = "T1_THEN_SL" if trade["t1_hit"] else "SL_HIT"
                events.append({"type": "SL_HIT", "trade": trade})
                trade["last_processed_ts"] = candle["timestamp"]
                continue

            if _is_after_market_close(ts, trade.get("market_close_hhmm")):
                trade["status"] = "EOD_CLOSED"
                trade["final_status"] = "EOD_CLOSED"
                trade["eod_last_price"] = c
                events.append({"type": "EOD_CLOSED", "trade": trade})

            trade["last_processed_ts"] = candle["timestamp"]
            continue

        # T1_HIT status: still actively tracking toward T2, same logic as ACTIVE
        if trade["status"] == "T1_HIT":
            trailing_event = _maybe_apply_trailing_stop(trade, ts)
            if trailing_event:
                events.append(trailing_event)

            trade["highest_since_entry"] = max(trade["highest_since_entry"], h)
            trade["lowest_since_entry"] = min(trade["lowest_since_entry"], l)
            entry_price = trade["tracked_entry_price"]
            trade["max_favorable_pct"] = max(
                trade["max_favorable_pct"], _pct_move(entry_price, trade["highest_since_entry"])
            )
            trade["max_adverse_pct"] = min(
                trade["max_adverse_pct"], _pct_move(entry_price, trade["lowest_since_entry"])
            )

            sl = trade["stop_loss"]
            t2 = trade["target_2"]
            hit_sl = l <= sl
            hit_t2 = h >= t2

            # What-if data (2026-11-03): did price come back to the entry price after T1 (before T2)? Lets the ledger
            # compute "move SL to breakeven after T1" / "book half at T1" variants without changing live behaviour.
            # Conservative: a candle that touches both entry and T2 counts as the entry touch first.
            trade["be_tracked"] = True
            if "be_touch_price" not in trade and l <= entry_price:
                trade["be_touch_price"] = entry_price

            # What-if running trail (2026-11-04), never affects live behaviour: after T1 the stop starts at entry and then
            # follows the running high at a distance of half the entry->T1 move. A candle is checked against the stop as it
            # stood BEFORE that candle's own high lifted it (same conservative posture as above).
            _dist = 0.5 * (trade["target_1"] - entry_price)
            _trail = trade.get("trail_sl", entry_price)
            if "trail_exit_price" not in trade:
                if l <= _trail:
                    trade["trail_exit_price"] = _trail
                else:
                    trade["trail_sl"] = round(max(_trail, trade["highest_since_entry"] - _dist), 4)

            if hit_sl and hit_t2:
                trade["status"] = "AMBIGUOUS"
                trade["final_status"] = "T1_HIT_THEN_AMBIGUOUS"
                events.append({"type": "AMBIGUOUS_AFTER_T1", "trade": trade, "candle": candle})
                trade["last_processed_ts"] = candle["timestamp"]
                continue

            if hit_t2:
                trade["t2_hit"] = True
                trade["t2_hit_time"] = ts.isoformat()
                trade["exit_candle_open"] = o       # gap audit: a candle opening beyond the level fills at its open, not the level
                trade["status"] = "T2_HIT"
                trade["final_status"] = "T2_HIT"
                events.append({"type": "T2_HIT", "trade": trade})
                trade["last_processed_ts"] = candle["timestamp"]
                continue

            if hit_sl:
                trade["sl_hit_time"] = ts.isoformat()
                trade["exit_candle_open"] = o
                trade["status"] = "SL_HIT"
                # 2026-07-31: same distinction as the ACTIVE block above --
                # T1 was already hit either way, but if trailing ALSO raised
                # the SL further before this reversal, the exit was at a
                # better level than the original SL, worth its own label.
                if trade.get("_trailing_stop_applied"):
                    trade["final_status"] = "T1_THEN_TRAILING_SL"
                else:
                    trade["final_status"] = "T1_THEN_SL"
                events.append({"type": "SL_HIT", "trade": trade})
                trade["last_processed_ts"] = candle["timestamp"]
                continue

            if _is_after_market_close(ts, trade.get("market_close_hhmm")):
                trade["status"] = "EOD_CLOSED"
                trade["final_status"] = "T1_HIT_THEN_EOD"
                trade["eod_last_price"] = c
                events.append({"type": "EOD_CLOSED", "trade": trade})

            trade["last_processed_ts"] = candle["timestamp"]
            continue

        # Terminal states: nothing more to do
        trade["last_processed_ts"] = candle["timestamp"]

    return events


def compute_time_taken(entry_iso: str, event_iso: str) -> int:
    """Minutes between entry activation and an event, for messages/summary."""
    if not entry_iso or not event_iso:
        return None
    entry = _parse_ts(entry_iso)
    event = _parse_ts(event_iso)
    return int((event - entry).total_seconds() // 60)
