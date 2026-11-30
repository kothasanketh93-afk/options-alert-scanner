// POST /broker/place : intentionally disabled. Real order placement is not built; this returns 403 always.
import { json } from "../_lib/broker.js";
export async function onRequestPost() {
  return json({ error: "Live order placement is disabled. This app is paper only until the owner approves and the code is built.", sent: false }, 403);
}
