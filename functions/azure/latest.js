// Cloudflare Pages Function: serves the Azure VM's published alerts/trades (state repo, branch `azure`, azure/latest.json) to the app's VM tab.
// The site is behind Cloudflare Access. Needs a Pages environment secret AZURE_READ_TOKEN (read-only access to the state repo).
export async function onRequestGet({ env }) {
  if (!env.AZURE_READ_TOKEN) return new Response(JSON.stringify({ error: "AZURE_READ_TOKEN is not set" }), { status: 503, headers: { "content-type": "application/json" } });
  const repo = env.STATE_REPO || "kothasanketh93-afk/options-scanner-state";
  const r = await fetch(`https://api.github.com/repos/${repo}/contents/azure/latest.json?ref=azure`, {
    headers: { Authorization: `Bearer ${env.AZURE_READ_TOKEN}`, Accept: "application/vnd.github.raw", "User-Agent": "options-scanner-app" },
  });
  if (!r.ok) return new Response(JSON.stringify({ error: "not published yet", status: r.status }), { status: r.status === 404 ? 404 : 502, headers: { "content-type": "application/json" } });
  return new Response(r.body, { headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
}
