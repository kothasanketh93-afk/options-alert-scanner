"""LAB engines: open-source-inspired strategies run as an isolated paper experiment on the Azure VM only.

Enabled only when env LAB_ENGINES=1 (config.LAB_ENGINES_ENABLED); the GitHub scanner never sets it, so live behaviour is unchanged.
Results go to state["lab_shadow_trades"] only, never Telegram. Strategies: lab_supertrend_adx, lab_cpr_vwap.
"""
