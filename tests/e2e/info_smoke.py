"""Info tab smoke test (events, summary, watchlist, learn). Run: python3 tests/e2e/info_smoke.py"""
import asyncio, functools, http.server, json, os, shutil, sys, threading
from datetime import datetime, timedelta, timezone
from playwright.async_api import async_playwright
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'docs', 'app'))
IST = timezone(timedelta(hours=5, minutes=30))
today = datetime.now(IST).date()
def D(n): return (today + timedelta(days=n)).isoformat()
EV = {"generated": datetime.now(IST).isoformat(timespec='seconds'), "today": D(0), "next_trading_day": D(1), "sources": {"nse_calendar": True, "nse_board": True, "nse_actions": True, "instruments": True},
      "days": [{"date": D(i), "weekday": "Xxx", "trading": True, "holiday": None, "results": [], "boards": [], "actions": [], "expiry": [], "macro": []} for i in range(0, 11)]}
EV["days"][1]["results"] = [{"symbol": "INFY", "company": "Infosys", "purpose": "Financial Results", "results": True, "fno": True}] + \
    [{"symbol": f"ZZ{i}", "company": f"Zed {i}", "purpose": "Financial Results", "results": True, "fno": False} for i in range(14)] + \
    [{"symbol": "TCS", "company": "Tata Consultancy", "purpose": "Financial Results", "results": True, "fno": True, "lot": 175}]
EV["days"][1]["expiry"] = [{"name": "NIFTY", "monthly": False}]
EV["days"][1]["macro"] = [{"title": "RBI policy decision", "kind": "rbi", "note": "x"}]
EV["days"][1]["actions"] = [{"symbol": "PATANJALI", "company": "Patanjali Foods", "subject": "Interim Dividend", "type": "ex", "fno": False}]
EV["days"][2]["holiday"] = "Christmas"; EV["days"][2]["trading"] = False
SM = {"watch": {"TCS": {"ltp": 3900.5, "pct": 1.25}}, "date": D(0), "generated": EV["generated"], "source": "nse", "advances": 31, "declines": 19,
      "indices": [{"name": "Nifty 50", "last": 25921.8, "change": 202.35, "pct": 0.79}, {"name": "Bank Nifty", "last": 64552.9, "change": 683.35, "pct": 1.07},
                  {"name": "Sensex", "last": 84605.19, "change": 765.42, "pct": 0.91}, {"name": "India VIX", "last": 14.85, "change": 0.33, "pct": 2.23}],
      "gainers": [{"symbol": "TMPV", "ltp": 400, "pct": 3.35}], "losers": [{"symbol": "DRREDDY", "ltp": 1200, "pct": -3.47}]}
posted = []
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
        wl = {"symbols": ["TCS"]}
        async def route(r):
            u = r.request.url
            if '/data/info/events.json' in u: return await r.fulfill(status=200, body=json.dumps(EV), content_type='application/json')
            if '/data/info/summary.json' in u: return await r.fulfill(status=200, body=json.dumps(SM), content_type='application/json')
            if u.endswith('/api/watchlist'):
                if r.request.method == 'POST':
                    wl['symbols'] = json.loads(r.request.post_data)['symbols']; posted.append(wl['symbols'])
                return await r.fulfill(status=200, body=json.dumps(wl), content_type='application/json')
            if u.startswith(base + '/data/') or '/azure/' in u or '/mcx/' in u or '/broker/' in u or '/download/' in u: return await r.fulfill(status=404, body='{}')
            await r.continue_()
        await pg.route('**/*', route)
        await pg.goto(base + '/index.html'); await pg.wait_for_timeout(500); await pg.evaluate('start()'); await pg.wait_for_timeout(1000)
        await pg.evaluate("localStorage.removeItem('lkx_wl_v1');localStorage.removeItem('lkx_learn_v1')")
        await pg.click('.tabs button[data-v="info"]'); await pg.wait_for_timeout(900)
        txt = await pg.inner_text('#view')
        check('Tomorrow' in txt and 'INFY' in txt and 'RBI policy decision' in txt and 'NIFTY weekly expiry' in txt, 'Events: tomorrow card with results, macro and expiry')
        check(txt.index('TCS') < txt.index('INFY'), 'watchlist stock (TCS, from server) listed first and starred')
        check('★ TCS' in txt, 'star shown for watchlist stock')
        check('lot 175' in txt, 'F&O lot size shown')
        check('IV crush' in txt, 'results IV note shown')
        check('Show all' in txt, 'long list is collapsed with Show all')
        check('Christmas' in txt, 'holiday banner shown')
        await pg.click('[data-more]'); await pg.wait_for_timeout(300)
        check('ZZ13' in await pg.inner_text('#view'), 'Show all expands')
        await pg.click('[data-inf="summary"]'); await pg.wait_for_timeout(500)
        t = await pg.inner_text('#view')
        check('25,921.80' in t and 'Bank Nifty' in t and 'India VIX' in t and 'TMPV' in t and 'DRREDDY' in t, 'Summary: indices, VIX, gainers, losers')
        check('3,900.50' in t and '+1.25%' in t, 'Summary: watchlist close card')
        await pg.click('[data-inf="watch"]'); await pg.wait_for_timeout(400)
        await pg.fill('#inf-wi', 'infy'); await pg.press('#inf-wi', 'Enter'); await pg.wait_for_timeout(600)
        check(posted and 'INFY' in posted[-1], f'Watchlist add posts to server: {posted[-1:]}')
        check('INFY' in await pg.inner_text('#inf-wl'), 'INFY chip shown')
        await pg.fill('#inf-wi', 'bad symbol!'); await pg.press('#inf-wi', 'Enter'); await pg.wait_for_timeout(300)
        check('Enter an NSE symbol' in await pg.inner_text('#inf-wmsg'), 'invalid symbol rejected')
        await pg.click('[data-wdel="TCS"]'); await pg.wait_for_timeout(600)
        check('TCS' not in await pg.inner_text('#inf-wl'), 'remove works')
        # Learn
        await pg.click('[data-inf="learn"]'); await pg.wait_for_timeout(400)
        t = await pg.inner_text('#view')
        check('Basics' in t and 'Options & Greeks' in t and 'Risk & discipline' in t and 'Technical analysis' in t, 'Learn: four modules')
        check('0 / 23' in t, 'Learn: 23 lessons counted')
        await pg.click('[data-lm="0"]'); await pg.wait_for_timeout(200)
        await pg.click('[data-ll="0"]'); await pg.wait_for_timeout(200)
        check('షేర్ అంటే ఏమిటి' in await pg.inner_text('#view'), 'lesson text (Telugu with English terms)')
        await pg.click('[data-ld]'); await pg.wait_for_timeout(200)
        await pg.click('[data-lm="0"]'); await pg.wait_for_timeout(200)
        await pg.click('[data-lq="0"]'); await pg.wait_for_timeout(200)
        await pg.click('[data-qa="0:1"]'); await pg.wait_for_timeout(200)
        check('Demat' in await pg.inner_text('.inf-opt.ok'), 'quiz marks the right answer')
        for i in range(1, 5): await pg.click(f'[data-qa="{i}:1"]'); await pg.wait_for_timeout(100)
        check('Score:' in await pg.inner_text('#view'), 'quiz score shown after all answers')
        await pg.click('[data-lv="gloss"]'); await pg.wait_for_timeout(200)
        await pg.fill('#inf-gs', 'theta'); await pg.wait_for_timeout(300)
        g = await pg.inner_text('#inf-gl')
        check('Theta' in g and 'Demat' not in g, 'glossary search filters')
        st = await pg.evaluate("JSON.parse(localStorage.getItem('lkx_learn_v1'))")
        check(st['done'].get('basics:0') is True and st['best'].get('basics') is not None, f'progress saved on the phone: {st}')
        await pg.reload(); await pg.wait_for_timeout(600); await pg.evaluate('start()'); await pg.wait_for_timeout(600)
        await pg.click('.tabs button[data-v="info"]'); await pg.wait_for_timeout(500); await pg.click('[data-inf="learn"]'); await pg.wait_for_timeout(300)
        check('1 / 23' in await pg.inner_text('#view'), 'progress survives reload (1 / 23)')
        for k in ['today', 'days', 'settings']:
            await pg.click(f'.tabs button[data-v="{k}"]'); await pg.wait_for_timeout(500)
        check(not errs, f'no JS errors {errs[:2]}')
        await b.close()
    srv.shutdown(); print('RESULT OK' if not fails else 'RESULT FAIL ' + str(fails)); sys.exit(0 if not fails else 1)
asyncio.run(main())
