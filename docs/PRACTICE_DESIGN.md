# Practice mode (paper trading) - design

Goal: practise option trades on live prices with execution that is as close to real as a paper system can be, and
measure discipline (SL, overtrading, revenge trading), not just P&L. Display/practice only: no orders, no strategy change.

## Data flow
Upstox WebSocket (read-only analytics token) -> `scripts/price_stream.py` (GitHub Actions, `stream.yml`)
 - index spots (ltpc) -> `prices.json` (existing)
 - options: nearest expiry, ATM +-8 strikes, CE+PE, `full` mode (best-5 bid/ask depth, OI, volume) -> `options.json` (every ~3 s)
 - 1-minute low/high/close bars of every subscribed option, last 60 min -> `optbars.json` (every ~60 s)
Cloudflare function `/data/*` serves them (allow-list). App tab "Practice" reads `options.json` only while open.

## Fill model (why it is realistic)
- Buy = walk the ASK depth for the quantity (partial levels are priced), Sell = walk the BID depth.
  Beyond the visible 5 levels, the last level price is worsened 0.5 % per extra level-equivalent.
- Plus `EXEC_SLIPPAGE_PCT` 0.25 % each side (same constant the scanner ledger uses).
- Stale-price guard: no entry when `options.json` is older than 20 s or the market is closed.
- SL is an SL-M: trigger when LTP <= SL, fill at the BID at detection time (not at the SL price), so gaps lose more than the SL,
  exactly like the real BIOCON case. Target is a limit: fills at the target price only if the BID reached it.
- Charges: Rs20/order brokerage, STT 0.15 % of sell turnover, exchange 0.03553 %/side (SENSEX/BSE 0.0325 %), SEBI 0.0001 %, stamp 0.003 % buy, GST 18 % on
  (brokerage + exchange + SEBI). Same assumptions as `scripts/config.py`.

## SL while the app is closed
Tick checks only run while the app is open. On reopen the engine replays `optbars.json` (1-min low/high since entry): if a bar low
was <= SL the trade is closed at that bar's time with the bar-low-based exit (pessimistic: SL minus slippage on gap) and tagged
`closed-offline`. Bars older than 60 min cannot be replayed: those trades are closed at the earliest available price and tagged `unverified`.

## Discipline engine (the point of the tab)
Rules (editable in the tab, stored locally): max trades/day (6), max loss/day (Rs3000), stop time (13:30), max risk per trade (Rs1500).
A trade that breaks a rule is allowed only through an explicit override and is tagged. Tags per trade:
`no-SL`, `SL-widened`, `SL-ignored` (manual exit below SL), `revenge` (entered within 10 min after a loss, same index),
`overtrade`, `late`, `after-limit`, `big-risk`. The summary shows P&L with and without tagged trades, win rate, avg win/loss,
charges, and "if SL rules were followed" P&L.

## Storage
localStorage on the device (`prac_v1`), CSV export. Nothing leaves the device.

## Tests
- python: strike/expiry resolution, depth parsing, bars, recentering (`scripts/tests/test_price_stream.py`)
- node: fill walk, charges, SL/target/gap, offline replay, tags, day meter (`tests/js/practice_engine.test.js`)
- browser smoke: Practice tab renders, buy -> position -> exit with mocked feed (`tests/e2e/app_smoke.py`)

## Added after reviewing openbull / openalgo / OptionsPilot (2026-12-04)
- Trailing SL (OptionsPilot idea, our own rules): arms at +30 % of entry (bid), trails 15 % below the peak bid, only moves up, exit reason `TRAIL`.
- Virtual capital (default Rs50,000): available = capital + realised net - premium of open positions; an order that does not fit is a hard block.
- Expiry-day entries are tagged `expiry-day` (info only, no override needed).
- Day-by-day list (net, wins/trades, number of rule-tagged trades) and a "vs the scanner" breakdown: each entry is tagged with-/against-/mixed-/no-scanner
  from any scanner trade on the same index within the last 30 min (state/<date>.json), because direction agreement is the biggest edge in the ledger.
- SENSEX uses the BSE exchange charge (0.0325 %), from openalgo's charge table.
