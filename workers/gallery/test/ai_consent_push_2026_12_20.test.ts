/**
 * Dec 20 2026 — the Apple review's first items on the Worker side:
 *   - POST /api/account/ai-consent records the app's AI-data answer
 *     (App Store guideline 5.1.2(i)); GET /api/account reports it; a
 *     declined member's spec carries `ai_personal: false` in both exports.
 *   - POST /api/admin/push-send sends nothing until the APNs key is set,
 *     signs an ES256 provider token Apple can verify, sends only to iOS
 *     devices on the topic (and only to the members whose edition was
 *     built), and forgets a device Apple reports gone.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { handleAccount, handleAdminSpecs, handleAiConsent, handleWeeklySpecs } from "../src/personal";
import {
  apnsJwt, apnsPayload, clipWords, deviceGone, handlePushSend, parsePushMessage,
  resetApnsJwtCache,
} from "../src/push";
import { signJwt } from "../src/jwt";
import type { Env } from "../src/types";

const SECRET = "test-secret-test-secret-test-secret!";
const FEED = "a".repeat(32);

class FakeKV {
  store = new Map<string, string>();
  async get(key: string) { return this.store.get(key) ?? null; }
  async put(key: string, value: string) { this.store.set(key, value); }
  async delete(key: string) { this.store.delete(key); }
  async list(opts: { prefix: string }) {
    return {
      keys: [...this.store.keys()].filter((k) => k.startsWith(opts.prefix)).map((name) => ({ name })),
      list_complete: true, cursor: undefined,
    };
  }
}

function envWith(overrides: Record<string, unknown> = {}): Env {
  return {
    JWT_SECRET: SECRET,
    RATE_LIMIT_KV: new FakeKV() as unknown as KVNamespace,
    PERSONAL_ADMIN_TOKEN: "admin-token",
    ...overrides,
  } as unknown as Env;
}
const kvOf = (env: Env) => env.RATE_LIMIT_KV as unknown as FakeKV;

async function jwt(email: string, verified = true) {
  return signJwt({ sub: email, scope: "gallery-subscriber", ttlSeconds: 3600,
    ...(verified ? { v: 1 as const } : {}) }, SECRET);
}
const post = (path: string, body: unknown, headers: Record<string, string> = {}) =>
  new Request(`https://api.example.com${path}`, { method: "POST", body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", ...headers } });

function paid(env: Env, email: string, extra: Record<string, unknown> = {}) {
  kvOf(env).store.set(`member:${email}`, JSON.stringify({
    shows: ["spacex", "tesla"], first_name: "Dana", city: "Halifax", tier: "personal",
    status: "active", feed_token: FEED, updated_at: "", ...extra,
  }));
}

describe("AI-data consent", () => {
  it("records the answer and reports it on the account", async () => {
    const env = envWith();
    paid(env, "dana@example.com");
    const auth = { Authorization: `Bearer ${await jwt("dana@example.com")}` };
    const res = await handleAiConsent(post("/api/account/ai-consent",
      { choice: "declined", version: "2026-12-20" }, auth), env);
    expect(res.status).toBe(200);
    const stored = JSON.parse(kvOf(env).store.get("member:dana@example.com")!);
    expect(stored.ai_consent).toMatchObject({ choice: "declined", version: "2026-12-20", via: "app" });
    expect(stored.feed_token).toBe(FEED); // nothing else on the record changed
    const acct: any = await (await handleAccount(new Request("https://api.example.com/api/account",
      { headers: auth }), env)).json();
    expect(acct.member.ai_consent).toMatchObject({ choice: "declined", version: "2026-12-20" });
  });

  it("reports null for a member never asked", async () => {
    const env = envWith();
    paid(env, "web@example.com");
    const acct: any = await (await handleAccount(new Request("https://api.example.com/api/account",
      { headers: { Authorization: `Bearer ${await jwt("web@example.com")}` } }), env)).json();
    expect(acct.member.ai_consent).toBeNull();
  });

  it("refuses anything but granted or declined, and a bad version", async () => {
    const env = envWith();
    const auth = { Authorization: `Bearer ${await jwt("x@example.com")}` };
    expect((await handleAiConsent(post("/api/account/ai-consent",
      { choice: "maybe", version: "2026-12-20" }, auth), env)).status).toBe(400);
    expect((await handleAiConsent(post("/api/account/ai-consent",
      { choice: "granted", version: "v1" }, auth), env)).status).toBe(400);
    expect((await handleAiConsent(post("/api/account/ai-consent",
      { choice: "granted", version: "2026-12-20" }), env)).status).toBe(401);
  });

  it("an unverified session cannot answer for a paid record", async () => {
    const env = envWith();
    paid(env, "dana@example.com");
    const res = await handleAiConsent(post("/api/account/ai-consent",
      { choice: "granted", version: "2026-12-20" },
      { Authorization: `Bearer ${await jwt("dana@example.com", false)}` }), env);
    expect(res.status).toBe(403);
  });

  it("a declined member's spec says ai_personal false; a granted one says nothing", async () => {
    const env = envWith();
    paid(env, "no@example.com", { ai_consent: { choice: "declined", version: "2026-12-20", at: "", via: "app" } });
    kvOf(env).store.set("member:yes@example.com", JSON.stringify({
      shows: ["spacex", "tesla"], first_name: "Yo", city: "", tier: "personal", status: "active",
      feed_token: "b".repeat(32), updated_at: "",
      ai_consent: { choice: "granted", version: "2026-12-20", at: "", via: "app" } }));
    const admin = new Request("https://api.example.com/api/admin/personal-specs",
      { headers: { Authorization: "Bearer admin-token" } });
    const { specs }: any = await (await handleAdminSpecs(admin, env)).json();
    const byToken = Object.fromEntries(specs.map((s: any) => [s.token, s]));
    expect(byToken[FEED].ai_personal).toBe(false);
    expect("ai_personal" in byToken["b".repeat(32)]).toBe(false);
  });

  it("the weekly export carries the same flag", async () => {
    const env = envWith();
    kvOf(env).store.set("member:free@example.com", JSON.stringify({
      shows: ["spacex", "tesla"], first_name: "Fi", city: "", tier: "none", status: "none",
      weekly_token: "c".repeat(32), updated_at: "",
      ai_consent: { choice: "declined", version: "2026-12-20", at: "", via: "app" } }));
    const res = await handleWeeklySpecs(new Request("https://api.example.com/api/admin/weekly-specs",
      { headers: { Authorization: "Bearer admin-token" } }), env);
    const { specs }: any = await res.json();
    for (const s of specs) expect(s.ai_personal).toBe(false);
  });
});

// --- push -----------------------------------------------------------------

async function p8(): Promise<{ pem: string; publicKey: CryptoKey }> {
  const pair = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, true,
    ["sign", "verify"]) as CryptoKeyPair;
  const der = new Uint8Array(await crypto.subtle.exportKey("pkcs8", pair.privateKey) as ArrayBuffer);
  let s = "";
  for (const b of der) s += String.fromCharCode(b);
  return { pem: `-----BEGIN PRIVATE KEY-----\n${btoa(s)}\n-----END PRIVATE KEY-----\n`,
    publicKey: pair.publicKey };
}

function device(env: Env, token: string, topics: string[], extra: Record<string, unknown> = {}) {
  kvOf(env).store.set(`push:${token}`, JSON.stringify({ platform: "ios", topics,
    updated_at: "", ...extra }));
}
const adminPost = (body: unknown) => post("/api/admin/push-send", body,
  { Authorization: "Bearer admin-token" });

describe("push send", () => {
  beforeEach(() => resetApnsJwtCache());
  afterEach(() => vi.unstubAllGlobals());

  it("sends nothing and says so until the key is set", async () => {
    const env = envWith();
    device(env, "1".repeat(64), ["nerra_daily"]);
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const res = await handlePushSend(adminPost({ topic: "nerra_daily", title: "Nerra Daily",
      body: "Today's edition is ready." }), env);
    expect(res.status).toBe(503);
    expect(((await res.json()) as any).error).toBe("push_not_configured");
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("a dry run counts devices without the key", async () => {
    const env = envWith();
    device(env, "1".repeat(64), ["nerra_daily"]);
    device(env, "2".repeat(64), ["show:spacex"]);
    const out: any = await (await handlePushSend(adminPost({ topic: "nerra_daily", title: "t",
      body: "b", dry_run: true }), env)).json();
    expect(out).toMatchObject({ devices: 1, configured: false });
  });

  it("needs the admin token", async () => {
    const res = await handlePushSend(post("/api/admin/push-send", { topic: "nerra_daily",
      title: "t", body: "b" }), envWith());
    expect(res.status).toBe(401);
  });

  it("signs a provider token Apple can verify", async () => {
    const { pem, publicKey } = await p8();
    const env = envWith({ APNS_KEY_P8: pem, APNS_KEY_ID: "ABC123DEFG" });
    const token = await apnsJwt(env, 1_766_000_000_000);
    const [h, c, s] = token.split(".");
    const dec = (x: string) => JSON.parse(atob(x.replace(/-/g, "+").replace(/_/g, "/")));
    expect(dec(h)).toEqual({ alg: "ES256", kid: "ABC123DEFG" });
    expect(dec(c)).toEqual({ iss: "GZ9G6943WH", iat: 1_766_000_000 });
    const sig = Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "==".slice(0, (4 - s.length % 4) % 4)),
      (ch) => ch.charCodeAt(0));
    expect(sig.length).toBe(64);
    const ok = await crypto.subtle.verify({ name: "ECDSA", hash: "SHA-256" }, publicKey, sig,
      new TextEncoder().encode(`${h}.${c}`));
    expect(ok).toBe(true);
  });

  it("sends to iOS devices on the topic and forgets a dead one", async () => {
    const { pem } = await p8();
    const env = envWith({ APNS_KEY_P8: pem, APNS_KEY_ID: "ABC123DEFG" });
    const live = "1".repeat(64);
    const dead = "2".repeat(64);
    device(env, live, ["nerra_daily"]);
    device(env, dead, ["nerra_daily"], { email: "gone@example.com" });
    kvOf(env).store.set("pushdev:gone@example.com", JSON.stringify([dead]));
    device(env, "3".repeat(64), ["show:tesla"]);
    const calls: { url: string; init: RequestInit }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      return url.endsWith(dead)
        ? new Response(JSON.stringify({ reason: "Unregistered" }), { status: 410 })
        : new Response(null, { status: 200 });
    }));
    const out: any = await (await handlePushSend(adminPost({ topic: "nerra_daily",
      title: "Nerra Daily", body: "Today's edition is ready.",
      url: "https://nerranetwork.com/blog/nerra_daily/ep120.html" }), env)).json();
    expect(out).toMatchObject({ sent: 1, failed: 1, removed: 1 });
    expect(calls).toHaveLength(2);
    expect(calls[0].url.startsWith("https://api.push.apple.com/3/device/")).toBe(true);
    const headers = calls[0].init.headers as Record<string, string>;
    expect(headers["apns-topic"]).toBe("com.planetterrianventures.nerra");
    expect(headers["apns-push-type"]).toBe("alert");
    expect(kvOf(env).store.has(`push:${dead}`)).toBe(false);
    expect(kvOf(env).store.has("pushdev:gone@example.com")).toBe(false);
    expect(kvOf(env).store.has(`push:${live}`)).toBe(true);
  });

  it("edition sends go only to the members whose edition was built", async () => {
    const { pem } = await p8();
    const env = envWith({ APNS_KEY_P8: pem, APNS_KEY_ID: "ABC123DEFG" });
    paid(env, "dana@example.com");
    kvOf(env).store.set("member:late@example.com", JSON.stringify({ shows: [], first_name: "",
      city: "", tier: "personal", status: "active", feed_token: "f".repeat(32), updated_at: "" }));
    device(env, "1".repeat(64), ["edition"], { email: "dana@example.com" });
    device(env, "2".repeat(64), ["edition"], { email: "late@example.com" });
    const seen: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      seen.push(url.slice(-64));
      return new Response(null, { status: 200 });
    }));
    const out: any = await (await handlePushSend(adminPost({ topic: "edition",
      title: "Your edition is ready", body: "Your Nerra edition for today is ready.",
      feed_tokens: [FEED] }), env)).json();
    expect(out.sent).toBe(1);
    expect(seen).toEqual(["1".repeat(64)]);
  });
});

describe("push message", () => {
  it("clips on a word and never mid-word", () => {
    const t = clipWords("Starship flight sixteen lifts off from Starbase with a new booster today", 40);
    expect(t.length).toBeLessThanOrEqual(40);
    expect(t.endsWith("…")).toBe(true);
    expect("Starship flight sixteen lifts off from Starbase".startsWith(t.slice(0, -1))).toBe(true);
  });

  it("keeps only a nerranetwork.com link", () => {
    const m = parsePushMessage({ topic: "show:spacex", title: "t", body: "b",
      url: "https://evil.example.com/x" });
    expect(typeof m).toBe("object");
    expect((m as any).url).toBeUndefined();
  });

  it("time-sensitive only when asked; collapses per topic per day", () => {
    const m = parsePushMessage({ topic: "show:spacex", title: "Launch", body: "Liftoff",
      time_sensitive: true }) as any;
    const p = apnsPayload(m, "2026-12-20");
    expect(JSON.parse(p.body).aps["interruption-level"]).toBe("time-sensitive");
    expect(p.headers["apns-collapse-id"]).toBe("show:spacex-2026-12-20");
    const n = apnsPayload(parsePushMessage({ topic: "nerra_daily", title: "t", body: "b" }) as any, "d");
    expect(JSON.parse(n.body).aps["interruption-level"]).toBe("active");
  });

  it("treats 410 and dead-token reasons as gone, nothing else", () => {
    expect(deviceGone(410, "")).toBe(true);
    expect(deviceGone(400, "BadDeviceToken")).toBe(true);
    expect(deviceGone(400, "PayloadTooLarge")).toBe(false);
    expect(deviceGone(429, "TooManyRequests")).toBe(false);
  });
});
