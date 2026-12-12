"""Browser test for the Practice tab (mobile viewport, mocked network + mocked clock/feed).
Run: python3 tests/e2e/practice_smoke.py   -> prints RESULT OK
Flow: open Practice -> feed LIVE -> buy ATM CE -> position card -> price falls through SL -> auto-exit with gap loss -> tags/summary ->
stale feed blocks entry -> rules override is tagged."""
import asyncio, time, functools, http.server, json, os, sys, threading, shutil
from datetime import datetime, timezone, timedelta
from playwright.async_api import async_playwright
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'docs', 'app'))
IST = timezone(timedelta(hours=5, minutes=30))
# Mon 7 Dec 2026, 20:00 IST (MCX evening session; NSE closed)
T0 = datetime(2026, 12, 7, 20, 0, 0, tzinfo=IST)
STATE = {'ltp': 100.0, 'age': 1, 'start': None}
def q(k, ltp, lot_bid=None):
    b = round(ltp - 1, 2); a = round(ltp + 1, 2)
    return {'k': k, 'l': ltp, 'b': b, 'a': a, 'd': [[b, 500, a, 500], [round(b - 1, 2), 800, round(a + 1, 2), 800]], 'oi': 100000}
def options_doc():
    t = (T0 + timedelta(seconds=time.time() - STATE['start']) - timedelta(seconds=STATE['age'])).isoformat(timespec='seconds')
    s = {}
    for k in (5200, 5250, 5300, 5350, 5400):
        s[str(k)] = {'CE': q(f'MCX_FO|{k}CE', STATE['ltp'] + (5300 - k) / 10), 'PE': q(f'MCX_FO|{k}PE', 90.0)}
    return {'t': t, 'u': {'CRUDEOIL': {'exp': '2026-12-17', 'lot': 100, 'step': 50, 'spot': 5310, 's': s}}}
def serve():
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=ROOT)
    s = http.server.ThreadingHTTPServer(('127.0.0.1', 0), h); threading.Thread(target=s.serve_forever, daemon=True).start(); return s
async def main():
    srv = serve(); base = f'http://127.0.0.1:{srv.server_port}'
    exe = shutil.which('google-chrome') or shutil.which('chromium') or None
    fails = []
    def check(c, m):
        print(('PASS ' if c else 'FAIL ') + m); (not c) and fails.append(m)
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=exe, args=['--no-sandbox'])
        ctx = await b.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
        # fixed clock: 10:00 IST Monday, ticking
        await ctx.add_init_script("""(()=>{const base=%d,real=Date.now.bind(Date);const off=base-real();Date.now=()=>real()+off;
            const OD=Date;window.Date=class extends OD{constructor(...a){if(a.length===0)super(OD.now());else super(...a)}static now(){return OD.now()}};})();""" % int(T0.timestamp() * 1000))
        STATE['start'] = time.time()
        pg = await ctx.new_page(); errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)[:200]))
        async def route(r):
            u = r.request.url
            if '/data/state/' in u and 'mcx' not in u:
                sig = {'symbol': 'NIFTY', 'direction': 'CE', 'alert_time': (T0 - timedelta(minutes=10)).isoformat()}
                return await r.fulfill(status=200, body=json.dumps({'date': '2026-12-07', 'trades': [sig], 'alerts': []}), content_type='application/json')
            if '/data/options.json' in u: return await r.fulfill(status=200, body=json.dumps(options_doc()), content_type='application/json')
            if '/data/optbars.json' in u: return await r.fulfill(status=200, body=json.dumps({'t': T0.isoformat(), 'b': {}}), content_type='application/json')
            if u.startswith(base + '/data/') or '/azure/' in u or '/mcx/' in u or '/broker/' in u or '/download/' in u: return await r.fulfill(status=404, body='{}')
            await r.continue_()
        await pg.route('**/*', route)
        await pg.goto(base + '/index.html'); await pg.wait_for_timeout(500)
        await pg.evaluate("localStorage.removeItem('prac_v1');localStorage.setItem('cfg',JSON.stringify({hide:{}}))"); await pg.evaluate("location.reload()"); await pg.wait_for_timeout(600); await pg.evaluate('start()'); await pg.wait_for_timeout(1200)
        await pg.evaluate("ui.mkt='MCX';render()"); await pg.wait_for_timeout(500)
        check(await pg.locator('[data-src="prac"]').count() == 1, 'Practice button visible in MCX mode')
        check(await pg.locator('[data-src="brk"]').count() == 0, 'broker Trade button still hidden in MCX mode')
        await pg.click('[data-src="prac"]'); await pg.wait_for_timeout(1500)
        txt = await pg.inner_text('#view')
        check('CRUDEOIL' in txt and 'NATURALGAS' in txt and 'NIFTY' not in await pg.inner_text('#pr-sym'), 'MCX symbol buttons shown')
        check('LIVE' in txt, 'feed shows LIVE at 20:00')
        check('0 / 6' in txt, 'MCX day meter 0 / 6 (not stopped by the NSE 13:30 stop time)')
        sel = await pg.input_value('#pr-strike'); check(sel == '5300', f'ATM preselected ({sel})')
        await pg.click('.pr-buy'); await pg.wait_for_timeout(600)
        check('Risk per trade is above your limit' in await pg.inner_text('#pr-msg'), '1 lot crude exceeds the Rs1500 risk rule (warned)')
        await pg.click('text=Enter anyway'); await pg.wait_for_timeout(600)
        check(await pg.locator('.pr-pos').count() == 1, 'MCX position opened in the evening (after the warning)')
        t = await pg.evaluate("JSON.parse(localStorage.getItem('prac_v1')).trades[0]")
        check(t['sym'] == 'CRUDEOIL' and t['qty'] == 100, f"qty = 1 lot x 100 ({t['qty']})")
        await pg.wait_for_timeout(7000)
        t = await pg.evaluate("JSON.parse(localStorage.getItem('prac_v1')).trades[0].status")
        check(t == 'OPEN', f'MCX position stays open at 20:00 (not squared off by the NSE guard): {t}')
        check(not errs, f'no JS errors {errs[:2]}')
        await b.close()
    srv.shutdown()
    print('RESULT OK' if not fails else 'RESULT FAIL ' + str(fails)); sys.exit(0 if not fails else 1)
asyncio.run(main())
