"""Shadow-only FCM sender: same as scripts/fcm_notify.send_one but with its own Android notification tag, so a shadow ([AZ]) push
never replaces the live GitHub push in the phone's notification shade (the live code uses tag 'scanner' for every push)."""
import json
import urllib.error
import urllib.request

SHADOW_TAG = "scanner-az"


def install(fcm_notify):
    def send_one(info, token, title, body, high, strategy=None, extra=None):
        msg = {"message": {"token": token,
                           "notification": {"title": title, "body": body},
                           "data": {"strategy": fcm_notify.base_of(strategy) if strategy else "",
                                    **{str(k): str(v) for k, v in (extra or {}).items()}},
                           "android": {"priority": "HIGH" if high else "NORMAL",
                                       "notification": {"channel_id": fcm_notify.CHANNEL_ID, "tag": SHADOW_TAG}}}}
        url = f"https://fcm.googleapis.com/v1/projects/{info['project_id']}/messages:send"
        try:
            req = urllib.request.Request(url, data=json.dumps(msg).encode(), method="POST",
                                         headers={"Authorization": f"Bearer {fcm_notify._access_token(info)}",
                                                  "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=6) as r:
                return 200 <= r.status < 300
        except urllib.error.HTTPError as exc:
            fcm_notify.log.warning("FCM send rejected (HTTP %s) for a device token ...%s", exc.code, token[-6:])
            return False
        except Exception as exc:  # noqa: BLE001
            fcm_notify.log.warning("FCM send failed (%s: %s).", type(exc).__name__, exc)
            return False

    fcm_notify.send_one = send_one
