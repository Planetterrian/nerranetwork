/**
 * Nerra Personal — member accounts + personalized-feed endpoints.
 *
 * Extends the gallery Worker (same host, same JWT cookie: a "Nerra
 * account" IS the existing gallery-subscriber identity, which is what
 * unifies gallery downloads + newsletter + member perks + the paid
 * personal feed under one sign-in). Everything here degrades to 503
 * "not configured" until the operator provisions the KV namespace,
 * the personal R2 bucket, and the Stripe secrets — the pre-existing
 * gallery routes are untouched either way.
 *
 * Storage (all in the one KV namespace, prefix-separated like rl:/revoke:):
 *   member:<email>   {shows, first_name, city, tier, status,
 *                     feed_token, sub_id, updated_at}
 *   feedtok:<token>  <email>        (deleted on cancel = instant revoke)
 *   sub:<subId>      <email>        (Stripe subscription -> member)
 *
 * Endpoints:
 *   GET  /api/account                    - member record for the cookie's email
 *   POST /api/account/preferences        - save shows/order/name/city (+ profile,
 *                                          target_minutes since Oct 18 2026)
 *   POST /api/account/rebuild            - build/rebuild today's edition now
 *   POST /api/account/portal             - Stripe's billing page (billing.ts)
 *   POST /api/stripe/webhook             - checkout + cancel lifecycle
 *   GET  /api/feed/<token>/<file>        - token-gated private feed/audio
 *   GET  /api/admin/personal-specs       - batch-builder input (bearer auth;
 *                                          tokens + prefs, NEVER emails)
 *   GET  /api/admin/personal-feed-health - counts of fresh / behind private
 *                                          feeds (Nov 6 2026; counts only)
 *   POST /api/admin/reconcile-billing    - every membership against Stripe,
 *                                          nightly (Dec 28 2026; counts only)
 */

import { MEMBER_SYMBOL_RE } from "./stocknews";
import { cleanPodcasts, type MemberPodcast } from "./podcasts";
import {
  billingChanged,
  customerIdOf,
  DEAD_STATUSES,
  openPortal,
  readSubscription,
  recordFromSubscription,
  sendPaymentFailed,
  sendTrialEnding,
  subscriptionsFor,
  unpaidInvoiceId,
  type MailOutcome,
  type PortalFlow,
} from "./billing";
import {
  applyEmailChange,
  EMAIL_SHOW_TAGS,
  isEmailFrequency,
  readEmailState,
  type EmailChange,
} from "./email";
import {
  AUDIO_FETCH_SINCE_KEY,
  audioFetchKey,
  BUILD_ETA_MINUTES,
  datesInWindow,
  dispatchAvailable,
  dispatchPersonalBuild,
  noteRebuild,
  readLatestEditionDate,
  summariseAudioFetches,
  summariseFeedFreshness,
  todayIso,
  todayStatus,
} from "./build";
import { corsHeaders, jsonResponse } from "./cors";
import { requireJsonBody } from "./handlers";
import { signJwt, verifyJwt } from "./jwt";
import { buildWelcomeEmail } from "./magic-email";
import { readRefusals } from "./refusals";
import type { Env, HandlerDeps } from "./types";

/** Constant-time compare for Authorization bearer strings. */
function bearerEquals(a: string, b: string): boolean {
  const enc = new TextEncoder();
  const aa = enc.encode(a);
  const bb = enc.encode(b);
  if (aa.length !== bb.length) return false;
  let diff = 0;
  for (let i = 0; i < aa.length; i++) diff |= aa[i] ^ bb[i];
  return diff === 0;
}

/** The admin token, or PERSONAL_DEMAND_TOKEN: the one the public repo's
 *  workflows hold, for routes that answer in counts only. Two of them also
 *  act (the billing and email-tag checks), and both only make a record
 *  match what Stripe already says; the caller chooses nothing. */
function countsBearerOk(request: Request, env: Env): boolean {
  const auth = request.headers.get("Authorization") || "";
  return [env.PERSONAL_DEMAND_TOKEN, env.PERSONAL_ADMIN_TOKEN]
    .some((t) => !!t && bearerEquals(auth, `Bearer ${t}`));
}

// Closed show vocabulary — mirrors engine.personal_edition.PERSONAL_SHOW_SLUGS
// (the EN edition lineup). Keep the two in sync; an unknown slug is dropped
// server-side, never stored.
export const PERSONAL_SHOWS = [
  "spacex",
  "tesla",
  "fascinating_frontiers",
  "models_agents",
  "planetterrian",
  "omni_view",
  "modern_investing",
  "unintended_consequences",
  "first_principles",
  "models_agents_beginners",
  "env_intel",
  "offshore_north",
  "dp_pod",
  // Sep 24 2026 — the launch cohort (engine.personal_edition.PERSONAL_EXTRA_SHOW_SLUGS)
  "vancouver",
  "collingwood",
  "prediction_markets",
  "mag7",
  "ai_chips",
  "peptides",
  "longevity",
  "omni_view_world",
  "omni_view_north_america",
  "omni_view_europe",
  "omni_view_asia_pacific",
  "omni_view_africa_mideast",
  "omni_view_latam",
] as const;

// Starter lineup for a paying subscriber who hasn't picked 2+ shows yet
// (Aug 27 2026): the builder needs at least two segments to make an
// edition, and the old spec filter silently EXCLUDED such members — they
// paid, their feed URL 404'd forever, and nothing anywhere said why. A
// subscription must always produce a feed; the starter is the network's
// flagship mix, replaced the moment they save their own lineup.
export const DEFAULT_LINEUP = [
  "spacex",
  "tesla",
  "models_agents",
  "planetterrian",
  "dp_pod",
] as const;

// Closed add-on vocabulary — MUST mirror PERSONAL_ADDONS in
// engine/personal_edition.py (drift-guarded in tests/test_nerra_personal.py).
// The Worker validates ids only; tier gating and build behavior live in
// the Python builder, which re-validates everything anyway.
export const PERSONAL_ADDONS = [
  "weather",
  "local_news",
  "events",
  "traffic",
  "markets",
  // Oct 18 2026: trim a later show's retelling of a story an earlier show
  // in the lineup already told. Off unless the member turns it on.
  "skip_repeats",
  // Dec 15 2026: the teams, leagues and athletes the member follows
  // (engine/personal_sports.py).
  "sports",
] as const;
const ADDONS_MAX = 8;

// "Tell Mira about you" (Oct 18 2026) — one member-typed note, scrubbed by
// cleanList like every free-text field. Mirrors
// engine.personal_edition.PROFILE_MAX_CHARS — drift-guarded.
const PROFILE_MAX = 240;
// Edition length preference, minutes. Mirrors
// engine.personal_edition.TARGET_MINUTES — drift-guarded.
export const TARGET_MINUTES = [20, 30, 45, 60] as const;
// Member tickers (Oct 29 2026): the stocks a member follows, shown live on
// My Nerra and read about in the edition. Mirrors
// engine.personal_edition.TICKERS_MAX — drift-guarded. The shape check is
// stocknews.ts MEMBER_SYMBOL_RE (one owner in the Worker).
export const TICKERS_MAX = 8;
// How often Mira reads news about them (Dec 25 2026). Mirrors
// engine.stock_news.CADENCES — drift-guarded.
export const STOCK_NEWS = ["daily", "weekly", "monthly"] as const;

/** A member's ticker list: upper-cased, valid shapes only, no duplicates,
 *  at most TICKERS_MAX, in the member's order. */
export function cleanTickers(raw: unknown): string[] {
  const out: string[] = [];
  if (!Array.isArray(raw)) return out;
  for (const t of raw) {
    const s = String(t ?? "").trim().toUpperCase();
    if (!MEMBER_SYMBOL_RE.test(s) || out.includes(s)) continue;
    out.push(s);
    if (out.length >= TICKERS_MAX) break;
  }
  return out;
}

// Routes and trips (Nov 13 2026). Mirrors engine/personal_travel.py
// (ROUTES_MAX, ROUTE_PART_MAX, ROUTE_DAYS, ROUTE_MODES, TRIPS_MAX,
// TRIP_PLACE_MAX) — drift-guarded in tests/test_personal_travel_2026_11_13.py.
// Personal data: stored on the member record, exported only through the
// bearer-protected admin specs (no email beside them), never logged.
export const ROUTES_MAX = 3;
const ROUTE_PART_MAX = 80;
export const ROUTE_DAYS = ["weekdays", "daily", "weekends"] as const;
export const ROUTE_MODES = ["any", "drive", "transit", "cycle"] as const;
export const TRIPS_MAX = 3;
const TRIP_PLACE_MAX = 80;
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

export interface MemberRoute {
  from: string;
  to: string;
  via?: string;
  days: (typeof ROUTE_DAYS)[number];
  mode: (typeof ROUTE_MODES)[number];
}

export interface MemberTrip {
  place: string;
  start?: string; // ISO date
  end?: string;   // ISO date, >= start
}

/** A member's routes: from + to required, via optional, days and mode
 *  from their closed sets (anything else is the default), scrubbed like
 *  every free-text field, de-duplicated, at most ROUTES_MAX. */
export function cleanRoutes(raw: unknown): MemberRoute[] {
  const out: MemberRoute[] = [];
  if (!Array.isArray(raw)) return out;
  for (const r of raw) {
    if (!r || typeof r !== "object") continue;
    const o = r as Record<string, unknown>;
    const from = cleanList([o.from], 1, ROUTE_PART_MAX)[0] ?? "";
    const to = cleanList([o.to], 1, ROUTE_PART_MAX)[0] ?? "";
    if (!from || !to) continue;
    const via = cleanList([o.via], 1, ROUTE_PART_MAX)[0] ?? "";
    const days = (ROUTE_DAYS as readonly string[]).includes(String(o.days))
      ? String(o.days) as MemberRoute["days"] : "weekdays";
    const mode = (ROUTE_MODES as readonly string[]).includes(String(o.mode))
      ? String(o.mode) as MemberRoute["mode"] : "any";
    const ident = `${from}|${to}|${via}`.toLowerCase();
    if (out.some((x) => `${x.from}|${x.to}|${x.via ?? ""}`.toLowerCase() === ident)) continue;
    out.push({ from, to, ...(via ? { via } : {}), days, mode });
    if (out.length >= ROUTES_MAX) break;
  }
  return out;
}

function realIsoDate(v: unknown): string | undefined {
  const s = String(v ?? "").trim();
  if (!ISO_DATE_RE.test(s)) return undefined;
  const d = new Date(`${s}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === s ? s : undefined;
}

/** A member's trips: a place (required), optional ISO dates. An end
 *  without a start is dropped; a start alone is a one-day stay; a trip
 *  that has already ended is dropped (it never needs to be kept). The
 *  builder re-validates (engine.personal_travel.clean_trips). */
export function cleanTrips(raw: unknown, today = new Date()): MemberTrip[] {
  const out: MemberTrip[] = [];
  if (!Array.isArray(raw)) return out;
  // A day of grace: a member west of UTC must not lose today's trip.
  const floor = new Date(today.getTime() - 86400000).toISOString().slice(0, 10);
  for (const t of raw) {
    if (!t || typeof t !== "object") continue;
    const o = t as Record<string, unknown>;
    const place = cleanList([o.place], 1, TRIP_PLACE_MAX)[0] ?? "";
    if (!place) continue;
    const start = realIsoDate(o.start);
    let end = start ? realIsoDate(o.end) : undefined;
    if (start && (!end || end < start)) end = start;
    if (end && end < floor) continue;
    const ident = `${place}|${start ?? ""}`.toLowerCase();
    if (out.some((x) => `${x.place}|${x.start ?? ""}`.toLowerCase() === ident)) continue;
    out.push({ place, ...(start ? { start, end } : {}) });
    if (out.length >= TRIPS_MAX) break;
  }
  return out;
}

// Sports (Dec 15 2026). Mirrors engine/personal_sports.py
// (SPORTS_STORE_MAX, SPORT_NAME_MAX, SPORTS_DETAIL) — drift-guarded in
// tests/test_personal_sports_2026_12_15.py. Stored up to the top tier's
// count whatever the plan; the builder caps to the tier.
export const SPORTS_MAX = 6;
const SPORT_NAME_MAX = 60;
export const SPORTS_DETAIL = ["full", "scores", "no_scores"] as const;

/** A member's followed teams, leagues, athletes and events: scrubbed like
 *  every free-text field, de-duplicated, at most SPORTS_MAX. */
// ---------------------------------------------------------------------------
// More like this / less like this (Dec 15 2026, review proposal G). Mirrors
// engine.personal_edition.STORY_VOTES_MAX / clean_story_votes. A vote is a
// story title from My Nerra's front page and +1 or -1; one per title, the
// newest first. The builder reads them into the rundown and the length
// budget; nothing else does.
// ---------------------------------------------------------------------------

export const STORY_VOTES_MAX = 30;
export const STORY_VOTE_TITLE_MAX = 200;

export interface StoryVote {
  t: string;   // the story's title as the card showed it
  v: 1 | -1;
  d: string;   // ISO date of the vote
}

/** A title as the builder's _clean_free_text sees it: tags go whole,
 *  then control characters, then whitespace, then the cap. */
function cleanVoteTitle(raw: unknown): string {
  return String(raw ?? "").replace(/<[^>]*>/g, " ").replace(/[\u0000-\u001f<>]/g, " ")
    .replace(/\s+/g, " ").trim().slice(0, STORY_VOTE_TITLE_MAX);
}

/** A stored or posted vote list, cleaned: titles capped, votes exactly
 *  +1/-1, one per title (the first, i.e. newest, wins), ≤ STORY_VOTES_MAX. */
export function cleanStoryVotes(raw: unknown): StoryVote[] {
  if (!Array.isArray(raw)) return [];
  const out: StoryVote[] = [];
  const seen = new Set<string>();
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const t = cleanVoteTitle((item as any).t);
    const v = Number((item as any).v);
    if (!t || (v !== 1 && v !== -1) || seen.has(t.toLowerCase())) continue;
    seen.add(t.toLowerCase());
    const d = String((item as any).d ?? "");
    out.push({ t, v: v as 1 | -1, d: /^\d{4}-\d{2}-\d{2}$/.test(d) ? d : "" });
    if (out.length >= STORY_VOTES_MAX) break;
  }
  return out;
}

/** One vote applied to a list: 1/-1 puts the title first with that vote,
 *  0 takes the title's vote away. */
export function applyStoryVote(list: StoryVote[], title: string, vote: number,
                               today: string): StoryVote[] {
  const t = cleanVoteTitle(title);
  if (!t) return cleanStoryVotes(list);
  const rest = cleanStoryVotes(list).filter((x) => x.t.toLowerCase() !== t.toLowerCase());
  if (vote !== 1 && vote !== -1) return rest;
  return cleanStoryVotes([{ t, v: vote, d: today }, ...rest]);
}

export function cleanSports(raw: unknown): string[] {
  return cleanList(Array.isArray(raw) ? raw : [], SPORTS_MAX, SPORT_NAME_MAX);
}

export function cleanSportsDetail(raw: unknown): (typeof SPORTS_DETAIL)[number] {
  const v = String(raw ?? "");
  return (SPORTS_DETAIL as readonly string[]).includes(v)
    ? v as (typeof SPORTS_DETAIL)[number] : "full";
}

const COOKIE_NAME = "nn_gallery";
const FEED_FILE_RE = /^[A-Za-z0-9_.-]+$/;
const TOKEN_RE = /^[a-f0-9]{16,64}$/;
const NAME_MAX = 40;
const CITY_MAX = 80;
// Personal News Network (Sep 13 2026): multiple locations + member
// topics. The Worker stores up to the TOP tier's counts whatever the
// member's plan (so an upgrade applies what they already typed); the
// builder's validate_spec caps to the actual tier. Mirrors
// engine.personal_edition.TIER_LIMITS — drift-guarded.
const CITIES_MAX = 3;
const TOPICS_MAX = 5;
const TOPIC_MAX = 60;

/** Dec 20 2026 (App Store guideline 5.1.2(i)): the member's answer to
 *  "may xAI's model read your details to write your edition?", the version
 *  of the wording they answered, when, and from which client. Absent =
 *  never asked (members who joined on the website before the app). */
export interface AiConsent {
  choice: "granted" | "declined";
  version: string;
  at: string;
  via: "app" | "site";
}

/** True when the member said no: the admin exports then mark the spec
 *  `ai_personal: false` and the builder (engine.personal_edition
 *  .validate_spec) leaves every personal detail out of every model call. */
export function aiDeclined(rec: MemberRecord | null | undefined): boolean {
  return rec?.ai_consent?.choice === "declined";
}

export interface MemberRecord {
  shows: string[];
  addons?: string[];   // validated subset of PERSONAL_ADDONS; absent = defaults
  first_name: string;
  city: string;        // primary location — always cities[0] (legacy readers)
  cities?: string[];   // all locations, member's order, ≤ CITIES_MAX
  topics?: string[];   // member-named subjects, ≤ TOPICS_MAX
  profile?: string;    // "Tell Mira about you", ≤ PROFILE_MAX (absent = never saved)
  target_minutes?: number | null; // one of TARGET_MINUTES; null/absent = no budget
  tickers?: string[];  // member-chosen symbols, ≤ TICKERS_MAX (absent = never saved)
  stock_news?: (typeof STOCK_NEWS)[number]; // Dec 25 2026: absent = daily
  routes?: MemberRoute[]; // Nov 13 2026: routes the traffic add-on follows
  trips?: MemberTrip[];   // Nov 13 2026: places the member is going
  podcasts?: MemberPodcast[]; // Dec 15 2026: other podcasts, before/after the edition
  sports?: string[];      // Dec 15 2026: teams/leagues followed, ≤ SPORTS_MAX
  sports_detail?: (typeof SPORTS_DETAIL)[number]; // how much Mira reads
  story_votes?: StoryVote[]; // Dec 15 2026: more/less like this, newest first
  ai_consent?: AiConsent;    // Dec 20 2026: may Mira's model read this member's details
  weekly_token?: string;     // Dec 15 2026: the free weekly edition's feed token
  weekly_off?: boolean;      // Dec 15 2026: the free account turned the weekly edition off
  tier: string;          // "personal" | "personal_local"
  status: string;        // "none" | "active" | "cancelled"
  feed_token?: string;
  sub_id?: string;
  customer_id?: string;  // Stripe customer — needed to open the billing portal
  ends_at?: string;      // ISO date when a cancel-at-period-end takes effect
  trial_ends_at?: string; // ISO date the free trial converts (Sep 17 2026)
  /** Dec 28 2026: whether the running trial has a card to convert with.
   *  Since Dec 17 a trial starts without one, and a trial that ends with
   *  none CANCELS (scripts/stripe_personal_trial.py), so "the first charge
   *  is on <date>" would be untrue for it. Absent outside a trial, and
   *  when it could not be read (billing.ts subscriptionHasCard). */
  trial_card?: boolean;
  /** A promotion code is on the trial, so its first charge is not the
   *  plan's price. Absent outside a trial. */
  trial_discount?: boolean;
  /** ISO date a payment was first seen to have failed (Stripe `past_due`):
   *  still served while Stripe keeps trying the card. */
  past_due_since?: string;
  /** Who bills this membership (Dec 21 2026, iap.ts). Absent on every
   *  record made before the app sold memberships: those are Stripe's. An
   *  "apple" membership follows App Store notifications only: no Stripe
   *  event may end it, and the Stripe portal is never offered for it. */
  billing?: "stripe" | "apple";
  apple_otid?: string;        // Apple's originalTransactionId (the subscription)
  apple_product?: string;     // the product id last seen on it
  apple_expires_at?: string;  // ISO time the paid period ends
  apple_env?: string;         // "Production" | "Sandbox"
  /** The UUID the app passes as StoreKit's appAccountToken, so a purchase
   *  names the account it was made for. Minted on request, never an email. */
  iap_token?: string;
  /** Where the paying member came from (Dec 1 2026, checkout attribution):
   *  the browser's first touch (Planetterrian attribution convention v1)
   *  plus the page that started the checkout. Written once, on the first
   *  activation, never overwritten. Tags, a host, a path and times; never a
   *  person. Absent for members who paid before it existed. */
  acquisition?: CheckoutTouch;
  /** Issued-at of the UNVERIFIED session that created this free record
   *  (Oct 28 2026, mayUseRecord). Absent when a verified session or the
   *  webhook made it. */
  created_iat?: number;
  updated_at: string;
}

/** How long past its paid period an App Store membership keeps getting
 *  editions when no notification has moved the date (admin specs). */
export const APPLE_LAPSE_GRACE_MS = 7 * 24 * 60 * 60 * 1000;

export function appleLapsed(rec: MemberRecord, now = Date.now()): boolean {
  if (rec.billing !== "apple" || !rec.apple_expires_at) return false;
  const end = Date.parse(rec.apple_expires_at);
  return Number.isFinite(end) && now > end + APPLE_LAPSE_GRACE_MS;
}

// Checkout references: an opaque, short-lived id the signed-in account
// page appends to the Payment Links as ?client_reference_id=… so the
// webhook can attach the purchase to THIS account even when the wallet
// (Apple Pay / Link) reports a different email than the one signed in.
// Seen for real on 2026-09-06: checkout prefilled with one address, the
// membership landed on another. Never the email itself in a URL.
const CREF_TTL_SECONDS = 60 * 60;
const CREF_RE = /^[a-f0-9]{32}$/;

// Checkout attribution (Dec 1 2026). Two paying members and no record of
// what brought either of them: the funnel could count signups by source,
// but "pay" was a bare total, so no surface, show or email could ever be
// credited with a membership. The page that opens a Payment Link now sends
// the visitor's first touch (localStorage pv_first_touch, the Planetterrian
// attribution convention v1) and the page's own tagged link, if any, with
// its checkout-ref request. They ride a `creft:<ref>` key for the ref's
// hour and land on the member record at activation as `acquisition`.
// Everything is re-cleaned here (the same shapes handlers.ts's
// sanitizeFirstTouch accepts for a signup): slugs, a referrer HOST, a
// landing PATH, ISO times. Never an email, a name or a full URL.
export interface CheckoutTouch {
  first_touch_source?: string;
  first_touch_medium?: string;
  first_touch_campaign?: string;
  first_touch_content?: string;
  first_touch_referrer?: string;
  first_touch_landing?: string;
  first_touch_at?: string;
  /** The tagged link the checkout page itself was opened with (an email's
   *  "See Personal", a show-notes line). Null when it was untagged. */
  last_touch_source?: string;
  last_touch_medium?: string;
  last_touch_campaign?: string;
  last_touch_content?: string;
  /** The page whose button opened Stripe, e.g. /join.html. */
  checkout_page?: string;
  /** When the activation recorded this. */
  paid_at?: string;
}

const TOUCH_SLUG_KEYS = [
  "first_touch_source", "first_touch_medium", "first_touch_campaign",
  "first_touch_content", "last_touch_source", "last_touch_medium",
  "last_touch_campaign", "last_touch_content",
] as const;

function cleanPath(v: string): string {
  const path = v.split(/[?#]/)[0];
  return path.startsWith("/") && /^[A-Za-z0-9/_.~%-]{1,200}$/.test(path)
    ? path.slice(0, 80) : "";
}

/** Clean a client-sent checkout touch. Unknown keys are dropped and every
 *  value is rebuilt, never trusted as sent. */
export function sanitizeCheckoutTouch(raw: unknown): CheckoutTouch {
  const out: Record<string, string> = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out;
  const r = raw as Record<string, unknown>;
  const str = (k: string): string =>
    typeof r[k] === "string" ? (r[k] as string).trim() : "";
  for (const k of TOUCH_SLUG_KEYS) {
    const v = str(k).toLowerCase().replace(/[^a-z0-9_.()-]+/g, "_").slice(0, 80);
    if (v && v !== "_") out[k] = v;
  }
  const ref = str("first_touch_referrer").toLowerCase();
  if (/^[a-z0-9.-]{1,80}$/.test(ref)) out.first_touch_referrer = ref;
  const landing = cleanPath(str("first_touch_landing"));
  if (landing) out.first_touch_landing = landing;
  const page = cleanPath(str("checkout_page"));
  if (page) out.checkout_page = page;
  const at = str("first_touch_at");
  const t = Date.parse(at);
  if (at && Number.isFinite(t)) out.first_touch_at = new Date(t).toISOString();
  return out as CheckoutTouch;
}

/** True when a touch says anything beyond the page (an anonymous visitor
 *  with nothing to credit gets no ref: the wallet email is enough). */
function touchHasSource(t: CheckoutTouch): boolean {
  return !!(t.first_touch_source || t.first_touch_campaign ||
    t.first_touch_referrer || t.last_touch_source || t.last_touch_campaign);
}

// An anonymous visitor may mint a ref only to carry a touch, and only a few
// an hour from one address: each one is a KV write.
const ANON_REF_PER_HOUR = 12;

function notConfigured(request: Request): Response {
  return jsonResponse(request, 503, {
    ok: false,
    error: "personal tier not configured",
  });
}

export interface Session {
  email: string;
  /** Opened from an emailed link (jwt.ts `v`). */
  verified: boolean;
  /** The cookie's issued-at — ties a free record to the session that made it. */
  iat: number;
}

export async function sessionFromCookie(
  request: Request,
  env: Env,
): Promise<Session | null> {
  let token: string | null = null;
  const header = request.headers.get("Cookie");
  if (header) {
    for (const part of header.split(/;\s*/)) {
      const eq = part.indexOf("=");
      if (eq !== -1 && part.slice(0, eq) === COOKIE_NAME) {
        token = decodeURIComponent(part.slice(eq + 1));
      }
    }
  }
  // Dec 20 2026: the iPhone and iPad app holds the same session JWT in the
  // Keychain and sends it as a bearer token (app.ts). The cookie wins when
  // both are present, so nothing changes for the website. Admin routes
  // check their own bearer tokens and never reach this function.
  if (!token) {
    const auth = request.headers.get("Authorization") || "";
    const m = auth.match(/^Bearer\s+([A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)$/);
    if (m) token = m[1];
  }
  if (!token) return null;
  const verify = await verifyJwt(token, env.JWT_SECRET, {
    expectedScope: "gallery-subscriber",
  });
  if (!verify.ok || !verify.claims?.sub) return null;
  const email = (verify.claims.sub as string).toLowerCase();
  // Dec 1 2026: an operator revocation ("revoke:<email>", see handlers.ts)
  // ends the account session too, not only downloads and sign-in.
  if (env.RATE_LIMIT_KV && await env.RATE_LIMIT_KV.get(`revoke:${email}`)) return null;
  return {
    email,
    verified: verify.claims.v === 1,
    iat: verify.claims.iat,
  };
}

/**
 * Whether this session may read or change this member record.
 *
 * Oct 28 2026: POST /api/subscribe signs a 90-day cookie for whatever
 * address is typed into a form, with no proof the visitor owns it, and
 * every endpoint here accepted that cookie — so anyone who knew a member's
 * email could read their private feed URL, name, cities, topics and
 * profile note, change their lineup, and (with the Stripe key set) open
 * their billing portal. Now:
 *   - a VERIFIED session (opened from an emailed link) may use the record;
 *   - with no record there is nothing private yet, so anyone may start one;
 *   - an unverified session may keep editing a FREE record it created
 *     itself (the same cookie, by issued-at), so a new account can still
 *     pick shows straight after signing up;
 *   - a paid record (active, or one that has ever held a feed token) needs
 *     a verified session, whatever made it.
 */
export function mayUseRecord(sess: Session, member: MemberRecord | null): boolean {
  if (sess.verified) return true;
  if (!member) return true;
  if (member.status === "active" || member.feed_token || member.sub_id) return false;
  return typeof member.created_iat === "number" && member.created_iat === sess.iat;
}

function verifyRequired(request: Request): Response {
  return jsonResponse(request, 403, {
    ok: false,
    error: "verify_required",
    message: "Open the sign-in link we email you to see or change this account.",
  });
}

export async function loadMember(env: Env, email: string): Promise<MemberRecord | null> {
  if (!env.RATE_LIMIT_KV) return null;
  const raw = await env.RATE_LIMIT_KV.get(`member:${email}`);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as MemberRecord;
  } catch {
    return null;
  }
}

export async function saveMember(env: Env, email: string, rec: MemberRecord) {
  await env.RATE_LIMIT_KV!.put(`member:${email}`, JSON.stringify(rec));
}

// ---------------------------------------------------------------------------
// A member's record, kept in line with their subscription (Dec 28 2026)
//
// The webhook, GET /api/account and the nightly reconcile all go through
// settleSubscription, so they cannot disagree about what a subscription
// means. billing.ts holds the reading itself.
// ---------------------------------------------------------------------------

/** Statuses a member is served on. */
const SERVED_STATUSES = new Set(["active", "trialing", "past_due"]);

/** How long GET /api/account trusts its last reading of a membership. Most
 *  changes arrive by webhook; this covers the ones that send no event we
 *  receive (a card saved on the customer) and any event that was missed. */
const BILLING_CHECK_SECONDS = 6 * 3600;
/** Back from the billing page (`?billing=1`) the page asks for a fresh
 *  reading: at most one in this many seconds. */
const BILLING_RECHECK_SECONDS = 10;
/** Stripe's trial_will_end arrives three days ahead; the nightly check uses
 *  the same window, with a little room for the clock. */
const TRIAL_NOTICE_MS = (3 * 24 + 2) * 3600 * 1000;

/** End a membership now. Deleting the token mapping revokes the feed at
 *  once; the R2 objects can linger for the lifecycle rule to clean. */
async function endMembership(
  env: Env, email: string, member: MemberRecord,
): Promise<MemberRecord> {
  if (member.feed_token) {
    await env.RATE_LIMIT_KV!.delete(`feedtok:${member.feed_token}`);
  }
  const rec: MemberRecord = {
    ...member, status: "cancelled", ends_at: undefined, trial_ends_at: undefined,
    trial_card: undefined, trial_discount: undefined, past_due_since: undefined,
    updated_at: new Date().toISOString(),
  };
  await saveMember(env, email, rec);
  await applyEmailChange(env, email, { paid: false });
  return rec;
}

/** Whether a subscription speaks for this record at all: not for a member
 *  the App Store bills (Dec 21 2026), and not when they have since moved to
 *  another subscription (Oct 28 2026: someone who bought a second plan and
 *  then cancelled the first used to lose the feed they were paying for). */
function speaksFor(member: MemberRecord | null, subId: string): member is MemberRecord {
  return !!member && member.billing !== "apple"
    && (!member.sub_id || member.sub_id === subId);
}

/**
 * Bring one record in line with its subscription, then send whatever email
 * that calls for (each is sent once). `live` is false for the copy inside
 * an event, which can arrive late or out of order: only a live reading may
 * bring an ended membership back, which is what happens when someone pays
 * the invoice Stripe had given up on.
 */
async function settleSubscription(
  env: Env,
  email: string,
  sub: any,
  live: boolean,
  mail?: { deps?: HandlerDeps; host: string },
  now = new Date(),
): Promise<{ member: MemberRecord | null; change: "" | "updated" | "ended" | "restored"; mail: MailOutcome }> {
  const subId = String(sub?.id || "");
  let member = await loadMember(env, email);
  if (!speaksFor(member, subId)) return { member, change: "", mail: "skipped" };
  const status = String(sub.status || "");
  if (DEAD_STATUSES.has(status)) {
    if (member.status !== "active") return { member, change: "", mail: "skipped" };
    member = await endMembership(env, email, member);
    console.log("stripe: subscription", status, "→ cancelled", subId.slice(0, 12));
    return { member, change: "ended", mail: "skipped" };
  }
  let change: "" | "updated" | "restored" = "";
  let next = recordFromSubscription(env, member, sub, now);
  if (live && member.status === "cancelled" && member.feed_token && SERVED_STATUSES.has(status)) {
    next = { ...next, status: "active" };
    await env.RATE_LIMIT_KV!.put(`feedtok:${member.feed_token}`, email);
    change = "restored";
  } else if (billingChanged(member, next)) {
    change = "updated";
  }
  if (change) {
    await saveMember(env, email, next);
    console.log("stripe: membership", change, member.tier, "→", next.tier, status,
      next.ends_at ? `ends ${next.ends_at}` : "");
    if (change === "restored") await applyEmailChange(env, email, { paid: true });
    member = next;
  }
  if (!mail || member.status !== "active") return { member, change, mail: "skipped" };
  let sent: MailOutcome = "skipped";
  if (status === "past_due") {
    sent = await sendPaymentFailed(env, mail.deps, mail.host, email, member,
      unpaidInvoiceId(sub));
  } else if (status === "trialing" && member.trial_ends_at && !member.ends_at) {
    // Not to someone who already cancelled (`ends_at`): they know. And not
    // when the trial is over: ending one early sends the same event.
    const left = Number(sub.trial_end) * 1000 - now.getTime();
    if (left > 0 && left <= TRIAL_NOTICE_MS) {
      sent = await sendTrialEnding(env, mail.deps, mail.host, email, member,
        member.trial_ends_at);
    }
  }
  return { member, change, mail: sent };
}

/** The record for the account page, checked against Stripe now and then.
 *  Never fails the page: with no key or no answer the record stands. */
async function refreshBilling(
  env: Env, email: string, member: MemberRecord, fresh: boolean, now = Date.now(),
): Promise<MemberRecord> {
  if (!env.STRIPE_SECRET_KEY || member.status !== "active"
      || member.billing === "apple" || !member.sub_id) return member;
  const kv = env.RATE_LIMIT_KV!;
  const key = `billchk:${member.sub_id}`;
  const last = Number(await kv.get(key)) || 0;
  const wait = fresh ? BILLING_RECHECK_SECONDS : BILLING_CHECK_SECONDS;
  if (last && now - last < wait * 1000) return member;
  await kv.put(key, String(now), { expirationTtl: BILLING_CHECK_SECONDS });
  try {
    const sub = await readSubscription(env, member.sub_id);
    return (await settleSubscription(env, email, sub, true)).member ?? member;
  } catch (e) {
    console.warn("account: billing not read:", (e as Error).message);
    return member;
  }
}

// ---------------------------------------------------------------------------
// GET /api/account
// ---------------------------------------------------------------------------

export async function handleAccount(request: Request, env: Env): Promise<Response> {
  const sess = await sessionFromCookie(request, env);
  if (!sess) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const email = sess.email;
  let member = env.RATE_LIMIT_KV ? await loadMember(env, email) : null;
  if (!mayUseRecord(sess, member)) {
    // Signed in by a form, not by a link: say only that a link is needed.
    // Nothing about the record — not even whether it is a paid one.
    return jsonResponse(request, 200, {
      ok: true,
      shows: PERSONAL_SHOWS,
      email,
      verify_required: true,
      member: null,
      perks: { book_discount_code: null, library: false },
    });
  }
  if (member) {
    member = await refreshBilling(env, email, member,
      new URL(request.url).searchParams.get("billing") === "1");
  }
  const active = member?.status === "active" && member.feed_token;
  // Dec 20 2026: the free weekly edition is minted for every VERIFIED free
  // account the first time it signs in, record or not. Before this only a
  // saved lineup made a record, so the first Sunday (Dec 20) found 0
  // eligible accounts among the newsletter signups.
  if (!active && sess.verified && env.RATE_LIMIT_KV) {
    member = await ensureWeeklyRecord(env, email, member);
  }
  return jsonResponse(request, 200, {
    ok: true,
    shows: PERSONAL_SHOWS,
    // The member's own address, for "signed in as" on their own page.
    // (The admin export stays email-free; this is the account holder.)
    email,
    member: {
      preferences: member
        ? {
            shows: member.shows || [],
            first_name: member.first_name || "",
            city: member.city || "",
            cities: member.cities ?? (member.city ? [member.city] : []),
            topics: member.topics ?? [],
            addons: member.addons ?? null,
            profile: member.profile ?? "",
            target_minutes: member.target_minutes ?? null,
            tickers: member.tickers ?? null,
            stock_news: member.stock_news ?? "daily",
            routes: member.routes ?? [],
            trips: cleanTrips(member.trips ?? []),
            podcasts: member.podcasts ?? [],
            sports: member.sports ?? [],
            sports_detail: member.sports_detail ?? "full",
            story_votes: cleanStoryVotes(member.story_votes ?? []),
          }
        : null,
      tier: member?.tier || "none",
      status: member?.status || "none",
      // Dec 20 2026: the AI-data answer (null = never asked).
      ai_consent: member?.ai_consent
        ? { choice: member.ai_consent.choice, version: member.ai_consent.version,
            at: member.ai_consent.at }
        : null,
      ends_at: member?.ends_at || null,
      trial_ends_at: member?.trial_ends_at || null,
      // Dec 28 2026: null outside a trial and when it could not be read;
      // false = no card yet, so the trial ends (and the feed stops) unless
      // one is added.
      trial_card: member?.trial_ends_at ? (member.trial_card ?? null) : null,
      // A promotion code is on the trial: its first charge is not the
      // plan's price.
      trial_discount: Boolean(member?.trial_ends_at && member.trial_discount),
      // The last payment failed; the feed runs while Stripe tries again.
      past_due_since: active ? member!.past_due_since || null : null,
      feed_url: active
        ? `https://api.nerranetwork.com/api/feed/${member!.feed_token}/feed.rss`
        : null,
      // True when the page may offer "Manage plan & billing" (portal) —
      // a member with a Stripe subscription and a Worker that has the key.
      billing_portal: Boolean(
        env.STRIPE_SECRET_KEY && member && member.billing !== "apple"
        && (member.customer_id || member.sub_id)),
      // Dec 21 2026: who bills an active membership, so the page and the
      // app send the member to the right place to change or cancel it
      // ("apple": the iPhone's subscription settings, never the portal).
      billing: active ? (member!.billing === "apple" ? "apple" : "stripe") : null,
      // Today's edition (Sep 17 2026): built when, building now, rebuilds
      // left — so the page can offer "Build my edition now" after a
      // change instead of "check back tomorrow".
      today: active ? await todayStatus(env, member!.feed_token!) : null,
      // Dec 15 2026 (proposal B): the free weekly edition.
      weekly: active ? null : await weeklyBlock(env, member, sess.verified),
    },
    perks: {
      // Set via `wrangler secret put MEMBER_BOOK_CODE` (or a plain var) —
      // the store-side discount code members redeem on /books.html titles.
      book_discount_code: env.MEMBER_BOOK_CODE || null,
      // Books for members (Sep 14 2026): every Nerra EPUB is included
      // with Personal News Network, served by /api/books/<vol>/<file>.
      // The page carries the catalog (public metadata); this flag says
      // whether the download links will answer for this member.
      library: libraryUnlocked(env, member),
    },
  });
}

/** The free Sunday edition, as the account page shows it.
 *
 *  `needs_link` (Dec 28 2026): signed in by a form, so nothing is made for
 *  this address yet (weeklyEligible). The page asks for the step that is
 *  missing; it used to promise an edition that Sunday, and by Dec 28 not one
 *  free account had been through a sign-in link.
 *
 *  `feed_url` is there from the first verified sign-in, opening with the
 *  sample edition, so the reader can add it to a podcast app while they are
 *  on the page. It used to appear after the first Sunday, with nothing to
 *  tell the reader to come back for it. */
async function weeklyBlock(env: Env, member: MemberRecord | null, verified: boolean) {
  const on = !member?.weekly_off;
  const tok = on && verified ? member?.weekly_token : undefined;
  const latest = tok ? await readLatestEditionDate(env, tok) : null;
  let ready = latest !== null;
  if (tok && !ready) {
    try {
      ready = await writeWelcomeFeedIfAbsent(env, tok, member?.first_name || "", true);
    } catch (e) {
      console.warn("account: no starter feed for the weekly edition:", (e as Error).message);
    }
  }
  return {
    on,
    needs_link: on && !verified,
    feed_url: tok && ready ? feedUrlFor(tok) : null,
    latest,
  };
}

function libraryUnlocked(env: Env, member: MemberRecord | null): boolean {
  return Boolean(env.BOOKS_BUCKET && member &&
    member.status === "active" && member.tier === "personal_local");
}

// ---------------------------------------------------------------------------
// GET /api/books/<volume_id>/<file>
//
// Session-checked (cookie), tier-checked (PNN only), streamed from the
// private masters bucket. A top-level navigation from nerranetwork.com
// carries the SameSite=Lax cookie, so a plain <a href> on the account
// page works — no token in the URL, nothing to leak or share.
// ---------------------------------------------------------------------------

const BOOK_VOLUME_RE = /^[a-z0-9_]{3,60}$/;
const BOOK_FILE_RE = /^[a-z0-9_]{3,80}\.epub$/;

export async function handleBookDownload(
  request: Request,
  env: Env,
  volume: string,
  file: string,
): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !env.BOOKS_BUCKET) return notConfigured(request);
  if (!BOOK_VOLUME_RE.test(volume) || !BOOK_FILE_RE.test(file) ||
      !file.startsWith(volume)) {
    return jsonResponse(request, 400, { ok: false, error: "bad request" });
  }
  const sess = await sessionFromCookie(request, env);
  if (!sess) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const email = sess.email;
  const member = await loadMember(env, email);
  if (!mayUseRecord(sess, member)) return verifyRequired(request);
  if (!libraryUnlocked(env, member)) {
    return jsonResponse(request, 403, {
      ok: false, error: "books are included with Personal News Network",
    });
  }
  const object = await env.BOOKS_BUCKET.get(`books/${volume}/${file}`);
  if (!object) {
    return jsonResponse(request, 404, { ok: false, error: "not found" });
  }
  const headers = new Headers(corsHeaders(request));
  object.writeHttpMetadata(headers);
  headers.set("etag", object.httpEtag);
  headers.set("Content-Type", "application/epub+zip");
  headers.set("Content-Disposition", `attachment; filename="${file}"`);
  headers.set("Cache-Control", "private, no-store");
  console.log("books: download", volume, "member", email.slice(0, 3) + "…");
  return new Response(object.body, { status: 200, headers });
}

// ---------------------------------------------------------------------------
// POST /api/account/checkout-ref
//
// Mints a one-hour opaque reference the signed-in page appends to the
// Payment Links (?client_reference_id=…). The webhook resolves it back
// to this account. See CREF_* above.
// ---------------------------------------------------------------------------

export async function handleCheckoutRef(
  request: Request,
  env: Env,
): Promise<Response> {
  if (!env.RATE_LIMIT_KV) return notConfigured(request);
  // An unverified session may start a checkout: paying for an address you
  // typed can only give that address a membership, never read its record.
  const sess = await sessionFromCookie(request, env);
  // Dec 1 2026: an optional JSON body carries the checkout touch. A missing
  // or unreadable body is the old request and behaves exactly as before.
  let touch: CheckoutTouch = {};
  try {
    const text = await request.text();
    if (text) touch = sanitizeCheckoutTouch(JSON.parse(text)?.touch);
  } catch {
    touch = {};
  }
  if (!sess) {
    // A visitor without an account may still be credited: the ref then
    // carries only the touch, and the webhook falls back to the wallet
    // email for the membership itself.
    if (!touchHasSource(touch)) {
      return jsonResponse(request, 401, { ok: false, error: "auth required" });
    }
    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    const hour = Math.floor(Date.now() / 3_600_000);
    const rlKey = `rl:checkout-ref:${ip}:${hour}`;
    const used = parseInt((await env.RATE_LIMIT_KV.get(rlKey)) || "0", 10) || 0;
    if (used >= ANON_REF_PER_HOUR) {
      return jsonResponse(request, 429, { ok: false, error: "rate limited" });
    }
    await env.RATE_LIMIT_KV.put(rlKey, String(used + 1), { expirationTtl: 3700 });
  }
  // Dec 1 2026: a ref attaches the checkout to this account, and a ref for
  // a PAID account lets that checkout supersede its subscription. Only a
  // verified session (the emailed link) may do that.
  if (sess && !sess.verified) {
    const stored = await loadMember(env, sess.email);
    if (stored && stored.status === "active") return verifyRequired(request);
  }
  const ref = randomToken();
  if (sess) {
    await env.RATE_LIMIT_KV.put(`cref:${ref}`, sess.email,
      { expirationTtl: CREF_TTL_SECONDS });
  }
  if (Object.keys(touch).length > 0) {
    await env.RATE_LIMIT_KV.put(`creft:${ref}`, JSON.stringify(touch),
      { expirationTtl: CREF_TTL_SECONDS });
  }
  return jsonResponse(request, 200, { ok: true, ref });
}

// ---------------------------------------------------------------------------
// POST /api/account/portal
//
// Opens Stripe's customer portal for the signed-in member — the one
// place to switch Personal ↔ Personal News Network (prorated), update
// the card, or cancel. Replaces the account page's old "upgrade" link,
// which opened a FRESH checkout and would have created a second
// subscription for an existing member (found 2026-09-13).
// ---------------------------------------------------------------------------

/** `{"flow": "card"}` or `{"flow": "cancel"}` opens the billing page at that
 *  step (billing.ts portalForms); anything else opens its home. */
async function wantedFlow(request: Request): Promise<PortalFlow> {
  if (!(request.headers.get("Content-Type") || "").includes("application/json")) return "home";
  const body: any = await request.json().catch(() => null);
  return body?.flow === "card" || body?.flow === "cancel" ? body.flow : "home";
}

export async function handlePortal(
  request: Request,
  env: Env,
): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !env.STRIPE_SECRET_KEY) return notConfigured(request);
  const sess = await sessionFromCookie(request, env);
  if (!sess) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const email = sess.email;
  // Billing (cancel, card, plan) is never open to an unverified session.
  if (!sess.verified) return verifyRequired(request);
  const member = await loadMember(env, email);
  if (!member || (!member.customer_id && !member.sub_id)) {
    return jsonResponse(request, 404, { ok: false, error: "no subscription" });
  }
  // Dec 21 2026: a leftover Stripe customer never opens the portal for a
  // membership the App Store bills.
  if (member.billing === "apple") {
    return jsonResponse(request, 409, { ok: false, error: "billed_by_apple",
      message: "This membership is billed through the App Store. Change or cancel it in your iPhone's subscription settings." });
  }
  try {
    let customer = member.customer_id || "";
    if (!customer) {
      // Members activated before customer_id was recorded (Sep 2026):
      // look the customer up once from the subscription and remember it.
      customer = customerIdOf(await readSubscription(env, member.sub_id!));
      if (!customer) throw new Error("subscription has no customer");
      await saveMember(env, email, { ...member, customer_id: customer,
        updated_at: new Date().toISOString() });
    }
    const url = await openPortal(env, customer, member, await wantedFlow(request));
    return jsonResponse(request, 200, { ok: true, url });
  } catch (e) {
    console.error("portal: failed", (e as Error).message);
    return jsonResponse(request, 502, { ok: false, error: "portal unavailable" });
  }
}

// ---------------------------------------------------------------------------
// POST /api/account/preferences
// ---------------------------------------------------------------------------

export async function handlePreferences(
  request: Request,
  env: Env,
): Promise<Response> {
  if (!env.RATE_LIMIT_KV) return notConfigured(request);
  const sess = await sessionFromCookie(request, env);
  if (!sess) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const email = sess.email;
  const stored = await loadMember(env, email);
  if (!mayUseRecord(sess, stored)) return verifyRequired(request);
  const notJson = requireJsonBody(request);
  if (notJson) return notJson;
  let body: any;
  try {
    body = await request.json();
  } catch {
    return jsonResponse(request, 400, { ok: false, error: "invalid json" });
  }
  const shows: string[] = [];
  if (Array.isArray(body?.shows)) {
    for (const s of body.shows) {
      const slug = String(s);
      if ((PERSONAL_SHOWS as readonly string[]).includes(slug) &&
          !shows.includes(slug)) {
        shows.push(slug);
      }
    }
  }
  const firstName = String(body?.first_name ?? "").trim().slice(0, NAME_MAX);
  // Locations: `cities` (array) is the Sep 2026 shape; a bare `city`
  // string from an older page becomes a one-element list. Primary `city`
  // is always cities[0] so nothing that reads it needs to change.
  let citiesIn: unknown[] = Array.isArray(body?.cities)
    ? body.cities
    : (body?.city !== undefined ? [body.city] : []);
  const cities = cleanList(citiesIn, CITIES_MAX, CITY_MAX);
  const city = cities[0] ?? "";
  const topics = cleanList(
    Array.isArray(body?.topics) ? body.topics : [], TOPICS_MAX, TOPIC_MAX);
  // addons: absent = leave the stored choice untouched; an array (even
  // empty — a real "no add-ons" choice) replaces it, unknown ids dropped.
  let addons: string[] | undefined;
  if (Array.isArray(body?.addons)) {
    addons = [];
    for (const a of body.addons.slice(0, ADDONS_MAX)) {
      const id = String(a);
      if ((PERSONAL_ADDONS as readonly string[]).includes(id) &&
          !addons.includes(id)) {
        addons.push(id);
      }
    }
  }

  // Oct 18 2026 — profile and length: absent = leave the stored value
  // untouched (an older page never sends them); present = replace. The
  // profile goes through the same scrub as every free-text field; a length
  // outside the closed set is "no budget", never a guess.
  let profile: string | undefined;
  if (body?.profile !== undefined) {
    profile = cleanList([body.profile], 1, PROFILE_MAX)[0] ?? "";
  }
  let targetMinutes: number | null | undefined;
  if (body?.target_minutes !== undefined) {
    const n = Number(body.target_minutes);
    targetMinutes = (TARGET_MINUTES as readonly number[]).includes(n) ? n : null;
  }

  // Oct 29 2026 — tickers: absent = untouched; an array (even empty)
  // replaces the stored list.
  let tickers: string[] | undefined;
  if (body?.tickers !== undefined) tickers = cleanTickers(body.tickers);
  // Dec 25 2026 — how often: absent or unknown = untouched.
  const stockNews = STOCK_NEWS.find((c) => c === body?.stock_news);
  // Nov 13 2026 — routes and trips: absent = untouched (an older page
  // never sends them); an array (even empty) replaces the stored list.
  const routes = body?.routes !== undefined ? cleanRoutes(body.routes) : undefined;
  const trips = body?.trips !== undefined ? cleanTrips(body.trips) : undefined;
  // Dec 15 2026 — other podcasts: absent = untouched; an array replaces.
  const podcasts = body?.podcasts !== undefined ? cleanPodcasts(body.podcasts) : undefined;
  // Dec 15 2026 — sports: absent = untouched; an array (even empty)
  // replaces the stored list. The detail level is a closed set.
  const sports = body?.sports !== undefined ? cleanSports(body.sports) : undefined;
  const sportsDetail = body?.sports_detail !== undefined
    ? cleanSportsDetail(body.sports_detail) : undefined;
  // Dec 15 2026 — the free weekly edition: absent = untouched.
  const weeklyOff = typeof body?.weekly_edition === "boolean" ? !body.weekly_edition : undefined;

  const existing: MemberRecord = stored || {
    shows: [], first_name: "", city: "", tier: "none", status: "none",
    // A record started by an unverified session stays editable by that
    // session only (mayUseRecord).
    ...(sess.verified ? {} : { created_iat: sess.iat }),
    updated_at: "",
  };
  const rec: MemberRecord = {
    ...existing,
    shows,
    first_name: firstName,
    city,
    cities,
    topics,
    ...(addons !== undefined ? { addons } : {}),
    ...(profile !== undefined ? { profile } : {}),
    ...(targetMinutes !== undefined ? { target_minutes: targetMinutes } : {}),
    ...(tickers !== undefined ? { tickers } : {}),
    ...(stockNews ? { stock_news: stockNews } : {}),
    ...(routes !== undefined ? { routes } : {}),
    ...(trips !== undefined ? { trips } : {}),
    ...(podcasts !== undefined ? { podcasts } : {}),
    ...(sports !== undefined ? { sports } : {}),
    ...(sportsDetail !== undefined ? { sports_detail: sportsDetail } : {}),
    ...(weeklyOff !== undefined ? { weekly_off: weeklyOff } : {}),
    updated_at: new Date().toISOString(),
  };
  // Dec 15 2026: a verified save proves the address — the record is no
  // longer one an unverified form made (mayUseRecord, weeklyEligible).
  if (sess.verified) delete rec.created_iat;
  await saveMember(env, email, rec);
  // Nov 1 2026: the Nerra Daily email follows the lineup. Shows added here
  // join the email; shows REMOVED from the lineup leave it. A show followed
  // from a show page and never in the lineup is left alone. Best-effort:
  // the saved lineup stands whatever Buttondown says.
  if (Array.isArray(body?.shows)) {
    const before = (existing.shows || []) as string[];
    await applyEmailChange(env, email, {
      addShows: shows,
      dropShows: before.filter((s) => !shows.includes(s)),
    });
  }
  return jsonResponse(request, 200, { ok: true, saved: {
    shows, first_name: firstName, city, cities, topics,
    addons: addons !== undefined ? addons : (existing as MemberRecord).addons ?? null,
    profile: rec.profile ?? "",
    target_minutes: rec.target_minutes ?? null,
    tickers: rec.tickers ?? null,
    stock_news: rec.stock_news ?? "daily",
    routes: rec.routes ?? [],
    trips: rec.trips ?? [],
    podcasts: rec.podcasts ?? [],
    sports: rec.sports ?? [],
    sports_detail: rec.sports_detail ?? "full",
  } });
}

// ---------------------------------------------------------------------------
// POST /api/account/story-vote  (Dec 15 2026, review proposal G)
//
// {title, vote: 1 | -1 | 0} from a My Nerra story card. Any account may
// vote (the free weekly edition reads them too); the same session rule as
// every preference write (mayUseRecord).
// ---------------------------------------------------------------------------

export async function handleStoryVote(request: Request, env: Env): Promise<Response> {
  if (!env.RATE_LIMIT_KV) return notConfigured(request);
  const sess = await sessionFromCookie(request, env);
  if (!sess) return jsonResponse(request, 401, { ok: false, error: "auth required" });
  const stored = await loadMember(env, sess.email);
  if (!mayUseRecord(sess, stored)) return verifyRequired(request);
  const notJson = requireJsonBody(request);
  if (notJson) return notJson;
  let body: any;
  try {
    body = await request.json();
  } catch {
    return jsonResponse(request, 400, { ok: false, error: "invalid json" });
  }
  const title = String(body?.title ?? "");
  if (!title.trim()) return jsonResponse(request, 400, { ok: false, error: "title required" });
  const vote = Number(body?.vote);
  const existing: MemberRecord = stored || {
    shows: [], first_name: "", city: "", tier: "none", status: "none",
    ...(sess.verified ? {} : { created_iat: sess.iat }),
    updated_at: "",
  };
  const votes = applyStoryVote(existing.story_votes ?? [], title, vote, todayIso());
  await saveMember(env, sess.email, { ...existing, story_votes: votes,
                                      updated_at: new Date().toISOString() });
  return jsonResponse(request, 200, { ok: true, story_votes: votes });
}

// ---------------------------------------------------------------------------
// POST /api/account/ai-consent  (Dec 20 2026)
//
// App Store guideline 5.1.2(i) (Nov 13 2025): an app must say where personal
// data goes, including to a third-party AI, and get explicit permission
// first. Nerra Personal sends a member's first name, cities, subjects,
// routes, trips and note to xAI's Grok so Mira can write their edition
// (privacy policy, "Nerra Personal members: xAI"). The app shows that before
// Personal setup and records the answer here:
//   body {"choice": "granted"|"declined", "version": "YYYY-MM-DD", "via"?: "app"|"site"}
// A "declined" member still gets an edition, built from their shows alone:
// the exports mark the spec `ai_personal: false`. Changing the answer later
// overwrites it. Nothing about the answer is logged.
// ---------------------------------------------------------------------------

const AI_CONSENT_VERSION_RE = /^\d{4}-\d{2}-\d{2}$/;

export async function handleAiConsent(request: Request, env: Env): Promise<Response> {
  if (!env.RATE_LIMIT_KV) return notConfigured(request);
  const sess = await sessionFromCookie(request, env);
  if (!sess) return jsonResponse(request, 401, { ok: false, error: "auth required" });
  const stored = await loadMember(env, sess.email);
  if (!mayUseRecord(sess, stored)) return verifyRequired(request);
  const notJson = requireJsonBody(request);
  if (notJson) return notJson;
  let body: any;
  try {
    body = await request.json();
  } catch {
    return jsonResponse(request, 400, { ok: false, error: "invalid json" });
  }
  const choice = body?.choice;
  if (choice !== "granted" && choice !== "declined") {
    return jsonResponse(request, 400, { ok: false, error: "choice must be granted or declined" });
  }
  const version = String(body?.version ?? "");
  if (!AI_CONSENT_VERSION_RE.test(version)) {
    return jsonResponse(request, 400, { ok: false, error: "version must be YYYY-MM-DD" });
  }
  const via = body?.via === "site" ? "site" : "app";
  const now = new Date().toISOString();
  const existing: MemberRecord = stored || {
    shows: [], first_name: "", city: "", tier: "none", status: "none",
    ...(sess.verified ? {} : { created_iat: sess.iat }),
    updated_at: "",
  };
  const ai_consent: AiConsent = { choice, version, at: now, via };
  await saveMember(env, sess.email, { ...existing, ai_consent, updated_at: now });
  return jsonResponse(request, 200, {
    ok: true,
    ai_consent: { choice, version, at: now },
  });
}

// ---------------------------------------------------------------------------
// GET/POST /api/account/email  (Nov 1 2026)
//
// My Nerra's "Your Nerra Daily email": which shows the one network email
// carries and whether it comes daily, on Sundays only or never. The state IS the
// subscriber's Buttondown tags (see email.ts). A verified session only:
// these read and change what an address receives.
// ---------------------------------------------------------------------------

export async function handleEmailPrefs(request: Request, env: Env): Promise<Response> {
  const sess = await sessionFromCookie(request, env);
  if (!sess) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  if (!sess.verified) return verifyRequired(request);
  if (!env.BUTTONDOWN_API_KEY) return notConfigured(request);
  if (request.method === "GET") {
    const state = await readEmailState(env, sess.email);
    if (!state) {
      return jsonResponse(request, 502, { ok: false, error: "email settings unavailable" });
    }
    return jsonResponse(request, 200, { ok: true, email: state });
  }
  const notJson = requireJsonBody(request);
  if (notJson) return notJson;
  let body: any;
  try {
    body = await request.json();
  } catch {
    return jsonResponse(request, 400, { ok: false, error: "invalid json" });
  }
  const change: EmailChange = {};
  if (Array.isArray(body?.shows)) {
    change.shows = [];
    for (const s of body.shows.slice(0, 40)) {
      const slug = String(s);
      if (EMAIL_SHOW_TAGS[slug] && !change.shows.includes(slug)) change.shows.push(slug);
    }
  }
  if (isEmailFrequency(body?.frequency)) change.frequency = body.frequency;
  // Dec 28 2026: a member who had unsubscribed could not come back. My Nerra
  // sent them to the sign-up form, and the form changed nothing. Only a caller
  // that says `subscribe` starts the email: the app sends a frequency with
  // every save and tells its reader that saving does not.
  change.subscribe = body?.subscribe === true && change.frequency !== "off";
  const tags = await applyEmailChange(env, sess.email, change);
  const state = await readEmailState(env, sess.email);
  // An address that gets no email and asks for none has nothing to save.
  const nothingToDo = change.frequency === "off" && state !== null && !state.subscribed;
  if (!tags && !nothingToDo) {
    return jsonResponse(request, 502, {
      ok: false,
      error: "not saved",
      message: "Your email settings could not be saved. Try again in a minute.",
    });
  }
  return jsonResponse(request, 200, { ok: true, email: state });
}

// ---------------------------------------------------------------------------
// POST /api/account/rebuild
//
// "Build my edition now." Wakes the batch workflow for this one member:
// a first build of today is free (activation should already have done
// it); re-making a date that exists costs one of REBUILDS_PER_DAY. 409
// while a build is in flight, 503 when the Worker has no dispatch token.
// ---------------------------------------------------------------------------

export async function handleRebuild(
  request: Request,
  env: Env,
): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !env.PERSONAL_BUCKET) return notConfigured(request);
  const sess = await sessionFromCookie(request, env);
  if (!sess) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const member = await loadMember(env, sess.email);
  if (!mayUseRecord(sess, member)) return verifyRequired(request);
  if (!member || member.status !== "active" || !member.feed_token) {
    return jsonResponse(request, 404, { ok: false, error: "no active subscription" });
  }
  if (!dispatchAvailable(env)) {
    return jsonResponse(request, 503, {
      ok: false, error: "on-demand builds not configured",
    });
  }
  const token = member.feed_token;
  const status = await todayStatus(env, token);
  if (status.building) {
    return jsonResponse(request, 409, {
      ok: false, error: "already building", today: status,
    });
  }
  const replace = Boolean(status.built_at);
  if (replace && status.rebuilds_left <= 0) {
    return jsonResponse(request, 429, {
      ok: false, error: "rebuild limit reached for today", today: status,
    });
  }
  const result = await dispatchPersonalBuild(env, token, {
    date: status.date, replace, reason: "rebuild",
  });
  if (!result.ok) {
    return jsonResponse(request, result.status, { ok: false, error: result.error });
  }
  if (replace) await noteRebuild(env, token, status.date);
  return jsonResponse(request, 202, {
    ok: true,
    eta_minutes: BUILD_ETA_MINUTES,
    today: await todayStatus(env, token),
  });
}

/** Member-typed free text bound for a prompt: tags out whole, control
 *  and markup characters out, whitespace collapsed, length capped,
 *  case-insensitive dedupe, list capped. Same rules as the builder's
 *  _clean_free_text so what the page shows is what Mira gets. */
function cleanList(values: unknown[], maxItems: number, maxChars: number): string[] {
  const out: string[] = [];
  for (const v of values) {
    let t = String(v ?? "").replace(/<[^>]*>/g, " ");
    t = t.replace(/[^\p{L}\p{N}_ \-.,'’&/()]/gu, "");
    t = t.replace(/\s+/g, " ").trim().slice(0, maxChars).trim();
    if (!t) continue;
    if (out.some((x) => x.toLowerCase() === t.toLowerCase())) continue;
    out.push(t);
    if (out.length >= maxItems) break;
  }
  return out;
}

// ---------------------------------------------------------------------------
// POST /api/stripe/webhook
// ---------------------------------------------------------------------------

/** Verify Stripe's `t=...,v1=...` signature header (HMAC-SHA256 of
 * `${t}.${payload}`, 5-minute tolerance). */
export async function verifyStripeSignature(
  payload: string,
  header: string | null,
  secret: string,
  nowSeconds = Math.floor(Date.now() / 1000),
): Promise<boolean> {
  if (!header) return false;
  let t = "";
  const v1s: string[] = [];
  for (const part of header.split(",")) {
    const [k, v] = part.split("=", 2);
    if (k === "t") t = v;
    if (k === "v1") v1s.push(v);
  }
  if (!t || v1s.length === 0) return false;
  if (Math.abs(nowSeconds - parseInt(t, 10)) > 300) return false;
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"],
  );
  const mac = await crypto.subtle.sign(
    "HMAC", key, new TextEncoder().encode(`${t}.${payload}`),
  );
  const expected = [...new Uint8Array(mac)]
    .map((b) => b.toString(16).padStart(2, "0")).join("");
  // Constant-time-ish compare (lengths are fixed for SHA-256 hex).
  return v1s.some((sig) => {
    if (sig.length !== expected.length) return false;
    let diff = 0;
    for (let i = 0; i < sig.length; i++) {
      diff |= sig.charCodeAt(i) ^ expected.charCodeAt(i);
    }
    return diff === 0;
  });
}

export function randomToken(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** The welcome email's sign-in link waits in an inbox, so it lives longer
 *  than a login link (15 minutes); still one day, not the cookie's 90. */
const WELCOME_SIGN_IN_HOURS = 24;
/** The public sample edition (join.html) stands in as the one item of a new
 *  member's feed until their first edition is built. */
const WELCOME_AUDIO_URL = "https://audio.nerranetwork.com/personal/sample/vancouver.mp3";
const WELCOME_AUDIO_BYTES = 4845026;
const NETWORK_COVER_URL = "https://nerranetwork.com/assets/covers/nerra-daily.jpg";

function feedUrlFor(token: string): string {
  return `https://api.nerranetwork.com/api/feed/${token}/feed.rss`;
}

function xmlEscape(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * Oct 28 2026: a new member's feed URL answered 404 until the first build
 * ran — hours when the build had to wait for the morning sweep — and Apple
 * Podcasts refuses to add a feed that 404s, at the one moment the member is
 * trying. This writes a valid one-item feed (the sample edition, titled as a
 * welcome) ONLY when the member has no feed yet; the builder replaces it
 * with the real feed on its first run. Same channel title and private
 * markers as engine.personal_edition.build_personal_feed_xml.
 */
export function welcomeFeedXml(
  token: string, firstName: string, weekly = false, now = new Date(),
): string {
  const who = firstName ? `${firstName}'s` : "Your";
  const title = xmlEscape(`${who} Nerra ${weekly ? "Sunday" : "Daily"}`);
  const copy = weekly ? {
    channel: "A short Sunday edition of the Nerra Network: the shows you chose, in your order, anchored by Mira. Private feed: it is yours alone.",
    item: "Welcome: your first Sunday edition is on its way",
    notes: "Your own edition arrives here on Sunday morning. Until then, here is five minutes of a sample one.",
  } : {
    channel: "Your personal edition of the Nerra Network — the shows you chose, in your order, anchored by Mira. Private feed: don't share this URL; it is your subscription.",
    item: "Welcome to Nerra Personal: your first edition is on its way",
    notes: "While your first edition is made, here is five minutes of a sample one. Your own editions replace this episode in this feed.",
  };
  return `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
<channel>
<title>${title}</title>
<link>https://nerranetwork.com/join.html</link>
<description>${copy.channel}</description>
<language>en</language>
<itunes:author>Nerra Network</itunes:author>
<itunes:image href="${NETWORK_COVER_URL}"/>
<itunes:block>yes</itunes:block>
<item>
<title>${copy.item}</title>
<description>${copy.notes}</description>
<guid isPermaLink="false">personal-${token.slice(0, 8)}-welcome</guid>
<pubDate>${now.toUTCString()}</pubDate>
<enclosure url="${WELCOME_AUDIO_URL}" length="${WELCOME_AUDIO_BYTES}" type="audio/mpeg"/>
<itunes:duration>300</itunes:duration>
</item>
</channel>
</rss>
`;
}

/** True when the feed is there to be read, whoever wrote it. */
export async function writeWelcomeFeedIfAbsent(
  env: Env, token: string, firstName: string, weekly = false,
): Promise<boolean> {
  if (!env.PERSONAL_BUCKET) return false;
  const key = `personal/${token}/feed.rss`;
  if (await env.PERSONAL_BUCKET.head(key)) return true;
  await env.PERSONAL_BUCKET.put(key, welcomeFeedXml(token, firstName, weekly), {
    httpMetadata: { contentType: "application/rss+xml; charset=utf-8" },
  });
  return true;
}

export async function sendWelcomeEmail(
  env: Env,
  deps: HandlerDeps,
  host: string,
  email: string,
  rec: MemberRecord,
  firstEditionNow: boolean,
) {
  if (!env.JWT_SECRET || !rec.feed_token) return;
  const token = await signJwt(
    { sub: email, scope: "magic-login", ttlSeconds: WELCOME_SIGN_IN_HOURS * 3600 },
    env.JWT_SECRET,
  );
  const mail = buildWelcomeEmail({
    firstName: rec.first_name || "",
    feedUrl: feedUrlFor(rec.feed_token),
    signInUrl: `https://${host}/api/magic?token=${encodeURIComponent(token)}`,
    signInHours: WELCOME_SIGN_IN_HOURS,
    firstEditionNow,
    // An App Store trial converts through Apple and says so itself.
    trial: rec.trial_ends_at && rec.billing !== "apple"
      ? { endsOn: rec.trial_ends_at, card: rec.trial_card ?? null } : undefined,
  });
  const send = await deps.resend.sendEmail(
    env.RESEND_API_KEY, env.RESEND_FROM_EMAIL,
    { to: email, subject: mail.subject, html: mail.html, text: mail.text },
  );
  if (!send.ok) console.warn("stripe: welcome email failed", send.error, send.status);
}

export async function handleStripeWebhook(
  request: Request,
  env: Env,
  deps?: HandlerDeps,
): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !env.STRIPE_WEBHOOK_SECRET) {
    return notConfigured(request);
  }
  const payload = await request.text();
  const ok = await verifyStripeSignature(
    payload, request.headers.get("Stripe-Signature"),
    env.STRIPE_WEBHOOK_SECRET,
  );
  if (!ok) {
    return jsonResponse(request, 400, { ok: false, error: "bad signature" });
  }
  let event: any;
  try {
    event = JSON.parse(payload);
  } catch {
    return jsonResponse(request, 400, { ok: false, error: "invalid json" });
  }

  if (event.type === "checkout.session.completed") {
    const session = event.data?.object ?? {};
    // Tier comes from the Payment Link's metadata, which Stripe copies
    // onto every Checkout Session the link creates (operator sets
    // {"tier": "personal"|"personal_local"} on each membership link).
    //
    // The marker is REQUIRED, not a hint. This endpoint receives EVERY
    // completed checkout in the account, and since 2026-08-23 that
    // includes the /support.html donation links. The earlier
    // `amount_total >= 799` fallback was written when memberships were
    // the only thing that could complete a checkout here; with donations
    // live it would hand a paid feed to anyone who gave $10 once. An
    // untagged session is not a membership purchase, so it is ignored.
    const tier = session.metadata?.tier;
    if (tier !== "personal" && tier !== "personal_local") {
      console.log(
        "stripe: ignoring non-membership checkout",
        session.metadata?.kind || "untagged",
      );
      return jsonResponse(request, 200, { ok: true });
    }
    // Prefer the signed-in account the page attached (client_reference_id
    // → cref:… → email) over whatever email the wallet reported.
    let email = "";
    let fromAccount = false;
    let touch: CheckoutTouch | undefined;
    const cref = String(session.client_reference_id || "");
    if (CREF_RE.test(cref)) {
      email = (await env.RATE_LIMIT_KV.get(`cref:${cref}`)) || "";
      if (email) {
        fromAccount = true;
        await env.RATE_LIMIT_KV.delete(`cref:${cref}`);
      }
      const rawTouch = await env.RATE_LIMIT_KV.get(`creft:${cref}`);
      if (rawTouch) {
        try {
          touch = sanitizeCheckoutTouch(JSON.parse(rawTouch));
        } catch {
          touch = undefined;
        }
        await env.RATE_LIMIT_KV.delete(`creft:${cref}`);
      }
    }
    if (!email) {
      email = String(
        session.customer_details?.email || session.customer_email || "",
      ).toLowerCase();
    }
    if (!email) {
      console.warn("stripe: membership checkout with no email");
      return jsonResponse(request, 200, { ok: true });
    }
    const existing = (await loadMember(env, email)) || {
      shows: [], first_name: "", city: "", tier: "none", status: "none",
      updated_at: "",
    };
    const subId = String(session.subscription || "");
    // Dec 1 2026 (security review): the checkout's own email is whatever
    // the payer typed. It may start a membership, but it never replaces an
    // ACTIVE member's subscription: that member's feed would then follow a
    // stranger's subscription, and its cancellation would end it. A plan
    // change by fresh checkout still works from the account page, whose
    // ref needs a verified session (handleCheckoutRef).
    if (!fromAccount && existing.status === "active" && existing.sub_id
        && subId && subId !== existing.sub_id) {
      console.warn("stripe: checkout by email for an active member; kept",
        existing.sub_id.slice(0, 12), "ignored", subId.slice(0, 12));
      return jsonResponse(request, 200, { ok: true });
    }
    // Dec 21 2026: a membership bought in the app is Apple's to bill. A
    // checkout that merely names the same email never takes it over.
    if (!fromAccount && existing.status === "active" && existing.billing === "apple") {
      console.warn("stripe: checkout by email for an App Store member; ignored",
        subId.slice(0, 12));
      return jsonResponse(request, 200, { ok: true });
    }
    const token = existing.feed_token || randomToken();
    let rec: MemberRecord = {
      ...existing,
      tier,
      status: "active",
      billing: "stripe",
      feed_token: token,
      sub_id: subId || existing.sub_id || "",
      customer_id: String(session.customer || existing.customer_id || ""),
      ends_at: undefined,
      trial_ends_at: undefined,
      trial_card: undefined,
      trial_discount: undefined,
      past_due_since: undefined,
      // A paid record is never tied to an unverified session (mayUseRecord).
      created_iat: undefined,
      // Dec 1 2026: the first activation keeps what brought them; a
      // restart or a second plan never rewrites it.
      acquisition: existing.acquisition ??
        { ...(touch ?? {}), paid_at: new Date().toISOString() },
      updated_at: new Date().toISOString(),
    };
    // Free trial (Sep 17 2026): the session doesn't say when a trial
    // converts; the subscription does. One read, best-effort — without
    // the key (or on any error) the member is simply "active".
    if (subId && env.STRIPE_SECRET_KEY) {
      try {
        const sub = await readSubscription(env, subId);
        if (DEAD_STATUSES.has(String(sub.status || ""))) {
          // An event delivered so late that the membership is already over.
          console.warn("stripe: checkout for a subscription that is", sub.status,
            subId.slice(0, 12), "— not activated");
          return jsonResponse(request, 200, { ok: true });
        }
        rec = recordFromSubscription(env, rec, sub);
      } catch (e) {
        console.log("stripe: trial lookup skipped:", (e as Error).message);
      }
    }
    await saveMember(env, email, rec);
    await env.RATE_LIMIT_KV.put(`feedtok:${token}`, email);
    if (rec.sub_id) {
      await env.RATE_LIMIT_KV.put(`sub:${rec.sub_id}`, email);
    }
    console.log("stripe: activated", tier, "token", token.slice(0, 8),
      "first_touch", rec.acquisition?.first_touch_campaign
        ?? rec.acquisition?.first_touch_source ?? "(none)");
    // Nov 1 2026: the Nerra Daily email stops pitching Personal to a member.
    await applyEmailChange(env, email, { paid: true });
    if (existing.status !== "active") {
      // First edition within minutes of paying (Sep 17 2026) — the
      // starter lineup until they pick shows. Best-effort: a failed or
      // unconfigured dispatch just means the morning batch does it.
      const r = await dispatchPersonalBuild(env, token, {
        date: todayIso(), replace: false, reason: "activation",
      });
      if (!r.ok) console.log("stripe: first-edition dispatch skipped:", r.error);
      // Oct 28 2026: a feed URL that works the moment they paste it, and an
      // email that tells them where it is. Both best-effort — neither may
      // fail the webhook (Stripe would retry and re-run the activation).
      try {
        await writeWelcomeFeedIfAbsent(env, token, rec.first_name || "");
      } catch (e) {
        console.warn("stripe: welcome feed skipped:", (e as Error).message);
      }
      if (deps) {
        try {
          await sendWelcomeEmail(env, deps, new URL(request.url).host,
            email, rec, r.ok);
        } catch (e) {
          console.warn("stripe: welcome email skipped:", (e as Error).message);
        }
      }
    }
  } else if (SUBSCRIPTION_EVENTS.has(event.type)) {
    // The Stripe account sells other things too, so most of these are not
    // ours: only a subscription we activated has a `sub:` key.
    const copy = event.data?.object ?? {};
    const subId = String(copy.id || "");
    const email = subId ? await env.RATE_LIMIT_KV.get(`sub:${subId}`) : null;
    if (!email || !speaksFor(await loadMember(env, email), subId)) {
      console.log("stripe:", event.type, "not for a current member", subId.slice(0, 12));
      return jsonResponse(request, 200, { ok: true });
    }
    // A deleted subscription is final; anything else is read as it is NOW.
    const { sub, live } = event.type === "customer.subscription.deleted"
      ? { sub: { ...copy, status: "canceled" }, live: true }
      : await currentSubscription(env, copy);
    const { mail } = await settleSubscription(env, email, sub, live,
      { deps, host: new URL(request.url).host });
    if (mail === "retry") {
      // Stripe sends the event again; the record above is already right,
      // and a second pass changes nothing but the email.
      return jsonResponse(request, 500, { ok: false, error: "email not sent" });
    }
  }
  return jsonResponse(request, 200, { ok: true });
}

/** A portal plan switch, a scheduled cancellation, a failed or recovered
 *  payment, a trial about to end, and the end of a membership. The feed
 *  token never changes on any of them: a member's URL survives an upgrade. */
const SUBSCRIPTION_EVENTS = new Set([
  "customer.subscription.updated",
  "customer.subscription.trial_will_end",
  "customer.subscription.deleted",
]);

/** The subscription as it is now when the Worker can ask, otherwise the
 *  event's own copy. */
async function currentSubscription(env: Env, copy: any): Promise<{ sub: any; live: boolean }> {
  if (env.STRIPE_SECRET_KEY) {
    try {
      return { sub: await readSubscription(env, String(copy.id)), live: true };
    } catch (e) {
      console.warn("stripe: using the event's copy:", (e as Error).message);
    }
  }
  return { sub: copy, live: false };
}

// ---------------------------------------------------------------------------
// POST /api/admin/reconcile-billing  (Dec 28 2026)
//
// Every membership Stripe bills, read back from Stripe once a night: what an
// event missed is put right, and the two billing emails go out if they have
// not. Then the other way round: every subscription Stripe is charging on our
// two prices must be somebody's membership here. One that is not was paid for
// twice, or its payment never reached us, and a person has to look
// (`billed_unmatched`; null when Stripe would not list them).
// Counts only in the response: no address, name or id leaves the Worker.
// Accepts PERSONAL_DEMAND_TOKEN or the full admin token, like show-demand.
// ---------------------------------------------------------------------------

const RECONCILE_MAX = 400;
/** The last run's counts, for the daily health read: a Stripe key that
 *  stops working shows as "none of them could be read". */
const RECONCILE_KEY = "billing:last-check";
/** A checkout this young may still be on its way here. */
const CHECKOUT_GRACE_SECONDS = 3600;

/** How many subscriptions Stripe is charging that are nobody's membership
 *  here (`known`: the ones that are). A member ended here by mistake is put
 *  right first; settleSubscription decides that, as it does everywhere. */
async function billedUnmatched(env: Env, known: Set<string>, now: Date): Promise<number> {
  let unmatched = 0;
  for (const price of [env.STRIPE_PRICE_PERSONAL, env.STRIPE_PRICE_PNN]) {
    if (!price) continue;
    for (const sub of await subscriptionsFor(env, price)) {
      const id = String(sub.id);
      if (!SERVED_STATUSES.has(sub.status) || known.has(id)
          || Number(sub.created) > now.getTime() / 1000 - CHECKOUT_GRACE_SECONDS) continue;
      const email = await env.RATE_LIMIT_KV!.get(`sub:${id}`);
      const { member } = email ? await settleSubscription(env, email, sub, true) : { member: null };
      if (member?.status !== "active" || member.sub_id !== id) unmatched += 1;
    }
  }
  return unmatched;
}

export async function handleReconcileBilling(
  request: Request,
  env: Env,
  deps?: HandlerDeps,
  now = new Date(),
): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !env.STRIPE_SECRET_KEY
      || !(env.PERSONAL_DEMAND_TOKEN || env.PERSONAL_ADMIN_TOKEN)) {
    return notConfigured(request);
  }
  if (!countsBearerOk(request, env)) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const counts = { members: 0, unreadable: 0, changed: 0, ended: 0, trialing: 0,
    trialing_no_card: 0, past_due: 0, emails_sent: 0, emails_failed: 0, not_checked: 0,
    billed_unmatched: null as number | null };
  const host = new URL(request.url).host;
  const known = new Set<string>();
  let cursor: string | undefined;
  do {
    const page = await env.RATE_LIMIT_KV.list({ prefix: "member:", cursor });
    for (const key of page.keys) {
      const email = key.name.slice("member:".length);
      const rec = await loadMember(env, email);
      if (!rec || rec.status !== "active" || rec.billing === "apple" || !rec.sub_id) continue;
      known.add(rec.sub_id);
      if (counts.members >= RECONCILE_MAX) {
        counts.not_checked += 1;
        continue;
      }
      counts.members += 1;
      try {
        const sub = await readSubscription(env, rec.sub_id);
        const done = await settleSubscription(env, email, sub, true, { deps, host }, now);
        if (done.change === "ended") counts.ended += 1;
        else if (done.change) counts.changed += 1;
        if (done.member?.trial_ends_at) counts.trialing += 1;
        if (done.member?.trial_card === false) counts.trialing_no_card += 1;
        if (done.member?.past_due_since) counts.past_due += 1;
        if (done.mail === "sent") counts.emails_sent += 1;
        if (done.mail === "retry") counts.emails_failed += 1;
      } catch (e) {
        // Unreadable is not ended: nobody loses a feed over a bad answer.
        counts.unreadable += 1;
        console.warn("reconcile: not read:", (e as Error).message);
      }
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  try {
    counts.billed_unmatched = await billedUnmatched(env, known, now);
  } catch (e) {
    console.warn("reconcile: subscriptions not listed:", (e as Error).message);
  }
  await env.RATE_LIMIT_KV.put(RECONCILE_KEY, JSON.stringify({ at: now.toISOString(), ...counts }));
  return jsonResponse(request, 200, { ok: true, ...counts });
}

// ---------------------------------------------------------------------------
// GET /api/feed/<token>/<file>
// ---------------------------------------------------------------------------

export async function handlePersonalFeed(
  request: Request,
  env: Env,
  token: string,
  file: string,
): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !env.PERSONAL_BUCKET) return notConfigured(request);
  if (!TOKEN_RE.test(token) || !FEED_FILE_RE.test(file) ||
      file.includes("..")) {
    return jsonResponse(request, 400, { ok: false, error: "bad request" });
  }
  const email = await env.RATE_LIMIT_KV.get(`feedtok:${token}`);
  // Dec 15 2026 (proposal B): a free account's weekly edition is served
  // from its own token, for as long as the record holds that token and the
  // weekly edition is on. It never unlocks a paid feed.
  const weeklyEmail = email ? null : await env.RATE_LIMIT_KV.get(`weeklytok:${token}`);
  if (!email && !weeklyEmail) {
    return jsonResponse(request, 404, { ok: false, error: "not found" });
  }
  const member = await loadMember(env, (email || weeklyEmail)!);
  const servable = email
    ? member?.status === "active"
    : !!member && member.weekly_token === token && !member.weekly_off;
  if (!member || !servable) {
    return jsonResponse(request, 404, { ok: false, error: "not found" });
  }
  const key = `personal/${token}/${file}`;
  // Oct 28 2026: byte ranges. An edition is a 1-2 hour MP3; Apple Podcasts
  // and iOS Safari's <audio> stream it in ranges and seek by range (chapter
  // jumps), and every request here used to get the whole file as a 200.
  const range = request.method === "HEAD"
    ? null : parseByteRange(request.headers.get("Range"));
  // A range is resolved against the object's size first, so an
  // unsatisfiable one is a 416, never an R2 error.
  let span: { start: number; end: number } | null = null;
  let object: R2Object | R2ObjectBody | null;
  if (request.method === "HEAD") {
    object = await env.PERSONAL_BUCKET.head(key);
  } else if (range) {
    const meta = await env.PERSONAL_BUCKET.head(key);
    if (!meta) {
      return jsonResponse(request, 404, { ok: false, error: "not found" });
    }
    span = resolveRange(range, meta.size);
    if (!span) {
      const h = new Headers(corsHeaders(request));
      h.set("Content-Range", `bytes */${meta.size}`);
      h.set("Accept-Ranges", "bytes");
      return new Response(null, { status: 416, headers: h });
    }
    object = await env.PERSONAL_BUCKET.get(key, {
      range: { offset: span.start, length: span.end - span.start + 1 },
    });
  } else {
    object = await env.PERSONAL_BUCKET.get(key);
  }
  if (!object) {
    return jsonResponse(request, 404, { ok: false, error: "not found" });
  }
  const headers = new Headers(corsHeaders(request));
  object.writeHttpMetadata(headers);
  headers.set("etag", object.httpEtag);
  if (file.endsWith(".rss")) {
    headers.set("Content-Type", "application/rss+xml; charset=utf-8");
  } else if (file.endsWith(".mp3")) {
    headers.set("Content-Type", "audio/mpeg");
  }
  headers.set("Cache-Control", "private, max-age=300");
  headers.set("Accept-Ranges", "bytes");
  const size = object.size;
  const hasSize = typeof size === "number";
  if (request.method === "HEAD") {
    if (hasSize) headers.set("Content-Length", String(size));
    return new Response(null, { status: 200, headers });
  }
  if (file.endsWith(".mp3") && (!span || span.start === 0)) {
    // Dec 15 2026: one date per member per day, never an error for the app.
    // Dec 28 2026: the free Sunday edition too, under its own token.
    try {
      const key = audioFetchKey(token);
      const today = todayIso();
      if ((await env.RATE_LIMIT_KV.get(key)) !== today) {
        await env.RATE_LIMIT_KV.put(key, today, { expirationTtl: 90 * 86_400 });
        if (!(await env.RATE_LIMIT_KV.get(AUDIO_FETCH_SINCE_KEY))) {
          await env.RATE_LIMIT_KV.put(AUDIO_FETCH_SINCE_KEY, today);
        }
      }
    } catch (e) {
      console.log("feed: fetch note skipped:", (e as Error).message);
    }
  }
  const body = (object as R2ObjectBody).body;
  if (span) {
    headers.set("Content-Range", `bytes ${span.start}-${span.end}/${size}`);
    headers.set("Content-Length", String(span.end - span.start + 1));
    return new Response(body, { status: 206, headers });
  }
  if (hasSize) headers.set("Content-Length", String(size));
  return new Response(body, { status: 200, headers });
}

/** One `bytes=` range as an R2 range, or null for no / an unusable header
 *  (a multi-range request is answered whole, which HTTP allows). */
export function parseByteRange(header: string | null): R2Range | null {
  const m = /^bytes=(\d*)-(\d*)$/.exec((header || "").trim());
  if (!m || (m[1] === "" && m[2] === "")) return null;
  if (m[1] === "") return { suffix: Number(m[2]) };
  const offset = Number(m[1]);
  if (m[2] === "") return { offset };
  const end = Number(m[2]);
  if (end < offset) return null;
  return { offset, length: end - offset + 1 };
}

/** The inclusive byte span an R2 range covers in an object of `size`. */
export function resolveRange(range: R2Range, size: number): { start: number; end: number } | null {
  let start: number;
  let end: number;
  if ("suffix" in range && range.suffix !== undefined) {
    if (range.suffix <= 0) return null;
    start = Math.max(0, size - range.suffix);
    end = size - 1;
  } else {
    start = (range as { offset?: number }).offset ?? 0;
    const len = (range as { length?: number }).length;
    end = len !== undefined ? Math.min(size - 1, start + len - 1) : size - 1;
  }
  if (start >= size || start < 0 || end < start) return null;
  return { start, end };
}

// ---------------------------------------------------------------------------
// GET /api/admin/personal-specs
// ---------------------------------------------------------------------------

export async function handleAdminSpecs(
  request: Request,
  env: Env,
): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !env.PERSONAL_ADMIN_TOKEN) {
    return notConfigured(request);
  }
  const auth = request.headers.get("Authorization") || "";
  const expected = `Bearer ${env.PERSONAL_ADMIN_TOKEN}`;
  // Oct 16 2026: constant-time compare (same shape as JWT sig check).
  if (!bearerEquals(auth, expected)) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const specs: object[] = [];
  let appleLapsedCount = 0;
  let cursor: string | undefined;
  do {
    const page = await env.RATE_LIMIT_KV.list({
      prefix: "member:",
      cursor,
    });
    for (const key of page.keys) {
      const raw = await env.RATE_LIMIT_KV.get(key.name);
      if (!raw) continue;
      let rec: MemberRecord;
      try {
        rec = JSON.parse(raw);
      } catch {
        continue;
      }
      // Dec 21 2026: a backstop for App Store memberships. Their end is
      // Apple's notification (iap.ts); if every delivery of one failed,
      // the paid period's own end date stops new editions a week later.
      // Nothing is deleted here: opening the app renews the record.
      if (rec.status === "active" && rec.feed_token && appleLapsed(rec)) {
        appleLapsedCount += 1;
        continue;
      }
      if (rec.status === "active" && rec.feed_token) {
        // A paying member ALWAYS gets a feed: fewer than 2 chosen shows
        // falls back to the starter lineup instead of silently dropping
        // the member from the build (their feed URL used to 404 forever).
        const chosen = (rec.shows?.length ?? 0) >= 2
          ? rec.shows
          : [...DEFAULT_LINEUP];
        // Deliberately NO email: the batch builder is PII-light.
        specs.push({
          token: rec.feed_token,
          shows: chosen,
          tier: rec.tier,
          first_name: rec.first_name || "",
          city: rec.city || "",
          cities: rec.cities ?? (rec.city ? [rec.city] : []),
          topics: rec.topics ?? [],
          ...(rec.addons !== undefined ? { addons: rec.addons } : {}),
          // Oct 18 2026: the member's own note and length budget. The
          // builder re-scrubs and re-validates both (validate_spec).
          ...(rec.profile ? { profile: rec.profile } : {}),
          ...(rec.target_minutes ? { target_minutes: rec.target_minutes } : {}),
          // Oct 29 2026: the stocks they hear news about. The builder
          // re-validates the shapes (validate_spec).
          ...(rec.tickers !== undefined ? { tickers: rec.tickers } : {}),
          ...(rec.stock_news ? { stock_news: rec.stock_news } : {}),
          // Nov 13 2026: routes and trips (personal data — this route is
          // bearer-only and carries no address). A finished trip is dropped
          // here too, so nothing past its date leaves the Worker.
          ...(rec.routes?.length ? { routes: rec.routes } : {}),
          ...(rec.trips?.length ? { trips: cleanTrips(rec.trips) } : {}),
          // Dec 15 2026: other podcasts (feed URLs + place). The builder
          // re-validates them (engine.personal_podcasts.clean_podcasts).
          ...(rec.podcasts?.length ? { podcasts: cleanPodcasts(rec.podcasts) } : {}),
          // Dec 15 2026: the sports they follow (re-cleaned by the builder).
          ...(rec.sports?.length ? { sports: rec.sports, sports_detail: rec.sports_detail ?? "full" } : {}),
          // Dec 15 2026: more/less like this (re-cleaned by the builder).
          ...(rec.story_votes?.length ? { story_votes: cleanStoryVotes(rec.story_votes) } : {}),
          default_lineup: (rec.shows?.length ?? 0) < 2,
          // Dec 20 2026: the member declined AI use of their details.
          ...(aiDeclined(rec) ? { ai_personal: false } : {}),
        });
      }
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return jsonResponse(request, 200, {
    ok: true, specs,
    ...(appleLapsedCount ? { apple_lapsed: appleLapsedCount } : {}),
  });
}

// ---------------------------------------------------------------------------
// POST /api/admin/sync-email-tags  (Nov 1 2026)
//
// Reconciles the Nerra Daily email's `personal-paid` tag with every member
// record: set while the membership is active, cleared otherwise. Covers the
// members who paid before the tag existed and any webhook that failed to
// reach Buttondown. `?lineups=1` (a one-time backfill) also adds each
// record's lineup shows to the email; the nightly run never does, because a
// member may have taken a lineup show out of the email on purpose.
// Counts only in the response: no address leaves the Worker.
//
// Dec 28 2026: also accepts PERSONAL_DEMAND_TOKEN, except for the backfill.
// The nightly run had skipped itself every night since Nov 1: the public
// repo has never held the admin token.
// ---------------------------------------------------------------------------

export async function handleEmailSync(request: Request, env: Env): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !env.BUTTONDOWN_API_KEY
      || !(env.PERSONAL_DEMAND_TOKEN || env.PERSONAL_ADMIN_TOKEN)) {
    return notConfigured(request);
  }
  const withLineups = new URL(request.url).searchParams.get("lineups") === "1";
  const auth = request.headers.get("Authorization") || "";
  const allowed = withLineups
    ? !!env.PERSONAL_ADMIN_TOKEN && bearerEquals(auth, `Bearer ${env.PERSONAL_ADMIN_TOKEN}`)
    : countsBearerOk(request, env);
  if (!allowed) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const counts = { members: 0, paid: 0, updated: 0, not_on_list: 0 };
  let cursor: string | undefined;
  do {
    const page = await env.RATE_LIMIT_KV.list({ prefix: "member:", cursor });
    for (const key of page.keys) {
      const raw = await env.RATE_LIMIT_KV.get(key.name);
      if (!raw) continue;
      let rec: MemberRecord;
      try {
        rec = JSON.parse(raw);
      } catch {
        continue;
      }
      const email = key.name.slice("member:".length);
      const paid = rec.status === "active" && !!rec.feed_token;
      counts.members += 1;
      if (paid) counts.paid += 1;
      const tags = await applyEmailChange(env, email, {
        paid,
        ...(withLineups ? { addShows: rec.shows || [] } : {}),
      });
      if (tags) counts.updated += 1;
      else counts.not_on_list += 1;
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return jsonResponse(request, 200, { ok: true, ...counts });
}

// ---------------------------------------------------------------------------
// GET /api/admin/show-demand
// ---------------------------------------------------------------------------
//
// Oct 13 2026, Nerra Personal gating (engine/access.py): a members-only show
// runs only on a day paying members carry it. This answers "how many active
// paying members have each show in their lineup" — COUNTS ONLY, never a
// name, city, email or feed token, so the public repo's show runs can hold
// the token that reads it. A member with fewer than two chosen shows counts
// toward the starter lineup, exactly as the feed builder will build them.
// Accepts PERSONAL_DEMAND_TOKEN (the counts-only token) or the full admin token.

export function countShowDemand(records: MemberRecord[]): Record<string, number> {
  const demand: Record<string, number> = {};
  for (const rec of records) {
    if (rec.status !== "active" || !rec.feed_token) continue;
    const chosen = (rec.shows?.length ?? 0) >= 2 ? rec.shows : [...DEFAULT_LINEUP];
    for (const slug of new Set(chosen)) {
      demand[slug] = (demand[slug] || 0) + 1;
    }
  }
  return demand;
}

/** Paying members by what brought them (Dec 1 2026) — COUNTS of tags and
 *  page paths, the same no-person rule as the demand above. A member who
 *  paid before checkout attribution existed is `(before capture)`, never
 *  direct; one whose checkout carried no source is `(none)`. */
export function countAcquisition(records: MemberRecord[]): {
  by_first_touch_source: Record<string, number>;
  by_first_touch_campaign: Record<string, number>;
  by_last_touch_campaign: Record<string, number>;
  by_checkout_page: Record<string, number>;
} {
  const out = {
    by_first_touch_source: {} as Record<string, number>,
    by_first_touch_campaign: {} as Record<string, number>,
    by_last_touch_campaign: {} as Record<string, number>,
    by_checkout_page: {} as Record<string, number>,
  };
  const bump = (m: Record<string, number>, k: string) => { m[k] = (m[k] || 0) + 1; };
  for (const rec of records) {
    if (rec.status !== "active" || !rec.feed_token) continue;
    const a = rec.acquisition;
    if (!a) {
      for (const m of Object.values(out)) bump(m, "(before capture)");
      continue;
    }
    bump(out.by_first_touch_source,
      a.first_touch_source || a.first_touch_referrer || "(none)");
    bump(out.by_first_touch_campaign, a.first_touch_campaign || "(none)");
    bump(out.by_last_touch_campaign, a.last_touch_campaign || "(none)");
    bump(out.by_checkout_page, a.checkout_page || "(none)");
  }
  return out;
}

export async function handleShowDemand(
  request: Request,
  env: Env,
): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !(env.PERSONAL_DEMAND_TOKEN || env.PERSONAL_ADMIN_TOKEN)) {
    return notConfigured(request);
  }
  if (!countsBearerOk(request, env)) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const records: MemberRecord[] = [];
  let cursor: string | undefined;
  do {
    const page = await env.RATE_LIMIT_KV.list({ prefix: "member:", cursor });
    for (const key of page.keys) {
      const raw = await env.RATE_LIMIT_KV.get(key.name);
      if (!raw) continue;
      try {
        records.push(JSON.parse(raw));
      } catch {
        continue;
      }
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  const demand = countShowDemand(records);
  const members = records.filter((r) => r.status === "active" && r.feed_token).length;
  const acquisition = countAcquisition(records);
  return jsonResponse(request, 200, {
    ok: true, members, demand, acquisition,
    free_accounts: records.filter(isFreeAccount).length,
  });
}

// ---------------------------------------------------------------------------
// GET /api/admin/personal-feed-health  (Nov 6 2026)
// ---------------------------------------------------------------------------
//
// How fresh the members' PRIVATE feeds are: for every active paying member,
// the newest edition date in personal/<token>/episodes.json, summarised as
// COUNTS (engine/build summariseFeedFreshness) — never a name, city, email
// or feed token, so the public repo's daily audit can hold the token that
// reads it. Accepts PERSONAL_DEMAND_TOKEN or the full admin token, like
// show-demand. Nov 2-6 2026: every batch run failed on a 401 and no member's
// feed moved for five days while every public check stayed green.

export async function handleFeedHealth(
  request: Request,
  env: Env,
  now = new Date(),
): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !env.PERSONAL_BUCKET
      || !(env.PERSONAL_DEMAND_TOKEN || env.PERSONAL_ADMIN_TOKEN)) {
    return notConfigured(request);
  }
  if (!countsBearerOk(request, env)) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const latest: (string | null)[] = [];
  const fetched: (string | null)[] = [];
  const weeklyLatest: (string | null)[] = [];
  const weeklyFetched: (string | null)[] = [];
  let pastDue = 0;
  let pastDueLong = 0;
  const longAgo = new Date(now.getTime() - PAST_DUE_LONG_DAYS * 86400_000).toISOString().slice(0, 10);
  let cursor: string | undefined;
  do {
    const page = await env.RATE_LIMIT_KV.list({ prefix: "member:", cursor });
    for (const key of page.keys) {
      const raw = await env.RATE_LIMIT_KV.get(key.name);
      if (!raw) continue;
      let rec: MemberRecord;
      try {
        rec = JSON.parse(raw);
      } catch {
        continue;
      }
      if (weeklyEligible(rec)) {
        const tok = rec.weekly_token;
        weeklyLatest.push(tok ? await readLatestEditionDate(env, tok) : null);
        weeklyFetched.push(tok ? await env.RATE_LIMIT_KV.get(audioFetchKey(tok)) : null);
      }
      if (rec.status !== "active" || !rec.feed_token) continue;
      if (rec.past_due_since) pastDue += 1;
      if (rec.past_due_since && rec.past_due_since <= longAgo) pastDueLong += 1;
      latest.push(await readLatestEditionDate(env, rec.feed_token));
      fetched.push(await env.RATE_LIMIT_KV.get(audioFetchKey(rec.feed_token)));
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return jsonResponse(request, 200, {
    ok: true, ...summariseFeedFreshness(latest, todayIso(now)),
    ...summariseAudioFetches(fetched, todayIso(now)),
    audio_counter_since: await env.RATE_LIMIT_KV.get(AUDIO_FETCH_SINCE_KEY),
    // Dec 28 2026: the free accounts a Sunday edition is made for, how many
    // got one this week, and how many of their apps fetched it. The first of
    // these was 0 from the day the edition shipped, and nothing said so.
    weekly_accounts: weeklyLatest.length,
    weekly_built_7d: datesInWindow(weeklyLatest, todayIso(now)),
    weekly_fetched_7d: datesInWindow(weeklyFetched, todayIso(now)),
    // Dec 28 2026: a payment that keeps failing is served for free.
    members_past_due: pastDue,
    members_past_due_long: pastDueLong,
    billing_check: JSON.parse((await env.RATE_LIMIT_KV.get(RECONCILE_KEY)) || "null"),
    settings: workerSettings(env),
    refused: await readRefusals(env),
  });
}

/** Stripe tries a card for two to four weeks; past this, someone should
 *  look at what the account is set to do when it gives up. */
const PAST_DUE_LONG_DAYS = 21;

/** Which of the things a paying member relies on this Worker is set up for.
 *  Yes or no, never a value. For the whole life of the account page the
 *  Stripe key was missing here, "Manage plan & billing" was hidden from every
 *  member, and nothing said so (found Dec 28 2026). */
export function workerSettings(env: Env): Record<string, boolean> {
  return {
    billing_page: Boolean(env.STRIPE_SECRET_KEY),
    stripe_webhook: Boolean(env.STRIPE_WEBHOOK_SECRET),
    plan_prices: Boolean(env.STRIPE_PRICE_PERSONAL && env.STRIPE_PRICE_PNN),
    first_edition: dispatchAvailable(env),
    sign_in_email: Boolean(env.RESEND_API_KEY && env.RESEND_FROM_EMAIL),
    email_list: Boolean(env.BUTTONDOWN_API_KEY),
  };
}

// ---------------------------------------------------------------------------
// GET /api/admin/weekly-specs  (Dec 15 2026, review proposal B)
//
// The free accounts' weekly edition: every record with no active plan, made
// by a VERIFIED session (an unverified form can create a record for any
// address; that one never gets an edition), and the weekly edition not
// turned off. A record gets its weekly token here, once. Same shape as
// /personal-specs, minus every paid field; no email in the response.
// ---------------------------------------------------------------------------

/** A free account: no plan running, and an address its owner has opened a
 *  sign-in link at. A reader of the email who never did is not one. */
export function isFreeAccount(rec: MemberRecord): boolean {
  return rec.status !== "active" && rec.created_iat === undefined;
}

export function weeklyEligible(rec: MemberRecord): boolean {
  return isFreeAccount(rec) && !rec.weekly_off;
}

/**
 * A verified free account's weekly token, minted once (Dec 20 2026). A
 * missing record becomes the empty free record a lineup save would make;
 * an account that turned the edition off is left alone.
 */
export async function ensureWeeklyRecord(
  env: Env, email: string, member: MemberRecord | null,
): Promise<MemberRecord | null> {
  if (member?.weekly_off || member?.weekly_token) return member;
  if (member?.status === "active") return member;
  const rec: MemberRecord = member ? { ...member } : {
    shows: [], first_name: "", city: "", tier: "none", status: "none",
    updated_at: new Date().toISOString(),
  };
  delete rec.created_iat;
  rec.weekly_token = randomToken();
  await env.RATE_LIMIT_KV!.put(`weeklytok:${rec.weekly_token}`, email);
  await saveMember(env, email, rec);
  return rec;
}

export async function handleWeeklySpecs(request: Request, env: Env): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !env.PERSONAL_ADMIN_TOKEN) return notConfigured(request);
  const auth = request.headers.get("Authorization") || "";
  if (!bearerEquals(auth, `Bearer ${env.PERSONAL_ADMIN_TOKEN}`)) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const specs: object[] = [];
  let cursor: string | undefined;
  do {
    const page = await env.RATE_LIMIT_KV.list({ prefix: "member:", cursor });
    for (const key of page.keys) {
      const raw = await env.RATE_LIMIT_KV.get(key.name);
      if (!raw) continue;
      let rec: MemberRecord;
      try {
        rec = JSON.parse(raw);
      } catch {
        continue;
      }
      if (!weeklyEligible(rec)) continue;
      const email = key.name.slice("member:".length);
      if (!rec.weekly_token) {
        rec.weekly_token = randomToken();
        await env.RATE_LIMIT_KV.put(`weeklytok:${rec.weekly_token}`, email);
        await saveMember(env, email, rec);
      }
      const chosen = (rec.shows?.length ?? 0) >= 2 ? rec.shows : [...DEFAULT_LINEUP];
      specs.push({
        token: rec.weekly_token,
        shows: chosen,
        first_name: rec.first_name || "",
        ...(rec.profile ? { profile: rec.profile } : {}),
        ...(rec.story_votes?.length ? { story_votes: cleanStoryVotes(rec.story_votes) } : {}),
        ...(aiDeclined(rec) ? { ai_personal: false } : {}),
      });
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return jsonResponse(request, 200, { ok: true, specs });
}

// ---------------------------------------------------------------------------
// GET /api/admin/personal-silent  (Dec 15 2026, review proposal H)
//
// The paying members whose edition audio has not left R2 in
// AUDIO_FETCH_WINDOW_DAYS days: first name, address and the last fetch
// date, for a personal note from the operator. Bearer-only on the ADMIN
// token (never the demand token), never logged, never written to the repo:
// the daily audit reads only the count from /personal-feed-health.
// ---------------------------------------------------------------------------

export async function handleSilentMembers(
  request: Request,
  env: Env,
  now = new Date(),
): Promise<Response> {
  if (!env.RATE_LIMIT_KV || !env.PERSONAL_ADMIN_TOKEN) return notConfigured(request);
  const auth = request.headers.get("Authorization") || "";
  if (!bearerEquals(auth, `Bearer ${env.PERSONAL_ADMIN_TOKEN}`)) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const today = todayIso(now);
  const silent: { first_name: string; email: string; last_fetched: string | null }[] = [];
  let cursor: string | undefined;
  do {
    const page = await env.RATE_LIMIT_KV.list({ prefix: "member:", cursor });
    for (const key of page.keys) {
      const raw = await env.RATE_LIMIT_KV.get(key.name);
      if (!raw) continue;
      let rec: MemberRecord;
      try {
        rec = JSON.parse(raw);
      } catch {
        continue;
      }
      if (rec.status !== "active" || !rec.feed_token) continue;
      const last = await env.RATE_LIMIT_KV.get(audioFetchKey(rec.feed_token));
      if (summariseAudioFetches([last], today).audio_not_fetched_7d) {
        silent.push({ first_name: rec.first_name || "", email: key.name.slice("member:".length),
                      last_fetched: last });
      }
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return jsonResponse(request, 200, { ok: true, today, silent });
}
