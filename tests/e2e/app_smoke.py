"""Browser smoke test for docs/app/index.html (mobile viewport, mocked network).
Run: python3 tests/e2e/app_smoke.py   (needs: pip install playwright; a Chrome/Chromium)
Checks: every tab renders with no JS errors, banner reflects order lock, PIN lock, CSV export."""
import asyncio, functools, http.server, json, os, sys, threading, shutil
from playwright.async_api import async_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', 'docs', 'app'))
CSV = ("trade_id,date,symbol,direction,strike,alert_time,engine,strategy,final_status,t1_hit,entry_price,net_result_pct,realistic_net_pct,expiry_day\n"
       "t1,2026-11-30,NIFTY,CE,25850,2026-11-30T10:05:00,main,trade_score,T2_HIT,true,100,20,18,false\n"
       "t2,2026-11-30,BANKNIFTY,PE,58000,2026-11-30T11:05:00,shadow,\"a,b\",SL_HIT,false,200,-10,-12,false\n")
STATE = {"date": "2026-11-30", "trades": [], "alerts": []}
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
        for live in (False, True):
            ctx = await b.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True, accept_downloads=True)
            pg = await ctx.new_page(); errs = []
            pg.on('pageerror', lambda e: errs.append(str(e)[:200]))
            async def route(r):
                u = r.request.url
                if '/data/state/' in u and '/mcx/' not in u: return await r.fulfill(status=200, body=json.dumps(STATE), content_type='application/json')
                if 'ledger/outcomes.csv' in u and '/mcx/' not in u: return await r.fulfill(status=200, body=CSV, content_type='text/csv')
                if '/download/version' in u: return await r.fulfill(status=200, body='{"uploaded":"2026-12-01T03:42:00.000Z","size":1}', content_type='application/json')
                if '/broker/status' in u: return await r.fulfill(status=200, body=json.dumps({'liveOrders': live, 'limits': {}, 'brokers': []}), content_type='application/json')
                if u.startswith(base + '/data/') or '/azure/' in u or '/mcx/' in u: return await r.fulfill(status=404, body='{}')
                await r.continue_()
            await pg.route('**/*', route)
            await pg.goto(base + '/index.html'); await pg.wait_for_timeout(600); await pg.evaluate('start()'); await pg.wait_for_timeout(1500)
            txt = await pg.inner_text('#edu')
            check(('UNLOCKED' in txt) == live, f'banner liveOrders={live}: {txt!r}')
            if not live:
                for t in ['today', 'days', 'strat', 'insight', 'settings']:
                    await pg.click(f'.tabs button[data-v="{t}"]'); await pg.wait_for_timeout(800)
                    check(len(await pg.inner_html('#view')) > 200, f'tab {t} renders')
                lc = await pg.evaluate("(()=>{CFG.capital=20000;CFG.lossPct=2;return lotChip(100,80,65,130,160)})()")
                check('6,500' in lc and '1,300' in lc and '1,950' in lc and '3,900' in lc and 'warn' in lc and 'risk limit' in lc.lower().replace('మీ రిస్క్ పరిమితి మించింది','risk limit'), f'lot chip shows cost, SL loss and warns above limit')
                check(await pg.evaluate("lotChip(null,null,65)")=='' , 'lot chip empty without price')
                await pg.click('.tabs button[data-v="today"]'); await pg.wait_for_timeout(800)
                check(await pg.evaluate("!!document.getElementById('trendb')"), 'trend badge slot present on Today')
                lc = await pg.evaluate("levelsCard({levels:{for_date:'2026-12-28',by:{NIFTY:{asof:'2026-12-24',close:25526,pdh:25600,pdl:25450,p:25525.3,r1:25600.5,r2:25675,r3:25750,s1:25450.6,s2:25375,s3:25300,cpr_lo:25520,cpr_hi:25530,wk_h:25800,wk_l:25400,m_h:26000,m_l:25200,rnd_dn:25500,rnd_up:25600}}}})")
                check('NIFTY' in lc and '25,600.5' in lc and 'R3' in lc and 'S3' in lc, f'levels card renders {lc[:60]!r}')
                sl = await pg.evaluate("stocksLv({stocks:{BIOCON:{close:433,pdh:440,pdl:430,p:434,r1:438,r2:442,s1:429,s2:425,wk_h:447,wk_l:420},TCS:{close:3000,pdh:3010,pdl:2980,p:2995,r1:3010,r2:3025,s1:2980,s2:2965,wk_h:3050,wk_l:2950}}})")
                check('BIOCON' in sl and 'TCS' in sl and 'lvq' in sl and 'data-s="BIOCON"' in sl, 'stock levels table renders')
                nxt = await pg.evaluate("levelsCard({levels:null,levels_next:{for_date:'2026-12-28',by:{NIFTY:{asof:'2026-12-28',close:1,pdh:1,pdl:1,p:1,r1:2,r2:3,r3:4,s1:0,s2:0,s3:0,cpr_lo:1,cpr_hi:1,wk_h:1,wk_l:1,m_h:1,m_l:1,rnd_dn:0,rnd_up:100}}}})+levelsCard({})")
                check('next session' in nxt or 'తర్వాతి' in nxt, 'levels_next preferred after close')
                gt = await pg.evaluate("[ghostTxt({_s:'NOT_ENTERED',ghost_live:{state:'T2',t:'10:07'}}),ghostTxt({_s:'NOT_ENTERED',ghost_live:{state:'OPEN'}}),ghostTxt({_s:'NOT_ENTERED',ghost_view:{result:'SL_FIRST'}}),ghostTxt({_s:'SL_HIT',ghost_live:{state:'T2'}})]")
                check('T2' in gt[0] and 'pos' in gt[0] and '10:07' in gt[0], f'ghost T2 text {gt[0][:60]!r}')
                check('neg' in gt[2] and 'SL' in gt[2] and gt[3]=='' and 'mut' in gt[1], 'ghost SL / open / non-NE texts')
                rc = await pg.evaluate("(async()=>{const d=document.createElement('div');d.innerHTML=rateChip({_src:'MCX',_live:false,strategy:'ema_pb_wsl'})+rateChip({_src:'NSE',_live:true,strategy:'x'});document.body.appendChild(d);const keys=[...d.querySelectorAll('.srate')].map(e=>e.dataset.rk);await ratePaint();const out=[...d.querySelectorAll('.srate')].map(e=>e.innerText);d.remove();return {keys,out}})()")
                check(rc['keys']==['MCX|ema_pb_wsl','NSE|live_scored'], f'rating keys {rc["keys"]}')
                check(len(rc['out'][0])>0 and ('★' in rc['out'][0] or 'rating' in rc['out'][0].lower() or 'రేటింగ్' in rc['out'][0]), f'rating renders: {rc["out"][0][:80]!r}')
                await pg.click('.tabs button[data-v="settings"]'); await pg.wait_for_timeout(800)
                await pg.wait_for_timeout(800); ut = await pg.inner_text('#upd'); check('Latest APK' in ut and '1 Dec' in ut, f'updates card shows APK date: {ut[:90]!r}')
                # CSV export
                async with pg.expect_download() as d:
                    await pg.click('[data-csv]')
                path = await (await d.value).path(); body = open(path).read().splitlines()
                check(len(body) == 3 and body[0].startswith('date,market'), f'csv has header + 2 rows ({len(body)} lines)')
                check('"a,b"' in ''.join(body), 'csv quotes commas')
                # PIN: set, lock on reload, wrong, right
                await pg.click('[data-pin="set"]')
                for k in '1234': await pg.click(f'#lkp [data-k="{k}"]')
                await pg.wait_for_timeout(200)
                for k in '1234': await pg.click(f'#lkp [data-k="{k}"]')
                await pg.wait_for_timeout(600)
                check(await pg.evaluate("document.querySelector('#lock').hidden"), 'pin set, overlay closed')
                await pg.reload(); await pg.wait_for_timeout(500); await pg.evaluate('start()'); await pg.wait_for_timeout(600)
                check(not await pg.evaluate("document.querySelector('#lock').hidden"), 'locked after reload')
                for k in '9999': await pg.click(f'#lkp [data-k="{k}"]')
                await pg.wait_for_timeout(500)
                check(not await pg.evaluate("document.querySelector('#lock').hidden"), 'wrong pin stays locked')
                for k in '1234': await pg.click(f'#lkp [data-k="{k}"]')
                await pg.wait_for_timeout(500)
                check(await pg.evaluate("document.querySelector('#lock').hidden"), 'right pin unlocks')
                await pg.screenshot(path='/tmp/smoke_unlocked.png')
            check(not errs, f'no JS errors {errs[:2]}')
            await ctx.close()
        await b.close()
    print('RESULT', 'FAIL' if fails else 'OK'); sys.exit(1 if fails else 0)
asyncio.run(main())
