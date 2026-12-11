"""LKX information feature, Phase 1: the evening "Tomorrow" job (NOT a trading signal; independent of the scanner).

Runs on weekday evenings (~20:00 IST, GitHub Actions workflow info_events.yml). Builds info/events.json (R2) with, per calendar day for the
next ~10 days: company results + board meetings, corporate actions (ex / record dates), index expiries, market holidays and the macro
dates from info/macro_events.json (editable). Then pushes a short summary of the NEXT TRADING DAY to the LKX app (FCM only, no Telegram).
Skips weekends and NSE trading holidays. Idempotent per day (a second cron slot only runs if the first did not send)."""
import gzip
import io
import json
import os
import re
import sys
from datetime import date, datetime, timedelta

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

WINDOW_DAYS = 10
RESULT_RX = re.compile(r"financial result|results", re.I)
GOOD_SERIES = {"EQ", "BE", "BZ", "SM", "ST", "SZ", ""}
WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def pdate(s):
    for f in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(s).strip(), f).date()
        except Exception:
            pass
    return None


def clean(t, n=140):
    return re.sub(r"\s+", " ", str(t or "")).strip()[:n]


def merge_company_events(cal, boards, fno=frozenset()):
    """event-calendar + board-meetings -> {date: [ {symbol, company, purpose, results, fno} ]} (one row per symbol+date)."""
    rows = {}
    for x in cal or []:
        d, sym = pdate(x.get("date")), clean(x.get("symbol"), 20).upper()
        if d and sym:
            r = rows.setdefault((d, sym), {"symbol": sym, "company": clean(x.get("company"), 60), "purposes": []})
            r["purposes"] += [clean(x.get("purpose"), 80), clean(x.get("bm_desc"), 120)]
    for x in boards or []:
        d, sym = pdate(x.get("bm_date")), clean(x.get("bm_symbol"), 20).upper()
        if d and sym:
            r = rows.setdefault((d, sym), {"symbol": sym, "company": clean(x.get("sm_name") or x.get("bm_symbol"), 60), "purposes": []})
            r["purposes"] += [clean(x.get("bm_purpose"), 80), clean(x.get("bm_desc"), 160)]
    out = {}
    for (d, sym), r in rows.items():
        ps = []
        for p in r["purposes"]:
            if p and p not in ps and not any(p in q for q in ps):
                ps.append(p)
        blob = " ".join(ps)
        item = {"symbol": sym, "company": r["company"] or sym, "purpose": clean("; ".join(ps[:2]), 160),
                "results": bool(RESULT_RX.search(blob)), "fno": sym in fno}
        out.setdefault(d, []).append(item)
    for d in out:
        out[d].sort(key=lambda i: (not i["fno"], not i["results"], i["symbol"]))
    return out


def parse_actions(ca, fno=frozenset()):
    """corporates-corporateActions -> {date: [ {symbol, company, subject, type: ex|record, fno} ]} (equity series only)."""
    out = {}
    for x in ca or []:
        if str(x.get("series") or "").upper() not in GOOD_SERIES or "GOVERNMENT" in str(x.get("comp") or "").upper():
            continue
        sym = clean(x.get("symbol"), 20).upper()
        for key, typ in (("exDate", "ex"), ("recDate", "record")):
            d = pdate(x.get(key))
            if d:
                out.setdefault(d, []).append({"symbol": sym, "company": clean(x.get("comp"), 60), "subject": clean(x.get("subject"), 120),
                                              "type": typ, "fno": sym in fno})
    for d in out:
        seen, keep = set(), []
        for a in sorted(out[d], key=lambda i: (not i["fno"], i["symbol"], i["type"])):
            k = (a["symbol"], a["subject"], a["type"])
            if k not in seen:
                seen.add(k)
                keep.append(a)
        out[d] = keep
    return out


LOTS = {}   # F&O underlying -> lot size (filled by load_instruments)


def load_instruments():
    """Upstox instrument files -> (F&O stock symbols, {index_name: sorted expiry dates}). Best effort; ({}, {}) on failure."""
    fno, exp = set(), {}
    want = {"NIFTY", "BANKNIFTY", "SENSEX", "MIDCPNIFTY", "FINNIFTY"}
    for seg in ("NSE", "BSE"):
        try:
            r = requests.get(f"https://assets.upstox.com/market-quote/instruments/exchange/{seg}.json.gz", timeout=90)
            rows = json.loads(gzip.GzipFile(fileobj=io.BytesIO(r.content)).read().decode())
        except Exception as exc:
            C.log(f"instrument file {seg} failed: {type(exc).__name__}")
            continue
        for x in rows:
            if x.get("instrument_type") not in ("CE", "PE") or x.get("segment") not in ("NSE_FO", "BSE_FO"):
                continue
            u = str(x.get("underlying_symbol") or "").upper()
            if u in want:
                try:
                    exp.setdefault(u, set()).add(datetime.fromtimestamp(x["expiry"] / 1000, C.IST).date())
                except Exception:
                    pass
            elif x.get("segment") == "NSE_FO" and u:
                fno.add(u)
                try:
                    LOTS.setdefault(u, int(x.get("lot_size") or 0) or None)
                except Exception:
                    pass
    return fno, {k: sorted(v) for k, v in exp.items()}


def expiries_by_day(exp):
    out = {}
    for name, ds in exp.items():
        last_of_month = {}
        for d in ds:
            last_of_month[(d.year, d.month)] = max(d, last_of_month.get((d.year, d.month), d))
        for d in ds:
            out.setdefault(d, []).append({"name": name, "monthly": last_of_month[(d.year, d.month)] == d})
    return out


def macro_events(path):
    try:
        evs = json.load(open(path, encoding="utf-8")).get("events", [])
    except Exception as exc:
        C.log(f"macro file unreadable: {type(exc).__name__}")
        return {}
    out = {}
    for e in evs:
        d0 = pdate(e.get("date"))
        d1 = pdate(e.get("end_date")) or d0
        if not d0:
            continue
        d = d0
        while d <= d1 and (d - d0).days < 10:
            out.setdefault(d, []).append({"title": clean(e.get("title"), 100), "kind": clean(e.get("kind") or "macro", 12), "note": clean(e.get("note"), 200)})
            d += timedelta(days=1)
    return out


def build_days(today, holidays_desc, company, actions, expiries, macro, holidays, window=WINDOW_DAYS):
    days = []
    for i in range(window + 1):
        d = today + timedelta(days=i)
        trading = C.is_trading_day(d, holidays)
        days.append({"date": d.isoformat(), "weekday": WD[d.weekday()], "trading": trading,
                     "holiday": holidays_desc.get(d), "results": [c for c in company.get(d, []) if c["results"]],
                     "boards": [c for c in company.get(d, []) if not c["results"]], "actions": actions.get(d, []),
                     "expiry": expiries.get(d, []), "macro": macro.get(d, [])})
    return days


def holiday_desc(nse):
    j = nse.get("holiday-master?type=trading") or {}
    out = {}
    for h in j.get("CM", []) or []:
        d = pdate(h.get("tradingDate"))
        if d:
            out[d] = clean(h.get("description"), 80)
    return out


def summary_text(day, wl=frozenset()):
    """(title, body) for the push about one day dict. wl = the device's watchlist symbols."""
    d = date.fromisoformat(day["date"])
    title = f"Tomorrow · {day['weekday']} {d.day} {d.strftime('%b')}" if (d - C.now_ist().date()).days == 1 else f"Next trading day · {day['weekday']} {d.day} {d.strftime('%b')}"
    lines = []
    mine = [x for x in day["results"] + day["boards"] if x["symbol"] in wl]
    mine_a = [x for x in day["actions"] if x["symbol"] in wl]
    if mine or mine_a:
        bits = [f"{x['symbol']} {'results' if x['results'] else 'board meeting'}" for x in mine] + \
               [f"{x['symbol']} {'ex-date' if x['type'] == 'ex' else 'record date'} ({x['subject'][:40]})" for x in mine_a]
        lines.append("★ Your watchlist: " + "; ".join(bits[:5]))
    for m in day["macro"]:
        lines.append(f"{m['title']}")
    for e in day["expiry"]:
        lines.append(f"{e['name'].title()} {'monthly ' if e['monthly'] else 'weekly '}expiry")
    res = [x["symbol"] for x in day["results"]]
    if res:
        top = [x["symbol"] for x in day["results"] if x["fno"]][:6] or res[:6]
        lines.append(f"Results: {len(res)}" + (f" (e.g. {', '.join(top)})" if top else ""))
    if day["boards"]:
        lines.append(f"Board meetings: {len(day['boards'])}")
    ex = [x for x in day["actions"] if x["type"] == "ex"]
    if ex:
        lines.append("Ex-date: " + ", ".join(f"{x['symbol']}" for x in ex[:6]) + (f" +{len(ex) - 6}" if len(ex) > 6 else ""))
    if not lines:
        lines.append("No notable events listed.")
    return title, "\n".join(lines)[:900]


def main():
    force = os.environ.get("FORCE") == "1"
    now = C.now_ist()
    today = now.date()
    nse = C.NSE()
    holidays_desc = holiday_desc(nse)
    holidays = set(holidays_desc) or C.nse_holidays(nse)
    if not force and not C.is_trading_day(today, holidays):
        C.log(f"{today} is a weekend/holiday: nothing to do")
        return 0
    if not force and C.already_sent("events", today):
        C.log("already sent today: nothing to do")
        return 0
    nxt = C.next_trading_day(today, holidays)
    q = f"index=equities&from_date={C.fmt_nse(today)}&to_date={C.fmt_nse(today + timedelta(days=WINDOW_DAYS))}"
    cal = nse.get(f"event-calendar?{q}")
    boards = nse.get(f"corporate-board-meetings?{q}")
    ca = nse.get(f"corporates-corporateActions?{q}")
    ok_nse = cal is not None or boards is not None or ca is not None
    fno, exp = load_instruments()
    company = merge_company_events(cal, boards, fno)
    actions = parse_actions(ca, fno)
    for lst in company.values():
        for c in lst:
            if c.get("fno") and LOTS.get(c["symbol"]):
                c["lot"] = LOTS[c["symbol"]]
    days = build_days(today, holidays_desc, company, actions, expiries_by_day(exp), macro_events(os.path.join(os.path.dirname(__file__), "..", "..", "info", "macro_events.json")), holidays)
    doc = {"generated": now.isoformat(timespec="seconds"), "today": today.isoformat(), "next_trading_day": nxt.isoformat(),
           "sources": {"nse_calendar": cal is not None, "nse_board": boards is not None, "nse_actions": ca is not None, "instruments": bool(exp)},
           "days": days}
    C.log(f"days={len(days)} results={sum(len(d['results']) for d in days)} boards={sum(len(d['boards']) for d in days)} "
          f"actions={sum(len(d['actions']) for d in days)} sources={doc['sources']}")
    C.log("sample purposes: " + " | ".join(sorted({(c.get('purpose') or '')[:40] for d in days for c in d['boards']})[:8]))
    if ok_nse or os.environ.get("ALLOW_EMPTY") == "1":
        C.r2_put_json("info/events.json", doc)
    else:
        C.log("NSE gave nothing: keeping the previous events.json")
    nd = next(d for d in days if d["date"] == nxt.isoformat()) if any(d["date"] == nxt.isoformat() for d in days) else None
    wls = C.watchlists()

    def msg(dev):
        if not nd:
            return None
        if not ok_nse:
            t, b = summary_text(nd)
            return t, "NSE event data could not be fetched tonight.\n" + b
        return summary_text(nd, frozenset(wls.get((dev.get("email") or "").lower(), [])))

    n = C.push_all(msg, "events")
    if n or not os.environ.get("FCM_SERVICE_ACCOUNT_JSON"):
        C.mark_sent("events", today)
    return 0


if __name__ == "__main__":
    sys.exit(main())
