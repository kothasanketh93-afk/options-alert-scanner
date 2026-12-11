// Cloudflare Pages Function for the LKX Info tab watchlist (GET /api/watchlist, POST /api/watchlist).
// The site sits behind Cloudflare Access, which puts the signed-in e-mail in Cf-Access-Authenticated-User-Email.
// Lists live in the private R2 bucket (binding DATA) as info/watchlist.json = { lists: { "<email>": ["TCS", ...] } }.
// The info_events workflow reads that file to highlight watchlist companies in the evening push. Not scanner data.
const KEY = "info/watchlist.json";
const MAX_SYMBOLS = 50, MAX_EMAILS = 20;
const SYM = /^[A-Z0-9][A-Z0-9&\-]{0,19}$/;
const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json", "cache-control": "no-store" } });

async function load(env) {
  const cur = await env.DATA.get(KEY);
  if (!cur) return { lists: {} };
  try { const d = await cur.json(); return d && d.lists ? d : { lists: {} }; } catch { return { lists: {} }; }
}
const who = (request) => (request.headers.get("Cf-Access-Authenticated-User-Email") || "").toLowerCase();

export async function onRequestGet({ request, env }) {
  const email = who(request);
  if (!email) return json({ error: "not signed in" }, 401);
  if (!env.DATA) return json({ error: "R2 binding DATA missing" }, 503);
  const doc = await load(env);
  return json({ symbols: doc.lists[email] || [] });
}

export async function onRequestPost({ request, env }) {
  const email = who(request);
  if (!email) return json({ error: "not signed in" }, 401);
  const origin = request.headers.get("Origin");
  if (origin && new URL(origin).host !== new URL(request.url).host) return json({ error: "bad origin" }, 403);
  if (!env.DATA) return json({ error: "R2 binding DATA missing" }, 503);
  let body;
  try { body = await request.json(); } catch { return json({ error: "bad json" }, 400); }
  let symbols = body && body.symbols;
  if (!Array.isArray(symbols) || symbols.length > MAX_SYMBOLS) return json({ error: "bad symbols" }, 400);
  symbols = [...new Set(symbols.map((s) => String(s).trim().toUpperCase()))];
  if (!symbols.every((s) => SYM.test(s))) return json({ error: "bad symbol" }, 400);
  const doc = await load(env);
  if (!doc.lists[email] && Object.keys(doc.lists).length >= MAX_EMAILS) return json({ error: "too many users" }, 429);
  doc.lists[email] = symbols;
  await env.DATA.put(KEY, JSON.stringify(doc), { httpMetadata: { contentType: "application/json" } });
  return json({ ok: true, symbols });
}
