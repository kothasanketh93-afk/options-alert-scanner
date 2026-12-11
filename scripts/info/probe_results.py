"""Probe: NSE financial results + historical price for 'past results' info (manual, standalone)."""
import json, sys
sys.path.insert(0, "scripts/info")
import common as C
n = C.NSE()
def show(label, path):
    try:
        d = n.get(path)
    except Exception as e:
        C.log(f"[{label}] ERROR {e}"); return None
    rows = d if isinstance(d, list) else d.get("data", d) if isinstance(d, dict) else d
    C.log(f"[{label}] type={type(d).__name__} n={len(rows) if hasattr(rows,'__len__') else '-'}")
    s = json.dumps(rows[0] if isinstance(rows, list) and rows else rows)[:900]
    C.log("   sample: " + s)
    return d
show("fin-results TCS quarterly", "/api/corporates-financial-results?index=equities&symbol=TCS&period=Quarterly")
show("fin-results all quarterly", "/api/corporates-financial-results?index=equities&period=Quarterly")
show("hist TCS 1y", "/api/historical/cm/equity?symbol=TCS&series=[%22EQ%22]&from=01-12-2025&to=11-12-2026")
show("quote TCS", "/api/quote-equity?symbol=TCS")
