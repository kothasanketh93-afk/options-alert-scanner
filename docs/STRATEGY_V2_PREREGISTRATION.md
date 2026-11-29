# Strategy V2 - pre-registration (written 2026-11-29, BEFORE any V2 result was seen)

Why: the 2-year backtest (deploy/backtest/run_strategies.py, NIFTY 24m, BANKNIFTY/SENSEX/MIDCPNIFTY 12m) showed vwap_scalp, fib_pivot_retest and
fib_pivot_4d losing consistently (90% interval below zero, same sign in DEV/VALID/OOS). They are replaced by renamed, modified versions.
Hit rates of ALL tested rule sets (31-40%) sit near the random-walk baseline for the stop/target geometry (~40% before costs, ~44-46% after),
so the changes below are structural (filter the day type, widen the payoff vs costs, demand confluence), not indicator tuning.

| old name | new name | change (fixed now) | hypothesis |
|---|---|---|---|
| vwap_scalp | vwap_trend_pullback | same VWAP trigger; ONLY in the direction of the day regime (RFP vote: UP for CE, DOWN for PE, PE needs the instrument's pe_min_score); window 09:45-14:00; stop 1.0 / T1 1.5 x ATR x delta (was 0.5 / 0.6); max 2 per day | 0.6 ATR targets cannot pay ~Rs60 charges + slippage; counter-trend scalps lose most |
| fib_pivot_retest | fib_pivot_trend_retest | same 15m retest trigger + EMA9; ONLY with the day regime; window 09:45-13:30 | retest entries against the day trend and late entries were the worst |
| fib_pivot_4d | fib_pivot_confluence | 4-day pivot pool; the crossed level must have >=1 other level (any pivot set, same side) within 0.25 ATR; day-regime aligned; window 09:45-13:30 | 4 days x 7 levels = noise; clustered levels are the meaningful ones |

Everything else (strike ATM, nearest non-expiry-day expiry, delta 0.5, slippage, charges, T1/T2 exit models) is identical to the baseline runs.

## Acceptance (fixed now, no re-tuning if it fails)
Evaluated on dates >= 2026-03-04 (VALID + OOS), model T1: n >= 100 trades, mean net > +3% of premium, 90% bootstrap CI lower bound > 0,
and OOS (>= 2026-07-16) mean > 0. Fail = the strategy is dropped, not adjusted. A pass is only a reason to run it as a FORWARD shadow in December
(a paper trade), never a reason to trade it with money: the old versions' failure was visible in all periods, so this is not a pristine hold-out.
