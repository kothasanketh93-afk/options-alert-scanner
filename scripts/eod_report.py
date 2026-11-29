"""End-of-day trade report (Telegram): every tracked trade today (live + shadow engines) grouped by outcome.

Educational/data tool, not investment advice. Pure formatting from state; sending is done by main.py once per day.
"""
from html import escape

import outcomes_ledger
import sell_view

_ENGINES = (("trades", "LIVE"), ("shadow_trades", "Main shadow"), ("fib_pivot_shadow_trades", "Fib pivot"),
            ("orb_pivot_shadow_trades", "ORB"), ("sweep_shadow_trades", "Sweep"), ("rfp_shadow_trades", "RFP"))
_GROUPS = (
    ("win", "✅ Targets hit (T2)", ("T2_HIT",)),
    ("partial", "🟡 T1 hit, then stopped", ("T1_THEN_SL", "T1_THEN_TRAILING_SL", "T1_HIT_THEN_EOD", "T1_HIT")),
    ("loss", "❌ Stop-loss hit", ("SL_HIT", "TRAILING_SL_HIT")),
    ("other", "⏳ Open / closed at end of day / not entered", None),
)


def _fmt(x):
    return "-" if x is None else (f"{x:.2f}" if isinstance(x, (int, float)) else str(x))


_SWEEP_LABELS = {"sweep_fvg": "Sweep+FVG", "amd": "AMD", "oi_flow": "OI flow", "fvg": "FVG", "ema_pb": "EMA pullback", "gap_orb": "Gap and go", "bos": "Break of structure", "order_block": "Order block", "pdhl_retest": "PDH/PDL retest", "vwap_pb": "VWAP pullback", "ema_cross": "EMA crossover", "NIFTY_trend_pullback_v2": "NIFTY trend pullback v2", "NIFTY_orb_gap_v2": "NIFTY orb gap v2", "NIFTY_level_break_v2": "NIFTY level break v2", "NIFTY_chop_fade_v2": "NIFTY chop fade v2", "BANKNIFTY_trend_pullback_v2": "BANKNIFTY trend pullback v2", "BANKNIFTY_orb_gap_v2": "BANKNIFTY orb gap v2", "BANKNIFTY_level_break_v2": "BANKNIFTY level break v2", "BANKNIFTY_chop_fade_v2": "BANKNIFTY chop fade v2", "SENSEX_trend_pullback_v2": "SENSEX trend pullback v2", "SENSEX_orb_gap_v2": "SENSEX orb gap v2", "SENSEX_level_break_v2": "SENSEX level break v2", "SENSEX_chop_fade_v2": "SENSEX chop fade v2", "MIDCPNIFTY_trend_pullback_v2": "MIDCPNIFTY trend pullback v2", "MIDCPNIFTY_orb_gap_v2": "MIDCPNIFTY orb gap v2", "MIDCPNIFTY_level_break_v2": "MIDCPNIFTY level break v2", "MIDCPNIFTY_chop_fade_v2": "MIDCPNIFTY chop fade v2"}


def lot_sizes_from_rows(master_rows: list) -> dict:
    """{underlying_symbol: lot_size} from the instrument master's option rows."""
    out = {}
    for r in master_rows or []:
        if r.get("option_type") in ("CE", "PE") and r.get("lot_size") and r.get("underlying_symbol"):
            out.setdefault(r["underlying_symbol"], int(r["lot_size"]))
    return out


def lot_sizes_from_gz(path: str) -> dict:
    import gzip, json
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return lot_sizes_from_rows(json.load(f).get("rows", []))
    except Exception:
        return {}


def load_lot_sizes(trading_date: str = None) -> dict:
    """Lot sizes from today's cached instrument master (never downloads); {} on any failure -> P&L column shows '-'."""
    try:
        import instrument_master as im
        d = trading_date or im.today_str()
        rows = im._inprocess_master.get(d)
        if rows is None:
            cached = im._CACHE.read(d)
            rows = (cached or {}).get("rows", [])
        return lot_sizes_from_rows(rows)
    except Exception:
        return {}


def _exit_price(t, status):
    return {"T2_HIT": t.get("target_2"), "SL_HIT": t.get("stop_loss"), "T1_THEN_SL": t.get("stop_loss"),
            "T1_THEN_TRAILING_SL": t.get("stop_loss"), "TRAILING_SL_HIT": t.get("stop_loss"),
            "EOD_CLOSED": t.get("eod_last_price"), "T1_HIT_THEN_EOD": t.get("eod_last_price")}.get(status)


def collect(state: dict, lot_sizes: dict = None, engines=None) -> list:
    """One dict per tracked trade. pnl_gross/pnl_net = rupees for ONE lot (net = minus the assumed round-trip cost)."""
    rows = []
    seen_keys = set()   # same contract + same alert time already counted under an earlier engine (LIVE first)
    for key, label in (engines or _ENGINES):
        for t in (state.get(key) or {}).values():
            status = t.get("final_status") or t.get("status")
            res = outcomes_ledger.result_pct(t)
            lot = (lot_sizes or {}).get(t.get("symbol"))
            entry, exit_ = t.get("tracked_entry_price"), _exit_price(t, status)
            gross = net = None
            if lot and entry and exit_ is not None:
                gross = round((exit_ - entry) * lot)
                net = round(gross - entry * lot * outcomes_ledger.config.LEDGER_ROUND_TRIP_COST_PCT / 100)
            _k = (t.get("symbol"), t.get("direction"), t.get("strike"), t.get("alert_time"))
            twin = _k in seen_keys
            seen_keys.add(_k)
            if key == "sweep_shadow_trades" and t.get("strategy") in _SWEEP_LABELS:
                label_row = _SWEEP_LABELS[t["strategy"]]
            else:
                label_row = label
            s_gross, s_net = sell_view.pnl(t, lot, outcomes_ledger.config.LEDGER_ROUND_TRIP_COST_PCT)
            rows.append({"engine": label_row, "t": t, "status": status, "net": outcomes_ledger.net_result_pct(res),
                         "lot": lot, "pnl_gross": gross, "pnl_net": net, "twin_of_live": twin,
                         "sell_gross": s_gross, "sell_net": s_net})
    return rows


def totals(rows: list) -> dict:
    """Closed-trade rupee totals for one lot each; a shadow copy of a live trade is not counted twice."""
    def agg(sel):
        g = [r["pnl_gross"] for r in sel if r["pnl_gross"] is not None and not r["twin_of_live"]]
        n = [r["pnl_net"] for r in sel if r["pnl_net"] is not None and not r["twin_of_live"]]
        return {"gross": sum(g), "net": sum(n), "n": len(g)}
    out = {"all": agg(rows)}
    for label in dict.fromkeys(r["engine"] for r in rows):
        out[label] = agg([r for r in rows if r["engine"] == label])
    return out


def _group_of(status):
    for gid, _title, members in _GROUPS:
        if members and status in members:
            return gid
    return "other"


def _line(r) -> str:
    t = r["t"]
    when = (t.get("alert_time") or "")[11:16]
    net = f" | net {r['net']:+.1f}%" if r["net"] is not None else ""
    return (f"• {escape(str(t.get('symbol')))} {escape(str(t.get('direction')))} {escape(str(t.get('strike')))} "
            f"[{r['engine']}, {when}] entry {_fmt(t.get('tracked_entry_price') or t.get('alert_premium'))}, "
            f"SL {_fmt(t.get('stop_loss'))}, T1 {_fmt(t.get('target_1'))}, T2 {_fmt(t.get('target_2'))} "
            f"→ {escape(str(r['status']))}{net}")


def build_messages(state: dict, date_str: str, limit: int = 3800) -> list:
    rows = collect(state)
    if not rows:
        return []
    by = {g[0]: [r for r in rows if _group_of(r["status"]) == g[0]] for g in _GROUPS}
    head = [f"📊 <b>End-of-day trade report {escape(date_str)}</b>",
            f"Tracked: {len(rows)} | T2: {len(by['win'])} | T1 then SL: {len(by['partial'])} | "
            f"SL: {len(by['loss'])} | open/other: {len(by['other'])}"]
    engines = []
    for _k, label in _ENGINES:
        er = [r for r in rows if r["engine"] == label]
        if er:
            engines.append(f"{label}: {sum(1 for r in er if _group_of(r['status']) == 'win')} T2, "
                           f"{sum(1 for r in er if _group_of(r['status']) == 'partial')} T1→SL, "
                           f"{sum(1 for r in er if _group_of(r['status']) == 'loss')} SL of {len(er)}")
    head.append("By engine – " + "; ".join(engines))
    lines = ["\n".join(head)]
    for gid, title, _m in _GROUPS:
        if by[gid]:
            lines.append(f"\n<b>{title}</b>")
            lines += [_line(r) for r in by[gid]]
    lines.append("\nNet % assumes round-trip costs. Shadow = data collection, not signals. "
                 "Educational only; not a SEBI-registered advisor.")
    msgs, cur = [], ""
    for ln in lines:
        if cur and len(cur) + len(ln) + 1 > limit:
            msgs.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + ln
    if cur:
        msgs.append(cur)
    return msgs


def _closed_rows(rows: list) -> list:
    return [r for r in rows if r["pnl_gross"] is not None and not r["twin_of_live"]]


def engine_summary(rows: list, keyfn=None) -> list:
    """Per engine/strategy label (or per keyfn(row), e.g. commodity): closed trades, T2 wins, losses (SL or T1-then-SL),
    one-lot gross and after-cost totals."""
    keyfn = keyfn or (lambda r: r["engine"])
    out = []
    for label in dict.fromkeys(keyfn(r) for r in rows):
        sel = [r for r in _closed_rows(rows) if keyfn(r) == label]
        if not sel:
            continue
        out.append({"engine": label, "n": len(sel),
                    "wins": sum(1 for r in sel if r["status"] == "T2_HIT"),
                    "losses": sum(1 for r in sel if _group_of(r["status"]) in ("loss", "partial") and (r["pnl_gross"] or 0) < 0),
                    "gross": sum(r["pnl_gross"] for r in sel), "net": sum(r["pnl_net"] for r in sel)})
    return out


def exit_rule_totals(rows: list) -> dict:
    """One-lot gross totals if every closed trade had used each exit rule (price % move x entry x lot). None where unknown."""
    rules = {"Original SL": lambda t, res: res,
             "SL to entry after T1": lambda t, res: outcomes_ledger.t1_variants(t, res)[0],
             "Half at T1, rest at entry-stop": lambda t, res: outcomes_ledger.t1_variants(t, res)[1],
             "Running trail after T1": lambda t, res: outcomes_ledger.trail_variant(t, res)}
    out = {}
    for name, fn in rules.items():
        total, known = 0.0, 0
        for r in _closed_rows(rows):
            t = r["t"]
            res = outcomes_ledger.result_pct(t)
            pct = fn(t, res) if res is not None else None
            if pct is None or not t.get("tracked_entry_price") or not r["lot"]:
                continue
            total += t["tracked_entry_price"] * r["lot"] * pct / 100.0
            known += 1
        out[name] = (round(total), known)
    return out


def buy_vs_sell(items: list, keyfn) -> list:
    """Per group, over closed trades that have BOTH sides known: n, buy wins / after-cost Rs, sell wins / after-cost Rs.
    items: dicts with buy_net and sell_net (rupees, one lot, after assumed costs); a win = after-cost P&L above zero.
    Last element is the TOTAL row (label "TOTAL"). Empty list when no trade has a sell result."""
    both = [x for x in items if x.get("buy_net") is not None and x.get("sell_net") is not None]
    if not both:
        return []

    def agg(label, sel):
        return {"label": label, "n": len(sel),
                "buy_wins": sum(1 for x in sel if x["buy_net"] > 0), "buy_net": round(sum(x["buy_net"] for x in sel)),
                "sell_wins": sum(1 for x in sel if x["sell_net"] > 0), "sell_net": round(sum(x["sell_net"] for x in sel))}
    out = [agg(lb, [x for x in both if keyfn(x) == lb]) for lb in dict.fromkeys(keyfn(x) for x in both)]
    return out + [agg("TOTAL", both)]


def buy_vs_sell_rows(rows: list) -> list:
    """buy_vs_sell() for the daily report rows (collect()), by engine label."""
    items = [{"engine": r["engine"], "buy_net": r["pnl_net"], "sell_net": r["sell_net"]} for r in _closed_rows(rows)]
    return buy_vs_sell(items, lambda x: x["engine"])


def day_summary(state: dict, engines=None) -> dict:
    """Compact end-of-day summary stored in state for the app (replaces the Telegram EOD report). Percent based, so it
    needs no lot sizes. Live = engine 'trades'; everything else is shadow data."""
    rows = collect(state, None, engines)
    def agg(sel):
        closed = [r for r in sel if r["net"] is not None]
        return {"n": len(sel), "closed": len(closed),
                "win": sum(1 for r in sel if _group_of(r["status"]) == "win"),
                "partial": sum(1 for r in sel if _group_of(r["status"]) == "partial"),
                "loss": sum(1 for r in sel if _group_of(r["status"]) == "loss"),
                "net_pct": round(sum(r["net"] for r in closed), 1)}
    by = {}
    for r in rows:
        if not r["twin_of_live"]:
            by.setdefault(r["engine"], []).append(r)
    out = {"date": state.get("date"), "engines": {k: agg(v) for k, v in by.items()}}
    live = [r for r in rows if r["engine"] == "LIVE"]
    out["live"] = agg(live)
    closed = [r for r in rows if r["net"] is not None and not r["twin_of_live"]]
    if closed:
        b, w = max(closed, key=lambda r: r["net"]), min(closed, key=lambda r: r["net"])
        f = lambda r: {"sym": r["t"].get("symbol"), "dir": r["t"].get("direction"), "strike": r["t"].get("strike"),
                       "engine": r["engine"], "net": round(r["net"], 1), "status": r["status"]}
        out["best"], out["worst"] = f(b), f(w)
    sl = {}
    for r in rows:
        if _group_of(r["status"]) == "loss":
            sl[r["status"]] = sl.get(r["status"], 0) + 1
    out["loss_reasons"] = sl
    return out


def day_summary_text(s: dict, market: str) -> str:
    lv = s.get("live") or {}
    head = f"{market} {s.get('date')}: "
    if lv.get("n"):
        head += f"LIVE {lv['n']} trade(s), {lv['win']} T2 / {lv['partial']} T1→SL / {lv['loss']} SL, net {lv['net_pct']:+.1f}%"
    else:
        eng = s.get("engines") or {}
        tot = sum(e["n"] for e in eng.values())
        head += f"no live alerts; shadow tracked {tot}"
    return head
