/**
 * GET /api/account/stock-news — news about the stocks a member follows
 * (Dec 25 2026). Nerra has no licence for share prices, so this replaced
 * the live quotes of /api/markets.
 *
 * The morning builder (engine/stock_news.py) writes one record per followed
 * company to the personal bucket: stories from Nerra's shows, the company's
 * SEC filings and headlines found through GDELT. This route reads the
 * member's own list from their account and returns the days their choice
 * (daily, weekly, monthly) covers. It asks no outside service. A company
 * with no record yet comes back `pending`, never as "no news".
 */

import { corsHeaders } from "./cors";
import type { Env } from "./types";
import { cleanTickers, loadMember, mayUseRecord, sessionFromCookie } from "./personal";

/** A member-chosen symbol (also used by personal.ts cleanTickers). Mirrors
 *  engine.personal_edition.TICKER_RE — drift-guarded. */
export const MEMBER_SYMBOL_RE = /^\^?[A-Z0-9][A-Z0-9.\-]{0,9}(=[XF])?$/;

/** Mirrors engine.stock_news.WINDOW_DAYS — drift-guarded. */
export const WINDOW_DAYS = { daily: 2, weekly: 7, monthly: 31 } as const;
/** Mirrors engine.stock_news.STORE_PREFIX — drift-guarded. */
export const STORE_PREFIX = "stock-news/v1";
/** Mirrors engine.personal_edition.DEFAULT_TICKERS. */
const DEFAULT_TICKERS = ["TSLA", "SPCX"];
const ITEMS_PER_STOCK = 6;
const KINDS = ["nerra", "filing", "news"];

export interface StockItem {
  title: string;
  source: string;
  url: string;
  date: string;
  kind: string;
  show?: string;
}

/** Mirrors engine.stock_news.store_key. */
export function storeKey(symbol: string): string {
  return `${STORE_PREFIX}/${symbol.toUpperCase().replace(/[^A-Z0-9.-]/g, "_")}.json`;
}

/** The record's items inside the window, re-checked: the page links them. */
export function windowItems(raw: unknown, days: number, now = new Date()): StockItem[] {
  // One more day than the builder's window: the record is dated in New York
  // and may be up to a day old when the page reads it.
  const first = new Date(now.getTime() - days * 86400_000).toISOString().slice(0, 10);
  const out: StockItem[] = [];
  for (const it of Array.isArray(raw) ? raw : []) {
    const date = String(it?.date ?? "");
    const url = String(it?.url ?? "");
    if (!/^\d{4}-\d\d-\d\d$/.test(date) || date < first) continue;
    if (!/^https?:\/\//.test(url) || !KINDS.includes(it?.kind) || !it?.title) continue;
    out.push({
      title: String(it.title), source: String(it.source ?? ""), url, date, kind: it.kind,
      ...(it.show ? { show: String(it.show) } : {}),
    });
    if (out.length >= ITEMS_PER_STOCK) break;
  }
  return out;
}

/** False when a source that covers the company has not answered for three
 *  days: an empty list is then a gap, not "nothing new". */
export function everySourceAnswered(rec: any, now = new Date()): boolean {
  const since = new Date(now.getTime() - 3 * 86400_000).toISOString();
  return ["nerra", "news", ...(rec?.files_with_sec ? ["filings"] : [])]
    .every((k) => String(rec?.checked?.[k] ?? "") >= since);
}

function answer(request: Request, status: number, body: unknown, cache: string): Response {
  const headers = new Headers(corsHeaders(request));
  headers.set("Content-Type", "application/json; charset=utf-8");
  headers.set("Cache-Control", cache);
  return new Response(JSON.stringify(body), { status, headers });
}

export async function handleStockNews(request: Request, env: Env): Promise<Response> {
  const sess = await sessionFromCookie(request, env);
  if (!sess) return answer(request, 401, { ok: false, error: "auth required" }, "no-store");
  const member = env.RATE_LIMIT_KV ? await loadMember(env, sess.email) : null;
  if (!mayUseRecord(sess, member)) {
    return answer(request, 403, { ok: false, error: "verify first" }, "no-store");
  }
  // The builder follows members' stocks only, so a free account is told so
  // rather than shown an empty list.
  if (member?.status !== "active") {
    return answer(request, 200, { ok: true, member: false, stocks: [] }, "no-store");
  }
  const every = member.stock_news ?? "daily";
  const chosen = cleanTickers(member.tickers);
  const symbols = chosen.length ? chosen : DEFAULT_TICKERS;
  const stocks = await Promise.all(symbols.map(async (symbol) => {
    let rec: any = null;
    try {
      const obj = await env.PERSONAL_BUCKET?.get(storeKey(symbol));
      rec = obj ? JSON.parse(await obj.text()) : null;
    } catch (e) {
      console.warn("stock news: record unreadable", (e as Error).message);
    }
    if (rec?.symbol !== symbol) return { symbol, name: "", pending: true, known: true, items: [] };
    return {
      symbol, name: String(rec.name ?? ""), pending: false, known: rec.known !== false,
      complete: everySourceAnswered(rec),
      items: windowItems(rec.items, WINDOW_DAYS[every]),
    };
  }));
  return answer(request, 200,
    { ok: true, member: true, every, days: WINDOW_DAYS[every], stocks }, "no-store");
}

/** GET /api/markets, retired: an answer with no quote in it. Pages built
 *  before the change and app builds up to 19 read `quotes` and show none. */
export function handleRetiredMarkets(request: Request): Response {
  return answer(request, 200, {
    ok: true, retired: true, fetched_at: new Date().toISOString(), stale: false,
    quotes: [], unknown: [],
  }, "public, max-age=3600");
}
