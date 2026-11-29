# Windows shadow runner

Runs the same scanner code on this laptop **without alerts and without writing to GitHub**, so its signals can be compared with the live GitHub run.
Live behaviour is untouched. Stop it any time with `install_tasks.ps1 -Remove`.

1. Python + Git installed, laptop Sleep = Never when plugged in.
2. `git clone https://github.com/kothasanketh93-afk/options-alert-scanner.git` and `cd` into it (branch `shadow-runner` until merged).
3. `powershell -ExecutionPolicy Bypass -File deploy\windows\setup.ps1`
4. Open `.env` in Notepad, fill the values yourself (never paste them in chat).
5. `.\.venv\Scripts\python deploy\windows\check_setup.py` -> must end with `ALL GOOD`.
6. `powershell -ExecutionPolicy Bypass -File deploy\windows\install_tasks.ps1`
7. After market: `.\.venv\Scripts\python deploy\shadow\compare_report.py` -> report in `%USERPROFILE%\scanner_shadow\reports\`.

Files written only under `%USERPROFILE%\scanner_shadow\`: `state_branch\` (own state), `outbox\` (messages that would have been sent),
`runs\` (per-run timing/errors), `run_DATE.log`, `scheduler.log`, `reports\`.
