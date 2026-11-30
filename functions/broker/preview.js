// POST /broker/preview : shows the request that WOULD be sent to a broker. Sends nothing anywhere. Secrets are shown as <PLACEHOLDERS>.
import { BROKERS, validate, json } from "../_lib/broker.js";
export async function onRequestPost({ request }) {
  let b; try { b = await request.json(); } catch { return json({ error: "invalid JSON" }, 400); }
  const br = BROKERS[b.broker];
  if (!br) return json({ error: "unknown broker" }, 400);
  const v = validate(b.order || {});
  if (v.error) return json({ error: v.error }, 400);
  const missingIds = br.needs.filter(() => !v.order.token);
  return json({ broker: b.broker, sent: false, warnings: [...(missingIds.length ? [`${br.needs[0]} is needed for a real order (instrument master lookup is not built yet)`] : []), "Verify field names against the broker's live docs before any live use"], request: br.build(v.order) });
}
