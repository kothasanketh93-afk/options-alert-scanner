# Per-index strategy search - pre-registration (written before any result)

Scope: NIFTY, BANKNIFTY, SENSEX, MIDCPNIFTY, each searched separately on its own expired-option history. Read-only research; no live/shadow code changes.

Families per index: trend_pullback, orb_gap, level_break, chop_fade (chop_fade replaces the failing sweep/bos/order_block reversal family; ema_cross-style logic is covered by trend_pullback).
Grid (16 configs/family): stop 1.0|1.5 ATR x target 1.5|2.5 ATR x window morning(9:30-12:00)|full(9:30-14:00). Max 2 trades/day/family, 30-min spacing, ATM, delta 0.5, slippage+charges as run_strategies.py.

Protocol: sessions split 60/20/20 DEV/VALID/OOS by date, per index.
1. Parameters chosen only on DEV (n>=40).
2. Family winner must be >0 on VALID (n>=20); best DEV+VALID mean = index candidate.
3. OOS looked at once. PASS = VALID+OOS n>=60, mean net >+2% of premium, 90% bootstrap CI low >0, OOS mean >0.
PASS -> freeze as `<INDEX>_<family>_v2`, FORWARD paper shadow in December only. FAIL -> "no edge found"; no re-tuning.

Caveats: BANKNIFTY/MIDCPNIFTY have only ~12 monthly expiries (small samples, low power). 64 configs/index means DEV winners are partly luck. Tuning cannot create an edge the signals lack. Nothing here authorises real money.
