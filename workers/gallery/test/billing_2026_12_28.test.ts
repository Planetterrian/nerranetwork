/**
 * Billing, second pass of the subscriptions review (Dec 28 2026).
 *
 * The live Worker had never held STRIPE_SECRET_KEY, so no member could open
 * the billing page, and a renewal that failed was seen by nobody. These pin
 * what happens once it can ask Stripe: one reading of a subscription for the
 * webhook, the account page and the nightly check; a failed payment and a
 * trial's end each emailed once; an unreadable answer never ends anything.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ACCOUNT_RETURN_URL, openPortal, portalForms } from "../src/billing";
import { dispatchPersonalBuild } from "../src/build";
import { handleLogin, handleSubscribe } from "../src/handlers";
import { signJwt } from "../src/jwt";
import {
  buildPaymentFailedEmail,
  buildTrialEndingEmail,
  buildWelcomeEmail,
} from "../src/magic-email";
import {
  handleAccount,
  handleFeedHealth,
  handlePortal,
  handleReconcileBilling,
  handleStripeWebhook,
  workerSettings,
  type MemberRecord,
} from "../src/personal";
import type { Env, HandlerDeps } from "../src/types";

class FakeKV {
  store = new Map<string, string>();
  async get(key: string) { return this.store.get(key) ?? null; }
  async put(key: string, value: string) { this.store.set(key, value); }
  async delete(key: string) { this.store.delete(key); }
  async list({ prefix }: { prefix: string }) {
    return { keys: [...this.store.keys()].filter((k) => k.startsWith(prefix))
      .map((name) => ({ name })), list_complete: true };
  }
}

const EMAIL = "t@example.com";
const TOKEN = "c".repeat(32);
const NOW = Date.UTC(2026, 11, 28, 12);
const TRIAL_END = Date.UTC(2026, 11, 31, 12) / 1000;

function envWith(overrides: Record<string, unknown> = {}): Env {
  return {
    GALLERY_BUCKET: {} as R2Bucket,
    JWT_SECRET: "test-secret-test-secret-test-secret!",
    BUTTONDOWN_API_KEY: "",
    RESEND_API_KEY: "x",
    RESEND_FROM_EMAIL: "x@example.com",
    RATE_LIMIT_KV: new FakeKV() as unknown as KVNamespace,
    STRIPE_WEBHOOK_SECRET: "whsec_test",
    STRIPE_SECRET_KEY: "rk_test_value",
    PERSONAL_ADMIN_TOKEN: "admin-token",
    ...overrides,
  } as unknown as Env;
}

function deps(): HandlerDeps & { sent: any[] } {
  const sent: any[] = [];
  return { sent, buttondown: {}, resend: {
    sendEmail: vi.fn(async (_k: string, _f: string, msg: any) => {
      sent.push(msg);
      return { ok: true, id: "m", status: 200 };
    }),
  } } as unknown as HandlerDeps & { sent: any[] };
}

const kv = (env: Env) => env.RATE_LIMIT_KV as unknown as FakeKV;
const member = (env: Env) => JSON.parse(kv(env).store.get(`member:${EMAIL}`)!) as MemberRecord;

function seed(env: Env, extra: Record<string, unknown> = {}) {
  kv(env).store.set(`member:${EMAIL}`, JSON.stringify({
    shows: [], first_name: "Sam", city: "", tier: "personal", status: "active",
    feed_token: TOKEN, sub_id: "sub_t", customer_id: "cus_t", updated_at: "", ...extra }));
  kv(env).store.set(`feedtok:${TOKEN}`, EMAIL);
  kv(env).store.set("sub:sub_t", EMAIL);
}

const customer = (card: string | null) =>
  ({ id: "cus_t", invoice_settings: { default_payment_method: card } });
const subscription = (extra: Record<string, unknown> = {}) => ({
  id: "sub_t", status: "active", customer: customer("pm_1"), items: { data: [] }, ...extra });

/** Stripe answers in turn with `answers` (the last one repeats); the calls
 *  it received come back. */
function stripe(...answers: (object | number)[]) {
  const calls: { method: string; url: string; form: URLSearchParams }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: any = {}) => {
    calls.push({ method: init.method || "GET", url: String(url),
      form: new URLSearchParams(init.body || "") });
    const a = answers[Math.min(calls.length, answers.length) - 1];
    return typeof a === "number"
      ? new Response(JSON.stringify({ error: { message: "no" } }), { status: a })
      : new Response(JSON.stringify(a));
  });
  return calls;
}

async function webhook(env: Env, type: string, object: object, d?: HandlerDeps) {
  const payload = JSON.stringify({ type, data: { object } });
  const t = Math.floor(Date.now() / 1000);
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode("whsec_test"),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`${t}.${payload}`));
  const v1 = [...new Uint8Array(mac)].map((b) => b.toString(16).padStart(2, "0")).join("");
  return handleStripeWebhook(new Request("https://api.example.com/api/stripe/webhook", {
    method: "POST", body: payload, headers: { "Stripe-Signature": `t=${t},v1=${v1}` } }), env, d);
}

async function signedIn(env: Env, path: string, init: RequestInit = {}) {
  const token = await signJwt({ sub: EMAIL, scope: "gallery-subscriber", v: 1, ttlSeconds: 600 },
    env.JWT_SECRET);
  return new Request(`https://api.example.com${path}`, { ...init,
    headers: { ...(init.headers || {}), Cookie: `nn_gallery=${encodeURIComponent(token)}` } });
}
const account = async (env: Env, path = "/api/account") =>
  ((await (await handleAccount(await signedIn(env, path), env)).json()) as any).member;

beforeEach(() => { vi.useFakeTimers({ now: NOW, toFake: ["Date"] }); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("a payment that fails", () => {
  it("is on the record and the account page, and emailed once for each invoice", async () => {
    const env = envWith();
    seed(env);
    const d = deps();
    stripe(subscription({ status: "past_due", latest_invoice: "in_1" }));
    expect((await webhook(env, "customer.subscription.updated", { id: "sub_t" }, d)).status).toBe(200);
    expect(member(env).past_due_since).toBe("2026-12-28");
    expect(member(env).status).toBe("active");       // still served
    expect(kv(env).store.has(`feedtok:${TOKEN}`)).toBe(true);
    expect((await account(env)).past_due_since).toBe("2026-12-28");
    await webhook(env, "customer.subscription.updated", { id: "sub_t" }, d);
    expect(d.sent).toHaveLength(1);
    expect(d.sent[0].subject).toBe("Your Nerra Personal payment didn't go through");
    // The first day it failed is kept while it stays unpaid.
    vi.setSystemTime(NOW + 5 * 86400_000);
    stripe(subscription({ status: "past_due", latest_invoice: { id: "in_2" } }));
    await webhook(env, "customer.subscription.updated", { id: "sub_t" }, d);
    expect(member(env).past_due_since).toBe("2026-12-28");
    expect(d.sent).toHaveLength(2);
    // Paid: the notice goes.
    stripe(subscription());
    await webhook(env, "customer.subscription.updated", { id: "sub_t" }, d);
    expect(member(env).past_due_since).toBeUndefined();
    expect(d.sent).toHaveLength(2);
  });

  it("given up on ends the membership; paid after that, it comes back", async () => {
    const env = envWith();
    seed(env, { past_due_since: "2026-12-20" });
    stripe(subscription({ status: "unpaid" }));
    await webhook(env, "customer.subscription.updated", { id: "sub_t" });
    expect(member(env).status).toBe("cancelled");
    expect(member(env).past_due_since).toBeUndefined();
    expect(kv(env).store.has(`feedtok:${TOKEN}`)).toBe(false);
    stripe(subscription());
    await webhook(env, "customer.subscription.updated", { id: "sub_t" });
    expect(member(env).status).toBe("active");
    expect(kv(env).store.get(`feedtok:${TOKEN}`)).toBe(EMAIL);
  });

  it("an old event cannot bring an ended membership back", async () => {
    const env = envWith();
    seed(env, { status: "cancelled" });
    kv(env).store.delete(`feedtok:${TOKEN}`);
    // Stripe says canceled now; the event's copy still says active.
    stripe(subscription({ status: "canceled" }));
    await webhook(env, "customer.subscription.updated", subscription());
    expect(member(env).status).toBe("cancelled");
    // And with no live answer the copy alone is not enough either.
    stripe(500);
    await webhook(env, "customer.subscription.updated", subscription());
    expect(member(env).status).toBe("cancelled");
    expect(kv(env).store.has(`feedtok:${TOKEN}`)).toBe(false);
  });

  it("events for the account's other products are left alone", async () => {
    const env = envWith();
    seed(env);
    const calls = stripe(subscription({ id: "sub_other", status: "past_due" }));
    const d = deps();
    await webhook(env, "customer.subscription.updated", { id: "sub_other" }, d);
    expect(calls).toHaveLength(0);
    expect(d.sent).toHaveLength(0);
  });
});

describe("a trial", () => {
  const trial = (extra: Record<string, unknown> = {}) =>
    subscription({ status: "trialing", trial_end: TRIAL_END, ...extra });

  it("ended early sends no 'ends in three days' email", async () => {
    // Ending a trial fires trial_will_end at once; the live status is active.
    const env = envWith();
    seed(env, { trial_ends_at: "2026-12-31", trial_card: true });
    const d = deps();
    stripe(subscription());
    await webhook(env, "customer.subscription.trial_will_end", trial(), d);
    expect(d.sent).toHaveLength(0);
    expect(member(env).trial_ends_at).toBeUndefined();
  });

  it("sees a card that was saved on the customer", async () => {
    const env = envWith();
    seed(env, { trial_ends_at: "2026-12-31", trial_card: false });
    stripe(trial({ customer: customer("pm_added") }));
    const m = await account(env, "/api/account?billing=1");
    expect(m.trial_card).toBe(true);
    expect(member(env).trial_card).toBe(true);
  });

  it("with a promotion code never states the plan's price as the first charge", async () => {
    const env = envWith();
    seed(env, { trial_ends_at: "2026-12-31" });
    const d = deps();
    stripe(trial({ discounts: ["di_1"] }));
    await webhook(env, "customer.subscription.trial_will_end", { id: "sub_t" }, d);
    expect(member(env).trial_discount).toBe(true);
    expect(d.sent[0].text).toContain("your promotion code comes off the first payment");
    expect(d.sent[0].text).not.toContain("$4.99");
  });

  it("whose checkout event arrives after it is over is not activated", async () => {
    const env = envWith();
    stripe(subscription({ status: "canceled" }));
    await webhook(env, "checkout.session.completed", { metadata: { tier: "personal" },
      subscription: "sub_t", customer: "cus_t", customer_details: { email: EMAIL } });
    expect(kv(env).store.has(`member:${EMAIL}`)).toBe(false);
  });
});

describe("the account page asks Stripe", () => {
  it("at most every six hours, and again when back from the billing page", async () => {
    const env = envWith();
    seed(env);
    const calls = stripe(subscription());
    await account(env);
    await account(env);
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toContain("/subscriptions/sub_t?expand[]=customer");
    vi.setSystemTime(NOW + 60_000);
    await account(env);
    expect(calls).toHaveLength(1);
    await account(env, "/api/account?billing=1");
    expect(calls).toHaveLength(2);
    vi.setSystemTime(NOW + 7 * 3600_000);
    await account(env);
    expect(calls).toHaveLength(3);
  });

  it("and never ends a membership over an answer it could not read", async () => {
    for (const status of [404, 401, 429, 500]) {
      const env = envWith();
      seed(env);
      stripe(status);
      expect((await account(env)).status).toBe("active");
      expect(kv(env).store.has(`feedtok:${TOKEN}`)).toBe(true);
    }
  });

  it("but does end one that Stripe says is over", async () => {
    const env = envWith();
    seed(env, { ends_at: "2026-12-27" });
    stripe(subscription({ status: "canceled" }));
    const m = await account(env);
    expect(m.status).toBe("cancelled");
    expect(m.feed_url).toBeNull();
    expect(m.ends_at).toBeNull();   // nothing is "set to end" any more
  });

  it("not for an App Store member, and not without the key", async () => {
    for (const [overrides, extra] of [
      [{}, { billing: "apple" }], [{ STRIPE_SECRET_KEY: undefined }, {}]] as const) {
      const env = envWith(overrides);
      seed(env, extra);
      const calls = stripe(subscription({ status: "canceled" }));
      expect((await account(env)).status).toBe("active");
      expect(calls).toHaveLength(0);
    }
  });

  it("reads the subscription alone when the key may not read customers", async () => {
    const env = envWith();
    seed(env, { trial_ends_at: "2026-12-31" });
    const calls = stripe(403, subscription({ status: "trialing", trial_end: TRIAL_END,
      customer: "cus_t" }));
    const m = await account(env);
    expect(calls[1].url).toMatch(/\/subscriptions\/sub_t$/);
    expect(m.trial_ends_at).toBe("2026-12-31");
    expect(m.trial_card).toBeNull();   // not known
  });
});

describe("the billing page", () => {
  const rec = (extra: Partial<MemberRecord> = {}) => ({ shows: [], first_name: "", city: "",
    tier: "personal", status: "active", sub_id: "sub_t", updated_at: "", ...extra }) as MemberRecord;

  it("opens at 'add a card' only for a trial that has none", () => {
    const flow = (m: MemberRecord) => portalForms("cus_t", m, "card")[0]["flow_data[type]"];
    expect(flow(rec({ trial_ends_at: "2026-12-31", trial_card: false }))).toBe("payment_method_update");
    // A card saved there never replaces the subscription's own.
    expect(flow(rec({ trial_ends_at: "2026-12-31", trial_card: true }))).toBeUndefined();
    expect(flow(rec({ past_due_since: "2026-12-28" }))).toBeUndefined();
  });

  it("opens at 'cancel' for this subscription, unless it is already ending", () => {
    const [form] = portalForms("cus_t", rec(), "cancel", "bpc_1");
    expect(form["flow_data[type]"]).toBe("subscription_cancel");
    expect(form["flow_data[subscription_cancel][subscription]"]).toBe("sub_t");
    expect(form.configuration).toBe("bpc_1");
    expect(form.return_url).toBe(ACCOUNT_RETURN_URL);
    expect(portalForms("cus_t", rec({ ends_at: "2027-01-10" }), "cancel")[0]["flow_data[type]"])
      .toBeUndefined();
  });

  it("a refused page or step still opens the plain one; an outage is not retried", async () => {
    const env = envWith({ STRIPE_PORTAL_CONFIG: "bpc_gone" });
    let calls = stripe(400, 400, { url: "https://billing.stripe.com/x" });
    expect(await openPortal(env, "cus_t", rec(), "cancel")).toBe("https://billing.stripe.com/x");
    expect(calls).toHaveLength(3);
    expect(calls[2].form.has("configuration")).toBe(false);
    calls = stripe(500);
    await expect(openPortal(env, "cus_t", rec(), "cancel")).rejects.toThrow("500");
    expect(calls).toHaveLength(1);
  });

  it("is opened by the account page's buttons", async () => {
    const env = envWith();
    seed(env);
    const calls = stripe({ url: "https://billing.stripe.com/x" });
    const open = async (init: RequestInit) =>
      (await handlePortal(await signedIn(env, "/api/account/portal", { method: "POST", ...init }), env)).json();
    expect(await open({ headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ flow: "cancel" }) })).toEqual({ ok: true, url: "https://billing.stripe.com/x" });
    expect(calls[0].form.get("flow_data[type]")).toBe("subscription_cancel");
    // The app and older pages send no body.
    await open({});
    expect(calls[1].form.has("flow_data[type]")).toBe(false);
  });

  it("finds the customer of a member recorded before the id was kept", async () => {
    const env = envWith();
    seed(env, { customer_id: "" });
    const calls = stripe(subscription(), { url: "https://billing.stripe.com/x" });
    const res = await handlePortal(await signedIn(env, "/api/account/portal", { method: "POST" }), env);
    expect(res.status).toBe(200);
    expect(calls[1].form.get("customer")).toBe("cus_t");   // an id, not "[object Object]"
    expect(member(env).customer_id).toBe("cus_t");
  });
});

describe("the nightly check", () => {
  const ask = (env: Env, d?: HandlerDeps, token = "admin-token") => handleReconcileBilling(
    new Request("https://api.example.com/api/admin/reconcile-billing", { method: "POST",
      headers: { Authorization: `Bearer ${token}` } }), env, d);

  it("finds a failed payment no event told us about, and says it once", async () => {
    const env = envWith();
    seed(env);
    const d = deps();
    stripe(subscription({ status: "past_due", latest_invoice: "in_1" }));
    const body = await (await ask(env, d)).json() as any;
    expect(body).toMatchObject({ ok: true, members: 1, changed: 1, past_due: 1, emails_sent: 1 });
    expect(JSON.stringify(body)).not.toMatch(/example\.com|Sam|sub_|cus_/);
    expect(await (await ask(env, d)).json()).toMatchObject({ changed: 0, emails_sent: 0 });
    expect(d.sent).toHaveLength(1);
  });

  it("sends the trial reminder an event missed, inside its last three days only", async () => {
    const env = envWith();
    seed(env, { trial_ends_at: "2026-12-31" });
    const d = deps();
    stripe(subscription({ status: "trialing", trial_end: TRIAL_END, customer: customer(null) }));
    vi.setSystemTime(NOW - 86400_000);
    expect(await (await ask(env, d)).json()).toMatchObject({ trialing: 1, trialing_no_card: 1, emails_sent: 0 });
    vi.setSystemTime(NOW);
    expect(await (await ask(env, d)).json()).toMatchObject({ emails_sent: 1 });
    expect(d.sent[0].text).toContain("There is no card on it yet");
  });

  it("counts what it could not read and ends nothing for it", async () => {
    const env = envWith();
    seed(env);
    stripe(404);
    expect(await (await ask(env, deps())).json()).toMatchObject({ members: 1, unreadable: 1, ended: 0 });
    expect(member(env).status).toBe("active");
  });

  // Somebody can pay twice (a second checkout while a membership runs is not
  // taken over), and Stripe goes on charging what no record here stands for.
  const PRICES = { STRIPE_PRICE_PERSONAL: "price_p", STRIPE_PRICE_PNN: "price_n" };
  const DAY_AGO = NOW / 1000 - 86400;
  const listed = (...subs: object[]) => ({ data: subs, has_more: false });

  it("counts a subscription Stripe charges that is nobody's membership here", async () => {
    const env = envWith(PRICES);
    seed(env);
    const calls = stripe(subscription(),
      listed(subscription({ created: DAY_AGO }),
        subscription({ id: "sub_twice", created: DAY_AGO }),
        subscription({ id: "sub_just_paid", created: NOW / 1000 - 60 }),
        subscription({ id: "sub_unpaid", status: "incomplete", created: DAY_AGO })),
      listed());
    expect(await (await ask(env, deps())).json()).toMatchObject({ members: 1, billed_unmatched: 1 });
    expect(calls.map((c) => c.url).slice(1)).toEqual([
      "https://api.stripe.com/v1/subscriptions?limit=100&price=price_p",
      "https://api.stripe.com/v1/subscriptions?limit=100&price=price_n"]);
  });

  it("gives back a membership that was ended here while Stripe still charges it", async () => {
    const env = envWith(PRICES);
    seed(env, { status: "cancelled" });
    kv(env).store.delete(`feedtok:${TOKEN}`);
    stripe(listed(subscription({ created: DAY_AGO })), listed());
    expect(await (await ask(env, deps())).json()).toMatchObject({ members: 0, billed_unmatched: 0 });
    expect(member(env).status).toBe("active");
    expect(kv(env).store.get(`feedtok:${TOKEN}`)).toBe(EMAIL);
  });

  it("reads every page of the list, and says nothing when Stripe won't list them", async () => {
    const env = envWith({ ...PRICES, STRIPE_PRICE_PNN: undefined });
    const calls = stripe({ data: [subscription({ id: "sub_a", created: DAY_AGO })], has_more: true },
      listed(subscription({ id: "sub_b", created: DAY_AGO })));
    expect(await (await ask(env, deps())).json()).toMatchObject({ billed_unmatched: 2 });
    expect(calls[1].url).toContain("&starting_after=sub_a");
    stripe(403);
    expect(await (await ask(env, deps())).json()).toMatchObject({ ok: true, billed_unmatched: null });
  });

  it("skips members the App Store bills, and needs the admin token and the key", async () => {
    const env = envWith();
    seed(env, { billing: "apple" });
    const calls = stripe(subscription());
    expect(await (await ask(env, deps())).json()).toMatchObject({ members: 0 });
    expect(calls).toHaveLength(0);
    expect((await ask(env, deps(), "nope")).status).toBe(401);
    expect((await ask(envWith({ STRIPE_SECRET_KEY: undefined }), deps())).status).toBe(503);
  });
});

describe("what the Worker is set up for", () => {
  it("is reported as yes or no, never a value", async () => {
    const env = envWith({ STRIPE_SECRET_KEY: undefined, GITHUB_DISPATCH_TOKEN: "ghp_value" });
    const s = workerSettings(env);
    expect(Object.values(s).every((v) => typeof v === "boolean")).toBe(true);
    expect(s).toMatchObject({ billing_page: false, stripe_webhook: true, first_edition: true });
  });

  it("is in the feed-health answer, with the payments that are failing", async () => {
    const env = envWith({ PERSONAL_BUCKET: { get: async () => null, head: async () => null },
      PERSONAL_DEMAND_TOKEN: "counts-token" });
    const health = async () => (await (await handleFeedHealth(new Request("https://api.example.com/x",
      { headers: { Authorization: "Bearer counts-token" } }), env)).json()) as any;
    seed(env, { past_due_since: "2026-12-20" });
    let body = await health();
    expect(body).toMatchObject({ members_past_due: 1, members_past_due_long: 0, billing_check: null });
    expect(body.settings.billing_page).toBe(true);
    // The answer lands in a public file: a count, never the day it failed.
    expect(JSON.stringify(body)).not.toMatch(/rk_test|whsec_|example\.com|2026-12-20/);
    seed(env, { past_due_since: "2026-12-01" });
    expect((await health()).members_past_due_long).toBe(1);
    // What the nightly check could read, kept for the next morning.
    stripe(401);
    await handleReconcileBilling(new Request("https://api.example.com/api/admin/reconcile-billing",
      { method: "POST", headers: { Authorization: "Bearer counts-token" } }), env);
    body = await health();
    expect(body.billing_check).toMatchObject({ members: 1, unreadable: 1 });
    expect(member(env).status).toBe("active");
  });
});

describe("a service that refuses us", () => {
  const refused = async (env: Env) => ((await (await handleFeedHealth(
    new Request("https://api.example.com/x", { headers: { Authorization: "Bearer admin-token" } }),
    env)).json()) as any).refused;
  const health = { PERSONAL_BUCKET: { get: async () => null, head: async () => null } };

  it("is named until it works again: the sign-in email and the sign-up form", async () => {
    const env = envWith({ ...health, BUTTONDOWN_API_KEY: "bd" });
    seed(env);
    let status = 403;
    const answer = async () => ({ ok: status === 200, exists: true, status });
    const d = { buttondown: { subscribe: answer, isSubscribed: answer },
      resend: { sendEmail: answer } } as unknown as HandlerDeps;
    const post = (path: string, body: object) => new Request(`https://api.example.com${path}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const both = async () => {
      // The answer to a sign-in never says the email failed. That is why
      // somebody else has to.
      expect((await handleLogin(post("/api/login", { email: EMAIL }), env, d)).status).toBe(200);
      await handleSubscribe(post("/api/subscribe", { email: "new@example.com" }), env, d);
    };
    await both();
    expect(await refused(env)).toEqual({
      sign_in_email: "2026-12-28 HTTP 403", email_list: "2026-12-28 HTTP 403" });
    // An outage says nothing about the key either way.
    status = 503;
    await both();
    expect(Object.keys(await refused(env))).toHaveLength(2);
    status = 200;
    await both();
    expect(await refused(env)).toEqual({});
  });

  it("is named when a first edition could not be started", async () => {
    const env = envWith({ ...health, GITHUB_DISPATCH_TOKEN: "t" });
    const build = () => dispatchPersonalBuild(env, TOKEN, { date: "2026-12-28", replace: false, reason: "welcome" });
    vi.stubGlobal("fetch", async () => new Response("{}", { status: 404 }));
    expect((await build()).ok).toBe(false);
    expect(await refused(env)).toEqual({ first_edition: "2026-12-28 HTTP 404" });
    vi.stubGlobal("fetch", async () => new Response(null, { status: 204 }));
    expect((await build()).ok).toBe(true);
    expect(await refused(env)).toEqual({});
  });
});

describe("the emails", () => {
  const base = { firstName: "Sam", endsOn: "2026-12-31", price: "$4.99", plan: "Nerra Personal",
    discounted: false, signInUrl: "https://x/y", signInHours: 72 };

  it("a trial whose card is not known is told what is true either way", () => {
    const { text } = buildTrialEndingEmail({ ...base, card: null });
    expect(text).toContain("If there is a card on it");
    expect(text).toContain("If there isn't, your private feed stops that day and nothing is charged");
  });

  it("a failed payment promises no date and escapes the name", () => {
    const mail = buildPaymentFailedEmail({ firstName: "<i>", plan: "Nerra Personal",
      signInUrl: "https://x/y?a=1&b=2", signInHours: 72 });
    expect(mail.html).toContain("&lt;i&gt;");
    expect(mail.html).toContain("https://x/y?a=1&amp;b=2");
    expect(mail.text).toContain("Your private feed is still running");
    expect(mail.text).not.toMatch(/\b(January|December|tomorrow|days)\b/);
  });

  it("the welcome says when the trial ends, and only for a trial", () => {
    const feedUrl = `https://api.nerranetwork.com/api/feed/${TOKEN}/feed.rss`;
    const opts = { firstName: "Sam", feedUrl, signInUrl: "https://x/y", signInHours: 72,
      firstEditionNow: false };
    expect(buildWelcomeEmail(opts).text).not.toContain("free trial");
    const noCard = buildWelcomeEmail({ ...opts, trial: { endsOn: "2026-12-31", card: false } });
    expect(noCard.text).toContain("Your free trial runs to December 31. There is no card on it");
    expect(noCard.html).toContain("There is no card on it");
    const withCard = buildWelcomeEmail({ ...opts, trial: { endsOn: "2026-12-31", card: true } });
    expect(withCard.text).toContain("you can cancel any time");
    expect(withCard.text).not.toContain("no card");
  });
});
