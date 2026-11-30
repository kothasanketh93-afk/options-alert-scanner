// READ-ONLY broker book: orders, trades and positions from Angel One, Upstox and mStock, normalised to one shape.
// Only GET requests to the brokers. No order is created, changed or cancelled anywhere in this file.
// Broker field names come from their public docs; positions for mStock are the least certain, so every field is read defensively.
const pick = (o, ...k) => { for (const x of k) if (o && o[x] != null && o[x] !== "") return o[x]; return null; };
const num = (v) => { const n = parseFloat(v); return Number.isFinite(n) ? n : null; };
const st = (s) => {
  const x = String(s || "").toLowerCase();
  if (/complete|traded|filled/.test(x)) return "COMPLETE";
  if (/reject/.test(x)) return "REJECTED";
  if (/cancel/.test(x)) return "CANCELLED";
  if (/open|pending|trigger|put|validation|after market|amo|modif/.test(x)) return "OPEN";
  return x ? x.toUpperCase() : "—";
};
const side = (s) => { const x = String(s || "").toUpperCase(); return x.startsWith("B") ? "BUY" : x.startsWith("S") ? "SELL" : x || "—"; };
const list = (j) => (Array.isArray(j) ? j : Array.isArray(j && j.data) ? j.data : []);

const mapOrder = (o) => ({
  id: String(pick(o, "orderid", "order_id", "norenordno") ?? ""), time: pick(o, "updatetime", "order_timestamp", "exchange_timestamp", "ordertime", "exchtime"),
  symbol: pick(o, "tradingsymbol", "trading_symbol", "symbol", "tsym"), exchange: pick(o, "exchange", "exch"), token: pick(o, "symboltoken", "instrument_token", "symbolToken"),
  side: side(pick(o, "transactiontype", "transaction_type", "trantype", "buysell")), qty: num(pick(o, "quantity", "qty", "orderqty")),
  filled: num(pick(o, "filledshares", "filled_quantity", "fillshares", "tradedqty")), price: num(pick(o, "price", "prc")),
  avg: num(pick(o, "averageprice", "average_price", "avgprc")), type: pick(o, "ordertype", "order_type", "prctyp"), product: pick(o, "producttype", "product", "prd"),
  status: st(pick(o, "orderstatus", "status", "stat")), text: pick(o, "text", "status_message", "rejreason", "message"),
});
const mapTrade = (o) => ({
  id: String(pick(o, "fillid", "trade_id", "tradeid", "orderid", "order_id") ?? ""), time: pick(o, "filltime", "trade_timestamp", "exchange_timestamp", "updatetime"),
  symbol: pick(o, "tradingsymbol", "trading_symbol", "symbol"), exchange: pick(o, "exchange"), side: side(pick(o, "transactiontype", "transaction_type")),
  qty: num(pick(o, "fillsize", "quantity", "qty", "tradedqty")), price: num(pick(o, "fillprice", "price", "average_price", "avgprice")), product: pick(o, "producttype", "product"),
});
const mapPos = (o) => {
  const qty = num(pick(o, "netqty", "quantity", "net_qty", "netquantity")) ?? 0;
  const avg = num(pick(o, "avgnetprice", "average_price", "avg_price", "netavgprice", "buyavgprice"));
  const ltp = num(pick(o, "ltp", "last_price", "lastprice"));
  let pnl = num(pick(o, "pnl", "m2m", "mtm", "unrealised"));
  const realised = num(pick(o, "realised", "realized", "realisedpnl"));
  if (pnl == null && realised != null) pnl = realised;
  return { symbol: pick(o, "tradingsymbol", "trading_symbol", "symbol"), exchange: pick(o, "exchange"), product: pick(o, "producttype", "product"), qty, avg, ltp, pnl, realised };
};

const BASES = {
  angelone: {
    base: "https://apiconnect.angelbroking.com/rest/secure/angelbroking",
    paths: { orders: "/order/v1/getOrderBook", trades: "/order/v1/getTradeBook", positions: "/order/v1/getPosition" },
    headers: (env) => ({ Authorization: `Bearer ${env.ANGEL_ACCESS_TOKEN}`, "X-PrivateKey": env.ANGEL_API_KEY, "X-UserType": "USER", "X-SourceID": "WEB", "X-ClientLocalIP": "127.0.0.1", "X-ClientPublicIP": "127.0.0.1", "X-MACAddress": "00:00:00:00:00:00", Accept: "application/json", "Content-Type": "application/json" }),
  },
  upstox: {
    base: "https://api.upstox.com/v2",
    paths: { orders: "/order/retrieve-all", trades: "/order/trades/get-trades-for-day", positions: "/portfolio/short-term-positions" },
    headers: (env) => ({ Authorization: `Bearer ${env.UPSTOX_ACCESS_TOKEN}`, Accept: "application/json" }),
  },
  mstock: {
    base: "https://api.mstock.trade/openapi/typeb",
    paths: { orders: "/orders", trades: "/trades", positions: "/portfolio/positions" },
    headers: (env) => ({ "X-Mirae-Version": "1", Authorization: `Bearer ${env.MSTOCK_ACCESS_TOKEN}`, "X-PrivateKey": env.MSTOCK_API_KEY, "Content-Type": "application/json" }),
  },
};

async function get(url, headers, f) {
  try {
    const r = await f(url, { method: "GET", headers });
    let j = null; try { j = await r.json(); } catch {}
    if (r.status === 401 || r.status === 403) return { ok: false, error: "token expired or rejected (renew the access token)" };
    if (!r.ok) return { ok: false, error: `broker returned HTTP ${r.status}` };
    if (j && (j.status === false || j.status === "error")) return { ok: false, error: String(j.message || j.errors?.[0]?.message || "broker error").slice(0, 160) };
    return { ok: true, rows: list(j) };
  } catch (e) { return { ok: false, error: "could not reach broker" }; }
}

export async function readBook(id, env, f = fetch) {
  const b = BASES[id]; if (!b) return { error: "unknown broker" };
  const h = b.headers(env);
  const [o, t, p] = await Promise.all([get(b.base + b.paths.orders, h, f), get(b.base + b.paths.trades, h, f), get(b.base + b.paths.positions, h, f)]);
  const errs = []; if (!o.ok) errs.push("orders: " + o.error); if (!t.ok) errs.push("trades: " + t.error); if (!p.ok) errs.push("positions: " + p.error);
  const positions = (p.rows || []).map(mapPos);
  return {
    broker: id, orders: (o.rows || []).map(mapOrder), trades: (t.rows || []).map(mapTrade), positions, errors: errs,
    summary: { open_positions: positions.filter((x) => x.qty).length, pnl: positions.reduce((a, x) => a + (x.pnl || 0), 0) },
  };
}
export const authHeaders = (id, env) => BASES[id].headers(env);
export const BASE_URL = (id) => BASES[id].base;
export const __test = { mapOrder, mapPos, st };
