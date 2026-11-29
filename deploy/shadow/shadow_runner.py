"""
Shadow runner: runs the REAL scanner code (scripts/main.py or scripts/mcx_main.py) on a second machine
without any side effect on the live system.

  python deploy/shadow/shadow_runner.py nse
  python deploy/shadow/shadow_runner.py mcx

What is blocked (so the GitHub Actions run stays the only live runner):
  * Telegram / ntfy / FCM / chart messages  -> written to  <SHADOW_HOME>/outbox/DATE.jsonl instead
  * every git commit / push / pull / fetch  -> skipped (the state branch is cloned ONCE per day, read-only use)
  * save_state / scan-log writes             -> plain local files inside <SHADOW_HOME>/state_branch

Own state: the shadow starts each day with an EMPTY state for today (today's files are deleted from the clone),
so it makes its own decisions from the same market data, which is exactly what compare_report.py compares.
Nothing here changes live behaviour; this file only wraps the existing code.

Env (put in .env, see .env.example): same broker secrets as the workflow, plus STATE_REPO / STATE_REPO_TOKEN
(read access is enough). SHADOW_HOME defaults to ~/scanner_shadow.
"""
import json
import logging
import os
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
IST = timezone(timedelta(hours=5, minutes=30))
HOME = Path(os.environ.get("SHADOW_HOME") or (Path.home() / "scanner_shadow"))


def _load_dotenv(path: Path):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, default=str) + "\n")


def main(market: str) -> int:
    _load_dotenv(REPO / ".env")
    os.environ["SHADOW_RUNNER"] = "1"
    os.environ.setdefault("GITHUB_TOKEN", "shadow-no-push")          # auth.get_github_token() only needs it to exist
    os.environ.setdefault("REPO_URL", "https://github.com/kothasanketh93-afk/options-alert-scanner.git")
    os.environ.setdefault("TZ", "Asia/Kolkata")
    # The scanner's startup check insists on Telegram settings; the shadow does not use Telegram unless SHADOW_ALERTS=1 with real values.
    for _k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        if not os.environ.get(_k):
            os.environ[_k] = "SHADOW_NO_TELEGRAM"
    os.chdir(REPO)
    started = datetime.now(IST)
    today = started.strftime("%Y-%m-%d")

    import state as state_mod
    import scan_log_store
    import subprocess

    clone = HOME / "state_branch"
    state_mod.STATE_CLONE_DIR = clone
    scan_log_store.STATE_CLONE_DIR = clone
    HOME.mkdir(parents=True, exist_ok=True)

    # 1) once per day: fresh read-only clone of the state branch, then drop today's files (shadow starts empty)
    marker = HOME / "day.txt"
    if not marker.exists() or marker.read_text().strip() != today or not clone.exists():
        shutil.rmtree(clone, ignore_errors=True)
        state_mod.ensure_state_branch_checked_out(os.environ["REPO_URL"], os.environ["GITHUB_TOKEN"], allow_create=False)
        for rel in (f"state/{today}.json", f"mcx/state/{today}.json", f"scan_logs/{today}.jsonl"):
            (clone / rel).unlink(missing_ok=True)
        marker.write_text(today)

    # 2) block every git write/sync from now on
    real_run = state_mod._run

    def guarded_run(cmd, cwd=None, check=True):
        if cmd and cmd[0] == "git" and len(cmd) > 1 and cmd[1] in ("push", "pull", "fetch", "commit", "clone"):
            return subprocess.CompletedProcess(cmd, 0, stdout="shadow: git blocked", stderr="")
        return real_run(cmd, cwd=cwd, check=check)

    state_mod._run = guarded_run
    scan_log_store._run = guarded_run
    state_mod._safe_pull = lambda cwd: True
    scan_log_store._safe_pull = lambda cwd: True
    state_mod.ensure_state_branch_checked_out = lambda *a, **k: None

    def local_save(state, commit_message, max_retries=6):
        p = state_mod._state_file_path(state["date"])
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, default=str), encoding="utf-8")
        tmp.replace(p)

    state_mod.save_state = local_save

    # 3) divert every outgoing message to a local outbox
    outbox = HOME / "outbox" / f"{today}.jsonl"

    def divert(kind):
        def _f(*args, **kwargs):
            text = args[0] if args else kwargs.get("text", "")
            _jsonl(outbox, {"t": datetime.now(IST).isoformat(), "market": market, "kind": kind, "text": str(text)[:2000]})
            return {"shadow": True}
        return _f

    import telegram_notify, ntfy_notify, fcm_notify, chart_notify
    orig_push, orig_fcm_publish = telegram_notify.push, fcm_notify.publish      # originals, kept for the optional app push
    for fn in ("send", "send_document", "send_photo", "push"):
        setattr(telegram_notify, fn, divert(f"telegram.{fn}"))
    if os.environ.get("SHADOW_ALERTS", "").strip() == "1":
        # Alerts from this machine reach YOUR Telegram, tagged [AZ] so they are never confused with the live GitHub ones.
        # Only Telegram (text); app push / ntfy stay diverted so the phone app does not get duplicates. State is still not written to GitHub.
        # Optional SHADOW_TELEGRAM_CHAT_ID sends them to a separate chat instead of the main one.
        import requests
        tag = os.environ.get("SHADOW_ALERT_TAG", "[AZ] ")
        _log_only = divert("telegram.send")

        def tg_send(text, critical=False):
            _log_only(text)
            tok = os.environ.get("TELEGRAM_BOT_TOKEN", "")
            chat = os.environ.get("SHADOW_TELEGRAM_CHAT_ID") or os.environ.get("TELEGRAM_CHAT_ID", "")
            if not tok or not chat or "SHADOW_NO_TELEGRAM" in (tok, chat):
                return {"shadow": True, "sent": False}
            try:
                requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", timeout=15,
                              data={"chat_id": chat, "text": tag + str(text), "parse_mode": "HTML"})
            except Exception as e:  # noqa: BLE001 - alert failure must never stop the scan
                logging.getLogger("trading_system").warning("shadow alert failed: %s", e)
            return {"shadow": True, "sent": True}

        telegram_notify.send = tg_send
    ntfy_notify.publish = divert("ntfy")
    fcm_notify.publish = divert("fcm")
    if os.environ.get("SHADOW_APP_PUSH", "").strip() == "1":
        # Real push to the Android app (FCM), text tagged [AZ]. Needs FCM_SERVICE_ACCOUNT_JSON + R2_* (device list) in .env.
        # The live GitHub push still arrives too, so each alert shows twice in the app: the [AZ] one is this machine's.
        import shadow_fcm
        shadow_fcm.install(fcm_notify)      # own notification tag, so [AZ] pushes do not replace the live ones
        real_fcm = orig_fcm_publish
        _tag = os.environ.get("SHADOW_ALERT_TAG", "[AZ] ")
        _log_fcm = divert("fcm")

        def app_push(text, *a, **k):
            _log_fcm(text)
            try:
                return real_fcm(_tag + str(text), *a, **k)
            except Exception as e:  # noqa: BLE001 - push failure must never stop the scan
                logging.getLogger("trading_system").warning("shadow app push failed: %s", e)
                return 0

        fcm_notify.publish = app_push
        if os.environ.get("SHADOW_ALERTS", "").strip() != "1":
            _tg_log = divert("telegram.send")

            def send_critical_to_app(text, critical=False):
                _tg_log(text)                      # Telegram stays off; failure alerts still reach the app like the live ones
                if critical:
                    app_push(text, priority=4)
                return {"shadow": True}

            telegram_notify.send = send_critical_to_app
        telegram_notify.push = orig_push     # original push() -> reaches app_push via fcm_notify.publish (ntfy stays diverted)
    chart_notify.later = lambda *a, **k: False
    chart_notify.flush = lambda *a, **k: 0

    # 4) count noisy log lines for the comparison report
    counts = {"log_errors": 0, "log_warnings": 0, "http403": 0}

    class Counter(logging.Handler):
        def emit(self, rec):
            msg = rec.getMessage()
            if rec.levelno >= logging.ERROR:
                counts["log_errors"] += 1
            elif rec.levelno >= logging.WARNING:
                counts["log_warnings"] += 1
            if "403" in msg:
                counts["http403"] += 1

    logging.getLogger("trading_system").addHandler(Counter())
    fh = logging.FileHandler(HOME / f"run_{today}.log", encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.getLogger().addHandler(fh)

    # 5) run the real entry point
    t0 = time.monotonic()
    rc, err = 0, None
    try:
        if market == "mcx":
            import mcx_main
            r = mcx_main.main()
        else:
            import main as nse_main
            r = nse_main.main()
        rc = r if isinstance(r, int) else 0
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 1
    except Exception as e:  # noqa: BLE001 - recorded, never raised: the scheduler must keep going
        rc, err = 1, f"{type(e).__name__}: {e}"
        logging.getLogger("trading_system").exception("shadow run failed")
    slot = started.replace(second=0, microsecond=0)
    slot = slot - timedelta(minutes=slot.minute % max(1, int(os.environ.get('SHADOW_INTERVAL_MIN', '5'))))
    _jsonl(HOME / "runs" / f"{today}.jsonl", {
        "market": market, "slot": slot.isoformat(), "start": started.isoformat(),
        "delay_s": round((started - slot).total_seconds(), 1),
        "duration_s": round(time.monotonic() - t0, 1), "rc": rc, "error": err, **counts,
    })
    return 0 if rc in (0, None) else 1


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("nse", "mcx"):
        sys.exit("usage: shadow_runner.py nse|mcx")
    sys.exit(main(sys.argv[1]))
