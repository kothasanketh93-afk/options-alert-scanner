#!/usr/bin/env bash
# One-time setup of the LKX trader runner on Oracle Linux 9 (user: opc). Run as opc:  bash install.sh
# Does NOT start anything. Fill /etc/lkx/trader.env first, then enable the timer (see README.md).
set -euo pipefail
REPO_URL="${REPO_URL:-https://github.com/kothasanketh93-afk/options-alert-scanner.git}"
APP=/opt/lkx
sudo timedatectl set-timezone Asia/Kolkata
sudo dnf -y install git python3.12 python3.12-pip util-linux
sudo mkdir -p "$APP" /etc/lkx /var/cache/lkx/scrip_master
sudo chown -R "$USER":"$USER" "$APP" /var/cache/lkx
if [ ! -d "$APP/repo/.git" ]; then git clone --depth 1 "$REPO_URL" "$APP/repo"; fi
python3.12 -m venv "$APP/venv"
"$APP/venv/bin/pip" install --upgrade pip
"$APP/venv/bin/pip" install -r "$APP/repo/requirements.txt"
[ -f /etc/lkx/trader.env ] || { sudo cp "$APP/repo/deploy/oracle/trader.env.example" /etc/lkx/trader.env; }
sudo chown "$USER":"$USER" /etc/lkx/trader.env; chmod 600 /etc/lkx/trader.env
sudo cp "$APP/repo/deploy/oracle/lkx-trader.service" /etc/systemd/system/
sudo cp "$APP/repo/deploy/oracle/lkx-trader.timer" /etc/systemd/system/
sudo systemctl daemon-reload
echo "Installed. Next: edit /etc/lkx/trader.env (nano), run one manual test, then enable the timer. See README.md."
