"""LKX information feature, Phase 2: post-market summary (NOT a trading signal; independent of the scanner).

Runs on weekday afternoons (~16:00 IST, workflow info_summary.yml). Writes info/summary.json (R2) and pushes one short notification to the
LKX app: Nifty 50, Bank Nifty, Sensex close and % change, India VIX, top 5 gainers and losers of the Nifty 50.
Sources: NSE first, Upstox (read-only token) as fallback for the index levels. Skips weekends and NSE trading holidays."""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

NSE_NAMES = {"NIFTY 50": "Nifty 50", "NIFTY BANK": "Bank Nifty", "INDIA VIX": "India VIX"}
UPSTOX_KEYS = {"NSE_INDEX:Nifty 50": "Nifty 50", "NSE_INDEX:Nifty Bank": "Bank Nifty", "BSE_INDEX:SENSEX": "Sensex", "NSE_INDEX:India VIX": "India VIX"}
ORDER = ["Nifty 50", "Bank Nifty", "Sensex", "India VIX"]


def r2n(x, n=2):
    try:
        return round(float(x), n)
    except Exception:
        return None


def indices_from_nse(j):
    out, adv, dec, stamp = {}, None, None, None
    if not j:
        return out, adv, dec, stamp
    for x in j.get("data", []):
        n = NSE_NAMES.get(x.get("index"))
        if n:
            out[n] = {"name": n, "last": r2n(x.get("last")), "change": r2n(x.get("variation")), "pct": r2n(x.get("percentChange")),
                      "prev": r2n(x.get("previousClose"))}
    return out, j.get("advances"), j.get("declines"), j.get("timestamp")


def indices_from_upstox(j):
    out = {}
    for k, v in ((j or {}).get("data") or {}).items():
        n = UPSTOX_KEYS.get(k.replace("|", ":"))
        if not n:
            continue
        last, chg = v.get("last_price"), v.get("net_change")
        if last is None or chg is None:
            continue
        prev = float(last) - float(chg)
        out[n] = {"name": n, "last": r2n(last), "change": r2n(chg), "pct": r2n(chg / prev * 100) if prev else None, "prev": r2n(prev)}
    return out


def movers(j, key):
    rows = []
    for x in ((j or {}).get("NIFTY") or {}).get("data", []):
        pct = x.get("perChange")
        if pct is None:
            continue
        rows.append({"symbol": str(x.get("symbol")), "ltp": r2n(x.get("ltp")), "pct": r2n(pct)})
    rows.sort(key=lambda r: r["pct"], reverse=(key == "gainers"))
    return rows[:5]


def fmt_idx(i):
    pct = f"{i['pct']:+.2f}%" if i.get("pct") is not None else "n/a"
    return f"{i['name']} {i['last']:,.2f} ({pct})"


def text(doc):
    title = f"Market close · {datetime.fromisoformat(doc['date']).strftime('%a %-d %b')}"
    lines = [fmt_idx(i) for i in doc["indices"]]
    if doc.get("gainers"):
        lines.append("Top gainers: " + ", ".join(f"{m['symbol']} {m['pct']:+.1f}%" for m in doc["gainers"]))
    if doc.get("losers"):
        lines.append("Top losers: " + ", ".join(f"{m['symbol']} {m['pct']:+.1f}%" for m in doc["losers"]))
    return title, "\n".join(lines)


def main():
    force = os.environ.get("FORCE") == "1"
    now = C.now_ist()
    today = now.date()
    nse = C.NSE()
    holidays = C.nse_holidays(nse)
    if not force and not C.is_trading_day(today, holidays):
        C.log(f"{today} is a weekend/holiday: nothing to do")
        return 0
    if not force and C.already_sent("summary", today):
        C.log("already sent today: nothing to do")
        return 0
    idx, adv, dec, stamp = indices_from_nse(nse.get("allIndices"))
    src = "nse"
    up = indices_from_upstox(C.upstox_get("/v2/market-quote/quotes", {"instrument_key": ",".join(k.replace(":", "|") for k in UPSTOX_KEYS)}))
    for n in ORDER:                         # fill anything NSE did not give (Sensex is BSE: always Upstox)
        if n not in idx and n in up:
            idx[n] = up[n]
            src = "nse+upstox" if idx else "upstox"
    if not idx:
        C.log("no index data from NSE or Upstox: nothing published")
        return 1
    if stamp:
        try:
            sd = datetime.strptime(stamp[:11], "%d-%b-%Y").date()
            if sd != today and not force:
                C.log(f"NSE data is dated {sd}, not today: market was not open; skipping")
                return 0
        except Exception:
            pass
    g = movers(nse.get("live-analysis-variations?index=gainers"), "gainers")
    l = movers(nse.get("live-analysis-variations?index=loosers"), "losers")
    doc = {"date": today.isoformat(), "generated": now.isoformat(timespec="seconds"), "source": src,
           "indices": [idx[n] for n in ORDER if n in idx], "gainers": g, "losers": l, "advances": adv, "declines": dec}
    C.log(f"indices={[i['name'] for i in doc['indices']]} gainers={len(g)} losers={len(l)} source={src}")
    C.r2_put_json("info/summary.json", doc)
    t, b = text(doc)
    n = C.push_all(lambda dev: (t, b), "summary")
    if n or not os.environ.get("FCM_SERVICE_ACCOUNT_JSON"):
        C.mark_sent("summary", today)
    return 0


if __name__ == "__main__":
    sys.exit(main())
