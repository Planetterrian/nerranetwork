/**
 * The Nerra app for iPhone and iPad: the Worker side (Dec 20 2026).
 *
 * Plan: the "Nerra on iPhone, iPad and Android" doc, Phase 0. The app is a
 * new front end on the existing account; nothing here forks the identity.
 *
 *   POST /api/account/delete   - delete this account (App Store 5.1.1(v))
 *   POST /api/app/push         - register a device for notifications
 *   POST /api/app/play         - count one start or finish of an episode
 *   GET  /api/app/play-counts  - those counts by day (counts-only token)
 *   GET  /api/admin/push-targets?topic=… - devices for a topic (admin token)
 *   POST /api/admin/push-send - send one alert to a topic (push.ts, Dec 20 2026)
 *
 * Sign-in reuses POST /api/login-code: with `"client":"app"` it also
 * returns the session JWT in the body, and sessionFromCookie accepts it as
 * `Authorization: Bearer <jwt>` (personal.ts).
 *
 * Rules carried over from the rest of the Worker:
 *   - Deleting an account never leaves a paying subscription behind: if the
 *     Stripe cancel fails, nothing is deleted and the app is told why.
 *   - Play counts are integers under a date, a show and an event. No
 *     device id, no member token, no IP is stored (a member's feed token
 *     never reaches analytics, Oct 29 2026).
 *   - No log line carries an email address or a whole token.
 */

import { jsonResponse } from "./cors";
import { cookieFor, countsKeyEquals, requireJsonBody, utcDateString } from "./handlers";
import { bump, countsKv } from "./landings";
import { sessionFromCookie } from "./personal";
import type { Env } from "./types";

const BUTTONDOWN_BASE = "https://api.buttondown.email/v1";
const STRIPE_API = "https://api.stripe.com/v1";

// --- push -----------------------------------------------------------------

/** APNs device tokens are 32 bytes, sent as 64 hex characters; allow up to
 *  100 bytes in case Apple lengthens them. FCM tokens (Android, later) are
 *  longer and use a different alphabet, so they get their own shape. */
const APNS_TOKEN_RE = /^[a-f0-9]{64,200}$/;
const FCM_TOKEN_RE = /^[A-Za-z0-9_:-]{100,300}$/;
export const PUSH_PLATFORMS = ["ios", "android"] as const;

/** What a device may ask to be told about. `edition` = this member's
 *  Personal edition is ready; `nerra_daily` = the network's morning
 *  edition; `show:<slug>` = a new episode of one show. */
const TOPIC_RE = /^(edition|nerra_daily|show:[a-z0-9_]{2,40})$/;
export const PUSH_TOPICS_MAX = 40;
const DEVICES_PER_MEMBER_MAX = 5;
const PUSH_TTL_SECONDS = 180 * 24 * 3600; // a device that stops checking in ages out

export interface PushRecord {
  platform: (typeof PUSH_PLATFORMS)[number];
  topics: string[];
  /** Set only when the device registered while signed in; read only to
   *  resolve the `edition` topic to that member's feed token. */
  email?: string;
  updated_at: string;
}

export function cleanTopics(raw: unknown): string[] {
  if (!Array.isArray(raw)) return [];
  const out: string[] = [];
  for (const t of raw) {
    if (typeof t !== "string") continue;
    const v = t.trim().toLowerCase();
    if (TOPIC_RE.test(v) && !out.includes(v)) out.push(v);
    if (out.length >= PUSH_TOPICS_MAX) break;
  }
  return out;
}

function tokenShapeOk(platform: string, token: string): boolean {
  return platform === "ios" ? APNS_TOKEN_RE.test(token) : FCM_TOKEN_RE.test(token);
}

// --- small helpers -------------------------------------------------------

async function ipAllowed(env: Env, route: string, request: Request,
                         perHour: number): Promise<boolean> {
  const kv = env.RATE_LIMIT_KV;
  if (!kv) return true;
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";
  const hour = Math.floor(Date.now() / 3_600_000);
  const key = `rl:app-${route}:${hour}:${ip}`;
  const n = parseInt((await kv.get(key)) || "0", 10) || 0;
  if (n >= perHour) return false;
  await kv.put(key, String(n + 1), { expirationTtl: 3700 });
  return true;
}

async function readJson(request: Request): Promise<Record<string, unknown> | null> {
  try {
    const body = await request.json();
    return body && typeof body === "object" && !Array.isArray(body)
      ? body as Record<string, unknown> : null;
  } catch {
    return null;
  }
}

function adminOk(request: Request, env: Env): boolean {
  const want = env.PERSONAL_ADMIN_TOKEN;
  const got = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  return !!want && !!got && countsKeyEquals(got, want);
}

// --- POST /api/account/delete ---------------------------------------------

async function deletePrefix(bucket: R2Bucket | undefined, prefix: string): Promise<number> {
  if (!bucket) return 0;
  let removed = 0;
  let cursor: string | undefined;
  do {
    const page = await bucket.list({ prefix, cursor });
    const keys = page.objects.map((o) => o.key);
    if (keys.length) {
      await bucket.delete(keys);
      removed += keys.length;
    }
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
  return removed;
}

/** Cancel now (not at period end): the account it belongs to is going. */
async function cancelSubscription(env: Env, subId: string): Promise<"cancelled" | "gone"> {
  const res = await fetch(`${STRIPE_API}/subscriptions/${encodeURIComponent(subId)}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${env.STRIPE_SECRET_KEY}` },
  });
  if (res.ok) return "cancelled";
  if (res.status === 404) return "gone";
  const body: any = await res.json().catch(() => ({}));
  // An already-cancelled subscription answers 400 with this code.
  if (body?.error?.code === "resource_missing") return "gone";
  throw new Error(`stripe cancel ${res.status}: ${body?.error?.message || "?"}`);
}

async function deleteEmailSubscriber(env: Env, email: string): Promise<"deleted" | "absent" | "failed"> {
  if (!env.BUTTONDOWN_API_KEY) return "failed";
  try {
    const res = await fetch(`${BUTTONDOWN_BASE}/subscribers/${encodeURIComponent(email)}`, {
      method: "DELETE",
      headers: { Authorization: `Token ${env.BUTTONDOWN_API_KEY}` },
    });
    if (res.ok) return "deleted";
    if (res.status === 404) return "absent";
    console.error("account-delete: buttondown", res.status);
    return "failed";
  } catch (e) {
    console.error("account-delete: buttondown unreachable", (e as Error).message);
    return "failed";
  }
}

export async function handleAccountDelete(request: Request, env: Env): Promise<Response> {
  if (!env.RATE_LIMIT_KV) {
    return jsonResponse(request, 503, { ok: false, error: "not configured" });
  }
  const sess = await sessionFromCookie(request, env);
  if (!sess) return jsonResponse(request, 401, { ok: false, error: "auth required" });
  // Same rule as billing: only a session that read the inbox may do this.
  if (!sess.verified) {
    return jsonResponse(request, 403, { ok: false, error: "verify_required",
      message: "Sign in with the code we email you, then delete the account." });
  }
  const notJson = requireJsonBody(request);
  if (notJson) return notJson;
  const body = await readJson(request);
  if (body?.confirm !== "delete") {
    return jsonResponse(request, 400, { ok: false, error: "confirm must be \"delete\"" });
  }
  const kv = env.RATE_LIMIT_KV;
  const email = sess.email;
  const raw = await kv.get(`member:${email}`);
  let member: Record<string, any> | null = null;
  try { member = raw ? JSON.parse(raw) : null; } catch { member = null; }

  // 1. Billing first. If Stripe will not cancel, stop before anything is
  //    deleted: a deleted account must never keep paying.
  let billing: "none" | "cancelled" | "gone" | "apple" = "none";
  // Dec 21 2026: only Apple can cancel a subscription it bills. The account
  // is still deleted (the member asked), and the answer says plainly that
  // the App Store subscription must be cancelled on the device; the app
  // opens Apple's own sheet for it before it calls this route.
  if (member?.billing === "apple" && member.status === "active") billing = "apple";
  // `active` covers a trial and a cancel-at-period-end too (personal.ts).
  if (member?.sub_id && member.status === "active") {
    if (!env.STRIPE_SECRET_KEY) {
      return jsonResponse(request, 409, { ok: false, error: "cancel_billing_first",
        message: "Cancel Nerra Personal from Manage billing first, then delete the account." });
    }
    try {
      billing = await cancelSubscription(env, String(member.sub_id));
    } catch (e) {
      console.error("account-delete: stripe cancel failed", (e as Error).message);
      return jsonResponse(request, 502, { ok: false, error: "billing_cancel_failed",
        message: "We could not cancel billing, so nothing was deleted. Try again, or cancel from Manage billing first." });
    }
  }

  // 2. Private feeds: the token mappings (instant revoke) and the audio.
  let audioRemoved = 0;
  for (const [prefix, tok] of [["feedtok:", member?.feed_token], ["weeklytok:", member?.weekly_token]] as const) {
    if (typeof tok === "string" && tok) {
      await kv.delete(`${prefix}${tok}`);
      try {
        audioRemoved += await deletePrefix(env.PERSONAL_BUCKET, `personal/${tok}/`);
      } catch (e) {
        console.error("account-delete: r2 cleanup failed", tok.slice(0, 8), (e as Error).message);
      }
    }
  }
  if (typeof member?.sub_id === "string" && member.sub_id) await kv.delete(`sub:${member.sub_id}`);
  // Dec 21 2026: the links to an App Store subscription and to the app's
  // purchase token go with the account.
  if (typeof member?.apple_otid === "string" && member.apple_otid) await kv.delete(`aotx:${member.apple_otid}`);
  if (typeof member?.iap_token === "string" && member.iap_token) await kv.delete(`iapacct:${member.iap_token}`);

  // 3. Devices registered while signed in.
  const devRaw = await kv.get(`pushdev:${email}`);
  let devices: string[] = [];
  try { devices = devRaw ? JSON.parse(devRaw) : []; } catch { devices = []; }
  for (const d of Array.isArray(devices) ? devices : []) {
    if (typeof d === "string") await kv.delete(`push:${d}`);
  }
  await kv.delete(`pushdev:${email}`);

  // 4. The member record itself, then the email list (Nerra Daily).
  await kv.delete(`member:${email}`);
  const emailList = await deleteEmailSubscriber(env, email);

  console.log("account-delete: done", JSON.stringify({ billing, audioRemoved, emailList,
    hadRecord: !!member, devices: devices.length }));
  return jsonResponse(request, 200, {
    ok: true, billing, email_list: emailList,
    ...(billing === "apple" ? {
      message: "Your account is deleted. Your App Store subscription is billed by Apple and keeps renewing until you cancel it in your iPhone's subscription settings.",
    } : {}),
  },
    // Clear the browser session as well (the app drops its bearer token).
    { "Set-Cookie": cookieFor("", 0),
      "Cache-Control": "no-store" });
}

// --- POST /api/app/push ---------------------------------------------------

export async function handlePushRegister(request: Request, env: Env): Promise<Response> {
  const kv = env.RATE_LIMIT_KV;
  if (!kv) return jsonResponse(request, 503, { ok: false, error: "not configured" });
  if (!await ipAllowed(env, "push", request, 30)) {
    return jsonResponse(request, 429, { ok: false, error: "rate limited" });
  }
  const notJson = requireJsonBody(request);
  if (notJson) return notJson;
  const body = await readJson(request);
  const platform = String(body?.platform ?? "");
  const token = String(body?.token ?? "").trim();
  if (!(PUSH_PLATFORMS as readonly string[]).includes(platform) || !tokenShapeOk(platform, token)) {
    return jsonResponse(request, 400, { ok: false, error: "platform and device token required" });
  }
  const topics = cleanTopics(body?.topics);
  const key = `push:${token}`;
  const prevRaw = await kv.get(key);
  let prev: PushRecord | null = null;
  try { prev = prevRaw ? JSON.parse(prevRaw) : null; } catch { prev = null; }

  // No topics = the listener turned notifications off: forget the device.
  if (!topics.length) {
    await kv.delete(key);
    if (prev?.email) await unlinkDevice(kv, prev.email, token);
    return jsonResponse(request, 200, { ok: true, topics: [] });
  }

  const sess = await sessionFromCookie(request, env);
  // `edition` only means something for a signed-in member.
  const kept = sess ? topics : topics.filter((t) => t !== "edition");
  const rec: PushRecord = { platform: platform as PushRecord["platform"], topics: kept,
    updated_at: new Date().toISOString() };
  if (sess) rec.email = sess.email;
  await kv.put(key, JSON.stringify(rec), { expirationTtl: PUSH_TTL_SECONDS });
  if (prev?.email && prev.email !== rec.email) await unlinkDevice(kv, prev.email, token);
  if (rec.email) await linkDevice(kv, rec.email, token);
  return jsonResponse(request, 200, { ok: true, topics: kept });
}

async function linkDevice(kv: KVNamespace, email: string, token: string) {
  const k = `pushdev:${email}`;
  let list: string[] = [];
  try { list = JSON.parse((await kv.get(k)) || "[]"); } catch { list = []; }
  list = [token, ...list.filter((t) => t !== token)].slice(0, DEVICES_PER_MEMBER_MAX);
  await kv.put(k, JSON.stringify(list), { expirationTtl: PUSH_TTL_SECONDS });
}

async function unlinkDevice(kv: KVNamespace, email: string, token: string) {
  const k = `pushdev:${email}`;
  let list: string[] = [];
  try { list = JSON.parse((await kv.get(k)) || "[]"); } catch { list = []; }
  const next = list.filter((t) => t !== token);
  if (next.length) await kv.put(k, JSON.stringify(next), { expirationTtl: PUSH_TTL_SECONDS });
  else await kv.delete(k);
}

// --- GET /api/admin/push-targets ------------------------------------------

/**
 * The devices to notify for one topic, for the sender (the private batch
 * host for `edition`, the Nerra Daily build for `nerra_daily`). For
 * `edition` each device comes with its member's CURRENT feed token, so the
 * batch can match it to the edition it just built; never an email.
 */
export interface PushTarget {
  platform: string;
  token: string;
  feed_token?: string;
}

/** Every device registered for one topic. For `edition` each device comes
 *  with its member's CURRENT feed token (paying members only); never an
 *  email. Shared by the targets route and the sender (push.ts). */
export async function collectPushTargets(kv: KVNamespace, topic: string): Promise<PushTarget[]> {
  const targets: PushTarget[] = [];
  const feedTokens = new Map<string, string | null>();
  let cursor: string | undefined;
  do {
    const page = await kv.list({ prefix: "push:", cursor });
    for (const key of page.keys) {
      let rec: PushRecord | null = null;
      try { rec = JSON.parse((await kv.get(key.name)) || "null"); } catch { rec = null; }
      if (!rec || !rec.topics?.includes(topic)) continue;
      const token = key.name.slice("push:".length);
      if (topic !== "edition") {
        targets.push({ platform: rec.platform, token });
        continue;
      }
      if (!rec.email) continue;
      if (!feedTokens.has(rec.email)) {
        let m: any = null;
        try { m = JSON.parse((await kv.get(`member:${rec.email}`)) || "null"); } catch { m = null; }
        feedTokens.set(rec.email, m?.status === "active" && m.feed_token ? String(m.feed_token) : null);
      }
      const ft = feedTokens.get(rec.email);
      if (ft) targets.push({ platform: rec.platform, token, feed_token: ft });
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return targets;
}

/** Forget one device (Apple said its token is dead). */
export async function forgetDevice(kv: KVNamespace, token: string): Promise<void> {
  let rec: PushRecord | null = null;
  try { rec = JSON.parse((await kv.get(`push:${token}`)) || "null"); } catch { rec = null; }
  await kv.delete(`push:${token}`);
  if (rec?.email) await unlinkDevice(kv, rec.email, token);
}

export async function handlePushTargets(request: Request, env: Env): Promise<Response> {
  const kv = env.RATE_LIMIT_KV;
  if (!kv) return jsonResponse(request, 503, { ok: false, error: "not configured" });
  if (!adminOk(request, env)) return jsonResponse(request, 401, { ok: false, error: "unauthorized" });
  const topic = (new URL(request.url).searchParams.get("topic") || "").toLowerCase();
  if (!TOPIC_RE.test(topic)) return jsonResponse(request, 400, { ok: false, error: "unknown topic" });
  const targets = await collectPushTargets(kv, topic);
  return jsonResponse(request, 200, { ok: true, topic, count: targets.length, targets },
    { "Cache-Control": "no-store" });
}

// --- POST /api/app/play, GET /api/app/play-counts -------------------------

export const PLAY_PREFIX = "appplay:";
export const PLAY_EVENTS = ["start", "finish"] as const;
const SHOW_RE = /^[a-z0-9_]{2,40}$/;
const PLAY_DAYS_DEFAULT = 28;
const PLAY_DAYS_MAX = 90;

/** The counter key for one play event, or "" when it is not ours to count:
 *  `<show>:<event>`. The episode is deliberately not part of the key. */
export function playKey(raw: unknown): string {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return "";
  const r = raw as Record<string, unknown>;
  const show = typeof r.show === "string" ? r.show.trim().toLowerCase() : "";
  const event = typeof r.event === "string" ? r.event.trim().toLowerCase() : "";
  if (!SHOW_RE.test(show) || !(PLAY_EVENTS as readonly string[]).includes(event)) return "";
  // A member's own edition counts under one name, whoever's it is.
  return `${show}:${event}`;
}

export async function handlePlay(request: Request, env: Env, ctx?: ExecutionContext): Promise<Response> {
  const done = new Response(null, { status: 204 });
  const kv = countsKv(env);
  if (!kv) return done;
  if (!await ipAllowed(env, "play", request, 240)) return done;
  let body: unknown = null;
  try {
    const text = await request.text();
    if (text.length <= 400) body = JSON.parse(text);
  } catch {
    return done;
  }
  const key = playKey(body);
  if (!key) return done;
  const work = bump(kv, PLAY_PREFIX, utcDateString(), key);
  if (ctx) ctx.waitUntil(work); else await work;
  return done;
}

export async function handlePlayCounts(request: Request, env: Env): Promise<Response> {
  const kv = countsKv(env);
  if (!kv) return jsonResponse(request, 503, { ok: false, error: "not configured" });
  const want = env.COUNTS_KEY;
  const got = request.headers.get("x-counts-key") || "";
  if (!want || !got || !countsKeyEquals(got, want)) {
    return jsonResponse(request, 401, { ok: false, error: "unauthorized" });
  }
  const daysParam = parseInt(new URL(request.url).searchParams.get("days") || "", 10);
  const days = Math.min(PLAY_DAYS_MAX, Math.max(1, Number.isFinite(daysParam) ? daysParam : PLAY_DAYS_DEFAULT));
  const by_day: Record<string, Record<string, number>> = {};
  const now = Date.now();
  for (let i = 0; i < days; i++) {
    const day = utcDateString(new Date(now - i * 86_400_000));
    let cursor: string | undefined;
    do {
      const page = await kv.list({ prefix: `${PLAY_PREFIX}${day}:`, cursor });
      for (const k of page.keys) {
        const n = parseInt((await kv.get(k.name)) || "0", 10);
        if (!Number.isFinite(n) || n <= 0) continue;
        (by_day[day] ??= {})[k.name.slice(`${PLAY_PREFIX}${day}:`.length)] = n;
      }
      cursor = page.list_complete ? undefined : page.cursor;
    } while (cursor);
  }
  return jsonResponse(request, 200, { ok: true, days, by_day }, { "Cache-Control": "no-store" });
}
