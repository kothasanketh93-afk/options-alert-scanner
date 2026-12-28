# Oracle VM runner for the LKX trader (parallel test first)

Purpose: run `scripts/main.py` every 2 minutes on an Oracle Always Free VM instead of GitHub Actions (5 min, queue delays, minutes quota).
Nothing here changes the live scanner. The GitHub Action keeps running until you explicitly cut over.

> Status: written 28 Dec 2026, NOT yet tested on the VM (python3.12 package name, venv, timer syntax). Test step 4 before enabling the timer.

## Safety rules
* Secrets live only in `/etc/lkx/trader.env` (chmod 600) on the VM. Never paste them in chat, never commit them.
* Parallel phase: `STATE_REPO` must point to a SEPARATE private repo (e.g. `options-scanner-state-vm`) with a fine-grained token limited to it, and Telegram must be a separate test bot/chat. Two writers on the same `state` branch will corrupt/conflict, and you would get duplicate alerts.
* Auto orders stay locked: do not set `BROKER_LIVE_ORDERS` on the VM.
* Broker risk: Angel One logins from two machines at once may invalidate each other's session. Watch the first runs.

## Steps
1. On GitHub create a private empty repo `options-scanner-state-vm` and a fine-grained token (Contents: read/write on that repo only).
2. On the VM:  `git clone --depth 1 https://github.com/kothasanketh93-afk/options-alert-scanner.git /tmp/lkx && bash /tmp/lkx/deploy/oracle/install.sh`
3. `nano /etc/lkx/trader.env` and fill the values.
4. Manual test (time it!):  `time bash /opt/lkx/repo/deploy/oracle/run_once.sh`
   * If one pass takes more than ~100 s, a 2-minute cadence is not possible on this VM (the E2.1.Micro is 1/8 OCPU). Use an A1.Flex VM or a 5-minute timer.
   * Check memory: `free -h` during the run.
5. Enable: `sudo systemctl enable --now lkx-trader.timer`
6. Watch: `systemctl list-timers | grep lkx`, `journalctl -u lkx-trader -n 50 --no-pager`
7. Compare VM state repo output vs the live `state` branch for a few trading days.
8. Cut-over (only on the owner's explicit go-ahead): disable the Trader workflow schedule and the cron-job.org triggers, point `STATE_REPO` to the real state repo, switch Telegram to the real bot.

## Stop
`sudo systemctl disable --now lkx-trader.timer`
