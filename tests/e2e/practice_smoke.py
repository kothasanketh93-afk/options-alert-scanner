"""Browser test for the Practice tab (mobile viewport, mocked network + mocked clock/feed).
Run: python3 tests/e2e/practice_smoke.py   -> prints RESULT OK
Flow: open Practice -> feed LIVE -> buy ATM CE -> position card -> price falls through SL -> auto-exit with gap loss -> tags/summary ->
stale feed blocks entry -> rules override is tagged."""
import asyncio, time, functools, http.server, json, os, sys, threading, shutil
from datetime import datetime, timezone, timedelta
from playwright.async_api import async_playwright
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'docs', 'app'))
IST = timezone(timedelta(hours=5, minutes=30))
# Mon 7 Dec 2026, 10:00 IST (market open)
T0 = datetime(2026, 12, 7, 10, 0, 0, tzinfo=IST)
STATE = {'ltp': 100.0, 'age': 1, 'start': None}
def q(k, ltp, lot_bid=None):
    b = round(ltp - 1, 2); a = round(ltp + 1, 2)
    return {'k': k, 'l': ltp, 'b': b, 'a': a, 'd': [[b, 500, a, 500], [round(b - 1, 2), 800, round(a + 1, 2), 800]], 'oi': 100000}
def options_doc():
    t = (T0 + timedelta(seconds=time.time() - STATE['start']) - timedelta(seconds=STATE['age'])).isoformat(timespec='seconds')
    s = {}
    for k in (25900, 25950, 26000, 26050, 26100):
        s[str(k)] = {'CE': q(f'NSE_FO|{k}CE', STATE['ltp'] + (26000 - k) / 10), 'PE': q(f'NSE_FO|{k}PE', 90.0)}
    return {'t': t, 'u': {'NIFTY': {'exp': '2026-12-08', 'lot': 65, 'step': 50, 'spot': 26010, 's': s}}}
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
        await pg.click('[data-src="prac"]'); await pg.wait_for_timeout(1500)
        txt = await pg.inner_text('#view')
        check('LIVE' in txt, 'feed shows LIVE')
        check('Trades' in txt and '0 / 6' in txt, 'day meter shows 0 / 6 trades')
        check(await pg.locator('#pr-strike option').count() == 5, 'strike list has 5 strikes')
        check('Est. fill' in txt and 'Bid' in txt and 'Ask' in txt, 'quote + est. fill shown')
        check('Virtual account' in txt and '₹50,000' in txt, 'virtual capital shown')
        check('same direction' in txt, 'scanner alignment shown in ticket')
        check('Trailing SL' in txt, 'trailing SL option shown')
        # default: ATM = 26000 (spot 26010) CE, 1 lot = 65, ltp 100 -> fill ~ ask 101 * 1.0025
        sel = await pg.input_value('#pr-strike'); check(sel == '26000', f'ATM preselected ({sel})')
        # layout must not move when live numbers change width (the reported 'UI moves' bug)
        async def geom():
            return await pg.evaluate("[...document.querySelectorAll('#pr-q,.pr-buy,details.how,#pr-meter,#pr-feed')].map(e=>[e.className||e.id,Math.round(e.getBoundingClientRect().top+scrollY),Math.round(e.getBoundingClientRect().height)])")
        await pg.fill('[data-pr="lots"]', '10'); await pg.wait_for_timeout(300)
        STATE['ltp'] = 100.0; await pg.wait_for_timeout(3300); g0 = await geom()
        moved = []
        for v in (9.55, 1005.5, 99.55, 12345.0, 100.0):
            STATE['ltp'] = v; await pg.wait_for_timeout(3300); g = await geom()
            if g != g0: moved.append((v, g0, g))
        check(not moved, f'layout stable while prices change: {moved[:1]}')
        await pg.fill('[data-pr="lots"]', '1'); await pg.wait_for_timeout(300)
        await pg.click('.pr-buy'); await pg.wait_for_timeout(500)
        check(await pg.locator('.pr-pos').count() == 1, 'position opened')
        st = json.loads(await pg.evaluate("localStorage.getItem('prac_v1')"))
        tr = st['trades'][0]; check(tr['status'] == 'OPEN' and 101 < tr['entry'] < 102 and tr['qty'] == 65, f"filled at ask+slip: {tr['entry']} x {tr['qty']}")
        check('with-scanner' in tr['tags'], f"tagged with-scanner: {tr['tags']}")
        check(tr['trailPct'] == 15, 'trailing SL on by default')
        check(abs(tr['sl'] - tr['entry'] * 0.85) < 0.02, f"default SL 15% below fill: {tr['sl']}")
        # price gaps far below SL -> auto exit at the bid book, tagged
        STATE['ltp'] = 70.0
        await pg.wait_for_timeout(3600)
        st = json.loads(await pg.evaluate("localStorage.getItem('prac_v1')")); tr = st['trades'][0]
        check(tr['status'] == 'CLOSED' and tr['reason'] == 'SL', f"SL exit fired: {tr.get('status')} {tr.get('reason')}")
        check(tr['exit'] < 70 and tr['net'] < (tr['sl'] - tr['entry']) * tr['qty'], f"gap loss worse than planned SL loss: exit {tr.get('exit')} net {tr.get('net')}")
        check('gap-through-SL' in tr['tags'], 'tagged gap-through-SL')
        txt = await pg.inner_text('#view'); check('Today' in txt and 'All practice trades' in txt and '1 / 6' in txt, 'today list + summary + meter updated')
        check('Day by day' in txt and '12-07' in txt, 'day-by-day list shown')
        # stale feed blocks entry
        STATE['ltp'] = 100.0; STATE['age'] = 60
        await pg.wait_for_timeout(3600)
        await pg.click('.pr-buy'); await pg.wait_for_timeout(400)
        txt = await pg.inner_text('#pr-msg'); check('stale' in txt.lower() or 'fresh' in txt.lower(), f'stale feed blocks entry: {txt[:80]!r}')
        check(len(json.loads(await pg.evaluate("localStorage.getItem('prac_v1')"))['trades']) == 1, 'no trade created while stale')
        # fresh again, no SL -> warning, override needed, tagged no-SL
        STATE['age'] = 1; await pg.wait_for_timeout(3600)
        await pg.fill('[data-pr="slp"]', ''); await pg.wait_for_timeout(200)
        await pg.click('.pr-buy'); await pg.wait_for_timeout(400)
        txt = await pg.inner_text('#pr-msg'); check('No stop-loss' in txt and 'Enter anyway' in txt, 'no-SL asks for explicit override')
        await pg.click('[data-pr="override"]'); await pg.wait_for_timeout(500)
        tr2 = json.loads(await pg.evaluate("localStorage.getItem('prac_v1')"))['trades'][1]
        check('no-SL' in tr2['tags'] and 'revenge' in tr2['tags'], f"tags {tr2['tags']} (revenge: same index right after a loss)")
        # manual exit
        await pg.click('[data-pr="exit"]'); await pg.wait_for_timeout(500)
        tr2 = json.loads(await pg.evaluate("localStorage.getItem('prac_v1')"))['trades'][1]; check(tr2['status'] == 'CLOSED' and tr2['reason'] == 'MANUAL', 'manual exit works')
        check(await pg.locator('.pr-pos').count() == 0, 'position card removed right after exit click')
        # csv export
        await pg.click('details.how summary'); await pg.wait_for_timeout(200)
        async with pg.expect_download() as d:
            await pg.click('[data-pr="csv"]')
        body = open(await (await d.value).path()).read().splitlines(); check(len(body) == 3 and body[0].startswith('date,symbol'), 'csv export header + 2 rows')
        check(not any(ord(ch) > 0x0C00 and ord(ch) < 0x0C80 for ch in ''.join(body)), 'csv has no Telugu')
        await pg.screenshot(path='/tmp/practice.png', full_page=True)
        check(not errs, f'no JS errors {errs[:2]}')
        await ctx.close(); await b.close()
    print('RESULT', 'FAIL' if fails else 'OK'); sys.exit(1 if fails else 0)
asyncio.run(main())
