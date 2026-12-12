"""Shared helpers for the LKX information features (events, summary, watchlist, push).

These jobs are NOT trading signals and live completely apart from the scanner: separate workflows, separate data files
(info/*.json in R2), no imports from scanner code. Everything is best-effort and logged; a failure only affects its own job.
"""
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone

import requests

IST = timezone(timedelta(hours=5, minutes=30))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def log(*a):
    print(*a, flush=True)


def now_ist() -> datetime:
    return datetime.now(IST)


def fmt_nse(d: date) -> str:
    return d.strftime("%d-%m-%Y")


# --------------------------------------------------------------------------------------------- NSE
class NSE:
    """NSE public JSON API with browser-like headers, cookie warm-up and retries. NSE sometimes answers 401/403 to cloud IPs."""

    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept": "application/json, text/plain, */*",
                               "Accept-Language": "en-US,en;q=0.9", "Referer": "https://www.nseindia.com/"})
        self._warm = False

    def warm(self):
        if self._warm:
            return
        try:
            self.s.get("https://www.nseindia.com/", timeout=20)
        except Exception as exc:
            log("NSE warm-up failed:", type(exc).__name__)
        self._warm = True

    def get(self, path: str, tries: int = 4):
        """GET https://www.nseindia.com/api/<path>; returns parsed JSON or None."""
        self.warm()
        url = "https://www.nseindia.com/api/" + path
        for i in range(tries):
            try:
                r = self.s.get(url, timeout=25)
                if r.status_code == 200:
                    return r.json()
                log(f"NSE {path.split('?')[0]} HTTP {r.status_code} (try {i + 1}/{tries})")
                if r.status_code in (401, 403):
                    self._warm = False
                    self.s.cookies.clear()
                    self.warm()
            except Exception as exc:
                log(f"NSE {path.split('?')[0]} {type(exc).__name__} (try {i + 1}/{tries})")
            time.sleep(2 + 2 * i)
        return None


# --------------------------------------------------------------------------------------------- Upstox
def upstox_get(path: str, params=None, auth=True):
    tok = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "")
    h = {"Accept": "application/json"}
    if auth:
        if not tok:
            return None
        h["Authorization"] = f"Bearer {tok}"
    try:
        r = requests.get("https://api.upstox.com" + path, headers=h, params=params, timeout=25)
        if r.status_code == 200:
            return r.json()
        log(f"Upstox {path} HTTP {r.status_code}")
    except Exception as exc:
        log(f"Upstox {path} {type(exc).__name__}")
    return None


# --------------------------------------------------------------------------------------------- trading days
def nse_holidays(nse: "NSE") -> set:
    """Set of date objects on which the NSE equity market (CM) is closed on a weekday. NSE first, Upstox as fallback."""
    out = set()
    j = nse.get("holiday-master?type=trading")
    if j and isinstance(j.get("CM"), list):
        for h in j["CM"]:
            try:
                out.add(datetime.strptime(h["tradingDate"], "%d-%b-%Y").date())
            except Exception:
                pass
    if out:
        return out
    j = upstox_get("/v2/market/holidays", auth=False)
    for h in (j or {}).get("data", []):
        try:
            if "NSE" in (h.get("closed_exchanges") or []) and h.get("holiday_type") == "TRADING_HOLIDAY":
                out.add(date.fromisoformat(h["date"]))
        except Exception:
            pass
    if not out:
        log("WARNING: no holiday list from NSE or Upstox; only weekends are skipped")
    return out


def is_trading_day(d: date, holidays: set) -> bool:
    return d.weekday() < 5 and d not in holidays


def next_trading_day(d: date, holidays: set) -> date:
    x = d + timedelta(days=1)
    for _ in range(15):
        if is_trading_day(x, holidays):
            return x
        x += timedelta(days=1)
    return d + timedelta(days=1)


# --------------------------------------------------------------------------------------------- R2
def r2():
    """boto3 S3 client for the private R2 bucket, or None when secrets are missing."""
    env = os.environ
    if not all(env.get(k) for k in ("R2_ACCOUNT_ID", "R2_BUCKET", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")):
        return None
    import boto3
    return boto3.client("s3", endpoint_url=f"https://{env['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com", region_name="auto")


def r2_get_json(key: str, default=None):
    c = r2()
    if not c:
        return default
    try:
        return json.loads(c.get_object(Bucket=os.environ["R2_BUCKET"], Key=key)["Body"].read().decode())
    except Exception as exc:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", type(exc).__name__)
        if code not in ("NoSuchKey", "404"):
            log(f"R2 read {key} failed: {code}")
        return default


def r2_put_json(key: str, doc) -> bool:
    c = r2()
    if not c:
        log("R2 secrets missing: not uploading", key)
        return False
    try:
        c.put_object(Bucket=os.environ["R2_BUCKET"], Key=key, Body=json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode(),
                     ContentType="application/json")
        return True
    except Exception as exc:
        log(f"R2 write {key} failed: {type(exc).__name__}: {str(exc)[:120]}")
        return False


# --------------------------------------------------------------------------------------------- push (FCM, app only)
def _fcm_token(info: dict) -> str:
    from google.oauth2 import service_account
    from google.auth.transport.requests import Request
    creds = service_account.Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/firebase.messaging"])
    creds.refresh(Request())
    return creds.token


def push_all(make_message, tag: str) -> int:
    """make_message(device_dict) -> (title, body) or None to skip that device. Sends only to registered LKX app devices.
    Returns how many devices accepted the message. Never raises."""
    raw = os.environ.get("FCM_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        log("FCM secret missing: no push sent")
        return 0
    try:
        info = json.loads(raw)
        devices = (r2_get_json("push/devices.json", {}) or {}).get("devices", [])
        tok = _fcm_token(info)
    except Exception as exc:
        log(f"push setup failed: {type(exc).__name__}: {str(exc)[:120]}")
        return 0
    sent = 0
    dead = []
    for d in devices:
        if not d.get("token"):
            continue
        try:
            m = make_message(d)
            if not m:
                continue
            title, body = m
            msg = {"message": {"token": d["token"], "notification": {"title": title[:120], "body": body[:900]},
                               "data": {"open": "info", "kind": tag},
                               "android": {"priority": "HIGH", "notification": {"channel_id": "alerts", "tag": f"info-{tag}-{int(time.time())}"}}}}
            r = requests.post(f"https://fcm.googleapis.com/v1/projects/{info['project_id']}/messages:send", json=msg,
                              headers={"Authorization": f"Bearer {tok}"}, timeout=15)
            if 200 <= r.status_code < 300:
                sent += 1
            else:
                log(f"FCM rejected ({r.status_code}) for device ...{d['token'][-6:]}")
                if r.status_code == 404 and "UNREGISTERED" in r.text.upper():
                    dead.append(d["token"])   # uninstalled app / rotated token: will never work again
        except Exception as exc:
            log(f"FCM send failed: {type(exc).__name__}")
    log(f"push '{tag}': {sent}/{len(devices)} device(s)")
    if dead:
        prune_devices(dead)
    return sent


def prune_devices(dead_tokens) -> int:
    """Remove tokens FCM reported as UNREGISTERED from push/devices.json (re-reads first so a device that registered
    meanwhile is kept). Never raises. Only touches the push registry, nothing about the scanner."""
    try:
        doc = r2_get_json("push/devices.json", {}) or {}
        devs = doc.get("devices", [])
        keep = [d for d in devs if d.get("token") not in set(dead_tokens)]
        if len(keep) != len(devs):
            doc["devices"] = keep
            r2_put_json("push/devices.json", doc)
        log(f"pruned {len(devs) - len(keep)} dead device token(s); {len(keep)} remain")
        return len(devs) - len(keep)
    except Exception as exc:
        log(f"prune failed: {type(exc).__name__}")
        return 0


def watchlists() -> dict:
    """{email: [SYMBOL, ...]} from info/watchlist.json (written by the app through /api/watchlist)."""
    return (r2_get_json("info/watchlist.json", {}) or {}).get("lists", {})


# --------------------------------------------------------------------------------------------- idempotency
def already_sent(job: str, day: date) -> bool:
    return (r2_get_json("info/sent.json", {}) or {}).get(job) == day.isoformat()


def mark_sent(job: str, day: date):
    doc = r2_get_json("info/sent.json", {}) or {}
    doc[job] = day.isoformat()
    r2_put_json("info/sent.json", doc)
