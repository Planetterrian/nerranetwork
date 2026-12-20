/**
 * Sending app notifications through Apple's push service (Dec 20 2026).
 *
 * The app registers devices with POST /api/app/push (app.ts). This file is
 * the other half: POST /api/admin/push-send, called by the network's own
 * jobs (Nerra Daily's build, a show run, the Personal batch) with the admin
 * token, sends one alert to every iOS device that asked for a topic.
 *
 * It stays a clean no-op until the operator creates an APNs key in the
 * Apple developer account and stores it on the Worker:
 *   wrangler secret put APNS_KEY_P8   (the .p8 file's PEM text)
 *   wrangler secret put APNS_KEY_ID   (the key's 10-character id)
 * Without them the route answers 503 `push_not_configured` and sends
 * nothing; a `dry_run` still reports how many devices would get it.
 *
 * Rules:
 *   - One alert per device per call; at most PUSH_SEND_MAX devices per call
 *     (a Worker request's subrequest budget), the rest reported, never
 *     silently dropped.
 *   - A device Apple reports gone (410, or 400 BadDeviceToken /
 *     Unregistered) is forgotten at once, so the list cannot rot.
 *   - `time_sensitive` is for a launch going live only; everything else is
 *     an ordinary alert the system may hold in a summary.
 *   - No log line carries a device token, an email or a feed token.
 */

import { jsonResponse } from "./cors";
import { countsKeyEquals, requireJsonBody } from "./handlers";
import { collectPushTargets, forgetDevice, type PushTarget } from "./app";
import type { Env } from "./types";

export const APNS_DEFAULT_BUNDLE_ID = "com.planetterrianventures.nerra";
export const APNS_DEFAULT_TEAM_ID = "GZ9G6943WH";
export const APNS_PRODUCTION_HOST = "api.push.apple.com";
export const APNS_SANDBOX_HOST = "api.sandbox.push.apple.com";
export const PUSH_SEND_MAX = 400;
export const PUSH_TITLE_MAX = 60;
export const PUSH_BODY_MAX = 178;
const PUSH_CONCURRENCY = 20;
/** Apple accepts a provider token for an hour; renew well before that. */
const APNS_JWT_TTL_MS = 45 * 60 * 1000;
/** A notification older than this is no longer news: Apple drops it. */
const PUSH_EXPIRY_SECONDS = 6 * 3600;

export function apnsConfigured(env: Env): boolean {
  return !!(env.APNS_KEY_P8 && env.APNS_KEY_ID);
}

// --- the provider token ----------------------------------------------------

function b64url(bytes: ArrayBuffer | Uint8Array): string {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let s = "";
  for (const b of u8) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function pemToDer(pem: string): Uint8Array {
  const body = pem.replace(/-----[^-]+-----/g, "").replace(/\s+/g, "");
  const bin = atob(body);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

let cachedJwt: { token: string; madeAt: number; keyId: string } | null = null;

/** The ES256 provider token Apple wants in `authorization: bearer`. Web
 *  Crypto's ECDSA signature is already the raw r||s form JWT uses. */
export async function apnsJwt(env: Env, now = Date.now()): Promise<string> {
  const keyId = env.APNS_KEY_ID!;
  if (cachedJwt && cachedJwt.keyId === keyId && now - cachedJwt.madeAt < APNS_JWT_TTL_MS) {
    return cachedJwt.token;
  }
  const header = b64url(new TextEncoder().encode(JSON.stringify({ alg: "ES256", kid: keyId })));
  const claims = b64url(new TextEncoder().encode(JSON.stringify({
    iss: env.APNS_TEAM_ID || APNS_DEFAULT_TEAM_ID,
    iat: Math.floor(now / 1000),
  })));
  const key = await crypto.subtle.importKey(
    "pkcs8", pemToDer(env.APNS_KEY_P8!),
    { name: "ECDSA", namedCurve: "P-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign(
    { name: "ECDSA", hash: "SHA-256" }, key,
    new TextEncoder().encode(`${header}.${claims}`));
  const token = `${header}.${claims}.${b64url(sig)}`;
  cachedJwt = { token, madeAt: now, keyId };
  return token;
}

/** For tests: forget the cached provider token. */
export function resetApnsJwtCache(): void {
  cachedJwt = null;
}

// --- the message ----------------------------------------------------------

export interface PushMessage {
  topic: string;
  title: string;
  body: string;
  /** An https nerranetwork.com link the app opens (an episode post, the
   *  edition); anything else is dropped. */
  url?: string;
  timeSensitive: boolean;
}

const URL_RE = /^https:\/\/(www\.)?nerranetwork\.com\/[A-Za-z0-9_\-./#?=&%]*$/;

/** Shorten on a word boundary, never mid-word (engine/titles.py's rule,
 *  in the Worker). */
export function clipWords(text: string, max: number): string {
  const t = text.replace(/\s+/g, " ").trim();
  if (t.length <= max) return t;
  const cut = t.slice(0, max - 1);
  const sp = cut.lastIndexOf(" ");
  return `${(sp > max * 0.5 ? cut.slice(0, sp) : cut).replace(/[\s,;:.-]+$/, "")}…`;
}

export function parsePushMessage(raw: Record<string, unknown> | null): PushMessage | string {
  if (!raw) return "invalid json";
  const topic = String(raw.topic ?? "").trim().toLowerCase();
  if (!/^(edition|nerra_daily|show:[a-z0-9_]{2,40})$/.test(topic)) return "unknown topic";
  const title = clipWords(String(raw.title ?? ""), PUSH_TITLE_MAX);
  const body = clipWords(String(raw.body ?? ""), PUSH_BODY_MAX);
  if (!title || !body) return "title and body required";
  const url = typeof raw.url === "string" && URL_RE.test(raw.url) ? raw.url : undefined;
  return { topic, title, body, url, timeSensitive: raw.time_sensitive === true };
}

export function apnsPayload(msg: PushMessage, collapseDay: string): {
  body: string; headers: Record<string, string>;
} {
  const payload: Record<string, unknown> = {
    aps: {
      alert: { title: msg.title, body: msg.body },
      sound: "default",
      "thread-id": msg.topic,
      "interruption-level": msg.timeSensitive ? "time-sensitive" : "active",
    },
    topic: msg.topic,
  };
  if (msg.url) payload.url = msg.url;
  return {
    body: JSON.stringify(payload),
    headers: {
      "apns-push-type": "alert",
      "apns-priority": msg.timeSensitive ? "10" : "5",
      "apns-expiration": String(Math.floor(Date.now() / 1000) + PUSH_EXPIRY_SECONDS),
      // A second send for the same topic on the same day replaces the
      // first on the Lock Screen instead of stacking.
      "apns-collapse-id": `${msg.topic}-${collapseDay}`.slice(0, 64),
    },
  };
}

/** Apple's answers that mean the device token is dead for good. */
export function deviceGone(status: number, reason: string): boolean {
  return status === 410 || (status === 400 && (reason === "BadDeviceToken" || reason === "Unregistered"));
}

// --- POST /api/admin/push-send --------------------------------------------

function adminOk(request: Request, env: Env): boolean {
  const want = env.PERSONAL_ADMIN_TOKEN;
  const got = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  return !!want && !!got && countsKeyEquals(got, want);
}

/**
 * Body: {topic, title, body, url?, time_sensitive?, feed_tokens?, dry_run?}
 * `feed_tokens` (topic `edition` only) limits the send to the members whose
 * edition was just built, so nobody is told an edition is ready before it is.
 */
export async function handlePushSend(request: Request, env: Env): Promise<Response> {
  const kv = env.RATE_LIMIT_KV;
  if (!kv) return jsonResponse(request, 503, { ok: false, error: "not configured" });
  if (!adminOk(request, env)) return jsonResponse(request, 401, { ok: false, error: "unauthorized" });
  const notJson = requireJsonBody(request);
  if (notJson) return notJson;
  let raw: Record<string, unknown> | null = null;
  try {
    const b = await request.json();
    raw = b && typeof b === "object" && !Array.isArray(b) ? b as Record<string, unknown> : null;
  } catch {
    raw = null;
  }
  const msg = parsePushMessage(raw);
  if (typeof msg === "string") return jsonResponse(request, 400, { ok: false, error: msg });

  let targets: PushTarget[] = (await collectPushTargets(kv, msg.topic))
    .filter((t) => t.platform === "ios");
  if (msg.topic === "edition" && Array.isArray(raw?.feed_tokens)) {
    const wanted = new Set((raw!.feed_tokens as unknown[]).map((t) => String(t)));
    targets = targets.filter((t) => t.feed_token && wanted.has(t.feed_token));
  }
  const overflow = Math.max(0, targets.length - PUSH_SEND_MAX);
  targets = targets.slice(0, PUSH_SEND_MAX);

  if (raw?.dry_run === true) {
    return jsonResponse(request, 200, { ok: true, dry_run: true, topic: msg.topic,
      devices: targets.length, overflow, configured: apnsConfigured(env) });
  }
  if (!apnsConfigured(env)) {
    return jsonResponse(request, 503, { ok: false, error: "push_not_configured",
      devices: targets.length });
  }

  const jwt = await apnsJwt(env);
  const host = env.APNS_HOST === APNS_SANDBOX_HOST ? APNS_SANDBOX_HOST : APNS_PRODUCTION_HOST;
  const bundle = env.APNS_BUNDLE_ID || APNS_DEFAULT_BUNDLE_ID;
  const { body, headers } = apnsPayload(msg, new Date().toISOString().slice(0, 10));
  let sent = 0;
  let failed = 0;
  let removed = 0;
  const reasons: Record<string, number> = {};

  for (let i = 0; i < targets.length; i += PUSH_CONCURRENCY) {
    const batch = targets.slice(i, i + PUSH_CONCURRENCY);
    await Promise.all(batch.map(async (t) => {
      try {
        const res = await fetch(`https://${host}/3/device/${t.token}`, {
          method: "POST",
          headers: { ...headers, "apns-topic": bundle, authorization: `bearer ${jwt}`,
            "content-type": "application/json" },
          body,
        });
        if (res.ok) {
          sent++;
          return;
        }
        failed++;
        const reason = String(((await res.json().catch(() => ({}))) as any)?.reason || res.status);
        reasons[reason] = (reasons[reason] || 0) + 1;
        if (deviceGone(res.status, reason)) {
          await forgetDevice(kv, t.token);
          removed++;
        }
      } catch {
        failed++;
        reasons.network = (reasons.network || 0) + 1;
      }
    }));
  }
  console.log("push-send", JSON.stringify({ topic: msg.topic, sent, failed, removed, overflow, reasons }));
  return jsonResponse(request, 200, { ok: true, topic: msg.topic, sent, failed, removed,
    overflow, reasons }, { "Cache-Control": "no-store" });
}
