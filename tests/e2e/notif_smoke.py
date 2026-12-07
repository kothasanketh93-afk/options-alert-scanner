"""Notification history: bell badge, list, clear. Run: python3 tests/e2e/notif_smoke.py"""
import asyncio, functools, http.server, json, os, sys, threading, shutil
from playwright.async_api import async_playwright
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'docs', 'app'))
def serve():
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=ROOT)
    s = http.server.ThreadingHTTPServer(('127.0.0.1', 0), h); threading.Thread(target=s.serve_forever, daemon=True).start(); return s
async def main():
    srv = serve(); base = f'http://127.0.0.1:{srv.server_port}'; fails = []
    def check(c, m):
        print(('PASS ' if c else 'FAIL ') + m); (not c) and fails.append(m)
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=shutil.which('google-chrome') or shutil.which('chromium') or None, args=['--no-sandbox'])
        ctx = await b.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
        pg = await ctx.new_page(); errs = []; pg.on('pageerror', lambda e: errs.append(str(e)[:200]))
        async def route(r):
            u = r.request.url
            if u.startswith(base + '/data/') or '/azure/' in u or '/mcx/' in u or '/broker/' in u or '/download/' in u: return await r.fulfill(status=404, body='{}')
            await r.continue_()
        await pg.route('**/*', route)
        await pg.goto(base + '/index.html'); await pg.wait_for_timeout(500); await pg.evaluate('start()'); await pg.wait_for_timeout(1000)
        await pg.evaluate("localStorage.removeItem('nlog');localStorage.removeItem('nlogSeen')")
        await pg.evaluate("notify('NIFTY 25850 CE entry','Entry 100','');notify('NIFTY stop-loss hit','SL 85','bad');notify('NIFTY stop-loss hit','SL 85','bad')")
        check(await pg.inner_text('#bn') == '2', 'badge shows 2 (duplicate within 90 s ignored)')
        await pg.click('#bell'); await pg.wait_for_timeout(500)
        txt = await pg.inner_text('#view')
        check('Notifications' in txt and 'NIFTY 25850 CE entry' in txt and 'stop-loss hit' in txt, 'list shows both alerts')
        check(await pg.locator('#bn').is_hidden(), 'badge cleared after opening')
        await pg.click('#nclr'); await pg.wait_for_timeout(300)
        check('No notifications yet' in await pg.inner_text('#view'), 'clear empties the list')
        await pg.click('.tabs button[data-v="today"]'); await pg.wait_for_timeout(500)
        check('Notifications' not in (await pg.inner_text('#view'))[:40], 'bottom tabs leave the notification view')
        check(not errs, f'no JS errors {errs[:2]}')
        await b.close()
    srv.shutdown(); print('RESULT OK' if not fails else 'RESULT FAIL ' + str(fails)); sys.exit(0 if not fails else 1)
asyncio.run(main())
