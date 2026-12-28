/**
 * Subscriptions review (Dec 28 2026): a trial started without a card is
 * warned before it ends, the account page knows whether a trial has a card,
 * and a cancellation set for a date (`cancel_at`) is shown like one set at
 * the period end.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { scheduledEndDate, subscriptionHasCard } from "../src/billing";
import { handleAccount, handleStripeWebhook } from "../src/personal";
import { buildTrialEndingEmail, readableDate } from "../src/magic-email";
import { signJwt } from "../src/jwt";
import type { Env, HandlerDeps } from "../src/types";

class FakeKV {
  store = new Map<string, string>();
  async get(key: string) { return this.store.get(key) ?? null; }
  async put(key: string, value: string) { this.store.set(key, value); }
  async delete(key: string) { this.store.delete(key); }
}

function envWith(overrides: Record<string, unknown> = {}): Env {
  return {
    GALLERY_BUCKET: {} as R2Bucket,
    JWT_SECRET: "test-secret-test-secret-test-secret!",
    BUTTONDOWN_API_KEY: "x",
    RESEND_API_KEY: "x",
    RESEND_FROM_EMAIL: "x@example.com",
    RATE_LIMIT_KV: new FakeKV() as unknown as KVNamespace,
    STRIPE_WEBHOOK_SECRET: "whsec_test",
    ...overrides,
  } as unknown as Env;
}

function deps(): HandlerDeps & { sent: any[] } {
  const sent: any[] = [];
  return {
    sent,
    buttondown: {
      subscribe: vi.fn(async () => ({ ok: true, alreadySubscribed: false, status: 201 })),
      isSubscribed: vi.fn(async () => ({ ok: true, exists: true, status: 200 })),
    },
    resend: {
      sendEmail: vi.fn(async (_k: string, _f: string, msg: any) => {
        sent.push(msg);
        return { ok: true, id: "m", status: 200 };
      }),
    },
  } as unknown as HandlerDeps & { sent: any[] };
}

async function sig(payload: string) {
  const t = Math.floor(Date.now() / 1000);
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode("whsec_test"),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`${t}.${payload}`));
  return `t=${t},v1=${[...new Uint8Array(mac)].map((b) => b.toString(16).padStart(2, "0")).join("")}`;
}

async function post(env: Env, event: object, d?: HandlerDeps) {
  const payload = JSON.stringify(event);
  return handleStripeWebhook(new Request("https://api.example.com/api/stripe/webhook", {
    method: "POST", body: payload, headers: { "Stripe-Signature": await sig(payload) } }), env, d);
}

const EMAIL = "t@example.com";
const TOKEN = "c".repeat(32);
const kv = (env: Env) => env.RATE_LIMIT_KV as unknown as FakeKV;
const member = (env: Env) => JSON.parse(kv(env).store.get(`member:${EMAIL}`)!);

function seed(env: Env, extra: Record<string, unknown> = {}) {
  kv(env).store.set(`member:${EMAIL}`, JSON.stringify({
    shows: [], first_name: "Sam", city: "", tier: "personal", status: "active",
    feed_token: TOKEN, sub_id: "sub_t", trial_ends_at: "2026-12-31",
    trial_card: false, updated_at: "", ...extra }));
  kv(env).store.set(`feedtok:${TOKEN}`, EMAIL);
  kv(env).store.set("sub:sub_t", EMAIL);
}

const TRIAL_END = Date.UTC(2026, 11, 31, 12) / 1000;  // 2026-12-31

// Three days before TRIAL_END: the clock decides whether a reminder is due.
beforeEach(() => {
  vi.useFakeTimers({ now: Date.UTC(2026, 11, 28, 12), toFake: ["Date"] });
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("a trial without a card", () => {
  it("records at checkout that the trial has no card", async () => {
    const env = envWith({ STRIPE_SECRET_KEY: "rk_test" });
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({
      id: "sub_t", status: "trialing", trial_end: TRIAL_END, default_payment_method: null,
      customer: { id: "cus_t", invoice_settings: { default_payment_method: null } } })));
    await post(env, { type: "checkout.session.completed", data: { object: {
      metadata: { tier: "personal" }, subscription: "sub_t", customer: "cus_t",
      customer_details: { email: EMAIL } } } });
    expect(member(env).trial_ends_at).toBe("2026-12-31");
    expect(member(env).trial_card).toBe(false);
  });

  it("records a card collected at checkout", async () => {
    const env = envWith({ STRIPE_SECRET_KEY: "rk_test" });
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({
      id: "sub_t", status: "trialing", trial_end: TRIAL_END, default_payment_method: "pm_1" })));
    await post(env, { type: "checkout.session.completed", data: { object: {
      metadata: { tier: "personal" }, subscription: "sub_t", customer: "cus_t",
      customer_details: { email: EMAIL } } } });
    expect(member(env).trial_card).toBe(true);
  });

  it("learns of a card added in the portal, and the account page says so", async () => {
    const env = envWith();
    seed(env);
    await post(env, { type: "customer.subscription.updated", data: { object: {
      id: "sub_t", status: "trialing", trial_end: TRIAL_END, customer: "cus_t",
      default_payment_method: "pm_new", items: { data: [] } } } });
    expect(member(env).trial_card).toBe(true);
    const token = await signJwt({ sub: EMAIL, scope: "gallery-subscriber", v: 1, ttlSeconds: 600 },
      env.JWT_SECRET);
    const acct = await (await handleAccount(new Request("https://api.example.com/api/account",
      { headers: { Cookie: `nn_gallery=${encodeURIComponent(token)}` } }), env)).json() as any;
    expect(acct.member.trial_card).toBe(true);
    // Conversion clears both trial fields.
    await post(env, { type: "customer.subscription.updated", data: { object: {
      id: "sub_t", status: "active", customer: "cus_t", default_payment_method: "pm_new",
      items: { data: [] } } } });
    expect(member(env).trial_ends_at).toBeUndefined();
    expect(member(env).trial_card).toBeUndefined();
  });

  it("is warned once, three days ahead, with a sign-in link", async () => {
    const env = envWith();
    seed(env);
    const d = deps();
    const event = { type: "customer.subscription.trial_will_end", data: { object: {
      id: "sub_t", status: "trialing", trial_end: TRIAL_END, default_payment_method: null } } };
    expect((await post(env, event, d)).status).toBe(200);
    expect(d.sent).toHaveLength(1);
    expect(d.sent[0].to).toBe(EMAIL);
    expect(d.sent[0].subject).toBe("Your Nerra Personal trial ends December 31");
    expect(d.sent[0].text).toContain("nothing is charged");
    expect(d.sent[0].text).toContain("/api/magic?token=");
    // Stripe retries an event; the member hears it once.
    await post(env, event, d);
    expect(d.sent).toHaveLength(1);
  });

  it("with a card is told the date and that nothing is needed", async () => {
    // Stripe sends its own notice for a Managed Payments trial only when the
    // trial is longer than 7 days; ours is 7, so nobody told these members.
    const env = envWith();
    seed(env);
    const d = deps();
    await post(env, { type: "customer.subscription.trial_will_end", data: { object: {
      id: "sub_t", status: "trialing", trial_end: TRIAL_END, default_payment_method: "pm_1" } } }, d);
    expect(d.sent).toHaveLength(1);
    expect(d.sent[0].text).toContain("there is nothing to do");
    expect(d.sent[0].text).toContain("$4.99 a month) is on December 31");
    expect(d.sent[0].text).not.toContain("no card");
  });

  it("is not emailed when cancelled already, on an App Store bill, on a newer subscription, or over", async () => {
    for (const [extra, obj] of [
      [{}, { cancel_at: TRIAL_END }],
      [{}, { trial_end: Date.UTC(2026, 11, 28, 11) / 1000 }],
      [{}, { status: "active" }],
      [{ billing: "apple" }, {}],
      [{ sub_id: "sub_newer" }, {}],
      [{ status: "cancelled" }, {}],
    ] as const) {
      const env = envWith();
      seed(env, extra);
      const d = deps();
      await post(env, { type: "customer.subscription.trial_will_end", data: { object: {
        id: "sub_t", status: "trialing", trial_end: TRIAL_END, ...obj } } }, d);
      expect(d.sent).toHaveLength(0);
    }
  });

  it("a failed send asks Stripe to send the event again", async () => {
    // It used to answer 200 to a failed send, so Stripe never retried and
    // the member was never told.
    const env = envWith();
    seed(env);
    const d = deps();
    (d.resend.sendEmail as any).mockImplementationOnce(async () => ({ ok: false, error: "x", status: 500 }));
    const event = { type: "customer.subscription.trial_will_end", data: { object: {
      id: "sub_t", status: "trialing", trial_end: TRIAL_END } } };
    expect((await post(env, event, d)).status).toBe(500);
    expect(kv(env).store.has("trialmail:sub_t")).toBe(false);
    expect((await post(env, event, d)).status).toBe(200);
    expect(kv(env).store.has("trialmail:sub_t")).toBe(true);
  });
});

describe("a cancellation set for a date", () => {
  it("reads cancel_at as well as cancel_at_period_end", () => {
    expect(scheduledEndDate({ cancel_at: TRIAL_END })).toBe("2026-12-31");
    expect(scheduledEndDate({ cancel_at_period_end: true,
      items: { data: [{ current_period_end: TRIAL_END }] } })).toBe("2026-12-31");
    expect(scheduledEndDate({ cancel_at_period_end: true, current_period_end: TRIAL_END }))
      .toBe("2026-12-31");
    expect(scheduledEndDate({ cancel_at: null, cancel_at_period_end: false })).toBeUndefined();
  });

  it("puts the last day on the member record", async () => {
    const env = envWith();
    seed(env, { trial_ends_at: undefined, trial_card: undefined });
    await post(env, { type: "customer.subscription.updated", data: { object: {
      id: "sub_t", status: "active", customer: "cus_t", cancel_at: TRIAL_END,
      cancel_at_period_end: false, items: { data: [] } } } });
    expect(member(env).ends_at).toBe("2026-12-31");
    expect(member(env).status).toBe("active");
  });
});

describe("helpers", () => {
  it("a card is the subscription's own or its customer's", () => {
    expect(subscriptionHasCard({ default_payment_method: "pm_1" })).toBe(true);
    expect(subscriptionHasCard({ default_source: "card_1" })).toBe(true);
    // The billing page saves an added card on the CUSTOMER.
    expect(subscriptionHasCard({ default_payment_method: null,
      customer: { id: "cus_t", invoice_settings: { default_payment_method: "pm_2" } } })).toBe(true);
    expect(subscriptionHasCard({ default_payment_method: null,
      customer: { id: "cus_t", invoice_settings: { default_payment_method: null } } })).toBe(false);
    // An event carries only the customer's id: not known is not "no".
    expect(subscriptionHasCard({ default_payment_method: null, customer: "cus_t" })).toBeNull();
  });

  it("the reminder escapes the name and reads the date", () => {
    expect(readableDate("2026-01-05")).toBe("January 5");
    expect(readableDate("soon")).toBe("soon");
    const mail = buildTrialEndingEmail({ firstName: "<b>", endsOn: "2026-12-31",
      price: "$8.99", plan: "Personal News Network", card: false, discounted: false,
      signInUrl: "https://x/y", signInHours: 72 });
    expect(mail.html).not.toContain("<b>,");
    expect(mail.html).toContain("&lt;b&gt;");
    expect(mail.text).toContain("$8.99 a month");
  });
});
