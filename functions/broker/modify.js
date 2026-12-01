// POST /broker/modify : change price/quantity of an open order. Locked unless BROKER_LIVE_ORDERS=1 (see _lib/trade.js).
import { modify as run } from "../_lib/trade.js";
import { BROKERS, json, fromApp } from "../_lib/broker.js";
export async function onRequestPost({ request, env }) {
  if (!fromApp(request)) return json({ error: "forbidden" }, 403);
  let b; try { b = await request.json(); } catch { return json({ error: "invalid JSON" }, 400); }
  if (!BROKERS[b.broker]) return json({ error: "unknown broker" }, 400);
  if (b.confirm !== true && "modify" !== "resolve") return json({ error: "confirm must be true" }, 400);
  const r = await run(b.broker, b.orderId, b.order, Number(b.ref) || 0, env);
  return json(r.body, r.status);
}
