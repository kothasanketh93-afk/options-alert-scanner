// GET /broker/status : which brokers have secrets configured, and whether live orders are unlocked. Never returns a secret value.
import { status, json } from "../_lib/broker.js";
import { limits } from "../_lib/trade.js";
export async function onRequestGet({ env }) {
  const L = limits(env);
  return json({ liveOrders: L.live, limits: { maxQty: L.maxQty, maxOrders: L.maxOrders, lossRs: L.lossRs, devPct: L.devPct, allowMarket: L.allowMarket }, brokers: status(env) });
}
