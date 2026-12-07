/* Practice mode engine: pure functions only (no DOM, no storage) so it can be unit-tested with node.
   Realism rules are documented in docs/PRACTICE_DESIGN.md. Practice only: nothing here can place a real order. */
(function (root) {
  const EXTRA_SLIP = 0.0025;        // same as scripts/config.py EXEC_SLIPPAGE_PCT (0.25 %) each side
  const NO_DEPTH_HALF_SPREAD = 0.005; // when no depth is published: assume 1 % quoted spread -> 0.5 % each side
  const BEYOND_BOOK_STEP = 0.005;   // each extra "visible book" of quantity beyond the 5 levels costs 0.5 % more
  const BAR_GAP_SLIP = 0.0075;      // offline SL replay: SL minus 0.75 % (typical option SL-M slip), worse if the bar low is far below SL
  const DEFAULT_CFG = { maxTrades: 6, maxLoss: 3000, stopTime: '13:30', stopTimeMcx: '22:30', maxRisk: 1500, maxLots: 10, staleSec: 20, revengeMin: 10, slPct: 15, tgtPct: 25, capital: 50000, trailOn: true, trailArm: 30, trailPct: 15, scanMin: 30 };

  const r2 = (x) => Math.round(x * 100) / 100;
  const IST = (ms) => { const d = new Date(ms + 5.5 * 36e5); return { y: d.getUTCFullYear(), mo: d.getUTCMonth() + 1, d: d.getUTCDate(), h: d.getUTCHours(), mi: d.getUTCMinutes(), wd: d.getUTCDay() }; };
  const dayKey = (ms) => { const p = IST(ms); return p.y + '-' + String(p.mo).padStart(2, '0') + '-' + String(p.d).padStart(2, '0'); };
  const minsOf = (ms) => { const p = IST(ms); return p.h * 60 + p.mi; };
  const hhmm = (s) => { const m = /^(\d{1,2}):(\d{2})$/.exec(s || ''); return m ? (+m[1]) * 60 + (+m[2]) : null; };
  const MCX = ['CRUDEOIL', 'NATURALGAS', 'GOLDM', 'GOLD', 'SILVERM'], isMcx = (sym) => MCX.indexOf(sym) >= 0;
  const marketOpen = (ms, sym) => { const p = IST(ms), m = p.h * 60 + p.mi; return p.wd > 0 && p.wd < 6 && (isMcx(sym) ? m >= 540 && m < 1410 : m >= 555 && m < 930); };   // NSE 09:15-15:30, MCX 09:00-23:30
  const squareOffDue = (ms, sym) => { const p = IST(ms); return p.wd > 0 && p.wd < 6 && p.h * 60 + p.mi >= (isMcx(sym) ? 23 * 60 + 25 : 15 * 60 + 25); };   // NSE 15:25, MCX 23:25

  /* Walk the order book. side 'buy' consumes asks (ascending), 'sell' consumes bids (descending).
     q = {l, b, a, d:[[bp,bq,ap,aq],...]}. Returns {price, filled, noDepth, beyond} -- price already includes the extra slippage. */
  function walkBook(q, qty, side) {
    const buy = side === 'buy', sgn = buy ? 1 : -1;
    const lv = ((q && q.d) || []).map((x) => ({ p: buy ? x[2] : x[0], n: buy ? x[3] : x[1] })).filter((x) => x.p > 0 && x.n > 0);
    if (!lv.length) {
      const base = q && q.l != null ? q.l : null;
      if (base == null) return null;
      return { price: r2(base * (1 + sgn * (NO_DEPTH_HALF_SPREAD + EXTRA_SLIP))), filled: qty, noDepth: true, beyond: 0 };
    }
    lv.sort((a, b) => (buy ? a.p - b.p : b.p - a.p));
    let rem = qty, cost = 0, vis = 0;
    for (const x of lv) { vis += x.n; const t = Math.min(rem, x.n); cost += t * x.p; rem -= t; if (rem <= 0) break; }
    let beyond = 0;
    if (rem > 0) {                  // more than the visible book: price the rest progressively worse than the last level
      const last = lv[lv.length - 1].p, k = 1 + Math.floor(rem / Math.max(vis, 1));
      cost += rem * last * (1 + sgn * BEYOND_BOOK_STEP * k); beyond = rem; rem = 0;
    }
    return { price: r2((cost / qty) * (1 + sgn * EXTRA_SLIP)), filled: qty, noDepth: false, beyond };
  }

  /* Round-trip charges for an option trade (same assumptions as scripts/config.py): Rs20/order, STT 0.15 % sell, MCX: CTT 0.05 % sell, exchange 0.0418 %; exchange 0.03553 %/side (NSE) or 0.0325 % (BSE: SENSEX),
     SEBI 0.0001 %, stamp 0.003 % buy, GST 18 % on brokerage+exchange+SEBI. */
  function charges(buyPx, sellPx, qty, sym) {
    const bt = buyPx * qty, st = sellPx * qty, brokerage = 40;
    const mcx = isMcx(sym), stt = st * (mcx ? 0.0005 : 0.0015), exch = (bt + st) * (mcx ? 0.000418 : sym === 'SENSEX' ? 0.000325 : 0.0003553), sebi = (bt + st) * 0.000001, stamp = bt * 0.00003;
    const gst = (brokerage + exch + sebi) * 0.18;
    return { total: r2(brokerage + stt + exch + sebi + stamp + gst), brokerage, stt: r2(stt), exch: r2(exch), gst: r2(gst), other: r2(sebi + stamp) };
  }

  const riskOf = (entry, sl, qty) => (sl > 0 && sl < entry ? r2((entry - sl) * qty) : null);

  /* Virtual account: starting capital + realised net P&L - cost of open positions (premium paid, as for any option buy). */
  function funds(trades, cfg) {
    const realised = r2(trades.filter((t) => t.status === 'CLOSED').reduce((s, t) => s + t.net, 0));
    const openCost = r2(trades.filter((t) => t.status === 'OPEN').reduce((s, t) => s + t.entry * t.qty, 0));
    const cash = r2(cfg.capital + realised - openCost);
    return { capital: cfg.capital, realised, openCost, available: cash, equity: r2(cfg.capital + realised) };
  }

  /* Did a scanner signal on the same index point the same way just before this entry?
     signals = [{symbol, direction:'CE'|'PE', alert_time}]. 'with' = same direction (and none opposite), 'against' = only opposite,
     'mixed' = both, 'none' = no signal in the window, null = scanner data unavailable. */
  function alignment(signals, sym, side, ms, windowMin) {
    if (!Array.isArray(signals)) return null;
    let same = 0, opp = 0;
    for (const x of signals) {
      if (!x || x.symbol !== sym || (x.direction !== 'CE' && x.direction !== 'PE')) continue;
      const t = Date.parse(x.alert_time);
      if (isNaN(t) || t > ms || ms - t > (windowMin || 30) * 60000) continue;
      if (x.direction === side) same++; else opp++;
    }
    return same && !opp ? 'with' : opp && !same ? 'against' : same && opp ? 'mixed' : 'none';
  }

  /* Per-day roll-up for the day-by-day list. */
  function dailyStats(trades) {
    const m = {};
    for (const t of trades.filter((x) => x.status === 'CLOSED')) {
      const k = dayKey(t.entryTs), d = m[k] || (m[k] = { day: k, n: 0, net: 0, wins: 0, charges: 0, tagged: 0 });
      d.n++; d.net = r2(d.net + t.net); d.charges = r2(d.charges + t.charges); if (t.net > 0) d.wins++;
      if (t.tags.some((x) => ['SL-ignored', 'SL-removed', 'SL-widened', 'revenge', 'overtrade', 'after-limit', 'late', 'rule-override'].includes(x))) d.tagged++;
    }
    return Object.values(m).sort((a, b) => (a.day < b.day ? 1 : -1));
  }

  /* Day meter for the discipline panel. trades = closed+open practice trades. */
  function meter(trades, cfg, ms, mcx) {
    const day = dayKey(ms), today = trades.filter((t) => dayKey(t.entryTs) === day && isMcx(t.sym) === !!mcx);   // NSE and MCX keep separate day counters
    const closed = today.filter((t) => t.status === 'CLOSED');
    const realised = r2(closed.reduce((s, t) => s + t.net, 0));
    const loss = Math.max(0, -realised), stop = hhmm(mcx ? (cfg.stopTimeMcx || '22:30') : cfg.stopTime);
    const pastStop = stop != null && minsOf(ms) >= stop;
    const hit = today.length >= cfg.maxTrades || loss >= cfg.maxLoss || pastStop;
    const warn = today.length >= cfg.maxTrades - 1 || loss >= cfg.maxLoss * 0.7;
    const reasons = [];
    if (today.length >= cfg.maxTrades) reasons.push('maxTrades');
    if (loss >= cfg.maxLoss) reasons.push('maxLoss');
    if (pastStop) reasons.push('stopTime');
    return { count: today.length, realised, loss, pastStop, state: hit ? 'stop' : warn ? 'warn' : 'ok', reasons };
  }

  /* Rule check before an entry. Returns {block:[reasons], warn:[reasons]}; a blocked entry needs an explicit override (tagged). */
  function preEntry(draft, trades, cfg, ms, feedAgeSec) {
    const block = [], warn = [];
    if (!marketOpen(ms, draft.sym)) block.push('closed');
    if (feedAgeSec == null || feedAgeSec > cfg.staleSec) block.push('stale');
    const m = meter(trades, cfg, ms, isMcx(draft.sym));
    if (m.reasons.includes('maxTrades')) block.push('maxTrades');
    if (m.reasons.includes('maxLoss')) block.push('maxLoss');
    if (m.reasons.includes('stopTime')) block.push('stopTime');
    if (draft.lots > cfg.maxLots) block.push('maxLots');
    if (draft.entry * draft.qty > funds(trades, cfg).available) block.push('funds');
    if (!(draft.sl > 0)) warn.push('noSL');
    const risk = riskOf(draft.entry, draft.sl, draft.qty);
    if (risk != null && risk > cfg.maxRisk) warn.push('bigRisk');
    const last = trades.filter((t) => t.status === 'CLOSED' && dayKey(t.exitTs) === dayKey(ms)).sort((a, b) => b.exitTs - a.exitTs)[0];
    if (last && last.net < 0 && ms - last.exitTs < cfg.revengeMin * 60000 && last.sym === draft.sym) warn.push('revenge');
    const info = draft.exp && draft.exp === dayKey(ms) ? ['expiryDay'] : [];
    return { block, warn, risk, info };
  }

  /* Tags frozen on the trade at entry (what the rules said at that moment). */
  function entryTags(pre, overridden, align) {
    const tags = [];
    if ((pre.info || []).includes('expiryDay')) tags.push('expiry-day');
    if (align === 'with') tags.push('with-scanner'); else if (align === 'against') tags.push('against-scanner'); else if (align === 'none') tags.push('no-scanner-signal'); else if (align === 'mixed') tags.push('mixed-scanner');
    if (pre.warn.includes('noSL')) tags.push('no-SL');
    if (pre.warn.includes('bigRisk')) tags.push('big-risk');
    if (pre.warn.includes('revenge')) tags.push('revenge');
    if (overridden) for (const b of pre.block) tags.push(b === 'maxTrades' ? 'overtrade' : b === 'maxLoss' ? 'after-limit' : b === 'stopTime' ? 'late' : 'rule-override');
    return [...new Set(tags)];
  }

  function newPosition(o) {
    const plan = { sl: o.sl, target: o.target };
    return { id: o.id, sym: o.sym, strike: o.strike, side: o.side, exp: o.exp, key: o.key, lots: o.lots, lot: o.lot, qty: o.qty, entryTs: o.ts,
      entry: o.entry, entryLtp: o.ltp, sl: o.sl || null, target: o.target || null, plan, slLog: [], status: 'OPEN', tags: o.tags || [], note: o.note || '',
      maxBid: o.entry, minBid: o.entry, lastBid: o.entry, lastTs: o.ts, noDepth: !!o.noDepth, beyond: o.beyond || 0, trailPct: o.trailPct || 0, trailArm: o.trailArm || 30 };
  }

  function closeTrade(pos, px, ts, reason, extraTags) {
    const c = charges(pos.entry, px, pos.qty, pos.sym), gross = r2((px - pos.entry) * pos.qty);
    pos.status = 'CLOSED'; pos.exit = r2(px); pos.exitTs = ts; pos.reason = reason; pos.charges = c.total; pos.gross = gross; pos.net = r2(gross - c.total);
    pos.retPct = r2((px / pos.entry - 1) * 100);
    for (const t of extraTags || []) if (!pos.tags.includes(t)) pos.tags.push(t);
    if (pos.slLog.some((x) => x.kind === 'remove') && !pos.tags.includes('SL-removed')) pos.tags.push('SL-removed');
    if (pos.slLog.some((x) => x.kind === 'widen') && !pos.tags.includes('SL-widened')) pos.tags.push('SL-widened');
    if (reason === 'MANUAL' && pos.plan.sl && pos.exit < pos.plan.sl && !pos.tags.includes('SL-ignored')) pos.tags.push('SL-ignored');
    return pos;
  }

  /* One live tick for an open position. q = the option's current quote. Returns the (mutated) position when it was closed, else null.
     SL-M: triggers when LTP <= SL, fills at the BID book at that moment (a gap fills below the SL, like the real BIOCON trade).
     Target: limit sell at target, fills when the best bid has reached it. EOD: square-off at 15:25. */
  function onTick(pos, q, ms) {
    if (pos.status !== 'OPEN' || !q) return null;
    const bid = q.b != null ? q.b : (q.l != null ? q.l * (1 - NO_DEPTH_HALF_SPREAD) : null);
    if (bid != null) { pos.lastBid = bid; pos.lastTs = ms; pos.maxBid = Math.max(pos.maxBid, bid); pos.minBid = Math.min(pos.minBid, bid); }
    if (pos.trailPct > 0 && pos.sl && pos.maxBid >= pos.entry * (1 + pos.trailArm / 100)) {        // trailing SL: only ever moves up
      const ns = r2(pos.maxBid * (1 - pos.trailPct / 100));
      if (ns > pos.sl) { pos.slLog.push({ kind: 'trail', from: pos.sl, to: ns, ts: ms }); pos.sl = ns; }
    }
    if (pos.sl && q.l != null && q.l <= pos.sl) {
      const f = walkBook(q, pos.qty, 'sell'), trailed = pos.slLog.some((x) => x.kind === 'trail') && pos.sl > pos.plan.sl;
      return closeTrade(pos, f.price, ms, trailed ? 'TRAIL' : 'SL', q.l < pos.sl * 0.97 ? ['gap-through-SL'] : []);
    }
    if (pos.target && bid != null && bid >= pos.target) return closeTrade(pos, pos.target, ms, 'TARGET');
    if (squareOffDue(ms, pos.sym)) { const f = walkBook(q, pos.qty, 'sell'); if (f) return closeTrade(pos, f.price, ms, 'EOD'); }
    return null;
  }

  function manualExit(pos, q, ms) {
    const f = walkBook(q, pos.qty, 'sell');
    return f ? closeTrade(pos, f.price, ms, 'MANUAL') : null;
  }

  /* SL edits. Lowering it (widening) or removing it is allowed -- it is what really happens -- but it is logged and tagged. */
  function editSL(pos, newSl, ms) {
    if (newSl == null || newSl === '' || +newSl <= 0) { if (pos.sl) pos.slLog.push({ kind: 'remove', from: pos.sl, ts: ms }); pos.sl = null; pos.trailPct = 0; return pos; }
    const v = +newSl;
    if (pos.sl && v < pos.sl) pos.slLog.push({ kind: 'widen', from: pos.sl, to: v, ts: ms });
    else pos.slLog.push({ kind: pos.sl ? 'tighten' : 'set', from: pos.sl, to: v, ts: ms });
    pos.sl = v;
    return pos;
  }

  function setTrail(pos, pct, arm) { pos.trailPct = pct > 0 ? pct : 0; if (arm > 0) pos.trailArm = arm; return pos; }

  /* Replay 1-minute bars [[epochMinute, low, high, close],...] for the time the app was closed. Entry minute is skipped (pre-entry low).
     SL first when SL and target fall in the same bar (pessimistic). Returns {closed:pos|null, unverified:bool}. */
  function replayBars(pos, bars, nowMs) {
    if (pos.status !== 'OPEN') return { closed: null, unverified: false };
    const from = Math.floor(pos.entryTs / 60000) + 1;
    const mine = (bars || []).filter((b) => b[0] >= from).sort((a, b) => a[0] - b[0]);
    const lastSeenMin = Math.floor((pos.lastTs || pos.entryTs) / 60000);
    const covered = bars && bars.length && bars[0][0] <= lastSeenMin + 1;   // bars reach back to where the app last saw the price
    for (const b of mine) {
      const ts = b[0] * 60000 + 59000;
      if (b[0] <= lastSeenMin) continue;                                     // the app itself already checked these minutes tick by tick
      if (pos.sl && b[1] <= pos.sl) {
        const px = b[1] < pos.sl * 0.95 ? (pos.sl + b[1]) / 2 : pos.sl * (1 - BAR_GAP_SLIP);
        return { closed: closeTrade(pos, px * (1 - EXTRA_SLIP), ts, 'SL', ['closed-offline']), unverified: false };
      }
      if (pos.target && b[2] >= pos.target) return { closed: closeTrade(pos, pos.target, ts, 'TARGET', ['closed-offline']), unverified: false };
    }
    return { closed: null, unverified: !covered && nowMs - (pos.lastTs || pos.entryTs) > 90000 };
  }

  /* Summary + "what if I had followed the rules". */
  function summary(trades) {
    const c = trades.filter((t) => t.status === 'CLOSED');
    const wins = c.filter((t) => t.net > 0), loss = c.filter((t) => t.net <= 0);
    const sum = (a, f) => a.reduce((s, t) => s + f(t), 0);
    const net = r2(sum(c, (t) => t.net)), gross = r2(sum(c, (t) => t.gross)), ch = r2(sum(c, (t) => t.charges));
    const aw = wins.length ? r2(sum(wins, (t) => t.net) / wins.length) : 0, al = loss.length ? r2(sum(loss, (t) => t.net) / loss.length) : 0;
    const bad = (t) => t.tags.some((x) => ['SL-ignored', 'SL-removed', 'SL-widened', 'revenge', 'overtrade', 'after-limit', 'late', 'rule-override'].includes(x));
    const clean = c.filter((t) => !bad(t));
    // SL-discipline what-if: trades where the SL was ignored/removed/widened re-priced at the planned SL (with the same slippage)
    const slBad = (t) => t.tags.some((x) => ['SL-ignored', 'SL-removed', 'SL-widened'].includes(x)) && t.plan && t.plan.sl && t.net < 0;
    const hypo = r2(sum(c, (t) => slBad(t) ? ((t.plan.sl * (1 - BAR_GAP_SLIP) * (1 - EXTRA_SLIP) - t.entry) * t.qty - charges(t.entry, t.plan.sl, t.qty, t.sym).total) : t.net));
    const tagCount = {};
    c.forEach((t) => t.tags.forEach((x) => { tagCount[x] = (tagCount[x] || 0) + 1; }));
    const byAlign = {};
    for (const [tag, key] of [['with-scanner', 'with'], ['against-scanner', 'against'], ['mixed-scanner', 'mixed'], ['no-scanner-signal', 'none']]) {
      const g = c.filter((t) => t.tags.includes(tag)); if (g.length) byAlign[key] = { n: g.length, net: r2(sum(g, (t) => t.net)), wins: g.filter((t) => t.net > 0).length };
    }
    return { byAlign, n: c.length, net, gross, charges: ch, winRate: c.length ? Math.round(wins.length / c.length * 100) : 0, avgWin: aw, avgLoss: al,
      rr: al ? r2(Math.abs(aw / al)) : null, profitFactor: sum(loss, (t) => t.net) ? r2(Math.abs(sum(wins, (t) => t.net) / sum(loss, (t) => t.net))) : null,
      cleanNet: r2(sum(clean, (t) => t.net)), cleanN: clean.length, ruleNet: hypo, tagCount };
  }

  /* Default SL / target from percentages of the entry price (defaults from the scanner ledger: avg loss -14.7 %, avg win +25.4 %). */
  const levels = (entry, slPct, tgtPct) => ({ sl: r2(entry * (1 - slPct / 100)), target: r2(entry * (1 + tgtPct / 100)) });

  const api = { funds, alignment, dailyStats, setTrail, DEFAULT_CFG, walkBook, charges, riskOf, meter, preEntry, entryTags, newPosition, closeTrade, onTick, manualExit, editSL, replayBars, summary, levels, marketOpen, squareOffDue, isMcx, dayKey, minsOf, IST };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.PR = api;
})(typeof window !== 'undefined' ? window : globalThis);
