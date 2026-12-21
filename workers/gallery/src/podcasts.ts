/**
 * Nerra Personal — other podcasts a member follows (Dec 15 2026).
 *
 * A member adds podcasts from outside the network on My Nerra (paste an
 * RSS URL or an Apple Podcasts link, search, or pick from the chart). Each
 * new episode joins their private feed at the next build, before or after
 * Mira's edition, in their order. The builder (engine/personal_podcasts.py)
 * reads the feeds and lists the PUBLISHER's own audio URL: nothing is
 * copied, stored or served here.
 *
 * Routes:
 *   GET  /api/podcasts/search?q=   Apple Podcasts search (signed-in only,
 *                                  so this is never an open proxy)
 *   GET  /api/podcasts/top         Apple's US top-podcasts chart with feed URLs
 *   POST /api/podcasts/resolve     {url} -> the feed's title/art/latest
 *                                  episode, or "not a podcast feed"
 *
 * Cost: Apple's search and lookup APIs are free and keyless; every answer
 * is cached in the colo's cache (search a day, chart six hours, a resolved
 * feed an hour), so a busy page costs a handful of upstream calls a day.
 */

import { jsonResponse } from "./cors";
import { requireJsonBody } from "./handlers";
import type { Env } from "./types";

/** Mirrors engine.personal_podcasts.PODCASTS_MAX — drift-guarded. */
export const PODCASTS_MAX = 12;
/** Mirrors engine.personal_podcasts.POSITIONS — drift-guarded. */
export const PODCAST_POSITIONS = ["before", "after"] as const;
export const DEFAULT_POSITION = "after";
const URL_MAX = 500;
const TITLE_MAX = 120;
const QUERY_MAX = 80;
/** Enough of any feed for its channel title, art and first item. */
const RESOLVE_READ_BYTES = 512 * 1024;
const UA = "NerraPersonal/1.0 (+https://nerranetwork.com/join.html)";

const SEARCH_URL = "https://itunes.apple.com/search";
const LOOKUP_URL = "https://itunes.apple.com/lookup";
const CHART_URL =
  "https://rss.applemarketingtools.com/api/v2/us/podcasts/top/50/podcasts.json";
const CACHE_BASE = "https://api.nerranetwork.com/__cache/podcasts/v1/";

export interface MemberPodcast {
  url: string;
  title: string;
  image?: string;
  position: string; // one of PODCAST_POSITIONS
}

export interface PodcastHit {
  url: string;
  title: string;
  author: string;
  image: string;
  genre?: string;
}

const HOST_RE = /^[a-z0-9.-]+$/;
const PRIVATE_HOST_RE = /^(localhost|.*\.local|.*\.internal|\d+\.\d+\.\d+\.\d+|\[.*\])$/;

/** An https feed URL on a public host, or "". Same rule as
 *  engine.personal_podcasts.clean_feed_url (drift-guarded). */
export function cleanFeedUrl(value: unknown): string {
  let url = String(value ?? "").trim();
  if (!url || url.length > URL_MAX) return "";
  if (/^feed:/i.test(url)) {
    url = url.slice(5).replace(/^\/+/, "");
    if (!/^http/i.test(url)) url = "https://" + url;
  }
  if (/^http:\/\//i.test(url)) url = "https://" + url.slice(7);
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return "";
  }
  const host = parsed.hostname.toLowerCase();
  if (parsed.protocol !== "https:" || !host || !host.includes(".") ||
      !HOST_RE.test(host) || PRIVATE_HOST_RE.test(host) ||
      parsed.username || parsed.password || (parsed.port && parsed.port !== "443")) {
    return "";
  }
  return url;
}

function cleanText(value: unknown, max: number): string {
  return String(value ?? "")
    .replace(/<[^>]*>/g, " ")
    .replace(/[\u0000-\u001f\u007f]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, max);
}

function cleanImage(value: unknown): string | undefined {
  const url = String(value ?? "").trim();
  return /^https:\/\/[^\s"'<>]{4,490}$/.test(url) ? url : undefined;
}

/** The member's list as stored: https URLs, no duplicates, ≤ PODCASTS_MAX,
 *  their order, a known position. */
export function cleanPodcasts(raw: unknown): MemberPodcast[] {
  const out: MemberPodcast[] = [];
  if (!Array.isArray(raw)) return out;
  const seen = new Set<string>();
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const rec = item as Record<string, unknown>;
    const url = cleanFeedUrl(rec.url);
    if (!url || seen.has(url.toLowerCase())) continue;
    seen.add(url.toLowerCase());
    const pos = String(rec.position ?? DEFAULT_POSITION);
    const image = cleanImage(rec.image);
    out.push({
      url,
      title: cleanText(rec.title, TITLE_MAX),
      ...(image ? { image } : {}),
      position: (PODCAST_POSITIONS as readonly string[]).includes(pos) ? pos : DEFAULT_POSITION,
    });
    if (out.length >= PODCASTS_MAX) break;
  }
  return out;
}

// ---------------------------------------------------------------------------
// Apple Podcasts directory (search, chart, lookup)
// ---------------------------------------------------------------------------

function hitFromItunes(r: any): PodcastHit | null {
  const url = cleanFeedUrl(r?.feedUrl);
  if (!url) return null;
  return {
    url,
    title: cleanText(r.collectionName || r.trackName, TITLE_MAX),
    author: cleanText(r.artistName, TITLE_MAX),
    image: cleanImage(r.artworkUrl600 || r.artworkUrl100) || "",
    ...(r.primaryGenreName ? { genre: cleanText(r.primaryGenreName, 40) } : {}),
  };
}

async function cachedJson(
  key: string,
  ttlSeconds: number,
  make: () => Promise<unknown | null>,
): Promise<unknown | null> {
  const cache = (globalThis as any).caches?.default as Cache | undefined;
  const req = new Request(CACHE_BASE + key);
  if (cache) {
    const hit = await cache.match(req);
    if (hit) return hit.json();
  }
  const fresh = await make();
  if (fresh !== null && cache) {
    await cache.put(req, new Response(JSON.stringify(fresh), {
      headers: { "Content-Type": "application/json",
                 "Cache-Control": `public, max-age=${ttlSeconds}` },
    }));
  }
  return fresh;
}

async function fetchJson(url: string): Promise<any | null> {
  try {
    const resp = await fetch(url, { headers: { "User-Agent": UA, Accept: "application/json" } });
    if (!resp.ok) return null;
    return await resp.json();
  } catch {
    return null;
  }
}

export async function searchPodcasts(query: string): Promise<PodcastHit[] | null> {
  const q = cleanText(query, QUERY_MAX).toLowerCase();
  if (q.length < 2) return [];
  const body = await cachedJson(`search/${encodeURIComponent(q)}`, 86400, async () => {
    const data = await fetchJson(
      `${SEARCH_URL}?media=podcast&entity=podcast&limit=15&term=${encodeURIComponent(q)}`);
    if (!data || !Array.isArray(data.results)) return null;
    return data.results.map(hitFromItunes).filter(Boolean);
  });
  return body as PodcastHit[] | null;
}

/** Why a chart build failed: which Apple call, and its HTTP status
 *  (0 = no answer at all). Carried on the 502 so a broken chart can be
 *  told apart from the outside: until Dec 21 2026 the route said only
 *  "chart unavailable" and nothing recorded which call had refused. */
export interface ChartFailure { stage: "chart" | "lookup" | "empty"; status: number }

const CHART_LAST_GOOD_KEY = "podcasts:top:us:last-good";
/** How long a last good chart may stand in for a live one. */
export const CHART_LAST_GOOD_SECONDS = 14 * 86400;

async function fetchJsonStatus(url: string): Promise<{ data: any | null; status: number }> {
  try {
    const resp = await fetch(url, { headers: { "User-Agent": UA, Accept: "application/json" } });
    if (!resp.ok) return { data: null, status: resp.status };
    return { data: await resp.json(), status: resp.status };
  } catch {
    return { data: null, status: 0 };
  }
}

async function buildChart(): Promise<PodcastHit[] | ChartFailure> {
  const chart = await fetchJsonStatus(CHART_URL);
  if (!chart.data) return { stage: "chart", status: chart.status };
  const ids: string[] = (chart.data?.feed?.results ?? [])
    .map((r: any) => String(r?.id ?? ""))
    .filter((id: string) => /^\d{1,15}$/.test(id))
    .slice(0, 50);
  if (!ids.length) return { stage: "empty", status: chart.status };
  // The chart carries no feed URL; one lookup call returns all of them.
  const looked = await fetchJsonStatus(`${LOOKUP_URL}?entity=podcast&id=${ids.join(",")}`);
  if (!looked.data || !Array.isArray(looked.data.results)) {
    return { stage: "lookup", status: looked.status };
  }
  const byId = new Map<string, PodcastHit>();
  for (const r of looked.data.results) {
    const hit = hitFromItunes(r);
    if (hit) byId.set(String(r.collectionId ?? r.trackId), hit);
  }
  const hits = ids.map((id) => byId.get(id)).filter(Boolean) as PodcastHit[];
  return hits.length ? hits : { stage: "empty", status: looked.status };
}

/** The chart, the last good one when Apple refuses, or why there is none.
 *  `kv` is optional: without it the route behaves as before (no fallback). */
export async function topPodcastsDetailed(kv?: KVNamespace): Promise<
  { results: PodcastHit[]; stale: boolean } | { failure: ChartFailure }
> {
  let failure: ChartFailure = { stage: "chart", status: 0 };
  const body = await cachedJson("top/us", 6 * 3600, async () => {
    const built = await buildChart();
    if (!Array.isArray(built)) {
      failure = built;
      return null;
    }
    if (kv) {
      try {
        await kv.put(CHART_LAST_GOOD_KEY, JSON.stringify(built),
          { expirationTtl: CHART_LAST_GOOD_SECONDS });
      } catch {
        // The fallback copy is a convenience; the live chart still answers.
      }
    }
    return built;
  });
  if (Array.isArray(body)) return { results: body as PodcastHit[], stale: false };
  if (kv) {
    try {
      const kept = JSON.parse((await kv.get(CHART_LAST_GOOD_KEY)) || "null");
      if (Array.isArray(kept) && kept.length) return { results: kept as PodcastHit[], stale: true };
    } catch {
      // An unreadable copy is no copy.
    }
  }
  return { failure };
}

export async function topPodcasts(): Promise<PodcastHit[] | null> {
  const out = await topPodcastsDetailed();
  return "results" in out ? out.results : null;
}

/** An Apple Podcasts show page (…/id1234567890) → its feed URL. */
async function feedFromApplePage(url: string): Promise<string> {
  const m = url.match(/^https:\/\/podcasts\.apple\.com\/.*\bid(\d{3,15})/i);
  if (!m) return "";
  const data = await fetchJson(`${LOOKUP_URL}?entity=podcast&id=${m[1]}`);
  return cleanFeedUrl(data?.results?.[0]?.feedUrl);
}

// ---------------------------------------------------------------------------
// Reading one feed (resolve)
// ---------------------------------------------------------------------------

function decodeEntities(s: string): string {
  return s
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"')
    .replace(/&#39;|&apos;/g, "'").replace(/&#(\d+);/g, (_m, d) => String.fromCodePoint(Number(d)))
    .replace(/&amp;/g, "&");
}

/** What My Nerra shows for a feed: title, art, author, newest episode.
 *  null when the text is not a podcast feed (no RSS channel, no audio). */
export function summariseFeed(xml: string): {
  title: string; author: string; image: string; latest: string;
} | null {
  if (!/<rss[\s>]/i.test(xml) || !/<channel[\s>]/i.test(xml)) return null;
  if (!/<enclosure\b[^>]*\burl=/i.test(xml)) return null;
  const head = xml.split(/<item[\s>]/i)[0];
  const firstItem = xml.split(/<item[\s>]/i)[1] ?? "";
  const tag = (src: string, name: string) => {
    const m = src.match(new RegExp(`<${name}[^>]*>([\\s\\S]*?)</${name}>`, "i"));
    return m ? cleanText(decodeEntities(m[1]), TITLE_MAX) : "";
  };
  const itunesImage = head.match(/<itunes:image[^>]*\bhref=["']([^"']+)["']/i)?.[1];
  const imageUrl = head.match(/<image[^>]*>[\s\S]*?<url>([\s\S]*?)<\/url>/i)?.[1];
  return {
    title: tag(head, "title"),
    author: tag(head, "itunes:author"),
    image: cleanImage(decodeEntities(itunesImage || imageUrl || "").trim()) || "",
    latest: tag(firstItem, "title"),
  };
}

async function readHead(resp: Response, max: number): Promise<string> {
  const reader = resp.body?.getReader();
  if (!reader) return "";
  const chunks: Uint8Array[] = [];
  let size = 0;
  while (size < max) {
    const { done, value } = await reader.read();
    if (done || !value) break;
    chunks.push(value);
    size += value.byteLength;
  }
  try { await reader.cancel(); } catch { /* already closed */ }
  const all = new Uint8Array(Math.min(size, max));
  let off = 0;
  for (const c of chunks) {
    const take = Math.min(c.byteLength, all.length - off);
    all.set(c.subarray(0, take), off);
    off += take;
    if (off >= all.length) break;
  }
  return new TextDecoder("utf-8").decode(all);
}

export async function resolvePodcast(input: string): Promise<
  { ok: true; podcast: MemberPodcast & { author: string; latest: string } } |
  { ok: false; error: string }
> {
  let url = cleanFeedUrl(input);
  if (!url) return { ok: false, error: "bad_url" };
  if (/^https:\/\/podcasts\.apple\.com\//i.test(url)) {
    url = await feedFromApplePage(url);
    if (!url) return { ok: false, error: "not_found" };
  }
  const body = await cachedJson(`resolve/${encodeURIComponent(url)}`, 3600, async () => {
    let resp: Response;
    try {
      resp = await fetch(url, {
        headers: { "User-Agent": UA, Accept: "application/rss+xml, application/xml;q=0.9, */*;q=0.5" },
        redirect: "follow",
      });
    } catch {
      return { error: "unreachable" };
    }
    if (!resp.ok) return { error: "unreachable" };
    // A redirect lands the stored URL on the feed's real home.
    const finalUrl = cleanFeedUrl(resp.url) || url;
    const summary = summariseFeed(await readHead(resp, RESOLVE_READ_BYTES));
    if (!summary) return { error: "not_a_podcast" };
    return { url: finalUrl, ...summary };
  }) as any;
  if (!body || body.error) return { ok: false, error: body?.error || "unreachable" };
  return {
    ok: true,
    podcast: {
      url: body.url,
      title: body.title || new URL(body.url).hostname,
      ...(body.image ? { image: body.image } : {}),
      position: DEFAULT_POSITION,
      author: body.author || "",
      latest: body.latest || "",
    },
  };
}

// ---------------------------------------------------------------------------
// Handlers (session check passed in, so this module needs no cookie code)
// ---------------------------------------------------------------------------

type SignedIn = (request: Request, env: Env) => Promise<boolean>;

export async function handlePodcastSearch(
  request: Request, env: Env, signedIn: SignedIn,
): Promise<Response> {
  if (!(await signedIn(request, env))) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const q = new URL(request.url).searchParams.get("q") || "";
  const results = await searchPodcasts(q);
  if (results === null) {
    return jsonResponse(request, 502, { ok: false, error: "search unavailable" });
  }
  return jsonResponse(request, 200, { ok: true, results });
}

export async function handlePodcastTop(request: Request, env?: Env): Promise<Response> {
  const out = await topPodcastsDetailed(env?.RATE_LIMIT_KV);
  if ("failure" in out) {
    console.warn(`podcast chart unavailable: ${out.failure.stage} ${out.failure.status}`);
    return jsonResponse(request, 502, {
      ok: false, error: "chart unavailable",
      stage: out.failure.stage, status: out.failure.status,
    });
  }
  return jsonResponse(request, 200, {
    ok: true, results: out.results, ...(out.stale ? { stale: true } : {}),
  });
}

export async function handlePodcastResolve(
  request: Request, env: Env, signedIn: SignedIn,
): Promise<Response> {
  if (!(await signedIn(request, env))) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const notJson = requireJsonBody(request);
  if (notJson) return notJson;
  let body: any;
  try {
    body = await request.json();
  } catch {
    return jsonResponse(request, 400, { ok: false, error: "invalid json" });
  }
  const out = await resolvePodcast(String(body?.url ?? ""));
  return jsonResponse(request, out.ok ? 200 : 422, out);
}
