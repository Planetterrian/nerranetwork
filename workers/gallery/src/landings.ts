/**
 * First-party landing and signup counts by campaign (Dec 8 2026).
 *
 * Why: the Nerra Daily ask went into every podcast note, YouTube
 * description and pinned comment on Dec 1, and a week later
 * api/funnel.json showed 0 GA4 sessions on any `-email` campaign. GA4 runs
 * in Consent Mode: a visitor who has not pressed "Accept" (every first-time
 * visitor arriving from a YouTube description, the exact person the ask is
 * for) sends only cookieless pings, which never become a session in the
 * reports. So "0 clicks" could not be told apart from "unmeasured", and the
 * Dec 15 read of the experiment would have been blind.
 *
 * What: the site sends ONE beacon per tab, on the visitor's first tap,
 * click, key press or turn of the wheel (never on load, and since Dec 23
 * 2026 never on a scroll alone: see handleLanding), when a page is opened
 * from one of
 * our own tagged links (an `nn-...` campaign or a cross-brand `<x>_x_<y>`
 * campaign), or from a spoken address typed in by hand (an extensionless
 * path such as /nerra-daily, which no link on the site uses). The Worker
 * adds 1 to a day counter for that key. A brand-new subscriber adds 1 to a
 * second counter under the key of their first touch.
 *
 * What it keeps: integers under keys made only of a date and a campaign id
 * (which names a show, an episode and a surface, never a person). No
 * cookie, no IP, no user agent, no email, no identifier of any kind.
 *
 * Read with GET /api/land-counts (counts-only bearer token, the same one
 * the show-demand route accepts). KV read-modify-write is not atomic; at
 * tens a day a lost increment is acceptable and the counts are a floor.
 */

import { jsonResponse } from "./cors";
import { countsKeyEquals, utcDateString } from "./handlers";
import type { Env } from "./types";

// Dec 17 2026: counts moved from "land:" to "landt:" when a landing became
// "arrived AND touched the page". Dec 23 2026: moved again, to "landh:",
// when a scroll stopped counting as a touch (see handleLanding). The two old
// prefixes hold an automated visitor opening every new link, and are never
// read.
export const LAND_PREFIX = "landh:";
export const SIGNUP_PREFIX = "landsub:";

const DEFAULT_DAYS = 28;
const MAX_DAYS = 90;
const MAX_BODY_BYTES = 600;

// engine/funnel.py _CAMPAIGN_RE (nn-<show>-<channel>-<kind>-ep<N>[-<variant>])
// and the cross-brand shape from the Planetterrian attribution convention v1.
const NN_CAMPAIGN_RE = /^nn-[a-z0-9_]+-[a-z0-9_]+-[a-z0-9_]+-ep\d{1,5}(?:-[a-z0-9_]+)?$/;
const CROSS_CAMPAIGN_RE = /^[a-z0-9]+_x_[a-z0-9]+(?:_[a-z0-9_]+)?$/;
const CONTENT_RE = /^[a-z0-9_]{1,32}$/;

// Addresses the shows SAY on air (engine/network_promo.py NETWORK_SURFACES
// and the Personal plug). Links on the site always carry ".html", so an
// extensionless landing with no referrer is someone who typed what they
// heard. Keep in step with assets/js/footer-subscribe.js SPOKEN_PATHS.
export const SPOKEN_PATHS = new Set<string>([
  "/nerra-daily", "/join", "/gallery", "/topics", "/mira", "/start-here",
  "/data", "/thedppod", "/age-of-ai-apply",
]);

/**
 * The counter key for one landing, or "" when the landing is not ours to
 * count. `campaign~content` for a tagged link (content is the placement:
 * description, comment, shownotes...), `spoken:<path>` for a typed address.
 */
export function landingKey(raw: unknown): string {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return "";
  const r = raw as Record<string, unknown>;
  const s = (k: string): string =>
    typeof r[k] === "string" ? (r[k] as string).trim().toLowerCase() : "";
  const campaign = s("campaign").slice(0, 120);
  if (campaign && (NN_CAMPAIGN_RE.test(campaign) || CROSS_CAMPAIGN_RE.test(campaign))) {
    const content = s("content");
    return CONTENT_RE.test(content) ? `${campaign}~${content}` : campaign;
  }
  if (campaign) return "";
  const path = s("spoken");
  if (path && SPOKEN_PATHS.has(path.replace(/\/+$/, ""))) {
    return `spoken:${path.replace(/\/+$/, "")}`;
  }
  return "";
}

/**
 * The key a NEW subscriber is counted under, from their cleaned first
 * touch (handlers.sanitizeFirstTouch output). "" when it was untagged and
 * not a spoken address: those stay in Buttondown's own first-touch
 * metadata and are not double counted here.
 */
export function signupKey(firstTouch: Record<string, string>): string {
  const campaign = firstTouch.first_touch_campaign ?? "";
  if (campaign) {
    return landingKey({ campaign, content: firstTouch.first_touch_content ?? "" });
  }
  const landing = (firstTouch.first_touch_landing ?? "").toLowerCase();
  if (!firstTouch.first_touch_referrer && SPOKEN_PATHS.has(landing.replace(/\/+$/, ""))) {
    return `spoken:${landing.replace(/\/+$/, "")}`;
  }
  return "";
}

/** The namespace the counters live in: their own when bound, else the
 *  shared prefix-separated one (types.ts lists its prefixes). */
export function countsKv(env: Env): KVNamespace | undefined {
  return env.SUB_COUNTS ?? env.RATE_LIMIT_KV;
}

export async function bump(kv: KVNamespace, prefix: string, day: string,
                           key: string): Promise<void> {
  const k = `${prefix}${day}:${key}`;
  const raw = await kv.get(k);
  const prev = raw ? parseInt(raw, 10) : 0;
  const next = Number.isFinite(prev) && prev >= 0 ? prev + 1 : 1;
  // A year is long enough for any readout; the counters clear themselves.
  await kv.put(k, String(next), { expirationTtl: 400 * 24 * 3600 });
}

// Only our own pages may count a landing. sendBeacon sends Origin on a
// cross-site POST; a request with none (curl) is refused too.
const LANDING_ORIGINS = new Set<string>([
  "https://nerranetwork.com",
  "https://www.nerranetwork.com",
]);

/** POST /api/land — always 204 (a beacon reads no answer). */
export async function handleLanding(
  request: Request,
  env: Env,
  ctx?: ExecutionContext,
): Promise<Response> {
  const done = new Response(null, { status: 204 });
  const origin = request.headers.get("Origin") ?? "";
  if (!LANDING_ORIGINS.has(origin)) return done;
  const kv = countsKv(env);
  if (!kv) return done;
  let text = "";
  try {
    text = await request.text();
  } catch {
    return done;
  }
  if (!text || text.length > MAX_BODY_BYTES) return done;
  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    return done;
  }
  // Only a beacon sent after a hand touched the page counts (a tap, a
  // click, a key, the wheel). Dec 16 2026, the counter's first day:
  // something that runs JavaScript opened all 69 links published that day
  // once or twice each, 125 "landings" on a site with about four real visits
  // a day. Dec 17: a landing became "touched the page" (touch: 1), with
  // scroll as one of the touches. It changed nothing, 33 to 46 a day for a
  // week, because our own links end in an anchor
  // (#show-nerra_daily-hero-newsletter) and the browser's jump to it fires a
  // scroll event on load. Read from this Worker's request logs on Dec 23:
  // 347 beacons in seven days, all but one between 09:00 and 12:00 UTC (when
  // the shows publish), in pairs a second apart from two addresses in one
  // country that changes daily, four in five within half a second of the
  // page's first request. A beacon with touch: 1 and no hand: 1 is that
  // visitor, or a cached copy of the page script, and is ignored.
  if ((body as Record<string, unknown> | null)?.hand !== 1) return done;
  const key = landingKey(body);
  if (!key) return done;
  const p = bump(kv, LAND_PREFIX, utcDateString(), key).catch((e) => {
    console.warn("land: count failed", (e as Error).message);
  });
  if (ctx) ctx.waitUntil(p);
  else await p;
  return done;
}

/** Count a brand-new subscriber under their first touch (never throws). */
export async function countSignup(env: Env, firstTouch: Record<string, string>): Promise<void> {
  const kv = countsKv(env);
  const key = signupKey(firstTouch);
  if (!kv || !key) return;
  try {
    await bump(kv, SIGNUP_PREFIX, utcDateString(), key);
  } catch (e) {
    console.warn("land: signup count failed", (e as Error).message);
  }
}

async function readPrefix(kv: KVNamespace, prefix: string): Promise<Record<string, number>> {
  const out: Record<string, number> = {};
  let cursor: string | undefined;
  do {
    const page = await kv.list({ prefix, cursor });
    for (const k of page.keys) {
      const raw = await kv.get(k.name);
      const n = raw ? parseInt(raw, 10) : 0;
      if (!Number.isFinite(n) || n <= 0) continue;
      const key = k.name.slice(prefix.length);
      out[key] = (out[key] ?? 0) + n;
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return out;
}

function authorised(request: Request, env: Env): boolean {
  const auth = request.headers.get("Authorization") ?? "";
  const bearers = [env.PERSONAL_DEMAND_TOKEN, env.PERSONAL_ADMIN_TOKEN]
    .filter((t): t is string => !!t)
    .map((t) => `Bearer ${t}`);
  if (bearers.some((b) => countsKeyEquals(auth, b))) return true;
  const key = request.headers.get("x-counts-key") ?? "";
  return !!env.COUNTS_KEY && countsKeyEquals(key, env.COUNTS_KEY);
}

/**
 * GET /api/land-counts?days=28 — per-day landings and new signups by key.
 * Body: { ok, days, since, landings: {date: {key: n}}, signups: {...} }.
 * Integers and campaign ids only.
 */
export async function handleLandingCounts(request: Request, env: Env): Promise<Response> {
  const noStore = { "Cache-Control": "no-store" };
  if (!authorised(request, env)) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" }, noStore);
  }
  const kv = countsKv(env);
  if (!kv) {
    return jsonResponse(request, 503, { ok: false, error: "not configured" }, noStore);
  }
  const url = new URL(request.url);
  let days = DEFAULT_DAYS;
  const raw = url.searchParams.get("days");
  if (raw) {
    const n = parseInt(raw, 10);
    if (Number.isFinite(n) && n >= 1) days = Math.min(n, MAX_DAYS);
  }
  const landings: Record<string, Record<string, number>> = {};
  const signups: Record<string, Record<string, number>> = {};
  const now = Date.now();
  let since = "";
  for (let i = days - 1; i >= 0; i--) {
    const day = utcDateString(new Date(now - i * 86400_000));
    if (!since) since = day;
    const l = await readPrefix(kv, `${LAND_PREFIX}${day}:`);
    const s = await readPrefix(kv, `${SIGNUP_PREFIX}${day}:`);
    if (Object.keys(l).length) landings[day] = l;
    if (Object.keys(s).length) signups[day] = s;
  }
  return jsonResponse(request, 200, { ok: true, days, since, landings, signups }, noStore);
}
