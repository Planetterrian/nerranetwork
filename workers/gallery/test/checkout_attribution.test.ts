/**
 * Checkout attribution (Dec 1 2026): a paying member is credited to what
 * brought them. The page sends its first touch with the checkout-ref
 * request, the webhook keeps it on the member record once, and the
 * counts-only show-demand answer reports paying members by source,
 * campaign and checkout page. Never an email, a name or a full URL.
 */

import { describe, expect, it } from "vitest";
import {
  countAcquisition,
  handleCheckoutRef,
  handleShowDemand,
  handleStripeWebhook,
  sanitizeCheckoutTouch,
  type MemberRecord,
} from "../src/personal";
import { signJwt } from "../src/jwt";
import type { Env } from "../src/types";

class FakeKV {
  store = new Map<string, string>();
  async get(key: string) { return this.store.get(key) ?? null; }
  async put(key: string, value: string) { this.store.set(key, value); }
  async delete(key: string) { this.store.delete(key); }
  async list(opts: { prefix: string; cursor?: string }) {
    const keys = [...this.store.keys()]
      .filter((k) => k.startsWith(opts.prefix))
      .map((name) => ({ name }));
    return { keys, list_complete: true, cursor: undefined };
  }
}

function envWith(): Env {
  return {
    JWT_SECRET: "test-secret-test-secret-test-secret!",
    BUTTONDOWN_API_KEY: "x",
    RATE_LIMIT_KV: new FakeKV() as unknown as KVNamespace,
    STRIPE_WEBHOOK_SECRET: "whsec_test",
    PERSONAL_ADMIN_TOKEN: "admin-token",
  } as unknown as Env;
}

async function stripeSig(payload: string, secret: string, t: number) {
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"],
  );
  const mac = await crypto.subtle.sign(
    "HMAC", key, new TextEncoder().encode(`${t}.${payload}`),
  );
  const hex = [...new Uint8Array(mac)]
    .map((b) => b.toString(16).padStart(2, "0")).join("");
  return `t=${t},v1=${hex}`;
}

async function webhook(env: Env, event: object) {
  const payload = JSON.stringify(event);
  const sig = await stripeSig(payload, "whsec_test", Math.floor(Date.now() / 1000));
  return handleStripeWebhook(
    new Request("https://api.example.com/api/stripe/webhook", {
      method: "POST", body: payload, headers: { "Stripe-Signature": sig },
    }), env);
}

async function memberCookie(env: Env, email: string) {
  const token = await signJwt(
    { sub: email, scope: "gallery-subscriber", v: 1, ttlSeconds: 3600 },
    env.JWT_SECRET,
  );
  return `nn_gallery=${encodeURIComponent(token)}`;
}

const TOUCH = {
  first_touch_source: "youtube",
  first_touch_medium: "long",
  first_touch_campaign: "nn-spacex-en-long-ep158-email",
  first_touch_content: "description",
  first_touch_referrer: "www.youtube.com",
  first_touch_landing: "/nerra-daily.html",
  first_touch_at: "2026-11-30T12:00:00Z",
  last_touch_source: "newsletter",
  last_touch_medium: "email",
  last_touch_campaign: "nn-nerra_daily-en-email-ep000-welcome_d7",
  last_touch_content: "cta",
  checkout_page: "/join.html",
};

function refRequest(body: unknown, headers: Record<string, string> = {}) {
  return new Request("https://api.example.com/api/account/checkout-ref", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

describe("sanitizeCheckoutTouch", () => {
  it("keeps the convention's shapes and nothing else", () => {
    const t = sanitizeCheckoutTouch({
      ...TOUCH,
      first_touch_landing: "/join.html?email=me@example.com#plans",
      first_touch_referrer: "https://evil.example.com/path",
      email: "me@example.com",
      first_touch_campaign: "NN-SpaceX en long!!",
    });
    expect(t.first_touch_landing).toBe("/join.html");
    expect(t.first_touch_referrer).toBeUndefined();
    expect((t as Record<string, unknown>).email).toBeUndefined();
    expect(t.first_touch_campaign).toBe("nn-spacex_en_long_");
    expect(t.first_touch_at).toBe("2026-11-30T12:00:00.000Z");
    expect(JSON.stringify(t)).not.toContain("@");
  });

  it("answers empty for anything that is not an object", () => {
    expect(sanitizeCheckoutTouch(null)).toEqual({});
    expect(sanitizeCheckoutTouch(["a"])).toEqual({});
    expect(sanitizeCheckoutTouch("youtube")).toEqual({});
  });
});

describe("checkout-ref carries the touch", () => {
  it("a signed-in checkout lands the touch on the member record once", async () => {
    const env = envWith();
    const kv = env.RATE_LIMIT_KV as unknown as FakeKV;
    const res = await handleCheckoutRef(
      refRequest({ touch: TOUCH }, { Cookie: await memberCookie(env, "fan@example.com") }),
      env);
    const { ref } = await res.json() as { ref: string };
    expect(kv.store.get(`cref:${ref}`)).toBe("fan@example.com");
    expect(kv.store.has(`creft:${ref}`)).toBe(true);

    await webhook(env, {
      type: "checkout.session.completed",
      data: { object: {
        client_reference_id: ref, customer_details: { email: "wallet@example.com" },
        metadata: { tier: "personal" }, subscription: "sub_1", amount_total: 499,
      } },
    });
    const rec = JSON.parse(kv.store.get("member:fan@example.com")!) as MemberRecord;
    expect(rec.acquisition?.first_touch_campaign).toBe("nn-spacex-en-long-ep158-email");
    expect(rec.acquisition?.last_touch_campaign).toBe("nn-nerra_daily-en-email-ep000-welcome_d7");
    expect(rec.acquisition?.checkout_page).toBe("/join.html");
    expect(rec.acquisition?.paid_at).toBeTruthy();
    expect(kv.store.has(`creft:${ref}`)).toBe(false);

    // A second plan bought later never rewrites what brought them.
    await webhook(env, {
      type: "checkout.session.completed",
      data: { object: {
        customer_email: "fan@example.com",
        metadata: { tier: "personal_local" }, subscription: "sub_2", amount_total: 899,
      } },
    });
    const again = JSON.parse(kv.store.get("member:fan@example.com")!) as MemberRecord;
    expect(again.acquisition?.first_touch_campaign).toBe("nn-spacex-en-long-ep158-email");
  });

  it("an anonymous visitor with a source gets a touch-only ref; the wallet email holds the membership", async () => {
    const env = envWith();
    const kv = env.RATE_LIMIT_KV as unknown as FakeKV;
    const res = await handleCheckoutRef(refRequest({ touch: TOUCH }), env);
    expect(res.status).toBe(200);
    const { ref } = await res.json() as { ref: string };
    expect(kv.store.has(`cref:${ref}`)).toBe(false);
    await webhook(env, {
      type: "checkout.session.completed",
      data: { object: {
        client_reference_id: ref, customer_details: { email: "new@example.com" },
        metadata: { tier: "personal" }, subscription: "sub_3", amount_total: 499,
      } },
    });
    const rec = JSON.parse(kv.store.get("member:new@example.com")!) as MemberRecord;
    expect(rec.status).toBe("active");
    expect(rec.acquisition?.first_touch_source).toBe("youtube");
  });

  it("an anonymous request with nothing to credit is still refused", async () => {
    const env = envWith();
    expect((await handleCheckoutRef(refRequest(undefined), env)).status).toBe(401);
    expect((await handleCheckoutRef(
      refRequest({ touch: { checkout_page: "/join.html" } }), env)).status).toBe(401);
  });

  it("anonymous refs are rate limited per address", async () => {
    const env = envWith();
    let last = 0;
    for (let i = 0; i < 13; i++) {
      last = (await handleCheckoutRef(
        refRequest({ touch: TOUCH }, { "CF-Connecting-IP": "203.0.113.9" }), env)).status;
    }
    expect(last).toBe(429);
  });

  it("a checkout without a ref still activates, credited to (none)", async () => {
    const env = envWith();
    const kv = env.RATE_LIMIT_KV as unknown as FakeKV;
    await webhook(env, {
      type: "checkout.session.completed",
      data: { object: {
        customer_email: "plain@example.com",
        metadata: { tier: "personal" }, subscription: "sub_4", amount_total: 499,
      } },
    });
    const rec = JSON.parse(kv.store.get("member:plain@example.com")!) as MemberRecord;
    expect(rec.status).toBe("active");
    expect(countAcquisition([rec]).by_first_touch_source).toEqual({ "(none)": 1 });
  });
});

describe("show-demand reports paying members by acquisition, counts only", () => {
  it("counts sources, campaigns and pages, and marks members from before capture", async () => {
    const env = envWith();
    const kv = env.RATE_LIMIT_KV as unknown as FakeKV;
    const base = { shows: [], first_name: "Alex", city: "Vancouver", tier: "personal",
                   status: "active", updated_at: "" };
    kv.store.set("member:a@example.com", JSON.stringify({ ...base, feed_token: "t1",
      acquisition: { first_touch_source: "youtube", first_touch_campaign: "nn-tesla-en-long-ep700-email",
                     checkout_page: "/join.html" } }));
    kv.store.set("member:b@example.com", JSON.stringify({ ...base, feed_token: "t2" }));
    kv.store.set("member:c@example.com", JSON.stringify({ ...base, status: "cancelled",
      feed_token: "t3", acquisition: { first_touch_source: "x" } }));
    const res = await handleShowDemand(
      new Request("https://api.example.com/api/admin/show-demand",
        { headers: { Authorization: "Bearer admin-token" } }), env);
    const body = await res.json() as Record<string, any>;
    expect(body.members).toBe(2);
    expect(body.acquisition.by_first_touch_source).toEqual({ youtube: 1, "(before capture)": 1 });
    expect(body.acquisition.by_checkout_page).toEqual({ "/join.html": 1, "(before capture)": 1 });
    const text = JSON.stringify(body);
    expect(text).not.toContain("@");
    expect(text).not.toContain("Alex");
    expect(text).not.toContain("Vancouver");
  });
});
