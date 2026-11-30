// GET /broker/status : which brokers have their secrets configured. Never returns a secret value. Live orders are always off here.
import { status, json } from "../_lib/broker.js";
export async function onRequestGet({ env }) {
  return json({ liveOrders: false, note: "Paper foundation: no order is ever sent to a broker.", brokers: status(env) });
}
