"""Live price stream: Upstox Market Data Feed V3 (WebSocket) -> prices.json in private R2 every few seconds (app live strip).

Why Upstox and not the scanner's Angel One: a second Angel login might disturb the scanner's session; a separate broker account
cannot. Uses a read-only 1-year Analytics Token (secret UPSTOX_ANALYTICS_TOKEN) -- no daily manual login, cannot place orders.
Run by .github/workflows/stream.yml. Independent of the scanner; if it dies the app falls back to the scanner's own prices.
Instrument keys are resolved from Upstox's public instrument files (indices fixed, MCX = nearest-expiry future per commodity).
"""
import argparse
import gzip
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import requests

IST = timezone(timedelta(hours=5, minutes=30))
API = "https://api.upstox.com/v3/feed/market-data-feed/authorize"
INSTR = "https://assets.upstox.com/market-quote/instruments/exchange/{}.json.gz"
INDEX_KEYS = {"NIFTY": "NSE_INDEX|Nifty 50", "BANKNIFTY": "NSE_INDEX|Nifty Bank",
              "MIDCPNIFTY": "NSE_INDEX|NIFTY MID SELECT", "SENSEX": "BSE_INDEX|SENSEX"}
MCX_NAMES = ("CRUDEOIL", "NATURALGAS", "GOLDM", "GOLD", "SILVERM")
# Practice mode (paper trading): option quotes for the app's Practice tab. Display/practice only -- no orders.
NSE_OPT = ("NIFTY", "BANKNIFTY", "MIDCPNIFTY", "SENSEX")
OPT_UNDERLYINGS = NSE_OPT + MCX_NAMES        # MCX options added for MCX practice (evening session to 23:30)
OPT_SEGMENTS = ("NSE_FO", "BSE_FO", "MCX_FO")
OPT_WIDTH = 8                 # strikes each side of ATM
OPT_MAX_KEYS = 400            # hard cap on subscribed option keys (Upstox allows far more; this keeps the files small)
BAR_KEEP_MIN = 60             # minutes of 1-minute bars kept for offline SL replay


def _load(exchange: str) -> list:
    r = requests.get(INSTR.format(exchange), timeout=90)
    r.raise_for_status()
    return json.loads(gzip.decompress(r.content))


def resolve_mcx(rows: list, today_ms: int) -> dict:
    """{name: instrument_key} -- nearest non-expired FUT per commodity (display only; the scanner picks its own contract)."""
    best = {}
    for x in rows:
        if x.get("segment") != "MCX_FO" or x.get("instrument_type") != "FUT":
            continue
        name = x.get("underlying_symbol") or x.get("asset_symbol")
        exp = x.get("expiry") or 0
        if name in MCX_NAMES and exp >= today_ms and (name not in best or exp < best[name][0]):
            best[name] = (exp, x["instrument_key"])
    return {n: v[1] for n, v in best.items()}


def filter_option_rows(rows: list) -> list:
    """Keep only CE/PE rows of the four practice underlyings (the instrument files are huge; keep memory small)."""
    keep = ("instrument_key", "segment", "instrument_type", "underlying_symbol", "strike_price", "expiry", "lot_size", "underlying_key")
    return [{k: x.get(k) for k in keep} for x in rows
            if x.get("segment") in OPT_SEGMENTS and x.get("instrument_type") in ("CE", "PE")
            and x.get("underlying_symbol") in OPT_UNDERLYINGS]


def resolve_options(rows: list, spots: dict, today_ms: int, width: int = OPT_WIDTH, prev: dict = None) -> dict:
    """{sym: {"exp": ms, "lot": n, "step": s, "center": atm, "strikes": {strike: {"CE": key, "PE": key}}}}.
    Nearest non-expired expiry per underlying; strikes = ATM +-width (by position in the strike list). `prev` (same shape) is merged
    in so a position opened earlier keeps its quote after ATM moves."""
    out = {}
    for sym in OPT_UNDERLYINGS:
        spot = (spots.get("~" + sym) or spots.get(sym) or {}).get("ltp")     # "~SYM" = the very future the options are written on (MCX)
        if not spot:
            continue
        mine = [x for x in rows if x.get("underlying_symbol") == sym and (x.get("expiry") or 0) >= today_ms and x.get("strike_price")]
        if not mine:
            continue
        exp = min(x["expiry"] for x in mine)
        mine = [x for x in mine if x["expiry"] == exp]
        by = {}
        for x in mine:
            by.setdefault(float(x["strike_price"]), {})[x["instrument_type"]] = x["instrument_key"]
        strikes = sorted(k for k, v in by.items() if "CE" in v and "PE" in v)
        if len(strikes) < 3:
            continue
        step = min(b - a for a, b in zip(strikes, strikes[1:]))
        i = min(range(len(strikes)), key=lambda j: abs(strikes[j] - spot))
        sel = strikes[max(0, i - width): i + width + 1]
        cur = {"exp": exp, "lot": int(next((x.get("lot_size") for x in mine if x.get("lot_size")), 0) or 0), "step": step,
               "center": strikes[i], "strikes": {k: by[k] for k in sel}}
        old = (prev or {}).get(sym)
        if old and old.get("exp") == exp:
            merged = dict(old["strikes"])
            merged.update(cur["strikes"])
            cur["strikes"] = merged
        out[sym] = cur
    return out


def mcx_underlying_keys(rows: list, today_ms: int) -> dict:
    """{"~SYM": underlying future key} for MCX option series (nearest expiry). The option chain must be centred on THIS future's price,
    which can differ from the nearest-month future shown in the strip (different contract month)."""
    out = {}
    for sym in MCX_NAMES:
        mine = [x for x in rows if x.get("underlying_symbol") == sym and x.get("segment") == "MCX_FO" and (x.get("expiry") or 0) >= today_ms and x.get("underlying_key")]
        if mine:
            exp = min(x["expiry"] for x in mine)
            out["~" + sym] = next(x["underlying_key"] for x in mine if x["expiry"] == exp)
    return out


def option_keys(meta: dict) -> dict:
    """{instrument_key: (sym, strike, side)} for every key in meta (capped)."""
    out = {}
    for sym, m in meta.items():
        for strike, sides in sorted(m["strikes"].items()):
            for side, key in sides.items():
                if len(out) < OPT_MAX_KEYS:
                    out[key] = (sym, strike, side)
    return out


def needs_recenter(meta: dict, spots: dict) -> bool:
    """True when any underlying's spot is >= 2 strike steps away from the centre strike we last subscribed around, or has no chain yet."""
    for sym in OPT_UNDERLYINGS:
        spot = (spots.get("~" + sym) or spots.get(sym) or {}).get("ltp")
        if not spot:
            continue
        m = meta.get(sym)
        if not m or abs(spot - m["center"]) >= 2 * m["step"]:
            return True
    return False


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_option_feed(msg: dict, by_key: dict) -> dict:
    """Decoded FeedResponse -> {instrument_key: {"l": ltp, "b": bid, "a": ask, "d": [[bp,bq,ap,aq],...], "oi":, "v":}} for option keys only."""
    out = {}
    for key, f in ((msg or {}).get("feeds") or {}).items():
        if key not in by_key or not isinstance(f, dict):
            continue
        ff = (f.get("fullFeed") or {}).get("marketFF") or {}
        ltpc = ff.get("ltpc") or f.get("ltpc") or {}
        ltp = _f(ltpc.get("ltp"))
        if ltp is None:
            continue
        depth = []
        for lv in ((ff.get("marketLevel") or {}).get("bidAskQuote") or [])[:5]:
            bp, bq, ap, aq = _f(lv.get("bidP")), _f(lv.get("bidQ")), _f(lv.get("askP")), _f(lv.get("askQ"))
            depth.append([bp or 0, int(bq or 0), ap or 0, int(aq or 0)])
        q = {"l": round(ltp, 2), "d": depth}
        bids = [d[0] for d in depth if d[0] > 0]
        asks = [d[2] for d in depth if d[2] > 0]
        if bids:
            q["b"] = max(bids)
        if asks:
            q["a"] = min(asks)
        if _f(ff.get("oi")) is not None:
            q["oi"] = int(_f(ff["oi"]))
        if _f(ff.get("vtt")) is not None:
            q["v"] = int(_f(ff["vtt"]))
        out[key] = q
    return out


class BarBook:
    """Rolling 1-minute (low, high, close) bars per instrument key, built from LTP ticks. Used by the app to replay SL checks
    for the minutes it was closed. Keeps BAR_KEEP_MIN minutes."""

    def __init__(self, keep: int = BAR_KEEP_MIN):
        self.keep = keep
        self.bars = {}

    def update(self, key: str, ltp: float, ts: float) -> None:
        m = int(ts // 60)
        arr = self.bars.setdefault(key, [])
        if arr and arr[-1][0] == m:
            b = arr[-1]
            b[1], b[2], b[3] = min(b[1], ltp), max(b[2], ltp), ltp
        else:
            arr.append([m, ltp, ltp, ltp])
            del arr[:-self.keep]

    def to_doc(self, now: datetime) -> dict:
        return {"t": now.isoformat(timespec="seconds"), "b": {k: v for k, v in self.bars.items() if v}}


def build_options_doc(meta: dict, quotes: dict, spots: dict, now: datetime) -> dict:
    """The options.json the app reads: {"t", "u": {sym: {"exp","lot","step","spot","s": {strike: {"CE": quote+{"k"}, "PE": ...}}}}}."""
    u = {}
    for sym, m in meta.items():
        chain = {}
        for strike, sides in m["strikes"].items():
            row = {}
            for side, key in sides.items():
                q = quotes.get(key)
                if q:
                    row[side] = dict(q, k=key)
            if row:
                chain[str(int(strike)) if float(strike).is_integer() else str(strike)] = row
        if chain:
            exp = datetime.fromtimestamp(m["exp"] / 1000, IST).strftime("%Y-%m-%d")
            u[sym] = {"exp": exp, "lot": m["lot"], "step": m["step"], "spot": (spots.get("~" + sym) or spots.get(sym) or {}).get("ltp"), "s": chain}
    return {"t": now.isoformat(timespec="seconds"), "u": u}


OPT_ROWS: list = []     # filled by resolve_keys() from the NSE/BSE instrument files (CE/PE rows of the practice underlyings only)


def resolve_keys() -> dict:
    keys = dict(INDEX_KEYS)                                 # well-known; verified against the instrument files when reachable
    try:
        nse, bse = _load("NSE"), _load("BSE")
        try:
            mcx_rows = _load("MCX")
        except Exception as exc:
            mcx_rows = []
            print("MCX instrument file unavailable:", exc, flush=True)
        OPT_ROWS[:] = filter_option_rows(nse + bse + mcx_rows)
        print(f"option rows for practice: {len(OPT_ROWS)}", flush=True)
        have = {x["instrument_key"] for x in nse + bse if str(x.get("segment", "")).endswith("_INDEX")}
        for n, k in list(keys.items()):
            if k not in have:
                print(f"index key {k} not in instrument files -- dropping {n}", flush=True)
                del keys[n]
    except Exception as exc:
        print("index key check skipped:", exc, flush=True)
    try:
        today_ms = int(datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
        keys.update(resolve_mcx(_load("MCX"), today_ms))
    except Exception as exc:
        print("MCX keys unavailable:", exc, flush=True)
    return keys


def parse_feeds(msg: dict, by_key: dict) -> dict:
    """Decoded FeedResponse (dict) -> {name: {"ltp","prev","chg"}}. Handles ltpc mode and full-feed shapes."""
    out = {}
    for key, f in ((msg or {}).get("feeds") or {}).items():
        name = by_key.get(key)
        if not name or not isinstance(f, dict):
            continue
        ltpc = f.get("ltpc")
        if not ltpc:
            ff = f.get("fullFeed") or {}
            ltpc = ((ff.get("indexFF") or ff.get("marketFF") or {}).get("ltpc"))
        if not ltpc or ltpc.get("ltp") is None:
            continue
        ltp, prev = float(ltpc["ltp"]), ltpc.get("cp")
        prev = float(prev) if prev else None
        out[name] = {"ltp": round(ltp, 2), "prev": round(prev, 2) if prev else None,
                     "chg": round((ltp - prev) / prev * 100, 2) if prev else None}
    return out


def write_snapshot(prices: dict, path: str, upload) -> None:
    doc = {"t": datetime.now(IST).isoformat(timespec="seconds"), "p": {k: v for k, v in prices.items() if not k.startswith("~")}}
    write_doc(doc, path, upload)


def write_doc(doc: dict, path: str, upload) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f, separators=(",", ":"))
    os.replace(tmp, path)
    upload(path)


_UPLOADING: set = set()
_POOL = None


def r2_upload_async(path: str) -> None:
    """Upload in a background thread so a slow `aws s3 cp` never delays the next snapshot. At most one upload per file is in flight; if the
    previous one is still running the new snapshot is skipped (the next one is newer anyway)."""
    global _POOL
    from concurrent.futures import ThreadPoolExecutor
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=3)
    if path in _UPLOADING:
        return
    _UPLOADING.add(path)

    def run():
        try:
            r2_upload(path)
        finally:
            _UPLOADING.discard(path)
    _POOL.submit(run)


def r2_upload(path: str) -> None:
    acct, bucket = os.environ.get("R2_ACCOUNT_ID"), os.environ.get("R2_BUCKET")
    if not (acct and bucket):
        return
    subprocess.run(["aws", "s3", "cp", path, f"s3://{bucket}/{os.path.basename(path)}", "--endpoint-url",
                    f"https://{acct}.r2.cloudflarestorage.com", "--only-show-errors", "--cache-control", "no-store"],
                   check=False, timeout=20)


def feed_url(token: str) -> str:
    r = requests.get(API, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}, timeout=15)
    r.raise_for_status()
    return r.json()["data"]["authorized_redirect_uri"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=350)
    ap.add_argument("--every", type=float, default=2.0)
    args = ap.parse_args()
    token = os.environ.get("UPSTOX_ANALYTICS_TOKEN")
    if not token:
        sys.exit("UPSTOX_ANALYTICS_TOKEN is not set")
    import websocket
    from upstox_client.feeder.proto import MarketDataFeedV3_pb2 as pb
    from google.protobuf import json_format

    keys = resolve_keys()
    by_key = {k: n for n, k in keys.items()}
    print("streaming:", keys, flush=True)
    prices, last_tick, state = {}, [time.time()], {"ws": None}
    opt = {"meta": {}, "by_key": {}, "quotes": {}, "bars": BarBook(), "subbed": set(), "ukeys": {}}

    def send_sub(ws, ks, mode):
        if ks:
            sub = {"guid": uuid.uuid4().hex[:12], "method": "sub", "data": {"mode": mode, "instrumentKeys": list(ks)}}
            ws.send(json.dumps(sub).encode(), opcode=websocket.ABNF.OPCODE_BINARY)

    def on_open(ws):
        send_sub(ws, list(keys.values()) + list(opt["ukeys"].values()), "ltpc")
        opt["subbed"] = set()                       # a fresh socket has no subscriptions: resend every option key
        send_sub(ws, list(opt["by_key"]), "full")
        opt["subbed"] = set(opt["by_key"])
        print("subscribed", flush=True)

    def refresh_options(now):
        """(Re)build the option chain around today's spots; subscribe only keys not yet subscribed on this socket."""
        if not OPT_ROWS or not prices:
            return
        today_ms = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
        if not opt["ukeys"]:                       # MCX: also stream the future each option series is written on
            opt["ukeys"] = mcx_underlying_keys(OPT_ROWS, today_ms)
            by_key.update({k: n for n, k in opt["ukeys"].items()})
            ws0 = state["ws"]
            if opt["ukeys"] and ws0 is not None and getattr(ws0, "sock", None) and ws0.sock.connected:
                try:
                    send_sub(ws0, list(opt["ukeys"].values()), "ltpc")
                except Exception as exc:
                    print("underlying subscribe failed:", exc, flush=True)
        if not needs_recenter(opt["meta"], prices):
            return
        meta = resolve_options(OPT_ROWS, prices, today_ms, prev=opt["meta"])
        if not meta:
            return
        opt["meta"].update(meta)
        opt["by_key"] = option_keys(opt["meta"])
        new = [k for k in opt["by_key"] if k not in opt["subbed"]]
        ws = state["ws"]
        if new and ws is not None and getattr(ws, "sock", None) and ws.sock.connected:
            try:
                send_sub(ws, new, "full")
                opt["subbed"].update(new)
                print(f"options: +{len(new)} keys ({len(opt['subbed'])} total)", flush=True)
            except Exception as exc:
                print("option subscribe failed:", exc, flush=True)

    def on_message(ws, message):
        try:
            d = json_format.MessageToDict(pb.FeedResponse.FromString(message))
        except Exception:
            return
        got = parse_feeds(d, by_key)
        if got:
            prices.update(got)
            last_tick[0] = time.time()
        oq = parse_option_feed(d, opt["by_key"])
        if oq:
            opt["quotes"].update(oq)
            ts = time.time()
            for k, q in oq.items():
                opt["bars"].update(k, q["l"], ts)

    def run():
        while True:                                                   # reconnect forever; main loop decides when to stop
            try:
                ws = websocket.WebSocketApp(feed_url(token), on_open=on_open, on_message=on_message,
                                            on_error=lambda w, e: print("ws error:", e, flush=True),
                                            on_close=lambda w, c, m: print("ws closed", c, m, flush=True))
                state["ws"] = ws
                ws.run_forever(ping_interval=20, ping_timeout=10)
            except Exception as exc:
                print("feed connect failed:", exc, flush=True)
            time.sleep(5)

    threading.Thread(target=run, daemon=True).start()
    end = time.time() + args.minutes * 60
    last_bars = [0.0]
    while time.time() < end:
        now = datetime.now(IST)
        if now.hour * 60 + now.minute >= 23 * 60 + 35:
            break
        time.sleep(args.every)
        if prices:
            write_snapshot(dict(prices), "/tmp/prices.json", r2_upload_async)
            try:
                refresh_options(now)
                if opt["quotes"]:
                    write_doc(build_options_doc(opt["meta"], dict(opt["quotes"]), dict(prices), now), "/tmp/options.json", r2_upload_async)
                    if time.time() - last_bars[0] >= 60:
                        last_bars[0] = time.time()
                        write_doc(opt["bars"].to_doc(now), "/tmp/optbars.json", r2_upload_async)
            except Exception as exc:                 # practice data must never break the spot strip
                print("options publish failed:", exc, flush=True)
    print("stream finished", flush=True)


if __name__ == "__main__":
    main()
