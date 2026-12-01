// POST /broker/preview : DRY RUN. Runs every safety check and shows the request that would be sent. Sends nothing to any broker order endpoint.
import { BROKERS, validate, json, fromApp } from "../_lib/broker.js";
import { check, limits } from "../_lib/trade.js";
export async function onRequestPost({ request, env }) {
  if (!fromApp(request)) return json({ error: "forbidden" }, 403);
  let b; try { b = await request.json(); } catch { return json({ error: "invalid JSON" }, 400); }
  const br = BROKERS[b.broker];
  if (!br) return json({ error: "unknown broker" }, 400);
  const v = validate(b.order || {});
  if (v.error) return json({ error: v.error }, 400);
  const configured = br.secrets.every((k) => env[k]);
  const warnings = [];
  if (!v.order.token) warnings.push("instrument token is missing (required to send)");
  let g = { ok: true, reasons: [] };
  if (configured) g = await check(b.broker, v.order, env, Number(b.ref) || 0);
  else warnings.push("broker keys are not set, so limits that read your broker book were not checked");
  const L = limits(env);
  return json({ broker: b.broker, sent: false, locked: !L.live, canSend: L.live && configured && g.ok && !!v.order.token, blocked: g.reasons, warnings, request: br.build(v.order) });
}
