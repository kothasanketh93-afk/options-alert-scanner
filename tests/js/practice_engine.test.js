// Run: node --test tests/js/practice_engine.test.js
const test = require('node:test'), assert = require('node:assert/strict');
const PR = require('../../docs/app/js/practice_engine.js');
const IST0 = Date.UTC(2026, 11, 7, 3, 45);          // Mon 7 Dec 2026 09:15 IST
const at = (hh, mm) => Date.UTC(2026, 11, 7, hh - 5, mm - 30);   // IST clock -> epoch ms (Mon 7 Dec 2026)
const book = { l: 100, b: 99, a: 101, d: [[99, 100, 101, 100], [98, 200, 102, 200], [97, 300, 103, 300]] };
const cfg = PR.DEFAULT_CFG;
const mk = (o = {}) => PR.newPosition(Object.assign({ id: 'a', sym: 'NIFTY', strike: 26000, side: 'CE', exp: '2026-12-08', key: 'k', lots: 1, lot: 100, qty: 100, ts: at(10, 0), entry: 100, ltp: 100, sl: 85, target: 125, tags: [] }, o));

test('walkBook buy: small qty fills at best ask + 0.25% slippage', () => {
  const f = PR.walkBook(book, 50, 'buy'); assert.equal(f.price, 101.25); assert.equal(f.noDepth, false);
});
test('walkBook buy walks levels (150 = 100@101 + 50@102)', () => {
  const f = PR.walkBook(book, 150, 'buy'); assert.equal(f.price, Math.round(((100 * 101 + 50 * 102) / 150) * 1.0025 * 100) / 100);
});
test('walkBook sell consumes bids downward and is below the bid', () => {
  const f = PR.walkBook(book, 150, 'sell'); assert.ok(f.price < 99 && f.price > 97);
});
test('walkBook beyond visible book is progressively worse', () => {
  const small = PR.walkBook(book, 600, 'buy'), big = PR.walkBook(book, 3000, 'buy');
  assert.ok(big.price > small.price); assert.ok(big.beyond > 0);
});
test('walkBook without depth assumes a 1% spread + slippage, flagged', () => {
  const f = PR.walkBook({ l: 100, d: [] }, 10, 'buy'); assert.equal(f.price, 100.75); assert.ok(f.noDepth);
  assert.equal(PR.walkBook({ l: 100, d: [] }, 10, 'sell').price, 99.25); assert.equal(PR.walkBook({}, 1, 'buy'), null);
});
test('charges: round trip on Rs 10,000 premium is realistic (~Rs 70-90)', () => {
  const c = PR.charges(100, 100, 100); assert.ok(c.total > 60 && c.total < 100, 'got ' + c.total);
  assert.equal(c.brokerage, 40); assert.equal(c.stt, 15);
});
test('charges: SENSEX (BSE) exchange fee is lower than NSE', () => {
  assert.ok(PR.charges(100, 100, 100, 'SENSEX').exch < PR.charges(100, 100, 100, 'NIFTY').exch); assert.equal(PR.charges(100, 100, 100, 'NIFTY').exch, 7.11);
});
test('risk and levels', () => {
  assert.equal(PR.riskOf(100, 85, 100), 1500); assert.equal(PR.riskOf(100, 0, 100), null); assert.equal(PR.riskOf(100, 110, 100), null);
  assert.deepEqual(PR.levels(100, 15, 25), { sl: 85, target: 125 });
});
test('SL-M triggers on LTP and fills at the BID, below SL when gapping', () => {
  const p = mk(); const gap = { l: 70, b: 68, a: 72, d: [[68, 500, 72, 500]] };
  const c = PR.onTick(p, gap, at(10, 5)); assert.equal(c.reason, 'SL'); assert.ok(c.exit < 68 && c.exit > 67); assert.ok(c.tags.includes('gap-through-SL'));
  assert.ok(c.net < (85 - 100) * 100, 'gap loss is bigger than the planned SL loss');
});
test('SL not triggered while LTP above SL; MFE/MAE tracked', () => {
  const p = mk(); assert.equal(PR.onTick(p, { l: 90, b: 89, a: 91, d: [] }, at(10, 1)), null); assert.equal(p.minBid, 89); assert.equal(p.status, 'OPEN');
});
test('target is a limit: fills at the target when bid reaches it', () => {
  const p = mk(); const c = PR.onTick(p, { l: 127, b: 126, a: 128, d: [] }, at(10, 9)); assert.equal(c.reason, 'TARGET'); assert.equal(c.exit, 125);
});
test('EOD square-off at 15:25 only', () => {
  const p = mk(); assert.equal(PR.onTick(p, { l: 100, b: 99, a: 101, d: [] }, at(15, 20)), null);
  assert.equal(PR.onTick(p, { l: 100, b: 99, a: 101, d: [] }, at(15, 25)).reason, 'EOD');
});
test('manual exit below planned SL is tagged SL-ignored; SL removal and widening are tagged', () => {
  const p = mk(); PR.editSL(p, null, at(10, 2)); assert.equal(p.sl, null);
  assert.equal(PR.onTick(p, { l: 60, b: 59, a: 61, d: [] }, at(10, 3)), null, 'no SL -> nothing triggers (what really happens)');
  const c = PR.manualExit(p, { l: 60, b: 59, a: 61, d: [] }, at(10, 4));
  assert.ok(c.tags.includes('SL-removed') && c.tags.includes('SL-ignored'));
  const q = mk(); PR.editSL(q, 70, at(10, 1)); assert.ok(PR.manualExit(q, { l: 80, b: 79, a: 81, d: [] }, at(10, 2)).tags.includes('SL-widened'));
  const r = mk(); PR.editSL(r, 90, at(10, 1)); assert.ok(!PR.manualExit(r, { l: 95, b: 94, a: 96, d: [] }, at(10, 2)).tags.includes('SL-widened'));
});
test('replayBars: SL hit while app closed -> closed-offline, pessimistic price', () => {
  const p = mk(); p.lastTs = at(10, 1); const m0 = Math.floor(at(10, 0) / 60000);
  const bars = [[m0, 98, 101, 100], [m0 + 1, 97, 99, 98], [m0 + 2, 90, 99, 92], [m0 + 3, 84, 93, 85], [m0 + 4, 80, 90, 88]];
  const r = PR.replayBars(p, bars, at(10, 30)); assert.equal(r.closed.reason, 'SL'); assert.ok(r.closed.tags.includes('closed-offline'));
  assert.ok(r.closed.exit < 85); assert.equal(Math.floor(r.closed.exitTs / 60000), m0 + 3);
});
test('replayBars: deep bar low assumes a partial gap; same-bar SL and target -> SL first; entry minute ignored', () => {
  const p = mk(); p.lastTs = at(10, 0); const m0 = Math.floor(at(10, 0) / 60000);
  const r = PR.replayBars(p, [[m0, 50, 130, 100], [m0 + 1, 60, 130, 100]], at(10, 30));
  assert.equal(r.closed.reason, 'SL'); assert.ok(r.closed.exit < 85 && r.closed.exit > 60);
  const q = mk(); q.lastTs = at(10, 0); assert.equal(PR.replayBars(q, [[m0, 50, 130, 100]], at(10, 30)).closed, null);
});
test('replayBars: target hit offline; gap in coverage is flagged unverified, not guessed', () => {
  const p = mk(); p.lastTs = at(10, 1); const m0 = Math.floor(at(10, 0) / 60000);
  assert.equal(PR.replayBars(p, [[m0 + 2, 100, 126, 120]], at(10, 30)).closed.reason, 'TARGET');
  const q = mk(); q.lastTs = at(10, 1); const r = PR.replayBars(q, [[m0 + 40, 95, 100, 97]], at(11, 0)); assert.equal(r.closed, null); assert.equal(r.unverified, true);
});
const closed = (o) => Object.assign(mk(), { status: 'CLOSED', exit: 90, exitTs: o.ts + 60000, net: -1000, gross: -950, charges: 50, retPct: -10, reason: 'SL' }, o);
test('meter: count, loss, stop time', () => {
  const ts = [closed({ ts: at(9, 20), net: -1500 }), closed({ ts: at(9, 40), net: -1600 })];
  const m = PR.meter(ts, cfg, at(10, 0)); assert.equal(m.count, 2); assert.equal(m.loss, 3100); assert.ok(m.reasons.includes('maxLoss')); assert.equal(m.state, 'stop');
  assert.equal(PR.meter([], cfg, at(13, 31)).state, 'stop'); assert.equal(PR.meter([], cfg, at(12, 0)).state, 'ok');
  assert.equal(PR.meter(Array.from({ length: 5 }, (_, i) => closed({ ts: at(9, 20 + i), net: 10 })), cfg, at(10, 0)).state, 'warn');
});
test('preEntry blocks: closed market, stale feed, limits; warns: no SL, big risk, revenge', () => {
  const d = { sym: 'NIFTY', lots: 1, qty: 100, entry: 100, sl: 85 };
  assert.deepEqual(PR.preEntry(d, [], cfg, at(10, 0), 3).block, []);
  assert.ok(PR.preEntry(d, [], cfg, at(16, 0), 3).block.includes('closed'));
  assert.ok(PR.preEntry(d, [], cfg, at(10, 0), 60).block.includes('stale'));
  assert.ok(PR.preEntry(d, [], cfg, at(10, 0), null).block.includes('stale'));
  assert.ok(PR.preEntry(Object.assign({}, d, { lots: 11 }), [], cfg, at(10, 0), 3).block.includes('maxLots'));
  assert.ok(PR.preEntry(d, [], cfg, at(13, 45), 3).block.includes('stopTime'));
  assert.ok(PR.preEntry(Object.assign({}, d, { sl: 0 }), [], cfg, at(10, 0), 3).warn.includes('noSL'));
  assert.ok(PR.preEntry(Object.assign({}, d, { qty: 300, sl: 80 }), [], cfg, at(10, 0), 3).warn.includes('bigRisk'));
  const lost = closed({ ts: at(9, 50), net: -800, exitTs: at(9, 55) });
  assert.ok(PR.preEntry(d, [lost], cfg, at(10, 0), 3).warn.includes('revenge'));
  assert.ok(!PR.preEntry(Object.assign({}, d, { sym: 'SENSEX' }), [lost], cfg, at(10, 0), 3).warn.includes('revenge'));
  assert.ok(!PR.preEntry(d, [lost], cfg, at(10, 30), 3).warn.includes('revenge'));
});
test('entryTags: override of blocks becomes tags', () => {
  const pre = { block: ['maxTrades', 'stopTime', 'maxLoss'], warn: ['noSL', 'revenge'] };
  assert.deepEqual(PR.entryTags(pre, true).sort(), ['after-limit', 'late', 'no-SL', 'overtrade', 'revenge']);
  assert.deepEqual(PR.entryTags({ block: [], warn: [] }, false), []);
});
test('summary: net, win rate, tags and the SL-discipline what-if', () => {
  const a = closed({ ts: at(9, 20), net: 1200, gross: 1250, charges: 50, retPct: 12, tags: [] });
  const b = closed({ ts: at(9, 50), net: -3000, gross: -2950, charges: 50, retPct: -30, tags: ['SL-ignored'], entry: 100, qty: 100, plan: { sl: 85, target: 125 } });
  const s = PR.summary([a, b]);
  assert.equal(s.n, 2); assert.equal(s.net, -1800); assert.equal(s.winRate, 50); assert.equal(s.cleanN, 1); assert.equal(s.cleanNet, 1200);
  assert.ok(s.ruleNet > s.net, 'following the SL would have been better'); assert.equal(s.tagCount['SL-ignored'], 1);
  assert.equal(PR.summary([]).n, 0);
});
test('market hours', () => {
  assert.ok(PR.marketOpen(at(9, 15))); assert.ok(!PR.marketOpen(at(9, 14))); assert.ok(!PR.marketOpen(at(15, 30))); assert.ok(!PR.marketOpen(Date.UTC(2026, 11, 5, 5, 0)));   // Saturday
});

test('trailing SL arms after +30% and only moves up; exit reason TRAIL', () => {
  const p = mk({ trailPct: 15, trailArm: 30, target: null });
  PR.onTick(p, { l: 120, b: 119, a: 121, d: [] }, at(10, 1)); assert.equal(p.sl, 85, 'not armed below +30%');
  PR.onTick(p, { l: 140, b: 139, a: 141, d: [] }, at(10, 2)); assert.equal(p.sl, Math.round(139 * 0.85 * 100) / 100);   // 118.15
  PR.onTick(p, { l: 130, b: 129, a: 131, d: [] }, at(10, 3)); assert.equal(p.sl, 118.15, 'never lowered');
  assert.equal(p.status, 'OPEN');
  const c = PR.onTick(p, { l: 118, b: 117, a: 119, d: [] }, at(10, 4));
  assert.equal(c.reason, 'TRAIL'); assert.ok(c.net > 0, 'locked a profit'); assert.ok(!c.tags.includes('SL-widened'), 'trailing is not widening');
});
test('trailing off when SL removed or pct 0; plain SL reason stays SL', () => {
  const p = mk({ trailPct: 0 }); PR.onTick(p, { l: 150, b: 149, a: 151, d: [] }, at(10, 1)); assert.equal(p.sl, 85);
  const q = mk({ trailPct: 15 }); PR.editSL(q, null, at(10, 1)); assert.equal(q.trailPct, 0);
  const r = mk({ trailPct: 15 }); assert.equal(PR.onTick(r, { l: 80, b: 79, a: 81, d: [] }, at(10, 1)).reason, 'SL');
  PR.setTrail(r, 20, 40); assert.equal(r.trailPct, 20); assert.equal(r.trailArm, 40);
});
test('virtual funds: capital + realised - open cost; entry blocked when short', () => {
  const t = [closed({ ts: at(9, 20), net: -2000 }), mk({ entry: 100, qty: 100 })];       // open cost 10,000
  const f = PR.funds(t, { capital: 50000 }); assert.equal(f.realised, -2000); assert.equal(f.openCost, 10000); assert.equal(f.available, 38000); assert.equal(f.equity, 48000);
  const d = { sym: 'NIFTY', lots: 1, qty: 100, entry: 100, sl: 85 };
  assert.ok(!PR.preEntry(d, [], Object.assign({}, cfg, { capital: 10000 }), at(10, 0), 3).block.includes('funds'));
  assert.ok(PR.preEntry(d, [], Object.assign({}, cfg, { capital: 9999 }), at(10, 0), 3).block.includes('funds'));
});
test('expiry day is flagged as info (no override needed) and tagged', () => {
  const d = { sym: 'NIFTY', lots: 1, qty: 100, entry: 100, sl: 85, exp: '2026-12-07' };
  const pre = PR.preEntry(d, [], cfg, at(10, 0), 3); assert.deepEqual(pre.info, ['expiryDay']); assert.deepEqual(pre.block, []); assert.deepEqual(pre.warn, []);
  assert.deepEqual(PR.entryTags(pre, false), ['expiry-day']);
  assert.deepEqual(PR.preEntry(Object.assign({}, d, { exp: '2026-12-08' }), [], cfg, at(10, 0), 3).info, []);
});
test('scanner alignment: with / against / mixed / none / unavailable', () => {
  const iso = (hh, mm) => new Date(at(hh, mm)).toISOString();
  const sig = [{ symbol: 'NIFTY', direction: 'CE', alert_time: iso(9, 50) }, { symbol: 'SENSEX', direction: 'PE', alert_time: iso(9, 55) }];
  assert.equal(PR.alignment(sig, 'NIFTY', 'CE', at(10, 0)), 'with');
  assert.equal(PR.alignment(sig, 'NIFTY', 'PE', at(10, 0)), 'against');
  assert.equal(PR.alignment(sig.concat([{ symbol: 'NIFTY', direction: 'PE', alert_time: iso(9, 58) }]), 'NIFTY', 'CE', at(10, 0)), 'mixed');
  assert.equal(PR.alignment(sig, 'BANKNIFTY', 'CE', at(10, 0)), 'none');
  assert.equal(PR.alignment(sig, 'NIFTY', 'CE', at(10, 40)), 'none', 'signal older than the 30 min window');
  assert.equal(PR.alignment(sig, 'NIFTY', 'CE', at(9, 40)), 'none', 'signal after the entry does not count');
  assert.equal(PR.alignment(null, 'NIFTY', 'CE', at(10, 0)), null);
  assert.deepEqual(PR.entryTags({ block: [], warn: [], info: [] }, false, 'against'), ['against-scanner']);
});
test('dailyStats and summary byAlign', () => {
  const a = closed({ ts: at(9, 20), net: 500, tags: ['with-scanner'] }), b = closed({ ts: at(9, 50), net: -900, tags: ['against-scanner', 'revenge'] });
  const c = closed({ ts: at(9, 20) - 86400000, entryTs: at(9, 20) - 86400000, net: 200, tags: [] });
  const d = PR.dailyStats([a, b, c]); assert.equal(d.length, 2); assert.equal(d[0].n, 2); assert.equal(d[0].net, -400); assert.equal(d[0].wins, 1); assert.equal(d[0].tagged, 1);
  const s = PR.summary([a, b]); assert.equal(s.byAlign.with.net, 500); assert.equal(s.byAlign.against.n, 1); assert.equal(s.byAlign.with.wins, 1);
});

test('MCX: hours, square-off, CTT charges, separate day meter', () => {
  const PR = require('../../docs/app/js/practice_engine.js');
  const at = (h, m) => Date.parse('2026-12-07T' + String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0') + ':00+05:30');
  assert.equal(PR.marketOpen(at(18, 0), 'CRUDEOIL'), true);
  assert.equal(PR.marketOpen(at(18, 0), 'NIFTY'), false);
  assert.equal(PR.marketOpen(at(9, 5), 'CRUDEOIL'), true);
  assert.equal(PR.marketOpen(at(23, 30), 'CRUDEOIL'), false);
  assert.equal(PR.squareOffDue(at(23, 26), 'GOLDM'), true);
  assert.equal(PR.squareOffDue(at(16, 0), 'GOLDM'), false);
  assert.equal(PR.squareOffDue(at(16, 0), 'NIFTY'), true);
  const c = PR.charges(100, 110, 100, 'CRUDEOIL');           // sell value 11000 -> CTT 0.05 % = 5.5
  assert.equal(c.stt, 5.5);
  const tr = [{ sym: 'NIFTY', entryTs: at(10, 0), status: 'CLOSED', net: -9000 }];
  const m = PR.meter(tr, PR.DEFAULT_CFG, at(20, 0), true);
  assert.equal(m.count, 0);                                   // NSE loss does not stop MCX trading
  assert.equal(m.pastStop, false);
});
