/**
 * Dec 20 2026 — the Worker side of the iPhone and iPad app (src/app.ts).
 *
 * What these pin:
 *   - the app's bearer session is the website's session, and the cookie
 *     still wins for the website;
 *   - only the emailed-code route hands the JWT out in a body;
 *   - deleting an account never leaves a paying subscription: a failed
 *     Stripe cancel deletes nothing;
 *   - a deleted account loses its record, feed tokens, audio, devices and
 *     email-list entry;
 *   - play counts keep a show and an event, never a device, token or IP;
 *   - the `edition` push topic resolves to a feed token, never an email.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cleanTopics,
  handleAccountDelete,
  handlePlay,
  handlePlayCounts,
  handlePushRegister,
  handlePushTargets,
  playKey,
} from "../src/app";
import { handleLoginCode } from "../src/handlers";
import { sessionFromCookie } from "../src/personal";
import { signJwt } from "../src/jwt";
import type { Env, HandlerDeps } from "../src/types";

const SECRET = "test-secret-test-secret-test-secret!";
const FEED = "a".repeat(32);
const WEEKLY = "c".repeat(32);
const DEVICE = "d".repeat(64);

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

class FakeBucket {
  keys = new Set<string>();
  async list(opts: { prefix: string }) {
    return { objects: [...this.keys].filter((k) => k.startsWith(opts.prefix)).map((key) => ({ key })),
      truncated: false };
  }
  async delete(keys: string[]) { for (const k of keys) this.keys.delete(k); }
}

function envWith(overrides: Record<string, unknown> = {}): Env {
  return {
    JWT_SECRET: SECRET,
    BUTTONDOWN_API_KEY: "bd",
    RESEND_API_KEY: "x",
    RESEND_FROM_EMAIL: "x@example.com",
    RATE_LIMIT_KV: new FakeKV() as unknown as KVNamespace,
    PERSONAL_BUCKET: new FakeBucket() as unknown as R2Bucket,
    PERSONAL_ADMIN_TOKEN: "admin-token",
    COUNTS_KEY: "counts-key",
    ...overrides,
  } as unknown as Env;
}

const kvOf = (env: Env) => env.RATE_LIMIT_KV as unknown as FakeKV;

async function jwt(email: string, verified = true) {
  return signJwt({ sub: email, scope: "gallery-subscriber", ttlSeconds: 3600,
    ...(verified ? { v: 1 as const } : {}) }, SECRET);
}

const req = (path: string, init: RequestInit = {}) => new Request(`https://api.example.com${path}`, init);
const jsonPost = (path: string, body: unknown, headers: Record<string, string> = {}) =>
  req(path, { method: "POST", body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", ...headers } });

function paidMember(env: Env, email: string, extra: Record<string, unknown> = {}) {
  kvOf(env).store.set(`member:${email}`, JSON.stringify({
    shows: ["spacex"], first_name: "Dana", city: "Halifax", tier: "personal",
    status: "active", feed_token: FEED, weekly_token: WEEKLY, sub_id: "sub_1",
    customer_id: "cus_1", updated_at: "", ...extra,
  }));
  kvOf(env).store.set(`feedtok:${FEED}`, email);
  kvOf(env).store.set(`weeklytok:${WEEKLY}`, email);
  kvOf(env).store.set("sub:sub_1", email);
  const bucket = env.PERSONAL_BUCKET as unknown as FakeBucket;
  bucket.keys.add(`personal/${FEED}/feed.rss`);
  bucket.keys.add(`personal/${FEED}/2026-12-20.mp3`);
  bucket.keys.add(`personal/${WEEKLY}/feed.rss`);
  bucket.keys.add(`personal/${"e".repeat(32)}/feed.rss`); // someone else's
}

afterEach(() => vi.unstubAllGlobals());

describe("the app's session is the website's session", () => {
  it("accepts the JWT as a bearer token", async () => {
    const env = envWith();
    const sess = await sessionFromCookie(req("/api/account", {
      headers: { Authorization: `Bearer ${await jwt("dana@example.com")}` } }), env);
    expect(sess?.email).toBe("dana@example.com");
    expect(sess?.verified).toBe(true);
  });

  it("the cookie wins when both are sent", async () => {
    const env = envWith();
    const sess = await sessionFromCookie(req("/api/account", { headers: {
      Cookie: `nn_gallery=${await jwt("web@example.com")}`,
      Authorization: `Bearer ${await jwt("app@example.com")}` } }), env);
    expect(sess?.email).toBe("web@example.com");
  });

  it("an admin token is not a session", async () => {
    const env = envWith();
    expect(await sessionFromCookie(req("/api/account", {
      headers: { Authorization: "Bearer admin-token" } }), env)).toBeNull();
  });

  it("only the code route returns the JWT in the body, and only for the app", async () => {
    const env = envWith();
    const email = "dana@example.com";
    const code = "123456";
    const hash = [...new Uint8Array(await crypto.subtle.digest("SHA-256",
      new TextEncoder().encode(`${SECRET}:${email}:${code}`)))]
      .map((b) => b.toString(16).padStart(2, "0")).join("");
    const deps = {} as HandlerDeps;

    kvOf(env).store.set(`login-code:${email}`, JSON.stringify({ hash, tries: 0 }));
    const web = await handleLoginCode(jsonPost("/api/login-code", { email, code }), env, deps);
    expect(web.status).toBe(200);
    expect((await web.json() as any).token).toBeUndefined();

    kvOf(env).store.set(`login-code:${email}`, JSON.stringify({ hash, tries: 0 }));
    const app = await handleLoginCode(jsonPost("/api/login-code", { email, code, client: "app" }), env, deps);
    const body = await app.json() as any;
    expect(typeof body.token).toBe("string");
    const sess = await sessionFromCookie(req("/api/account", {
      headers: { Authorization: `Bearer ${body.token}` } }), env);
    expect(sess).toMatchObject({ email, verified: true });
  });
});

describe("POST /api/account/delete", () => {
  it("refuses an unverified session", async () => {
    const env = envWith();
    const res = await handleAccountDelete(jsonPost("/api/account/delete", { confirm: "delete" },
      { Authorization: `Bearer ${await jwt("dana@example.com", false)}` }), env);
    expect(res.status).toBe(403);
  });

  it("needs the confirm word", async () => {
    const env = envWith();
    const res = await handleAccountDelete(jsonPost("/api/account/delete", {},
      { Authorization: `Bearer ${await jwt("dana@example.com")}` }), env);
    expect(res.status).toBe(400);
  });

  it("a failed Stripe cancel deletes nothing", async () => {
    const env = envWith({ STRIPE_SECRET_KEY: "sk" });
    paidMember(env, "dana@example.com");
    vi.stubGlobal("fetch", vi.fn(async () => new Response(
      JSON.stringify({ error: { message: "permission" } }), { status: 403 })));
    const res = await handleAccountDelete(jsonPost("/api/account/delete", { confirm: "delete" },
      { Authorization: `Bearer ${await jwt("dana@example.com")}` }), env);
    expect(res.status).toBe(502);
    expect(kvOf(env).store.has("member:dana@example.com")).toBe(true);
    expect(kvOf(env).store.has(`feedtok:${FEED}`)).toBe(true);
  });

  it("with no Stripe key a paying member is sent to billing first", async () => {
    const env = envWith();
    paidMember(env, "dana@example.com");
    const res = await handleAccountDelete(jsonPost("/api/account/delete", { confirm: "delete" },
      { Authorization: `Bearer ${await jwt("dana@example.com")}` }), env);
    expect(res.status).toBe(409);
    expect(kvOf(env).store.has("member:dana@example.com")).toBe(true);
  });

  it("removes the record, tokens, audio, devices and email entry", async () => {
    const env = envWith({ STRIPE_SECRET_KEY: "sk" });
    paidMember(env, "dana@example.com");
    kvOf(env).store.set(`push:${DEVICE}`, JSON.stringify({ platform: "ios", topics: ["edition"],
      email: "dana@example.com", updated_at: "" }));
    kvOf(env).store.set("pushdev:dana@example.com", JSON.stringify([DEVICE]));
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      calls.push(`${init.method} ${url}`);
      return new Response("{}", { status: 200 });
    }));
    const res = await handleAccountDelete(jsonPost("/api/account/delete", { confirm: "delete" },
      { Authorization: `Bearer ${await jwt("dana@example.com")}` }), env);
    expect(res.status).toBe(200);
    expect(await res.json()).toMatchObject({ ok: true, billing: "cancelled", email_list: "deleted" });
    const store = kvOf(env).store;
    for (const k of ["member:dana@example.com", `feedtok:${FEED}`, `weeklytok:${WEEKLY}`,
      "sub:sub_1", `push:${DEVICE}`, "pushdev:dana@example.com"]) {
      expect(store.has(k), k).toBe(false);
    }
    const left = [...(env.PERSONAL_BUCKET as unknown as FakeBucket).keys];
    expect(left).toEqual([`personal/${"e".repeat(32)}/feed.rss`]);
    expect(calls).toContain("DELETE https://api.stripe.com/v1/subscriptions/sub_1");
    expect(calls).toContain("DELETE https://api.buttondown.email/v1/subscribers/dana%40example.com");
    expect(res.headers.get("Set-Cookie")).toContain("Max-Age=0");
  });

  it("a free account deletes without touching Stripe", async () => {
    const env = envWith({ STRIPE_SECRET_KEY: "sk" });
    kvOf(env).store.set("member:free@example.com", JSON.stringify({ shows: [], first_name: "",
      city: "", tier: "personal", status: "none", updated_at: "" }));
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => { calls.push(url); return new Response("", { status: 404 }); }));
    const res = await handleAccountDelete(jsonPost("/api/account/delete", { confirm: "delete" },
      { Authorization: `Bearer ${await jwt("free@example.com")}` }), env);
    expect(await res.json()).toMatchObject({ ok: true, billing: "none", email_list: "absent" });
    expect(calls.some((u) => u.includes("stripe"))).toBe(false);
  });
});

describe("POST /api/app/push", () => {
  it("keeps only known topics and drops `edition` when signed out", () => {
    expect(cleanTopics(["nerra_daily", "show:spacex", "EDITION", "bad topic", 3])).toEqual(
      ["nerra_daily", "show:spacex", "edition"]);
  });

  it("registers a signed-out device without the edition topic", async () => {
    const env = envWith();
    const res = await handlePushRegister(jsonPost("/api/app/push",
      { platform: "ios", token: DEVICE, topics: ["edition", "nerra_daily"] }), env);
    expect(await res.json()).toMatchObject({ ok: true, topics: ["nerra_daily"] });
    const rec = JSON.parse(kvOf(env).store.get(`push:${DEVICE}`)!);
    expect(rec.email).toBeUndefined();
  });

  it("refuses a malformed device token", async () => {
    const env = envWith();
    const res = await handlePushRegister(jsonPost("/api/app/push",
      { platform: "ios", token: "nope", topics: ["nerra_daily"] }), env);
    expect(res.status).toBe(400);
  });

  it("no topics forgets the device", async () => {
    const env = envWith();
    const auth = { Authorization: `Bearer ${await jwt("dana@example.com")}` };
    await handlePushRegister(jsonPost("/api/app/push",
      { platform: "ios", token: DEVICE, topics: ["edition"] }, auth), env);
    expect(kvOf(env).store.get("pushdev:dana@example.com")).toContain(DEVICE);
    await handlePushRegister(jsonPost("/api/app/push",
      { platform: "ios", token: DEVICE, topics: [] }, auth), env);
    expect(kvOf(env).store.has(`push:${DEVICE}`)).toBe(false);
    expect(kvOf(env).store.has("pushdev:dana@example.com")).toBe(false);
  });

  it("the edition topic resolves to a feed token, never an email", async () => {
    const env = envWith();
    paidMember(env, "dana@example.com");
    await handlePushRegister(jsonPost("/api/app/push",
      { platform: "ios", token: DEVICE, topics: ["edition"] },
      { Authorization: `Bearer ${await jwt("dana@example.com")}` }), env);
    const res = await handlePushTargets(req("/api/admin/push-targets?topic=edition",
      { headers: { Authorization: "Bearer admin-token" } }), env);
    const text = await res.text();
    expect(JSON.parse(text)).toMatchObject({ count: 1, targets: [{ token: DEVICE, feed_token: FEED }] });
    expect(text).not.toContain("@");
  });

  it("push targets need the admin token", async () => {
    const env = envWith();
    const res = await handlePushTargets(req("/api/admin/push-targets?topic=nerra_daily"), env);
    expect(res.status).toBe(401);
  });
});

describe("POST /api/app/play", () => {
  it("a play key is a show and an event, nothing else", () => {
    expect(playKey({ show: "spacex", event: "finish", episode: "ep200", device: "x" })).toBe("spacex:finish");
    expect(playKey({ show: "spacex", event: "skip" })).toBe("");
    expect(playKey({ show: "../x", event: "start" })).toBe("");
  });

  it("counts by day and reads back with the counts key", async () => {
    const env = envWith();
    for (let i = 0; i < 3; i++) {
      const r = await handlePlay(req("/api/app/play", { method: "POST",
        body: JSON.stringify({ show: "nerra_daily", event: "start" }) }), env);
      expect(r.status).toBe(204);
    }
    const keys = [...kvOf(env).store.keys()].filter((k) => k.startsWith("appplay:"));
    expect(keys).toHaveLength(1);
    expect(keys[0]).toMatch(/^appplay:\d{4}-\d{2}-\d{2}:nerra_daily:start$/);
    const denied = await handlePlayCounts(req("/api/app/play-counts"), env);
    expect(denied.status).toBe(401);
    const res = await handlePlayCounts(req("/api/app/play-counts?days=2",
      { headers: { "x-counts-key": "counts-key" } }), env);
    const body = await res.json() as any;
    expect(Object.values(body.by_day)[0]).toEqual({ "nerra_daily:start": 3 });
  });
});
