"""
Back up the downloaded historical data to Cloudflare R2 (stdlib only; same SigV4 style as scripts/fcm_notify.py).
  set -a; . ./.env; set +a; python3 deploy/backtest/backup_r2.py [--hist DIR] [--prefix backtest-hist]
* One tar.gz per index (+ _spot, _fut) -> <prefix>/<YYYY-MM-DD>/<NAME>.tar.gz ; NEVER deletes or overwrites anything (new dated folder each run).
* Uses R2_ACCOUNT_ID / R2_BUCKET from .env and R2_BACKUP_ACCESS_KEY_ID / R2_BACKUP_SECRET_ACCESS_KEY (a separate Object Read&Write token) if set, else the R2_* keys (usually read-only -> HTTP 403); prints sizes and verifies each upload with a HEAD request.
* Does not print keys. Keep this prefix PRIVATE (no public r2.dev / custom-domain access to the bucket).
"""
import argparse, datetime, hashlib, hmac, os, sys, tarfile, tempfile, urllib.error, urllib.request
from pathlib import Path


def _h(key, msg): return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def signed(method, account, bucket, key, ak, sk, payload_hash, extra=None, now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    amz, ds = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    host = f"{account}.r2.cloudflarestorage.com"
    uri = "/" + bucket + "/" + urllib.request.quote(key, safe="/")
    canon = f"{method}\n{uri}\n\nhost:{host}\nx-amz-content-sha256:{payload_hash}\nx-amz-date:{amz}\n\nhost;x-amz-content-sha256;x-amz-date\n{payload_hash}"
    scope = f"{ds}/auto/s3/aws4_request"
    sts = f"AWS4-HMAC-SHA256\n{amz}\n{scope}\n{hashlib.sha256(canon.encode()).hexdigest()}"
    k = _h(("AWS4" + sk).encode(), ds)
    for part in ("auto", "s3", "aws4_request"):
        k = _h(k, part)
    sig = hmac.new(k, sts.encode(), hashlib.sha256).hexdigest()
    hdr = {"x-amz-date": amz, "x-amz-content-sha256": payload_hash,
           "Authorization": f"AWS4-HMAC-SHA256 Credential={ak}/{scope}, SignedHeaders=host;x-amz-content-sha256;x-amz-date, Signature={sig}"}
    return f"https://{host}{uri}", hdr


def put(env, key, path):
    data = Path(path).read_bytes()
    url, hdr = signed("PUT", env["R2_ACCOUNT_ID"], env["R2_BUCKET"], key, env["R2_ACCESS_KEY_ID"], env["R2_SECRET_ACCESS_KEY"], hashlib.sha256(data).hexdigest())
    hdr["Content-Type"] = "application/gzip"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, method="PUT", headers=hdr), timeout=600) as r:
        return r.status, len(data)


def head(env, key):
    url, hdr = signed("HEAD", env["R2_ACCOUNT_ID"], env["R2_BUCKET"], key, env["R2_ACCESS_KEY_ID"], env["R2_SECRET_ACCESS_KEY"], hashlib.sha256(b"").hexdigest())
    with urllib.request.urlopen(urllib.request.Request(url, method="HEAD", headers=hdr), timeout=60) as r:
        return int(r.headers.get("Content-Length", -1))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--hist", default=str(Path(os.environ.get("SHADOW_HOME") or Path.home() / "scanner_shadow") / "hist"))
    p.add_argument("--prefix", default="backtest-hist")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    env = dict(os.environ)
    if env.get("R2_BACKUP_ACCESS_KEY_ID") and env.get("R2_BACKUP_SECRET_ACCESS_KEY"):   # separate write-enabled token, so the live read-only keys stay untouched
        env["R2_ACCESS_KEY_ID"], env["R2_SECRET_ACCESS_KEY"] = env["R2_BACKUP_ACCESS_KEY_ID"], env["R2_BACKUP_SECRET_ACCESS_KEY"]
    miss = [n for n in ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY") if not env.get(n)]
    if miss and not a.dry_run:
        sys.exit("missing in env: " + ", ".join(miss))
    root = Path(a.hist)
    parts = sorted(d for d in root.iterdir() if d.is_dir())
    if not parts:
        sys.exit(f"nothing under {root}")
    day = datetime.date.today().isoformat()
    tmp = Path(tempfile.mkdtemp())
    for d in parts:
        tf = tmp / f"{d.name}.tar.gz"
        with tarfile.open(tf, "w:gz") as t:
            t.add(d, arcname=d.name)
        size = tf.stat().st_size
        key = f"{a.prefix}/{day}/{d.name}.tar.gz"
        if a.dry_run:
            print(f"[dry-run] {key}  {size/1e6:.1f} MB")
        else:
            try:
                st, n = put(env, key, tf)
                got = head(env, key)
                print(f"{key}  uploaded {n/1e6:.1f} MB  HTTP {st}  verified size {'OK' if got == n else 'MISMATCH ' + str(got)}")
            except urllib.error.HTTPError as e:
                print(f"{key}  FAILED HTTP {e.code} (write access on the R2 token?)")
        tf.unlink()
    print("done")


if __name__ == "__main__":
    main()
