"""Phase 0 data probe for the LKX information features (NOT part of the scanner).
Tests which source answers from GitHub Actions: NSE, BSE, Upstox, Yahoo. Prints status + a short sample, never a token."""
import json, os, sys, time
from datetime import datetime, timedelta, timezone
import requests

IST = timezone(timedelta(hours=5, minutes=30))
today = datetime.now(IST).date()
d0, d1 = today, today + timedelta(days=7)
fmt = lambda d: d.strftime("%d-%m-%Y")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
results = []


def show(name, r, pick=None):
    ok = r is not None and r.status_code == 200
    sample = ""
    info = ""
    if r is not None:
        txt = r.text or ""
        try:
            j = r.json()
            info = f"json:{type(j).__name__}"
            if isinstance(j, list):
                info += f" len={len(j)}"
                sample = json.dumps(j[:1], ensure_ascii=False)[:260]
            elif isinstance(j, dict):
                info += " keys=" + ",".join(list(j.keys())[:8])
                if pick:
                    v = pick(j)
                    sample = json.dumps(v, ensure_ascii=False)[:260]
                else:
                    sample = json.dumps(j, ensure_ascii=False)[:260]
        except Exception:
            info = "not-json"
            sample = txt[:160].replace("\n", " ")
        print(f"{'OK  ' if ok else 'FAIL'} {name}: HTTP {r.status_code} {info}\n      {sample}", flush=True)
    else:
        print(f"FAIL {name}: no response", flush=True)
    results.append((name, ok))


def get(s, url, **kw):
    try:
        return s.get(url, timeout=25, **kw)
    except Exception as e:
        print(f"      exception for {url[:70]}: {type(e).__name__}: {str(e)[:120]}", flush=True)
        return None


print(f"== probe {datetime.now(IST).isoformat(timespec='seconds')} ; window {fmt(d0)} .. {fmt(d1)}", flush=True)

# ---------------- NSE ----------------
n = requests.Session()
n.headers.update({"User-Agent": UA, "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9", "Referer": "https://www.nseindia.com/"})
r = get(n, "https://www.nseindia.com/")
print(f"NSE warm-up: HTTP {r.status_code if r is not None else None}, cookies={list(n.cookies.keys())}", flush=True)
time.sleep(1)
q = f"from_date={fmt(d0)}&to_date={fmt(d1)}"
show("NSE event-calendar", get(n, f"https://www.nseindia.com/api/event-calendar?index=equities&{q}"))
show("NSE board-meetings", get(n, f"https://www.nseindia.com/api/corporate-board-meetings?index=equities&{q}"))
show("NSE corporate-actions", get(n, f"https://www.nseindia.com/api/corporates-corporateActions?index=equities&{q}"))
show("NSE allIndices", get(n, "https://www.nseindia.com/api/allIndices"),
     lambda j: [x for x in j.get("data", []) if x.get("index") in ("NIFTY 50", "NIFTY BANK", "INDIA VIX")][:3])
show("NSE nifty50 constituents (gainers/losers)", get(n, "https://www.nseindia.com/api/equity-stockIndices?index=NIFTY%2050"),
     lambda j: [{k: x.get(k) for k in ("symbol", "lastPrice", "pChange")} for x in j.get("data", [])[:3]])
show("NSE live-analysis gainers", get(n, "https://www.nseindia.com/api/live-analysis-variations?index=gainers"))
show("NSE holiday-master", get(n, "https://www.nseindia.com/api/holiday-master?type=trading"),
     lambda j: {k: (v[:1] if isinstance(v, list) else v) for k, v in list(j.items())[:2]})

# ---------------- BSE ----------------
b = requests.Session()
b.headers.update({"User-Agent": UA, "Accept": "application/json, text/plain, */*", "Referer": "https://www.bseindia.com/", "Origin": "https://www.bseindia.com"})
y0, y1 = d0.strftime("%Y%m%d"), d1.strftime("%Y%m%d")
show("BSE corporate actions", get(b, f"https://api.bseindia.com/BseIndiaAPI/api/DefaultData/w?Fdate={y0}&Purposecode=&TDate={y1}&ddlcategorys=E&ddlindustrys=&scripcode=&segment=0&strSearch=S"))
show("BSE board meetings / results calendar", get(b, f"https://api.bseindia.com/BseIndiaAPI/api/Corpforthresults/w?scripcode=&Fdate={y0}&TDate={y1}&Purposecode=&strSearch=S&ddlcategorys=E&ddlindustrys="))
show("BSE Sensex quote", get(b, "https://api.bseindia.com/BseIndiaAPI/api/GetSensexData/w?indexcode=16"))
show("BSE index list", get(b, "https://api.bseindia.com/BseIndiaAPI/api/MktRGainerLoserData/w?GLtype=gainer&IndxGrp=AllMkt&IndxGrpval=16&orderby=all"))

# ---------------- Upstox ----------------
tok = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "")
print(f"Upstox token present: {bool(tok)}", flush=True)
u = requests.Session()
u.headers.update({"Accept": "application/json"})
show("Upstox holidays (public)", get(u, "https://api.upstox.com/v2/market/holidays"),
     lambda j: (j.get("data") or [])[:2])
if tok:
    u.headers["Authorization"] = f"Bearer {tok}"
    keys = "NSE_INDEX|Nifty 50,NSE_INDEX|Nifty Bank,BSE_INDEX|SENSEX,NSE_INDEX|India VIX"
    show("Upstox index LTP", get(u, "https://api.upstox.com/v2/market-quote/quotes", params={"instrument_key": keys}),
         lambda j: {k: {"ltp": v.get("last_price"), "net_change": v.get("net_change"), "ohlc": v.get("ohlc")} for k, v in (j.get("data") or {}).items()})
    show("Upstox Nifty50 constituents quotes (sample 3)", get(u, "https://api.upstox.com/v2/market-quote/quotes", params={"instrument_key": "NSE_EQ|INE002A01018,NSE_EQ|INE040A01034,NSE_EQ|INE467B01029"}),
         lambda j: {k: v.get("net_change") for k, v in (j.get("data") or {}).items()})
    show("Upstox historical index candle (1day)", get(u, f"https://api.upstox.com/v2/historical-candle/NSE_INDEX%7CNifty%2050/day/{d0.isoformat()}/{(d0 - timedelta(days=10)).isoformat()}"),
         lambda j: (j.get("data") or {}).get("candles", [])[:2])

# ---------------- Yahoo (index closes fallback) ----------------
y = requests.Session()
y.headers.update({"User-Agent": UA})
for sym in ("^NSEI", "^NSEBANK", "^BSESN", "^INDIAVIX"):
    show(f"Yahoo {sym}", get(y, f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=5d&interval=1d"),
         lambda j: {k: j["chart"]["result"][0]["meta"].get(k) for k in ("regularMarketPrice", "chartPreviousClose", "regularMarketTime")} if j.get("chart", {}).get("result") else j.get("chart"))


# ---------------- Phase 0b: detail checks ----------------
print("\n== DETAIL CHECKS", flush=True)
def cnt(name, r, key=None):
    try:
        j = r.json(); L = j if isinstance(j, list) else (j.get(key) if key else j)
        print(f"{name}: HTTP {r.status_code} count={len(L) if hasattr(L,'__len__') else L}", flush=True); return L
    except Exception as e:
        print(f"{name}: HTTP {r.status_code if r is not None else None} {type(e).__name__}", flush=True)
for span in (1, 3, 7, 14):
    e = today + timedelta(days=span)
    r = get(n, f"https://www.nseindia.com/api/corporates-corporateActions?index=equities&from_date={fmt(today)}&to_date={fmt(e)}")
    L = cnt(f"NSE corporate-actions today..+{span}d", r)
    if span == 14 and L:
        for x in L[:6]: print("   ", {k: x.get(k) for k in ("symbol","comp","subject","exDate","recDate")}, flush=True)
for span in (1, 7):
    e = today + timedelta(days=span)
    cnt(f"NSE event-calendar today..+{span}d", get(n, f"https://www.nseindia.com/api/event-calendar?index=equities&from_date={fmt(today)}&to_date={fmt(e)}"))
    cnt(f"NSE board-meetings today..+{span}d", get(n, f"https://www.nseindia.com/api/corporate-board-meetings?index=equities&from_date={fmt(today)}&to_date={fmt(e)}"))
r = get(n, "https://www.nseindia.com/api/live-analysis-variations?index=gainers")
try:
    j = r.json(); print("gainers NIFTY block:", [(x.get("symbol"), x.get("perChange")) for x in j["NIFTY"]["data"][:5]], flush=True)
except Exception as e: print("gainers parse", type(e).__name__, flush=True)
r = get(n, "https://www.nseindia.com/api/live-analysis-variations?index=loosers")
try:
    j = r.json(); print("loosers NIFTY block:", [(x.get("symbol"), x.get("perChange")) for x in j["NIFTY"]["data"][:5]], flush=True)
except Exception as e: print("loosers parse", type(e).__name__, flush=True)
r = get(n, "https://www.nseindia.com/api/allIndices")
try:
    for x in r.json()["data"]:
        if x.get("index") in ("NIFTY 50","NIFTY BANK","INDIA VIX"): print("allIndices:", x.get("index"), x.get("last"), x.get("percentChange"), x.get("previousClose"), flush=True)
except Exception as e: print("allIndices parse", type(e).__name__, flush=True)
if tok:
    r = get(u, "https://api.upstox.com/v2/market-quote/quotes", params={"instrument_key": "NSE_INDEX|Nifty 50,NSE_INDEX|Nifty Bank,BSE_INDEX|SENSEX,NSE_INDEX|India VIX"})
    try:
        for k, v in r.json()["data"].items(): print("upstox:", k, v.get("last_price"), v.get("net_change"), (v.get("ohlc") or {}).get("close"), flush=True)
    except Exception as e: print("upstox parse", type(e).__name__, flush=True)

print("\n== SUMMARY", flush=True)
for name, ok in results:
    print(("WORKS  " if ok else "BLOCKED"), name, flush=True)
