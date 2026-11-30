// Broker adapter FOUNDATION (paper only). Nothing here sends an order to any broker.
// Each adapter can (1) say whether its secrets are configured and (2) turn a generic order into the request it WOULD send.
// Secrets are Cloudflare Pages environment secrets that the owner types into the dashboard himself; they are never returned to the browser.
// Field names are taken from each broker's public docs and must be re-checked against the live docs and a tiny real test before any live use.
export const BROKERS = {
  angelone: {
    label: "Angel One SmartAPI",
    secrets: ["ANGEL_API_KEY", "ANGEL_ACCESS_TOKEN"],
    url: "https://apiconnect.angelbroking.com/rest/secure/angelbroking/order/v1/placeOrder",
    needs: ["symboltoken"],
    build: (o, env) => ({
      method: "POST",
      url: BROKERS.angelone.url,
      headers: { Authorization: "Bearer <ANGEL_ACCESS_TOKEN>", "X-PrivateKey": "<ANGEL_API_KEY>", "Content-Type": "application/json", Accept: "application/json" },
      body: {
        variety: "NORMAL", tradingsymbol: o.symbol, symboltoken: o.token || "", transactiontype: o.side, exchange: o.exchange,
        ordertype: o.orderType, producttype: o.product === "INTRADAY" ? "INTRADAY" : "CARRYFORWARD", duration: "DAY",
        price: String(o.price ?? 0), triggerprice: String(o.trigger ?? 0), squareoff: "0", stoploss: "0", quantity: String(o.qty),
      },
    }),
  },
  upstox: {
    label: "Upstox",
    secrets: ["UPSTOX_ACCESS_TOKEN"],
    url: "https://api.upstox.com/v2/order/place",
    needs: ["instrument_token"],
    build: (o) => ({
      method: "POST",
      url: BROKERS.upstox.url,
      headers: { Authorization: "Bearer <UPSTOX_ACCESS_TOKEN>", "Content-Type": "application/json", Accept: "application/json" },
      body: {
        quantity: o.qty, product: o.product === "INTRADAY" ? "I" : "D", validity: "DAY", price: o.price ?? 0, tag: "scanner",
        instrument_token: o.token || "", order_type: o.orderType === "STOP_LOSS" ? "SL" : o.orderType, transaction_type: o.side,
        disclosed_quantity: 0, trigger_price: o.trigger ?? 0, is_amo: false,
      },
    }),
  },
  mstock: {
    label: "mStock (Type B)",
    secrets: ["MSTOCK_API_KEY", "MSTOCK_ACCESS_TOKEN"],
    url: "https://api.mstock.trade/openapi/typeb/orders/regular",
    needs: ["symboltoken"],
    build: (o) => ({
      method: "POST (docs are inconsistent; confirm)",
      url: BROKERS.mstock.url,
      headers: { "X-Mirae-Version": "1", Authorization: "Bearer <MSTOCK_ACCESS_TOKEN>", "X-PrivateKey": "<MSTOCK_API_KEY>", "Content-Type": "application/json" },
      body: {
        variety: "NORMAL", tradingsymbol: o.symbol, symboltoken: o.token || "", exchange: o.exchange, transactiontype: o.side,
        ordertype: o.orderType === "STOP_LOSS" ? "STOPLOSS_LIMIT" : o.orderType, quantity: String(o.qty), producttype: o.product,
        price: String(o.price ?? 0), triggerprice: String(o.trigger ?? 0), squareoff: "0", stoploss: "0", trailingStopLoss: "", disclosedquantity: "", duration: "DAY", ordertag: "scanner",
      },
    }),
  },
};

export const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });

export function status(env) {
  return Object.entries(BROKERS).map(([id, b]) => {
    const missing = b.secrets.filter((k) => !env[k]);
    return { id, label: b.label, configured: missing.length === 0, missing };
  });
}

// Validates a generic order. Returns { order } or { error }.
export function validate(raw) {
  const o = {
    symbol: String(raw.symbol || "").trim().toUpperCase(), exchange: String(raw.exchange || "NFO").toUpperCase(),
    side: String(raw.side || "").toUpperCase(), qty: Math.floor(Number(raw.qty)), orderType: String(raw.orderType || "LIMIT").toUpperCase(),
    product: String(raw.product || "INTRADAY").toUpperCase(), price: raw.price == null || raw.price === "" ? null : Number(raw.price),
    trigger: raw.trigger == null || raw.trigger === "" ? null : Number(raw.trigger), token: raw.token ? String(raw.token) : "",
  };
  if (!/^[A-Z0-9&\-]{2,40}$/.test(o.symbol)) return { error: "symbol is invalid" };
  if (!["NSE", "BSE", "NFO", "BFO"].includes(o.exchange)) return { error: "exchange must be NSE, BSE, NFO or BFO (MCX is not supported by these adapters yet)" };
  if (!["BUY", "SELL"].includes(o.side)) return { error: "side must be BUY or SELL" };
  if (!(o.qty > 0 && o.qty <= 100000)) return { error: "qty is invalid" };
  if (!["MARKET", "LIMIT", "STOP_LOSS"].includes(o.orderType)) return { error: "orderType must be MARKET, LIMIT or STOP_LOSS" };
  if (!["INTRADAY", "DELIVERY", "CARRYFORWARD"].includes(o.product)) return { error: "product is invalid" };
  if (o.orderType !== "MARKET" && !(o.price > 0)) return { error: "price is required for LIMIT and STOP_LOSS" };
  return { order: o };
}
