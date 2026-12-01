/**
 * Dec 1 2026 — security review of the gallery Worker: JSON-only bodies on
 * state-changing routes, per-address login limits, the IPv6 /64 rate-limit
 * key, operator revocation on the account session, and a checkout by email
 * never superseding an active member's subscription.
 */

import { describe, expect, it, vi } from "vitest";
import {
  handleLogin,
  handleLoginCode,
  handleSubscribe,
  LOGIN_CODE_FAILURES_PER_EMAIL_HOUR,
  LOGIN_SENDS_PER_EMAIL_HOUR,
  rateLimitSubject,
} from "../src/handlers";
import {
  handleAccount,
  handleCheckoutRef,
  handleEmailPrefs,
  handlePreferences,
  handleStripeWebhook,
} from "../src/personal";
import { signJwt } from "../src/jwt";
import type { ButtondownClient, Env, HandlerDeps, ResendClient } from "../src/types";

const SECRET = "test-secret-test-secret-test-secret!";

class FakeKV {
  store = new Map<string, string>();
  async get(key: string) { return this.store.get(key) ?? null; }
  async put(key: string, value: string) { this.store.set(key, value); }
  async delete(key: string) { this.store.delete(key); }
  async list() { return { keys: [], list_complete: true, cursor: undefined }; }
}

function envWith(overrides: Record<string, unknown> = {}): Env {
  return {
    JWT_SECRET: SECRET, BUTTONDOWN_API_KEY: "x", RESEND_API_KEY: "x",
    RESEND_FROM_EMAIL: "x@example.com",
    RATE_LIMIT_KV: new FakeKV() as unknown as KVNamespace,
    STRIPE_WEBHOOK_SECRET: "whsec_test",
    ...overrides,
  } as unknown as Env;
}

function makeDeps(exists = true): HandlerDeps {
  const buttondown: ButtondownClient = {
    subscribe: vi.fn(async () => ({ ok: true, alreadySubscribed: false, status: 201 })),
    isSubscribed: vi.fn(async () => ({ ok: true, exists, status: 200 })),
  };
  const resend: ResendClient = { sendEmail: vi.fn(async () => ({ ok: true, id: "m", status: 200 })) };
  return { buttondown, resend };
}

async function cookie(email: string, verified = false) {
  const token = await signJwt({ sub: email, scope: "gallery-subscriber", ttlSeconds: 3600,
    ...(verified ? { v: 1 as const } : {}) }, SECRET);
  return `nn_gallery=${encodeURIComponent(token)}`;
}

const kvOf = (env: Env) => env.RATE_LIMIT_KV as unknown as FakeKV;
const req = (path: string, init: RequestInit = {}) => new Request(`https://api.example.com${path}`, init);

function paidMember(env: Env, email: string) {
  kvOf(env).store.set(`member:${email}`, JSON.stringify({
    shows: ["spacex"], first_name: "Dana", city: "", tier: "personal", status: "active",
    feed_token: "b".repeat(32), sub_id: "sub_original", customer_id: "cus_original", updated_at: "",
  }));
  kvOf(env).store.set(`sub:sub_original`, email);
}

async function webhook(env: Env, event: object) {
  const payload = JSON.stringify(event);
  const t = Math.floor(Date.now() / 1000);
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode("whsec_test"),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`${t}.${payload}`));
  const sig = `t=${t},v1=${[...new Uint8Array(mac)].map((b) => b.toString(16).padStart(2, "0")).join("")}`;
  return handleStripeWebhook(req("/api/stripe/webhook",
    { method: "POST", body: payload, headers: { "Stripe-Signature": sig } }), env);
}

describe("state-changing JSON routes take only application/json", () => {
  const plain = { "Content-Type": "text/plain" };

  it("subscribe and login-code refuse a text/plain body", async () => {
    const env = envWith();
    const sub = await handleSubscribe(req("/api/subscribe",
      { method: "POST", headers: plain, body: JSON.stringify({ email: "a@example.com" }) }), env, makeDeps());
    expect(sub.status).toBe(415);
    const code = await handleLoginCode(req("/api/login-code",
      { method: "POST", headers: plain, body: JSON.stringify({ email: "a@example.com", code: "123456" }) }),
      env, makeDeps());
    expect(code.status).toBe(415);
  });

  it("the account routes refuse a form post, even with a good session", async () => {
    const env = envWith();
    const c = await cookie("dana@example.com", true);
    paidMember(env, "dana@example.com");
    for (const handler of [handlePreferences, handleEmailPrefs]) {
      const r = await handler(req("/api/account/x", { method: "POST",
        headers: { Cookie: c, "Content-Type": "application/x-www-form-urlencoded" }, body: "shows=spacex" }),
        envWith({ RATE_LIMIT_KV: env.RATE_LIMIT_KV }));
      expect(r.status).toBe(415);
    }
  });

  it("accepts application/json with a charset", async () => {
    const env = envWith();
    const r = await handleSubscribe(req("/api/subscribe", { method: "POST",
      headers: { "Content-Type": "application/json; charset=utf-8" }, body: "{not json" }), env, makeDeps());
    expect(r.status).toBe(400);   // past the type check, failed on the body
  });
});

describe("the per-IP limit keys IPv6 on its /64", () => {
  it("collapses one /64 and keeps IPv4 whole", () => {
    expect(rateLimitSubject("203.0.113.7")).toBe("203.0.113.7");
    expect(rateLimitSubject("2001:db8:aa:bb:1:2:3:4")).toBe("2001:db8:aa:bb::/64");
    expect(rateLimitSubject("2001:db8:aa:bb::99")).toBe("2001:db8:aa:bb::/64");
    expect(rateLimitSubject("2001:0db8:00aa:00bb:ffff::1")).toBe("2001:db8:aa:bb::/64");
    expect(rateLimitSubject("2001:db8::1")).toBe("2001:db8:0:0::/64");
    expect(rateLimitSubject("unknown")).toBe("unknown");
  });

  it("two addresses in one /64 share a bucket", async () => {
    const env = envWith();
    const deps = makeDeps(false);
    let last = 0;
    for (let i = 0; i < 6; i++) {
      const r = await handleLogin(req(`/api/login?email=u${i}%40example.com`,
        { headers: { "CF-Connecting-IP": `2001:db8:1:2::${i + 1}` } }), env, deps);
      last = r.status;
    }
    expect(last).toBe(429);
  });
});

describe("per-address login limits", () => {
  it("sends at most LOGIN_SENDS_PER_EMAIL_HOUR emails an hour to one address, still answering 200", async () => {
    const env = envWith();
    const deps = makeDeps(true);
    for (let i = 0; i < LOGIN_SENDS_PER_EMAIL_HOUR + 3; i++) {
      const r = await handleLogin(req("/api/login?email=dana%40example.com",
        { headers: { "CF-Connecting-IP": `198.51.100.${i}` } }), env, deps);
      expect(r.status).toBe(200);
    }
    expect((deps.resend.sendEmail as any).mock.calls.length).toBe(LOGIN_SENDS_PER_EMAIL_HOUR);
  });

  it("caps wrong codes per address across reissued codes", async () => {
    const env = envWith();
    const kv = kvOf(env);
    let status = 0;
    for (let i = 0; i < LOGIN_CODE_FAILURES_PER_EMAIL_HOUR + 1; i++) {
      // A fresh code record every time, as a re-requested email would leave.
      kv.store.set("login-code:dana@example.com", JSON.stringify({ hash: "nope", tries: 0 }));
      const r = await handleLoginCode(req("/api/login-code", { method: "POST",
        headers: { "Content-Type": "application/json", "CF-Connecting-IP": `192.0.2.${i}` },
        body: JSON.stringify({ email: "dana@example.com", code: "000000" }) }), env, makeDeps());
      status = r.status;
      if (i < LOGIN_CODE_FAILURES_PER_EMAIL_HOUR) expect(r.status).toBe(401);
    }
    expect(status).toBe(429);
  });
});

describe("an operator revocation ends the account session", () => {
  it("a revoked address's cookie reads as signed out", async () => {
    const env = envWith();
    paidMember(env, "dana@example.com");
    const c = await cookie("dana@example.com", true);
    expect((await handleAccount(req("/api/account", { headers: { Cookie: c } }), env)).status).toBe(200);
    kvOf(env).store.set("revoke:dana@example.com", "2026-12-01");
    expect((await handleAccount(req("/api/account", { headers: { Cookie: c } }), env)).status).toBe(401);
  });
});

describe("a checkout never takes over an active member's subscription", () => {
  const checkout = (extra: Record<string, unknown>) => ({
    type: "checkout.session.completed",
    data: { object: { metadata: { tier: "personal" }, subscription: "sub_stranger",
      customer: "cus_stranger", ...extra } },
  });

  it("a checkout by the member's email alone keeps the existing subscription", async () => {
    const env = envWith();
    paidMember(env, "dana@example.com");
    const r = await webhook(env, checkout({ customer_details: { email: "Dana@example.com" } }));
    expect(r.status).toBe(200);
    const rec = JSON.parse(kvOf(env).store.get("member:dana@example.com")!);
    expect(rec.sub_id).toBe("sub_original");
    expect(rec.customer_id).toBe("cus_original");
    expect(kvOf(env).store.has("sub:sub_stranger")).toBe(false);
  });

  it("an unverified session cannot get a checkout ref for a paid account", async () => {
    const env = envWith();
    paidMember(env, "dana@example.com");
    const unverified = await handleCheckoutRef(req("/api/account/checkout-ref",
      { method: "POST", headers: { Cookie: await cookie("dana@example.com") } }), env);
    expect(unverified.status).toBe(403);
    const verified = await handleCheckoutRef(req("/api/account/checkout-ref",
      { method: "POST", headers: { Cookie: await cookie("dana@example.com", true) } }), env);
    expect(verified.status).toBe(200);
  });

  it("the member's own plan change from the account page still supersedes", async () => {
    const env = envWith();
    paidMember(env, "dana@example.com");
    const ref = "c".repeat(32);
    kvOf(env).store.set(`cref:${ref}`, "dana@example.com");
    await webhook(env, checkout({ client_reference_id: ref, subscription: "sub_upgrade" }));
    const rec = JSON.parse(kvOf(env).store.get("member:dana@example.com")!);
    expect(rec.sub_id).toBe("sub_upgrade");
  });

  it("a first checkout by email still starts a membership", async () => {
    const env = envWith();
    await webhook(env, checkout({ customer_details: { email: "new@example.com" } }));
    const rec = JSON.parse(kvOf(env).store.get("member:new@example.com")!);
    expect(rec.status).toBe("active");
    expect(rec.sub_id).toBe("sub_stranger");
  });
});
