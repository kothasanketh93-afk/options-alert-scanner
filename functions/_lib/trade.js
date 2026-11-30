// ORDER WRITE PATH (place / modify / cancel). LOCKED BY DEFAULT: nothing here can reach a broker unless the owner sets BROKER_LIVE_ORDERS=1
// as a Cloudflare Pages secret himself. Fail-closed guards (all env-configured): BROKER_MAX_QTY (must be set), BROKER_MAX_ORDERS_PER_DAY (default 5),
// BROKER_DAILY_LOSS_RS (new BUYs blocked once day P&L is at or below minus this), BROKER_PRICE_DEV_PCT (default 15, vs the reference price), BROKER_ALLOW_MARKET (default off).
// Counts and P&L are read from the broker's own book, so no database is needed. Field names follow public broker docs and are UNVERIFIED until a tiny real test.
import { BROKERS, validate } from "./broker.js";
import { readBook, authHeaders, BASE_URL } from "./book.js";

export const limits = (env) => ({
  live: env.BROKER_LIVE_ORDERS === "1", maxQty: parseInt(env.BROKER_MAX_QTY || "0", 10) || 0, maxOrders: parseInt(env.BROKER_MAX_ORDERS_PER_DAY || "5", 10) || 5,
  lossRs: parseFloat(env.BROKER_DAILY_LOSS_RS || "0") || 0, devPct: parseFloat(env.BROKER_PRICE_DEV_PCT || "15") || 15, allowMarket: env.BROKER_ALLOW_MARKET === "1",
});

// Returns { ok, reasons[] }. Fail-closed: if the broker book cannot be read, the order is blocked.
export async function check(brokerId, o, env, ref, f = fetch, { isNew = true } = {}) {
  const L = limits(env), reasons = [];
  if (!L.maxQty) reasons.push("BROKER_MAX_QTY is not set (orders stay blocked until you set a maximum quantity)");
  else if (o.qty > L.maxQty) reasons.push(`quantity ${o.qty} is above BROKER_MAX_QTY ${L.maxQty}`);
  if (o.orderType === "MARKET" && !L.allowMarket) reasons.push("MARKET orders are off; use LIMIT");
  if (ref > 0 && o.price > 0 && Math.abs(o.price - ref) / ref * 100 > L.devPct) reasons.push(`price ${o.price} is more than ${L.devPct}% away from the reference ${ref}`);
  if (isNew) {
    const b = await readBook(brokerId, env, f);
    if (b.error || b.errors.length === 3) reasons.push("could not read the broker's book to check limits (token expired?)");
    else {
      if (b.orders.length >= L.maxOrders) reasons.push(`daily order limit reached (${b.orders.length}/${L.maxOrders})`);
      if (b.orders.some((x) => x.status === "OPEN" && x.symbol === o.symbol && x.side === o.side)) reasons.push("an open order for the same symbol and side already exists");
      if (L.lossRs > 0 && o.side === "BUY" && b.summary.pnl <= -L.lossRs) reasons.push(`daily loss limit hit (P&L ${Math.round(b.summary.pnl)} <= -${L.lossRs}); new BUYs blocked`);
    }
  }
  return { ok: reasons.length === 0, reasons };
}

async function send(method, url, headers, body, f) {
  const r = await f(url, { method, headers, body: body == null ? undefined : JSON.stringify(body) });
  let j = null; try { j = await r.json(); } catch {}
  const id = j && (j.data?.orderid || j.data?.order_id || j.data?.orderId || j.orderid || null);
  const okFlag = r.ok && !(j && (j.status === false || j.status === "error"));
  return { sent: okFlag, http: r.status, orderId: id, message: j ? String(j.message || j.errors?.[0]?.message || "").slice(0, 200) : "" };
}
const log = (kind, brokerId, o, res) => console.log(JSON.stringify({ evt: "broker_order", kind, broker: brokerId, symbol: o && o.symbol, side: o && o.side, qty: o && o.qty, price: o && o.price, sent: res && res.sent, id: res && res.orderId, t: new Date().toISOString() }));

export async function place(brokerId, rawOrder, ref, env, f = fetch) {
  const v = validate(rawOrder || {}); if (v.error) return { status: 400, body: { error: v.error } };
  const o = v.order, L = limits(env);
  if (!L.live) return { status: 403, body: { error: "Orders are locked. Set BROKER_LIVE_ORDERS=1 as a Cloudflare Pages secret to unlock.", sent: false } };
  if (!o.token) return { status: 400, body: { error: "instrument token is required" } };
  const g = await check(brokerId, o, env, ref, f);
  if (!g.ok) return { status: 422, body: { error: "blocked by safety limits", reasons: g.reasons, sent: false } };
  const b = BROKERS[brokerId].build(o);
  const res = await send("POST", b.url, authHeaders(brokerId, env), b.body, f);
  log("place", brokerId, o, res);
  return { status: res.sent ? 200 : 502, body: res };
}

export async function cancel(brokerId, orderId, env, f = fetch) {
  if (!limits(env).live) return { status: 403, body: { error: "Orders are locked.", sent: false } };
  if (!/^[A-Za-z0-9_\-]{3,40}$/.test(String(orderId || ""))) return { status: 400, body: { error: "orderId is invalid" } };
  const h = authHeaders(brokerId, env), base = BASE_URL(brokerId); let res;
  if (brokerId === "angelone") res = await send("POST", base + "/order/v1/cancelOrder", h, { variety: "NORMAL", orderid: orderId }, f);
  else if (brokerId === "upstox") res = await send("DELETE", `${base}/order/cancel?order_id=${encodeURIComponent(orderId)}`, h, null, f);
  else res = await send("DELETE", `${base}/orders/regular/${encodeURIComponent(orderId)}`, h, null, f);
  log("cancel", brokerId, { symbol: orderId }, res);
  return { status: res.sent ? 200 : 502, body: res };
}

export async function modify(brokerId, orderId, rawOrder, ref, env, f = fetch) {
  const v = validate(rawOrder || {}); if (v.error) return { status: 400, body: { error: v.error } };
  const o = v.order;
  if (!limits(env).live) return { status: 403, body: { error: "Orders are locked.", sent: false } };
  if (!/^[A-Za-z0-9_\-]{3,40}$/.test(String(orderId || ""))) return { status: 400, body: { error: "orderId is invalid" } };
  const g = await check(brokerId, o, env, ref, f, { isNew: false });
  if (!g.ok) return { status: 422, body: { error: "blocked by safety limits", reasons: g.reasons, sent: false } };
  const h = authHeaders(brokerId, env), base = BASE_URL(brokerId); let res;
  if (brokerId === "angelone") res = await send("POST", base + "/order/v1/modifyOrder", h, { variety: "NORMAL", orderid: orderId, ordertype: o.orderType === "STOP_LOSS" ? "STOPLOSS_LIMIT" : o.orderType, producttype: o.product === "INTRADAY" ? "INTRADAY" : "CARRYFORWARD", duration: "DAY", price: String(o.price), quantity: String(o.qty), tradingsymbol: o.symbol, symboltoken: o.token, exchange: o.exchange }, f);
  else if (brokerId === "upstox") res = await send("PUT", base + "/order/modify", h, { order_id: orderId, quantity: o.qty, validity: "DAY", price: o.price, order_type: o.orderType === "STOP_LOSS" ? "SL" : o.orderType, disclosed_quantity: 0, trigger_price: o.trigger ?? 0 }, f);
  else res = await send("PUT", `${base}/orders/regular/${encodeURIComponent(orderId)}`, h, BROKERS.mstock.build(o).body, f);
  log("modify", brokerId, o, res);
  return { status: res.sent ? 200 : 502, body: res };
}

// Angel One only: look up tradingsymbol + symboltoken (public searchScrip API). Other brokers: paste the token.
export async function resolve(brokerId, exchange, text, env, f = fetch) {
  if (brokerId !== "angelone") return { status: 400, body: { error: "automatic token lookup is only built for Angel One; paste the instrument token for this broker" } };
  if (!/^[A-Za-z0-9&\-\s]{2,40}$/.test(text || "")) return { status: 400, body: { error: "search text is invalid" } };
  try {
    const r = await f(BASE_URL("angelone") + "/order/v1/searchScrip", { method: "POST", headers: authHeaders("angelone", env), body: JSON.stringify({ exchange: exchange || "NFO", searchscrip: text }) });
    const j = await r.json().catch(() => null);
    const rows = ((j && j.data) || []).slice(0, 12).map((x) => ({ symbol: x.tradingsymbol, token: x.symboltoken, exchange: x.exchange }));
    return { status: r.ok ? 200 : 502, body: { results: rows } };
  } catch { return { status: 502, body: { error: "could not reach broker" } }; }
}
