"""
MCX shadow runner (added 2026-11-05) -- Crude Oil, Natural Gas, Gold, Gold Mini OPTIONS, SHADOW ONLY (no alerts, no orders).

Separate from the NSE trader on purpose: own workflow (mcx_trader.yml, own concurrency group), own state and ledger
under mcx/ on the `state` branch, own cron-job.org schedule. Reuses the pure sweep/FVG/AMD/OI-flow signal functions
(app/engines/sweep_reversal/signals.py, fixed rules, never tuned on results) and tracker.process_trade_candles.

Run: python scripts/mcx_main.py   (every 5 minutes, 09:00-23:30 IST, Mon-Fri)
"""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auth
import state as state_mod
import tracker
import outcomes_ledger
import telegram_notify as tg
import mcx_report
import mcx_signals
import rfp
import shadow_notify
from angelone import AngelOneBroker
from app.engines.sweep_reversal import signals
from indicators import compute_atr
from logging_setup import get_logger
from trade_record import new_trade_record, TERMINAL_STATUSES
from exceptions import BrokerAPIError

log = get_logger("mcx_main")
IST = state_mod.IST

# --- MCX settings (fixed rules; a change = a new strategy name, not a tweak) -----------------------------------
from mcx_config import COMMODITIES, LOT_MULTIPLIER, NAMES, STRATEGY_LABELS, MCX_SKIP_SCAN_MIN, MCX_SKIP_EXCEPT_RFP
SESSION_OPEN = (9, 0)
SESSION_CLOSE = (23, 59)             # market closes 23:30; the extra window lets a late-dispatched 23:30 run still close trades and report
REPORT_AT = (23, 30)                   # daily report (and Friday weekly report) go out once, at/after this time
TRADE_CLOSE_HHMM = (23, 25)            # tracker closes open trades at/after this (last full 5-min bar)
LAST_SIGNAL_MINS = 22 * 60 + 30        # no new setups in the last hour
MIN_EXPIRY_DAYS = 1                    # skip the option expiry day itself
MAX_SPREAD_PCT = 4.0
MIN_PREMIUM_VOLUME = 20
ATM_DELTA_PROXY = 0.5                  # no greeks feed for MCX; ATM delta ~0.5 (recorded in each trade)
FLOW_RING = 3
STRATEGIES = tuple(STRATEGY_LABELS)

# The NSE-hour constants inside signals are patched for this process only (the MCX day is 09:00-23:30).
signals.LAST_SIGNAL_MINS = LAST_SIGNAL_MINS
signals.FLOW_LAST_MINS = LAST_SIGNAL_MINS
signals.FLOW_FIRST_MINS = 9 * 60 + 30

MCX_DIR = "mcx"
_CHART_CTX = {}        # commodity -> (today's 5m signal-future candles, prev high, prev low, future symbol) for setup charts
_BROKER = None         # set in main(): result charts fetch the option's 1-minute candles once per closed trade


def _state_path(date_str: str) -> Path:
    return state_mod.STATE_CLONE_DIR / MCX_DIR / "state" / f"{date_str}.json"


def load_state(date_str: str) -> dict:
    p = _state_path(date_str)
    if p.exists():
        try:
            st = json.load(open(p))
            st.setdefault("mcx_shadow_trades", {})
            st.setdefault("next_seq", {})
            st.setdefault("flow_snap", {})
            st.setdefault("rejects", {})
            return st
        except (json.JSONDecodeError, OSError):
            p.rename(p.with_suffix(f".corrupted-{datetime.now(IST).strftime('%H%M%S')}.json"))
    return {"date": date_str, "mcx_shadow_trades": {}, "next_seq": {}, "flow_snap": {}, "rejects": {}, "summary_sent": False}


def save_state(st: dict, msg: str):
    state_mod._state_file_path = _state_path          # save_state() writes through this path helper
    state_mod.save_state(st, msg)


def in_session(now: datetime) -> bool:
    """Weekday, inside the session window, and not an MCX holiday (morning-only holidays start the day at 17:00)."""
    import mcx_config as mc
    if now.weekday() >= 5:
        return False
    day = now.strftime("%Y-%m-%d")
    if now.year == mc.MCX_HOLIDAYS_YEAR:
        if day in mc.MCX_FULL_HOLIDAYS:
            return False
        hm = (now.hour, now.minute)
        if day in mc.MCX_MORNING_CLOSED and hm < (17, 0):
            return False
        if day in mc.MCX_EVENING_CLOSED and hm >= (17, 0):
            return False
    else:
        log.warning("MCX holiday list is for %s, today is %s: only weekends are skipped until it is refreshed.",
                    mc.MCX_HOLIDAYS_YEAR, now.year)
    return SESSION_OPEN <= (now.hour, now.minute) <= SESSION_CLOSE


# --- contract resolution ---------------------------------------------------------------------------------------
def _exp(row) -> datetime:
    return datetime.strptime(row["expiry"], "%d%b%Y")


def resolve_contracts(master: list, name: str, today: datetime):
    """Nearest future + nearest option expiry (>= MIN_EXPIRY_DAYS away) for one commodity, or None."""
    d0 = today.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    futs = sorted([x for x in master if x.get("exch_seg") == "MCX" and x.get("name") == name
                   and x.get("instrumenttype") == "FUTCOM" and _exp(x) >= d0], key=_exp)
    opts = [x for x in master if x.get("exch_seg") == "MCX" and x.get("name") == name and x.get("instrumenttype") == "OPTFUT"
            and _exp(x) >= d0 + timedelta(days=MIN_EXPIRY_DAYS)]
    if not futs or not opts:
        return None
    oexp = min(_exp(x) for x in opts)
    chain = [x for x in opts if _exp(x) == oexp]
    for x in chain:
        x["_strike"] = float(x["strike"]) / 100.0
    # opt_fut = the future the options settle against (first expiry on/after the option expiry): its live price decides ATM.
    opt_fut = next((f for f in futs if _exp(f) >= oexp), futs[0])
    return {"fut": futs[0], "futs": futs[:3], "opt_fut": opt_fut, "chain": chain, "expiry": oexp.strftime("%Y-%m-%d"),
            "lot": int(float(chain[0].get("lotsize") or 1))}


def pick_signal_future(broker, st: dict, name: str, c: dict) -> dict:
    """Candles for pattern detection come from the future that actually TRADES: highest previous-session volume among the
    first three expiries (open interest is a stock of old positions, not activity -- 2026-11-06: GOLDM Dec had the larger OI
    but flat, gappy bars; the Jan contract carried the volume). Chosen once per day. Falls back to OI, then the option-underlying future."""
    chosen = st.setdefault("sig_fut2", {})
    tok = chosen.get(name)
    futs = c.get("futs") or [c["fut"]]
    if tok:
        hit = next((f for f in futs if f["token"] == tok), None)
        if hit:
            return hit
    best, how = None, "fallback"
    try:
        vols = {}
        for f in futs:
            d = broker.get_daily_candles(f"MCX|{f['token']}", 2)
            vols[f["token"]] = float(d[-1].get("volume") or 0) if d else 0.0
        if max(vols.values() or [0]) > 0:
            best, how = max(futs, key=lambda f: vols[f["token"]]), "volume"
    except BrokerAPIError:
        pass
    if best is None:
        try:
            qs = broker._batch_quotes("MCX", [f["token"] for f in futs])
            cand = max(futs, key=lambda f: float((qs.get(f["token"]) or {}).get("opnInterest") or 0))
            if float((qs.get(cand["token"]) or {}).get("opnInterest") or 0) > 0:
                best, how = cand, "open_interest"
        except BrokerAPIError:
            pass
    best = best or c["opt_fut"]
    chosen[name] = best["token"]
    log.info("MCX %s signal future = %s by %s (option-underlying future %s)", name, best["symbol"], how, c["opt_fut"]["symbol"])
    return best


def _leg(chain, strike, direction):
    kind = "CE" if direction == "CE" else "PE"
    for x in chain:
        if abs(x["_strike"] - strike) < 1e-6 and x["symbol"].endswith(kind):
            return x
    return None


def _quote_fields(q: dict) -> dict:
    d = q.get("depth") or {}
    bid = (d.get("buy") or [{}])[0].get("price")
    ask = (d.get("sell") or [{}])[0].get("price")
    return {"ltp": q.get("ltp"), "bid": bid, "ask": ask, "oi": q.get("opnInterest"), "volume": q.get("tradeVolume")}



# --- silver data probe (2026-11-27) ------------------------------------------------------------------------------------
# DATA ONLY: silver is not scanned or traded. Every PROBE_EVERY_MIN minutes it records how liquid the silver options are
# (bid/ask spread, OI, volume near the money) so we can judge, from numbers, whether adding silver is worth it. Never raises.
SILVER_NAMES = ("SILVER", "SILVERM", "SILVERMIC")
PROBE_EVERY_MIN = 30
PROBE_MAX_SNAPSHOTS = 60


def _spread_pct(bid, ask):
    try:
        b, a = float(bid), float(ask)
        return round((a - b) / ((a + b) / 2) * 100, 1) if b > 0 and a > 0 and a >= b else None
    except (TypeError, ValueError):
        return None


def silver_probe(broker, st: dict, master: list, now: datetime) -> int:
    """One probe slot per PROBE_EVERY_MIN minutes. Returns the number of snapshots added (0 when not due / nothing listed)."""
    try:
        slot = (now.hour * 60 + now.minute) // PROBE_EVERY_MIN
        if st.get("silver_probe_slot") == slot:
            return 0
        st["silver_probe_slot"] = slot
        snaps = st.setdefault("silver_probe", [])
        added = 0
        for name in SILVER_NAMES:
            c = resolve_contracts(master, name, now)
            if not c:
                if not st.setdefault("silver_probe_missing", {}).get(name):
                    st["silver_probe_missing"][name] = True
                    log.info("SILVER_PROBE %s: no future/option contracts in the scrip master", name)
                continue
            fq = broker._batch_quotes("MCX", [c["opt_fut"]["token"]]).get(c["opt_fut"]["token"]) or {}
            fut = fq.get("ltp")
            if not fut:
                continue
            strikes = sorted({x["_strike"] for x in c["chain"]}, key=lambda k: abs(k - float(fut)))[:3]
            legs = [(k, d, _leg(c["chain"], k, d)) for k in strikes for d in ("CE", "PE")]
            legs = [(k, d, x) for k, d, x in legs if x]
            qs = broker._batch_quotes("MCX", [x["token"] for _, _, x in legs]) if legs else {}
            rows = []
            for k, d, x in legs:
                f = _quote_fields(qs.get(x["token"]) or {})
                rows.append({"strike": k, "dir": d, "ltp": f["ltp"], "bid": f["bid"], "ask": f["ask"],
                             "spread_pct": _spread_pct(f["bid"], f["ask"]), "oi": f["oi"], "volume": f["volume"]})
            sp = [r["spread_pct"] for r in rows if r["spread_pct"] is not None]
            snaps.append({"t": now.strftime("%H:%M"), "name": name, "expiry": c["expiry"], "lot": c["lot"], "fut": fut,
                          "n_strikes": len({x["_strike"] for x in c["chain"]}), "legs": rows})
            added += 1
            log.info("SILVER_PROBE %s exp=%s fut=%s strikes=%d legs=%d median_spread=%s%%", name, c["expiry"], fut,
                     len({x["_strike"] for x in c["chain"]}), len(rows), sorted(sp)[len(sp) // 2] if sp else "n/a")
        del snaps[:-PROBE_MAX_SNAPSHOTS]
        return added
    except Exception as exc:
        log.error("SILVER_PROBE failed (%s: %s) -- continuing.", type(exc).__name__, exc)
        return 0


# --- detection -------------------------------------------------------------------------------------------------
def weak_window_mode(name: str, minute_of_day: int) -> str:
    """'skip' = do not scan at all, 'rfp_only' = scan but keep only the RFP strategy, '' = normal."""
    lo, hi = MCX_SKIP_SCAN_MIN
    if not (lo <= minute_of_day < hi):
        return ""
    ex = MCX_SKIP_EXCEPT_RFP.get(name)
    return "rfp_only" if ex and ex[0] <= minute_of_day < ex[1] else "skip"


def scan_commodity(broker, st: dict, name: str, c: dict, now: datetime):
    today_str = st["date"]
    mode = weak_window_mode(name, now.hour * 60 + now.minute)
    if mode == "skip":
        return
    sig_fut = pick_signal_future(broker, st, name, c)
    fut_key = f"MCX|{sig_fut['token']}"
    since = (now - timedelta(days=3)).replace(hour=9, minute=0, second=0, microsecond=0).isoformat()
    allc = broker.get_candles(fut_key, "5minute", since_iso=since)
    today = [x for x in allc if x["timestamp"][:10] == today_str]
    try:   # live-price strip in the app: last 5m close vs the previous session's close (no extra API call)
        if today:
            prev = [x for x in allc if x["timestamp"][:10] < today_str]
            pc = prev[-1]["close"] if prev else today[0]["open"]
            ltp = today[-1]["close"]
            st.setdefault("spot", {})[name] = {"ltp": round(ltp, 2), "prev": round(pc, 2),
                                               "chg": round((ltp - pc) / pc * 100, 2) if pc else None,
                                               "t": today[-1]["timestamp"], "sym": sig_fut.get("symbol"), "token": sig_fut.get("token")}
    except Exception:
        pass
    if len(today) < 4:
        return
    elapsed = (now.hour * 60 + now.minute) - (SESSION_OPEN[0] * 60 + SESSION_OPEN[1])
    if elapsed >= 30 and len(today) < 0.6 * (elapsed // 5):          # thin / gappy series: patterns on it are not trustworthy
        key = f"{name}:sparse_candles"
        st["rejects"][key] = st["rejects"].get(key, 0) + 1
        log.warning("MCX %s: only %d of ~%d 5m candles on %s -- skipping scan.", name, len(today), elapsed // 5, sig_fut["symbol"])
        return
    atr = compute_atr(allc[-60:])
    if not atr or atr <= 0:
        return
    # Previous session's high/low is fixed for the whole day: fetch once per commodity per day (saves 1 historical call per run).
    hl = st.setdefault("prev_hl", {}).get(name)
    if hl:
        ph, pl = hl
    else:
        daily = broker.get_daily_candles(fut_key, 5)
        prev = daily[-1] if daily else None
        ph, pl = (prev["high"], prev["low"]) if prev else (None, None)
        if prev:
            st["prev_hl"][name] = [ph, pl]
    _CHART_CTX[name] = (today, ph, pl, sig_fut.get("symbol"))

    def safe(strategy, fn, *args):
        """Strategies are independent: a detector that raises is logged and skipped, never aborting the others."""
        try:
            return fn(*args)
        except Exception as exc:
            log.error("MCX_DETECTOR_FAILED %s %s: %s: %s", strategy, name, type(exc).__name__, exc)
            return None

    found = {"sweep": safe("sweep", signals.detect_sweep, today, ph, pl),
             "sweep_fvg": safe("sweep_fvg", signals.detect_sweep_fvg, today, ph, pl),
             "amd": safe("amd", signals.detect_amd, today, ph, pl), "fvg": safe("fvg", signals.detect_fvg, today, atr)}
    if not mcx_signals.in_news_blackout(name, now.weekday(), now.day, now.hour * 60 + now.minute):
        found["sess_orb"] = safe("sess_orb", mcx_signals.detect_session_orb, today, atr)
        found["sess_sweep"] = safe("sess_sweep", mcx_signals.detect_session_sweep, today)
        found["ema_pb"] = safe("ema_pb", mcx_signals.detect_ema_pullback, today)
        found["bos"] = safe("bos", mcx_signals.detect_bos, today, atr)
        found["order_block"] = safe("order_block", mcx_signals.detect_order_block, today, atr)
        found["pdhl_retest"] = safe("pdhl_retest", mcx_signals.detect_pdhl_retest, today, ph, pl, atr)
        found["vwap_pb"] = safe("vwap_pb", mcx_signals.detect_vwap_pullback, today)
        found["ema_cross"] = safe("ema_cross", mcx_signals.detect_ema_cross, today)
        if name in rfp.MCX_SYMBOLS:
            found["rfp"] = safe("rfp", rfp.detect, name, today, allc[-120:] if allc else today, atr)
    else:
        key = f"{name}:news_blackout"
        st["rejects"][key] = st["rejects"].get(key, 0) + 1
    # OI-flow snapshot (ATM +- FLOW_RING strikes) every run
    spot = today[-1]["close"]
    strikes = sorted({x["_strike"] for x in c["chain"]})
    opt_q = broker._batch_quotes("MCX", [c["opt_fut"]["token"]]).get(c["opt_fut"]["token"], {})
    spot_opt = opt_q.get("ltp") or spot
    atm = min(strikes, key=lambda s: abs(s - spot_opt))
    i = strikes.index(atm)
    ring = strikes[max(0, i - FLOW_RING): i + FLOW_RING + 1]
    toks = [x["token"] for x in c["chain"] if x["_strike"] in ring]
    qs = broker._batch_quotes("MCX", toks)
    call_oi = sum(float(qs[x["token"]].get("opnInterest") or 0) for x in c["chain"] if x["_strike"] in ring and x["symbol"].endswith("CE") and x["token"] in qs)
    put_oi = sum(float(qs[x["token"]].get("opnInterest") or 0) for x in c["chain"] if x["_strike"] in ring and x["symbol"].endswith("PE") and x["token"] in qs)
    snaps = st["flow_snap"].setdefault(name, [])
    snaps.append({"t": now.hour * 60 + now.minute, "spot": spot, "call_oi": call_oi, "put_oi": put_oi})
    del snaps[:-80]
    found["oi_flow"] = safe("oi_flow", signals.detect_oi_flow, snaps, atr)

    if mode == "rfp_only":
        found = {k: v for k, v in found.items() if k == "rfp"}
    for strategy, sig in found.items():
        if not sig:
            continue
        if any(t["strategy"] == strategy and t["symbol"] == name for t in st["mcx_shadow_trades"].values()):
            continue
        try:
            create_trade(broker, st, name, c, strategy, sig, atr, ph, pl, qs, now, spot_opt)
        except Exception as exc:                      # one strategy's trade must never block the other strategies
            log.error("MCX_TRADE_CREATE_FAILED %s %s: %s: %s", strategy, name, type(exc).__name__, exc)


def create_trade(broker, st, name, c, strategy, sig, atr, ph, pl, qs, now, spot_opt=None):
    direction = sig["direction"]
    spot = spot_opt or sig["signal_close"]      # ATM comes from the options' own underlying, never from the signal series
    strikes = sorted({x["_strike"] for x in c["chain"]})
    atm = min(strikes, key=lambda s: abs(s - spot))
    leg = _leg(c["chain"], atm, direction)
    if not leg:
        return
    q = qs.get(leg["token"]) or broker._batch_quotes("MCX", [leg["token"]]).get(leg["token"], {})
    qf = _quote_fields(q)
    prem = qf["ltp"]
    why = None
    if not prem or prem <= 0:
        why = "no_premium"
    elif not qf["bid"] or not qf["ask"]:
        why = "no_two_sided_quote"
    else:
        spread = (qf["ask"] - qf["bid"]) / prem * 100
        if spread > MAX_SPREAD_PCT:
            why = f"spread_{spread:.1f}pct"
        elif (qf["volume"] or 0) < MIN_PREMIUM_VOLUME:
            why = "low_volume"
    if why:
        key = f"{name}:{why}"
        st["rejects"][key] = st["rejects"].get(key, 0) + 1
        log.info("MCX_REJECTED %s %s %s: %s", strategy, name, direction, why)
        return
    lv = signals.option_levels(prem, ATM_DELTA_PROXY, sig["signal_close"], sig["extreme"], atr, direction)
    rr = (lv["target_1"] - prem) / (prem - lv["stop_loss"]) if prem > lv["stop_loss"] else 0.0
    spread_pct = round((qf["ask"] - qf["bid"]) / prem * 100, 2)
    setup = {
        "strategy": strategy, "symbol": name, "direction": direction, "moneyness": "ATM",
        "instrument_key": f"MCX|{leg['token']}", "strike": atm, "expiry": c["expiry"], "spot_price": spot,
        "alert_premium": prem, "entry_low": prem, "entry_high": prem,
        "stop_loss": lv["stop_loss"], "target_1": lv["target_1"], "target_2": lv["target_2"],
        "grade": "Shadow", "trade_score": 50, "probability_pct": None, "probability_label": "Shadow",
        "score_breakdown": [], "confidence_score": 5.0, "risk_score": round(min(10.0, rr * 3), 1),
        "reward_score": round(min(10.0, rr * 4), 1), "expected_rr": f"1:{rr:.1f}", "factor_checklist": [],
        "confidence_stars": "", "confidence_label": "Shadow", "risk_rating": "", "risk_label": "Unvalidated",
        "expected_holding_minutes": [30, 180], "why_reasons": [], "session": "MCX", "alternatives": [],
        "bid": qf["bid"], "ask": qf["ask"], "spread_pct": spread_pct,
    }
    key = f"MCX-{strategy}-{name}"
    seq = st["next_seq"].get(key, 0) + 1
    st["next_seq"][key] = seq
    trade_id = f"{key}-{direction}-{now.strftime('%Y%m%d-%H%M')}-{seq:02d}"
    t = new_trade_record(setup, trade_id, now, f"MCX {len(st['mcx_shadow_trades']) + 1}")
    t.update({"probability_status": "shadow_only", "execution_mode": "shadow", "live_alert_sent": False,
              "engine": "mcx", "market_close_hhmm": list(TRADE_CLOSE_HHMM), "delta_proxy": ATM_DELTA_PROXY,
              "lot_multiplier": LOT_MULTIPLIER[name], "level_name": sig.get("level_name"),
              "level_value": sig.get("level_value"), "signal_close": sig.get("signal_close"),
              "sweep_extreme": sig.get("extreme"), "fvg": sig.get("fvg"),
              "entry_oi": qf["oi"], "entry_volume": qf["volume"], "signal_future_token": (st.get("sig_fut") or {}).get(name)})
    if strategy == "rfp":
        t["be_trigger_pct"] = sig.get("be_trigger_pct")
        t["regime"], t["regime_score"] = sig.get("regime"), sig.get("regime_score")
    st["mcx_shadow_trades"][trade_id] = t
    if strategy != "rfp":
        _wide_sl_twin(st, t, setup, key, direction, now)
    notify_created(t)
    log.info("MCX_SHADOW_CANDIDATE_CREATED %s %s %s strike=%s prem=%s sl=%s t1=%s", strategy, name, direction, atm, prem, lv["stop_loss"], lv["target_1"])


def _wide_sl_twin(st, base, setup, key, direction, now):
    """Silent what-if twin of `base` with the stop distance multiplied (mcx_config.MCX_WIDE_SL_VARIANT). Never raises."""
    import mcx_config as mc
    try:
        if not mc.MCX_WIDE_SL_VARIANT:
            return
        e, sl = setup["alert_premium"], setup["stop_loss"]
        wide_sl = round(max(e - mc.MCX_WIDE_SL_MULT * (e - sl), e * 0.10), 2)
        twin_setup = {**setup, "stop_loss": wide_sl, "strategy": setup["strategy"] + mc.WIDE_SL_SUFFIX}
        tkey = key + mc.WIDE_SL_SUFFIX
        seq = st["next_seq"].get(tkey, 0) + 1
        st["next_seq"][tkey] = seq
        tid = f"{tkey}-{direction}-{now.strftime('%Y%m%d-%H%M')}-{seq:02d}"
        tw = new_trade_record(twin_setup, tid, now, f"MCX {len(st['mcx_shadow_trades']) + 1}")
        for k in ("probability_status", "execution_mode", "live_alert_sent", "engine", "market_close_hhmm", "delta_proxy",
                  "lot_multiplier", "level_name", "level_value", "signal_close", "sweep_extreme", "fvg", "entry_oi",
                  "entry_volume", "signal_future_token"):
            tw[k] = base.get(k)
        tw["variant_of"] = base["trade_id"]
        st["mcx_shadow_trades"][tid] = tw
    except Exception as exc:
        log.error("MCX wide-SL twin failed (%s: %s) -- continuing.", type(exc).__name__, exc)


def _inr(x) -> str:
    return f"{x:+,.0f}"


def _notice_ok(t: dict) -> bool:
    import chart_notify
    return not getattr(outcomes_ledger.config, "FOCUS_ONLY_NOTICES", False) or chart_notify.is_focus(t)


def notify_created(t: dict):
    if not _notice_ok(t):
        return
    try:
        mult = t.get("lot_multiplier") or LOT_MULTIPLIER.get(t["symbol"], 1)
        e, sl, t1, t2 = t["alert_premium"], t["stop_loss"], t["target_1"], t["target_2"]
        _p = lambda x, _s=t.get("strategy"): (tg.send(x), tg.push(x, _s, None, "MCX"))
        _p(f"🧪 <b>MCX SHADOW</b> – data collection, NOT a trade signal\n"
                f"<b>{NAMES.get(t['symbol'], t['symbol'])} {t['direction']} {t['strike']:g}</b> ({STRATEGY_LABELS.get(t['strategy'], t['strategy'])})\n"
                f"Premium {e} | SL {sl} | T1 {t1} | T2 {t2}\n"
                f"One lot: risk to SL Rs {abs((sl - e) * mult):,.0f}, T1 +Rs {(t1 - e) * mult:,.0f}, T2 +Rs {(t2 - e) * mult:,.0f}"
                + (f"\nSpread {t['spread_pct']}%" if t.get("spread_pct") is not None else ""))
    except Exception as exc:
        log.error("MCX created notice failed (%s: %s)", type(exc).__name__, exc)
    import chart_notify
    chart_notify.later(send_setup_chart, t)


def send_setup_chart(t: dict, sender=None) -> bool:
    """Signal-future 5-minute chart with the setup's levels (best-effort, once per trade)."""
    import chart_notify
    import trade_chart
    if not chart_notify.enabled() or t.get("chart_setup_sent") or not chart_notify.is_focus(t):
        return False
    t["chart_setup_sent"] = True
    try:
        candles, ph, pl, fut = _CHART_CTX.get(t["symbol"], ([], None, None, None))
        view = dict(t, spot_price=t.get("signal_close") or t.get("spot_price"))    # levels live on the signal future's prices
        path = trade_chart.temp_png(f"mcx_setup_{t['trade_id']}")
        label = STRATEGY_LABELS.get(t["strategy"], t["strategy"])
        if not trade_chart.setup_chart(view, candles, path, name=NAMES.get(t["symbol"], t["symbol"]),
                                       strategy=f"MCX {label}  |  {fut or 'future'}", pdh=ph, pdl=pl,
                                       lot=t.get("lot_multiplier") or LOT_MULTIPLIER.get(t["symbol"])):
            return False
        (sender or (lambda p, c: tg.send_photo(p, caption=c)))(path, f"MCX setup chart: {NAMES.get(t['symbol'], t['symbol'])} "
                                                                   f"{t['strike']:g} {t['direction']} ({label})")
        return True
    except Exception as exc:
        log.warning("MCX setup chart %s failed (%s: %s)", t.get("trade_id"), type(exc).__name__, exc)
        return False


def send_outcome_chart(t: dict, broker=None, sender=None) -> bool:
    """Option premium 1-minute chart from the alert to the exit (best-effort, once per closed trade)."""
    import chart_notify
    import trade_chart
    status = t.get("final_status") or t.get("status")
    broker = broker or _BROKER
    if (not chart_notify.enabled() or t.get("chart_outcome_sent") or status not in chart_notify.FINAL
            or not t.get("tracked_entry_price") or broker is None or not chart_notify.is_focus(t)):
        return False
    t["chart_outcome_sent"] = True
    try:
        since = (trade_chart._ts(t["alert_time"]) - timedelta(minutes=10)).isoformat()
        candles = broker.get_candles(t["instrument_key"], "1minute", since_iso=since)
        path = trade_chart.temp_png(f"mcx_result_{t['trade_id']}")
        label = STRATEGY_LABELS.get(t["strategy"], t["strategy"])
        if not trade_chart.outcome_chart(t, candles, path, name=NAMES.get(t["symbol"], t["symbol"]), strategy=f"MCX {label}",
                                         lot=t.get("lot_multiplier") or LOT_MULTIPLIER.get(t["symbol"]),
                                         underlying=_CHART_CTX.get(t["symbol"], ([],))[0]):
            return False
        (sender or (lambda p, c: tg.send_photo(p, caption=c)))(path, f"MCX result chart: {NAMES.get(t['symbol'], t['symbol'])} "
                                                                   f"{t['strike']:g} {t['direction']} -> {status.replace('_', ' ')}")
        return True
    except Exception as exc:
        log.warning("MCX result chart %s failed (%s: %s)", t.get("trade_id"), type(exc).__name__, exc)
        return False


def notify_events(t: dict, events: list):
    if not _notice_ok(t):
        return
    mult = t.get("lot_multiplier") or LOT_MULTIPLIER.get(t["symbol"], 1)
    for ev in events:
        et = ev.get("type")
        if et not in shadow_notify.OUTCOME_LABEL or t.get("variant_of"):
            continue                    # variant twins are data-only: no Telegram notices
        try:
            entry = t.get("tracked_entry_price")
            res = outcomes_ledger.result_pct(t) if et in ("SL_HIT", "T2_HIT", "EOD_CLOSED") else None
            pnl = f"\nOne lot result: Rs {_inr(entry * mult * res / 100.0)} before costs" if res is not None and entry else ""
            _q = lambda x, _s=t.get("strategy"): (tg.send(x), tg.push(x, _s, None, "MCX"))
            _q(f"🧪 MCX SHADOW\n{shadow_notify.OUTCOME_LABEL[et]}: <b>{NAMES.get(t['symbol'], t['symbol'])} {t['direction']} {t['strike']:g}</b> "
                    f"({STRATEGY_LABELS.get(t['strategy'], t['strategy'])})\nEntry {entry} | SL {t['stop_loss']} | T1 {t['target_1']} | T2 {t['target_2']}{pnl}")
        except Exception as exc:
            log.error("MCX outcome notice failed (%s: %s)", type(exc).__name__, exc)
    if any(ev.get("type") in ("SL_HIT", "T2_HIT", "EOD_CLOSED") for ev in events):
        import chart_notify
        chart_notify.later(send_outcome_chart, t)


def track_open(broker, st: dict):
    """Outcome tracking (T1/T2/SL alerts) runs BEFORE the scans so the shared Angel One rate limit is never spent on new
    signals while an open trade's target/stop alert waits. One candle fetch per instrument per run (many trades share one
    option); a failed fetch is retried once after a short pause."""
    import time
    open_trades = [(tid, t) for tid, t in st["mcx_shadow_trades"].items() if t["status"] not in TERMINAL_STATUSES]
    cache = {}
    # Tiered polling (poll_tier.py): an instrument is fetched when ANY of its trades is due (notice-sending trades every run,
    # data-only ones every ~15 min); once fetched, every open trade on it is processed and marked as polled.
    import config as _cfg
    import poll_tier
    now = datetime.now(IST)
    due_keys = {t["instrument_key"] for _, t in open_trades if poll_tier.due(t, now, _cfg.SHADOW_POLL_ALWAYS_FROM_MCX)}
    for ikey in due_keys:
        since = min(t["last_processed_ts"] for _, t in open_trades if t["instrument_key"] == ikey)
        for attempt in (1, 2):
            try:
                cache[ikey] = broker.get_candles(ikey, "1minute", since_iso=since)
                break
            except BrokerAPIError as exc:
                if attempt == 2:
                    log.error("MCX tracker fetch %s failed (%s) -- retry next run.", ikey, exc)
                else:
                    time.sleep(3)
    for tid, t in open_trades:
        candles = cache.get(t["instrument_key"])
        if candles is None:
            continue
        poll_tier.mark(t, now)
        mine = [c for c in candles if c["timestamp"] > t["last_processed_ts"]]
        if mine:
            notify_events(t, tracker.process_trade_candles(t, mine))


# --- end-of-day summary ----------------------------------------------------------------------------------------
def pnl_rows(st: dict):
    rows = []
    for t in st["mcx_shadow_trades"].values():
        if t.get("variant_of"):
            continue                    # wide-SL twins are measured in the ledger/scorecard, not in the P&L report
        res = outcomes_ledger.result_pct(t)
        if res is None or not t.get("tracked_entry_price"):
            continue
        entry = t["tracked_entry_price"]
        mult = t.get("lot_multiplier") or LOT_MULTIPLIER.get(t["symbol"], 1)
        gross = entry * mult * res / 100.0
        cost = entry * mult * outcomes_ledger.config.LEDGER_ROUND_TRIP_COST_PCT / 100.0
        rows.append({"symbol": t["symbol"], "strategy": t["strategy"], "status": t.get("final_status") or t["status"],
                     "gross": gross, "net": gross - cost, "res": res})
    return rows


def summary_text(st: dict) -> str:
    rows = pnl_rows(st)
    if not rows:
        return f"MCX shadow summary {st['date']}: no closed trades today."
    out = [f"<b>MCX shadow summary {st['date']}</b> (one lot per trade, after est. costs)"]
    for name in COMMODITIES:
        rs = [r for r in rows if r["symbol"] == name]
        if rs:
            wins = sum(1 for r in rs if r["gross"] > 0)
            out.append(f"{name}: {len(rs)} trades, {wins} wins, net Rs {sum(r['net'] for r in rs):,.0f}")
    out.append(f"<b>Total net Rs {sum(r['net'] for r in rows):,.0f}</b> on {len(rows)} trades")
    if st.get("rejects"):
        out.append("Skipped (liquidity): " + ", ".join(f"{k} x{v}" for k, v in sorted(st["rejects"].items())))
    return "\n".join(out)


def send_reports(st: dict, now: datetime):
    """Once a day at/after REPORT_AT: daily one-lot image (text fallback); Fridays also the weekly image."""
    if (now.hour, now.minute) < REPORT_AT:
        return
    import tempfile
    ledger = state_mod.STATE_CLONE_DIR / MCX_DIR / "ledger" / "outcomes.csv"
    if not st.get("day_summary"):
        try:
            import eod_report
            pseudo = {f"mcx_{k}": {i: t for i, t in st.get("mcx_shadow_trades", {}).items() if t.get("strategy") == k}
                      for k in STRATEGY_LABELS}
            ds = eod_report.day_summary(pseudo, tuple((f"mcx_{k}", v) for k, v in STRATEGY_LABELS.items()))
            ds["date"] = st["date"]
            st["day_summary"] = ds
            tg.push("📊 " + eod_report.day_summary_text(ds, "MCX"), None, {"kind": "eod"})
        except Exception as exc:
            log.error("MCX day summary failed (%s: %s) -- continuing.", type(exc).__name__, exc)
    if not st.get("summary_sent"):
        png = os.path.join(tempfile.mkdtemp(), f"mcx_daily_{st['date']}.png")
        with tg.allow():   # end-of-day report still goes out under config.TELEGRAM_EOD_ONLY
            if mcx_report.render_daily(st, png):
                tg.send_photo(png, caption=f"MCX daily trade report {st['date']} (one lot per trade, shadow data)")
            else:
                tg.send(f"MCX shadow report {st['date']}: no trades today.")
        st["summary_sent"] = True
    if not st.get("lesson_card_sent"):
        st["lesson_card_sent"] = True
        import chart_notify
        import trade_chart

        def _candles(t):
            since = (trade_chart._ts(t["alert_time"]) - timedelta(minutes=10)).isoformat()
            return _BROKER.get_candles(t["instrument_key"], "1minute", since_iso=since) if _BROKER else []
        chart_notify.lesson_card(list(st["mcx_shadow_trades"].values()), st["date"], "MCX", _candles, tg.send,
                                 lambda p, c: tg.send_photo(p, caption=c),
                                 lot_fn=lambda t: t.get("lot_multiplier") or LOT_MULTIPLIER.get(t["symbol"]),
                                 name_fn=lambda t: NAMES.get(t["symbol"], t["symbol"]),
                                 label_fn=lambda t: f"MCX {STRATEGY_LABELS.get(t['strategy'], t['strategy'])}",
                                 fetch_underlying=lambda t: _CHART_CTX.get(t["symbol"], ([],))[0])
    if now.weekday() == 4 and not st.get("weekly_sent"):
        png = os.path.join(tempfile.mkdtemp(), f"mcx_weekly_{st['date']}.png")
        data = mcx_report.render_weekly(ledger, st["date"], png)
        if data:
            tg.send_photo(png, caption=f"MCX weekly trade report {data['start']} to {data['end']} (one lot per trade, shadow data)")
        st["weekly_sent"] = True
    if now.weekday() == 4 and not st.get("scorecard_sent"):
        st["scorecard_sent"] = True                       # set first: a render problem must not repeat every run
        try:
            import strategy_scorecard
            png = os.path.join(tempfile.mkdtemp(), f"scorecard_{st['date']}.png")
            clone = state_mod.STATE_CLONE_DIR
            wk = strategy_scorecard.render_week(clone / "ledger" / "outcomes.csv", clone / MCX_DIR / "ledger" / "outcomes.csv",
                                                st["date"], png)
            if wk:
                tg.send_photo(png, caption=f"Weekly strategy scorecard {wk[0]} to {wk[1]} (shadow data, provisional)")
        except Exception as exc:
            log.error("Strategy scorecard failed (%s: %s) -- continuing.", type(exc).__name__, exc)


def main():
    import chart_notify
    chart_notify.DEFER = True
    now = state_mod.ist_now()
    if os.environ.get("MCX_FORCE") != "1" and not in_session(now):
        log.info("Outside MCX session (%s) -- nothing to do.", now.strftime("%a %H:%M"))
        return 0
    import time as _tm
    _t0 = _tm.monotonic()
    state_mod.ensure_state_branch_checked_out(os.environ["REPO_URL"], auth.get_github_token())
    _t_clone = _tm.monotonic()
    date_str = now.strftime("%Y-%m-%d")
    st = load_state(date_str)
    global _BROKER
    broker = AngelOneBroker()
    broker.login()
    _BROKER = broker
    _t_login = _tm.monotonic()
    master = broker._scrip_master()
    _t_master = _tm.monotonic()
    err = None
    try:
        track_open(broker, st)
        _t_track = _tm.monotonic()
        import time as _t
        import config as _cfg
        gap = float(getattr(_cfg, "MCX_SCAN_GAP_SEC", 0) or 0)
        backoff = float(getattr(_cfg, "MCX_SCAN_RETRY_BACKOFF_SEC", 0) or 0)
        prev_failed = [n for n in (st.get("mcx_scan_failed") or []) if n in COMMODITIES]
        order = prev_failed + [n for n in COMMODITIES if n not in prev_failed]
        failed_now = []
        for i, name in enumerate(order):
            if i and gap:
                _t.sleep(gap)
            for attempt in (1, 2):
                try:
                    c = resolve_contracts(master, name, now)
                    if not c:
                        log.warning("MCX %s: no contracts resolved", name)
                        break
                    if (now.hour * 60 + now.minute) <= LAST_SIGNAL_MINS + 5:
                        scan_commodity(broker, st, name, c, now)
                    break
                except BrokerAPIError as exc:
                    if attempt == 1 and backoff and "rate" in str(exc).lower():
                        log.warning("MCX %s rate limited -- retry in %.0fs", name, backoff)
                        _t.sleep(backoff)
                        continue
                    failed_now.append(name)
                    log.error("MCX %s scan failed (%s: %s) -- continuing.", name, type(exc).__name__, exc)
                    break
        st["mcx_scan_failed"] = failed_now
        if not failed_now:            # data-only silver liquidity probe (skipped when this run already hit API trouble)
            silver_probe(broker, st, master, now)
        _t_scan = _tm.monotonic()
        try:
            import sell_view
            n = sell_view.attach_all(list(st["mcx_shadow_trades"].values()), sell_view.mcx_opp_key_fn(master),
                                     lambda k, since: broker.get_candles(k, "1minute", since_iso=since), log)
            if n:
                log.info("MCX SELL_VIEW priced %d closed trade(s)", n)
        except Exception as exc:
            log.error("MCX sell view failed (%s: %s) -- continuing.", type(exc).__name__, exc)
        try:
            import ghost_view
            n = ghost_view.attach_all(list(st["mcx_shadow_trades"].values()),
                                      lambda k, since: broker.get_candles(k, "1minute", since_iso=since), now, log, TRADE_CLOSE_HHMM)
            if n:
                log.info("MCX GHOST_VIEW checked %d not-entered trade(s)", n)
        except Exception as exc:
            log.error("MCX ghost view failed (%s: %s) -- continuing.", type(exc).__name__, exc)
        try:
            import ghost_view
            n = ghost_view.attach_live(list(st["mcx_shadow_trades"].values()),
                                       lambda k, since: broker.get_candles(k, "1minute", since_iso=since), now, log, TRADE_CLOSE_HHMM)
            if n:
                log.info("MCX GHOST_LIVE refreshed %d not-entered trade(s)", n)
        except Exception as exc:
            log.error("MCX ghost live failed (%s: %s) -- continuing.", type(exc).__name__, exc)
        try:
            import chart_notify
            chart_notify.flush()          # all of this run's notices are out; now the charts
        except Exception as exc:
            log.error("MCX chart flush failed (%s: %s) -- continuing.", type(exc).__name__, exc)
        try:
            import pnl_snapshot
            slot = pnl_snapshot.due_slot(now, pnl_snapshot.MCX_SLOTS, st.setdefault("pnl_snaps", []))
            if slot:
                pnl_snapshot.mark_sent(now, pnl_snapshot.MCX_SLOTS, st["pnl_snaps"])
                pnl_snapshot.send_snapshot("MCX", st, slot, lambda p, caption: tg.send_photo(p, caption=caption), tg.send)
        except Exception as exc:
            log.error("MCX P&L snapshot failed (%s: %s) -- continuing.", type(exc).__name__, exc)
    except Exception as exc:       # save progress, then re-raise
        err = exc
        log.error("MCX run error (%s: %s)", type(exc).__name__, exc, exc_info=True)
    try:
        import candle_archive
        candle_archive.flush(state_mod.STATE_CLONE_DIR / MCX_DIR / "ledger" / "candles" / f"{date_str}.json.gz")
        candle_archive.flush_underlying(state_mod.STATE_CLONE_DIR / MCX_DIR / "ledger" / "underlying" / f"{date_str}.json.gz")
    except Exception as exc:
        log.error("MCX candle archive failed (%s: %s) -- continuing.", type(exc).__name__, exc)
    try:
        outcomes_ledger.STATE_KEYS = tuple(outcomes_ledger.STATE_KEYS) + (("mcx_shadow_trades", "mcx"),)
        added = outcomes_ledger.append_resolved(st, state_mod.STATE_CLONE_DIR / MCX_DIR / "ledger" / "outcomes.csv")
        if added:
            log.info("MCX ledger appended %d trade(s)", added)
    except Exception as exc:
        log.error("MCX ledger append failed (%s: %s) -- continuing.", type(exc).__name__, exc)
    try:
        send_reports(st, now)
    except Exception as exc:
        log.error("MCX report failed (%s: %s) -- continuing.", type(exc).__name__, exc)
    st["last_run_at"] = state_mod.ist_now().isoformat(timespec="seconds")   # dashboard freshness (no open trades -> no polls)
    _t_pre = _tm.monotonic()
    try:
        import retry_utils
        st["api_calls"] = retry_utils.call_stats()
    except Exception:
        pass
    save_state(st, f"MCX shadow state {date_str} {now.strftime('%H:%M')}")
    try:
        _te = _tm.monotonic()
        log.info("MCX TIMING clone=%.0fs login=%.0fs master=%.0fs track=%.0fs scan=%.0fs tail=%.0fs save=%.0fs total=%.0fs", _t_clone - _t0,
                 _t_login - _t_clone, _t_master - _t_login, _t_track - _t_master, _t_scan - _t_track, _t_pre - _t_scan, _te - _t_pre, _te - _t0)
    except NameError:
        pass
    if err:
        raise err
    return 0


if __name__ == "__main__":
    sys.exit(main())
