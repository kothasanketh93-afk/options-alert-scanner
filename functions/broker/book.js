// GET /broker/book?broker=angelone|upstox|mstock|all : READ-ONLY orders, trades and positions. Secrets stay on the server.
import { BROKERS, status, json } from "../_lib/broker.js";
import { readBook } from "../_lib/book.js";
export async function onRequestGet({ request, env }) {
  const want = new URL(request.url).searchParams.get("broker") || "all";
  const ready = status(env).filter((b) => b.configured).map((b) => b.id);
  const ids = want === "all" ? ready : [want];
  if (want !== "all" && !BROKERS[want]) return json({ error: "unknown broker" }, 400);
  if (!ids.length) return json({ brokers: [], note: "No broker keys are set yet", updated: new Date().toISOString() });
  if (want !== "all" && !ready.includes(want)) return json({ error: "broker keys are not set" }, 400);
  const books = await Promise.all(ids.map((id) => readBook(id, env)));
  return json({ brokers: books, updated: new Date().toISOString() });
}
