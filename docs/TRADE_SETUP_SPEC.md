# Trade setup spec: fib_pivot family + shared trade lifecycle

Written 2026-12-02 from the code (no behaviour changed). Purpose: monitor every trade against the rules and
decide the one final tuning batch before the freeze resumes. Sources: `scripts/app/engines/fib_pivot/*`,
`scripts/levels.py`, `scripts/tracker.py`, `scripts/config.py`.

## 1. Signal (fib_pivot_5m; the other variants differ in one thing each)
1. Underlying candles: 5-minute (baseline `fib_pivot` uses 15-minute). Needs >= 16 candles.
2. Trend filter: last closed candle close above EMA9 for CE, below EMA9 for PE (variant `_ema20` uses EMA20).
3. Pivots: daily Fibonacci pivots from the PREVIOUS trading day's H/L/C
   (P, R1=P+0.382R, R2=P+0.618R, R3=P+1.0R, S1..S3 mirror; R = prev high - prev low).
4. Trigger: a FRESH close beyond a level: CE `prev_close <= L < close`, PE `prev_close >= L > close`.
   Nearest qualifying level wins. Direction of the market (Nifty trend) is NOT checked beyond EMA9 on the symbol itself.
5. Option: ATM strike of the current expiry (variant `_itm1`: one strike ITM; `_retest`: breakout then retest;
   `_4d`: pivots of the last 4 days).
6. Gates: liquidity filter (OI, volume, spread) and reward:risk >= 1.5 (T1 distance / SL distance).
7. Runs every scanner cycle for every symbol in SYMBOLS (indices AND stocks), CE and PE separately.
   Shadow only: no live alert; the Azure VM and GitHub runs both record it.

## 2. Levels (levels.dynamic_trade_levels, shared by all engines)
- `premium_atr = ATR(14) of the underlying x |delta|`
- SL = premium - 1.0 x premium_atr (never below 50% of premium)
- T1 = premium + 1.5 x premium_atr; T2 = premium + 2.5 x premium_atr
- If the next pivot level is >= 1 ATR away, T2 is capped at 90% of the premium distance to it and T1 <= 0.7 T2 + 0.3 premium.
- Entry zone = premium +/- (1% to 5%, scaled by ATR) / 2. All levels come from the ALERT premium.

## 3. Lifecycle (tracker.py, 5-minute candles of the option)
- WAITING_ENTRY: filled when a candle's range touches the entry zone (`low <= entry_high and high >= entry_low`).
- Entry price recorded = THAT CANDLE'S CLOSE (not a price inside the zone).
- Cancelled as NOT_ENTERED if: the stop level traded first, T1 traded first, 20 minutes passed (ENTRY_VALID_MIN), or the market closed.
- ACTIVE: evaluated from the NEXT candle. SL when `low <= SL`, T1 / T2 when `high >= level`. If SL and a target are touched in the same
  candle the order is unknowable and the trade is marked AMBIGUOUS (excluded from win/loss). T1 then SL = neutral exit in reports.
- EOD_CLOSED at market close if nothing hit. `highest_since_entry` / `lowest_since_entry` are tracked until exit.

## 4. Known defects (found in the data; NOT fixed yet)
| # | Defect | Evidence | Why it happens |
|---|---|---|---|
| D1 | Entry price is the touching candle's CLOSE, not a fill inside the zone | 37 of 1,175 entered ledger trades filled >10% away from the alert premium | `tracker.py` sets `tracked_entry_price = c` |
| D2 | Entry can be at or below SL, so risk is negative and the trade is mis-stated | 11 trades with entry <= SL; 6 "SL_HIT" trades show a profit | SL/T1/T2 are fixed from the alert premium; the close can be far below it (fast drop through the zone) |
| D3 | (to verify) A candle that touches the zone and keeps running is entered at its close, after the move | 25 trades closed within 2 minutes of entry (cause not yet confirmed) | Fill at close + SL checked next candle |
| D4 | No market-direction alignment on the signal | Today (down day) PE 7/12 vs earlier up days PE 0-1 wins; 7-day PE 29% win | Only symbol EMA9 is used as trend |
| D5 | Late-day signals reverse | 14:12 and 15:00 PE trades hit SL on a down day | No time-of-day rule for this strategy |
| D6 | Several symbols fire the same direction together (index + stocks) | Today: 12 PEs at 09:30-10:00 | Each symbol is scored independently, so one market move = many correlated trades counted as separate wins/losses |
| D7 | One notification tag per trade is not unique | (live scanner) | Needs a unique FCM tag per trade |

## 5. Final tuning batch, implemented 2026-12-02 as `setup_version = v3-2026-12-02` (owner approved all)
- F1 (D1, D2): fill = `min(candle open, entry_high)` (a resting limit buy), not the candle close. A fill at or below the stop is
  NOT_ENTERED (`GAPPED_THROUGH_SL`). Shared `tracker.py`, so every engine (NSE live, shadows, MCX, VM) gets it.
- F2 (D4): ledger column `market_aligned` (yes / no / flat = signal direction vs Nifty % change at alert). Data only, no gate.
- F3 (D5): ledger column `time_bucket` (open_to_10:30 / mid / late). Data only, no gate.
- F4 (D6): analysis item for the 24 Dec review (cluster same-day same-direction signals); no code.
- F5 (D7): unique FCM notification tag per message (`scanner-<ms>`), so alerts no longer replace each other.
- Ledger column `setup_version`: trades without the stamp are `v2` (old fill model). Compare v2 vs v3 only, never mix them.
Freeze resumes after this batch; the next code change waits for the 24 Dec review.

## 6. Data capture added in the same v3 batch (nothing gates a trade)
- Every trade record carries `ctx` (delta, ATR, EMA9, pivot level name/value, all pivots, days_to_expiry) when the engine supplied them;
  engines now pass `delta`. Ledger columns `days_to_expiry` and `ctx` (JSON).
- Underlying (index/stock) candles that strategies read are archived per day at `ledger/underlying/<date>.json.gz`
  (key `instrument|interval`, rows `HH:MM -> [o,h,l,c,volume]`), next to the existing 1-minute OPTION candle archive
  `ledger/candles/<date>.json.gz` (already running since 13 Nov, so the premium path of every tracked trade is available).
  From these, level distance, signal-candle size vs ATR, VWAP side, gap and 15-minute trend can be recomputed offline for any signal.
- Cluster size (same minute, same direction) is derivable from the ledger; no capture needed.
- Not built yet: owner's real-trade journal (needs storage + UI).
