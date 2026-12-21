/**
 * Dec 21 2026 — Nerra Personal bought in the iPhone and iPad app
 * (src/apple.ts, src/iap.ts).
 *
 * What these pin:
 *   - only data that verifies to the trusted root changes a record: a
 *     stranger's chain, a borrowed chain, a tampered payload, a leaf or an
 *     intermediate without Apple's marker, and an expired certificate are
 *     all refused;
 *   - the routes are 503 until APPLE_IAP is "on";
 *   - a purchase needs a verified session, the right app and a known product;
 *   - one subscription belongs to one account, and a purchase named for an
 *     account is only that account's;
 *   - a website membership is never replaced, and Stripe events never end an
 *     App Store membership;
 *   - the feed address survives a move between billers;
 *   - Apple's notifications renew, end and mark a cancelled renewal, and do
 *     nothing to a record that is not theirs;
 *   - deleting an account billed by Apple says the subscription must be
 *     cancelled on the device, and drops the links to it.
 *
 * The chain is openssl-made (test/fixtures/make_iap_fixtures.mjs): the
 * parser under test did not write the certificates it reads.
 */

import { describe, expect, it } from "vitest";
import FIXTURES from "./fixtures/iap_fixtures.json";
import { APPLE_ROOT_CA_G3_SHA256, parseCert, verifyAppleJws } from "../src/apple";
import { handleAccountDelete } from "../src/app";
import {
  APPLE_BUNDLE_ID,
  handleAppleNotification,
  handleIap,
  handleIapToken,
  IAP_PRODUCT_TIERS,
  IAP_REMOVE_ADS,
} from "../src/iap";
import { signJwt } from "../src/jwt";
import {
  APPLE_LAPSE_GRACE_MS,
  appleLapsed,
  handleAccount,
  handleAdminSpecs,
  handlePortal,
  handleStripeWebhook,
  type MemberRecord,
} from "../src/personal";
import type { Env } from "../src/types";

const FX = FIXTURES as unknown as {
  now: number; root_sha256: string; account_token: string; x5c: string[];
  transactions: Record<string, string>; renewals: Record<string, string>;
  notifications: Record<string, string>;
};
const T: Record<string, string> = FX.transactions;
const R: Record<string, string> = FX.renewals;
const N: Record<string, string> = FX.notifications;
const NOW: number = FX.now;
const JWS = { roots: [FX.root_sha256], now: NOW };
const DEPS = { jws: JWS };

const SECRET = "test-secret-test-secret-test-secret!";
const ME = "member@example.com";
const OTHER = "other@example.com";
const OTID = "2000000000000001";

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
  async head(key: string) { return this.keys.has(key) ? { key } : null; }
  async put(key: string) { this.keys.add(key); }
  async list(opts: { prefix: string }) {
    return { objects: [...this.keys].filter((k) => k.startsWith(opts.prefix)).map((key) => ({ key })),
      truncated: false };
  }
  async delete(keys: string[]) { for (const k of keys) this.keys.delete(k); }
}

function envWith(overrides: Record<string, unknown> = {}): Env {
  return {
    JWT_SECRET: SECRET,
    BUTTONDOWN_API_KEY: "",
    RESEND_API_KEY: "x",
    RESEND_FROM_EMAIL: "x@example.com",
    RATE_LIMIT_KV: new FakeKV() as unknown as KVNamespace,
    PERSONAL_BUCKET: new FakeBucket() as unknown as R2Bucket,
    PERSONAL_ADMIN_TOKEN: "admin-token",
    APPLE_IAP: "on",
    ...overrides,
  } as unknown as Env;
}

const kvOf = (env: Env) => env.RATE_LIMIT_KV as unknown as FakeKV;
const memberOf = (env: Env, email = ME): MemberRecord | null => {
  const raw = kvOf(env).store.get(`member:${email}`);
  return raw ? JSON.parse(raw) : null;
};
const seed = (env: Env, email: string, rec: Partial<MemberRecord>) =>
  kvOf(env).store.set(`member:${email}`, JSON.stringify({
    shows: [], first_name: "", city: "", tier: "none", status: "none", updated_at: "", ...rec,
  }));

async function bearer(email: string, verified = true) {
  const jwt = await signJwt({ sub: email, scope: "gallery-subscriber", ttlSeconds: 3600,
    ...(verified ? { v: 1 as const } : {}) }, SECRET);
  return { Authorization: `Bearer ${jwt}` };
}

const post = (path: string, body: unknown, headers: Record<string, string> = {}) =>
  new Request(`https://api.example.com${path}`, {
    method: "POST", headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(body),
  });

async function buy(env: Env, transaction: string, email = ME, extra: Record<string, unknown> = {}) {
  const res = await handleIap(post("/api/app/iap", { transaction, ...extra }, await bearer(email)), env, DEPS);
  return { status: res.status, body: await res.json() as Record<string, any> };
}

async function notify(env: Env, signedPayload: string) {
  const res = await handleAppleNotification(post("/api/apple/notifications", { signedPayload }), env, DEPS);
  return res.status;
}

describe("Apple's signature", () => {
  it("accepts a transaction signed by the trusted chain", async () => {
    const r = await verifyAppleJws(T.personal, JWS);
    expect(r.ok).toBe(true);
    if (r.ok) {
      expect(r.payload.bundleId).toBe(APPLE_BUNDLE_ID);
      expect(r.payload.originalTransactionId).toBe(OTID);
    }
  });

  it("trusts Apple Root CA - G3 and nothing else by default", async () => {
    expect(APPLE_ROOT_CA_G3_SHA256).toBe(
      "63343abfb89a6a03ebb57e9b3f5fa7be7c4f5c756f3017b3a8c488c3653e9179");
    // The fixture chain is not Apple's, so the production default refuses it.
    const r = await verifyAppleJws(T.personal, { now: NOW });
    expect(r).toEqual({ ok: false, reason: "root not trusted" });
  });

  it.each([
    ["a stranger's chain", "untrusted_root", "root not trusted"],
    ["a trusted chain around someone else's key", "borrowed_chain", "signature"],
    ["a leaf without the App Store marker", "leaf_without_marker", "root not trusted"],
    ["a chain of two", "two_certs", "chain shape"],
    ["another algorithm", "wrong_alg", "alg"],
  ])("refuses %s", async (_name, key, reason) => {
    expect(await verifyAppleJws(T[key], JWS)).toEqual({ ok: false, reason });
  });

  it("refuses a leaf or an intermediate without Apple's marker even under a trusted root", async () => {
    for (const key of ["leaf_without_marker", "intermediate_without_marker"]) {
      const head = JSON.parse(Buffer.from(T[key].split(".")[0], "base64url").toString());
      const bytes = Buffer.from(head.x5c[2], "base64");
      const print = Buffer.from(await crypto.subtle.digest("SHA-256", bytes)).toString("hex");
      const r = await verifyAppleJws(T[key], { roots: [print], now: NOW });
      expect(r.ok).toBe(false);
      if (!r.ok) expect(r.reason).toMatch(/not Apple WWDR|not an App Store signer/);
    }
  });

  it("refuses a payload changed after signing", async () => {
    const [h, p, s] = T.personal.split(".");
    const payload = JSON.parse(Buffer.from(p, "base64url").toString());
    payload.productId = "com.planetterrianventures.nerra.personal_local.monthly";
    const forged = `${h}.${Buffer.from(JSON.stringify(payload)).toString("base64url")}.${s}`;
    expect(await verifyAppleJws(forged, JWS)).toEqual({ ok: false, reason: "signature" });
  });

  it("judges certificates on the signing day, and on today when none is given", async () => {
    const later = NOW + 10 * 365 * 86_400_000;
    // Signed while the leaf was valid: still verifies years later.
    expect((await verifyAppleJws(T.personal, { ...JWS, now: later })).ok).toBe(true);
    // No signing date: the leaf has expired by then.
    expect(await verifyAppleJws(T.no_signed_date, { ...JWS, now: later }))
      .toEqual({ ok: false, reason: "certificate dates" });
  });

  it("never throws on junk", async () => {
    for (const junk of [undefined, 7, "", "a.b", "a.b.c", "x".repeat(70_000), "e30.e30.e30"]) {
      expect((await verifyAppleJws(junk, JWS)).ok).toBe(false);
    }
  });

  it("reads the openssl-made certificates as written", () => {
    const [leaf, mid, root] = FX.x5c.map((c) => parseCert(Buffer.from(c, "base64")));
    expect([leaf.curve, mid.curve, root.curve]).toEqual(["P-256", "P-384", "P-384"]);
    expect([leaf.isCa, mid.isCa, root.isCa]).toEqual([false, true, true]);
    expect(leaf.issuer).toBe(mid.subject);
    expect(mid.issuer).toBe(root.subject);
    expect(leaf.notAfter).toBeGreaterThan(NOW);
  });
});

describe("the switch", () => {
  it("answers 503 on every route until APPLE_IAP is on", async () => {
    const env = envWith({ APPLE_IAP: "off" });
    const auth = await bearer(ME);
    expect((await handleIapToken(post("/api/app/iap/token", {}, auth), env)).status).toBe(503);
    expect((await handleIap(post("/api/app/iap", { transaction: T.personal }, auth), env, DEPS)).status).toBe(503);
    expect(await notify(env, N.renewed)).toBe(503);
    expect(memberOf(env)).toBeNull();
  });
});

describe("POST /api/app/iap", () => {
  it("activates Nerra Personal for the signed-in account", async () => {
    const env = envWith();
    const r = await buy(env, T.personal, ME, { renewal: R.on });
    expect(r.status).toBe(200);
    expect(r.body).toMatchObject({ ok: true, kind: "membership", tier: "personal", status: "active" });
    const m = memberOf(env)!;
    expect(m).toMatchObject({ status: "active", tier: "personal", billing: "apple",
      apple_otid: OTID, apple_env: "Production", sub_id: "" });
    expect(m.feed_token).toMatch(/^[a-f0-9]{32}$/);
    expect(kvOf(env).store.get(`feedtok:${m.feed_token}`)).toBe(ME);
    expect(kvOf(env).store.get(`aotx:${OTID}`)).toBe(ME);
    expect(m.ends_at).toBeUndefined();
    // A valid one-item feed exists at once, as for a web purchase.
    expect((env.PERSONAL_BUCKET as unknown as FakeBucket).keys.has(`personal/${m.feed_token}/feed.rss`)).toBe(true);
  });

  it("needs a session, and one that read the inbox", async () => {
    const env = envWith();
    expect((await handleIap(post("/api/app/iap", { transaction: T.personal }), env, DEPS)).status).toBe(401);
    const weak = await handleIap(post("/api/app/iap", { transaction: T.personal }, await bearer(ME, false)), env, DEPS);
    expect(weak.status).toBe(403);
    expect(memberOf(env)).toBeNull();
  });

  it.each([
    ["a stranger's chain", "untrusted_root", 400, "not_verified"],
    ["another app's purchase", "wrong_bundle", 400, "wrong_app"],
    ["a product this Worker does not sell", "unknown_product", 400, "unknown_product"],
    ["a lapsed subscription", "expired", 409, "expired"],
    ["a refunded one", "revoked", 409, "expired"],
  ])("refuses %s and writes nothing", async (_name, key, status, error) => {
    const env = envWith();
    const r = await buy(env, T[key]);
    expect(r.status).toBe(status);
    expect(r.body.error).toBe(error);
    expect(memberOf(env)).toBeNull();
    expect([...kvOf(env).store.keys()].filter((k) => k.startsWith("feedtok:") || k.startsWith("aotx:"))).toEqual([]);
  });

  it("acknowledges remove-ads and stores nothing", async () => {
    const env = envWith();
    const r = await buy(env, T.remove_ads);
    expect(r).toMatchObject({ status: 200, body: { ok: true, kind: "remove_ads" } });
    expect(memberOf(env)).toBeNull();
    expect(Object.keys(IAP_PRODUCT_TIERS)).not.toContain(IAP_REMOVE_ADS);
  });

  it("takes sandbox purchases unless they are turned off", async () => {
    expect((await buy(envWith(), T.sandbox)).status).toBe(200);
    const strict = envWith({ APPLE_IAP_SANDBOX: "off" });
    const r = await buy(strict, T.sandbox);
    expect(r).toMatchObject({ status: 400, body: { error: "environment_refused" } });
    expect(memberOf(strict)).toBeNull();
  });

  it("keeps one subscription on one account", async () => {
    const env = envWith();
    expect((await buy(env, T.personal, ME)).status).toBe(200);
    const r = await buy(env, T.personal, OTHER);
    expect(r).toMatchObject({ status: 409, body: { error: "other_account" } });
    expect(memberOf(env, OTHER)).toBeNull();
    // The owner presenting it again is fine, and nothing is re-welcomed.
    expect((await buy(env, T.renewed, ME)).status).toBe(200);
    expect(memberOf(env)!.apple_expires_at).toBe(new Date(NOW + 60 * 86_400_000).toISOString());
  });

  it("gives a purchase named for an account only to that account", async () => {
    const env = envWith();
    const res = await handleIapToken(post("/api/app/iap/token", {}, await bearer(ME)), env);
    const { app_account_token: token } = await res.json() as { app_account_token: string };
    expect(token).toMatch(/^[0-9a-f-]{36}$/);
    // Minting twice returns the same token.
    const again = await (await handleIapToken(post("/api/app/iap/token", {}, await bearer(ME)), env)).json() as any;
    expect(again.app_account_token).toBe(token);
    // The fixture purchase names FX.account_token: point it at ME.
    kvOf(env).store.set(`iapacct:${FX.account_token}`, ME);
    const stolen = await buy(env, T.personal_named, OTHER);
    expect(stolen).toMatchObject({ status: 409, body: { error: "other_account" } });
    expect((await buy(env, T.personal_named, ME)).status).toBe(200);
  });

  it("does not hand a token to a session that has not read the inbox", async () => {
    const env = envWith();
    const res = await handleIapToken(post("/api/app/iap/token", {}, await bearer(ME, false)), env);
    expect(res.status).toBe(403);
  });

  it("never replaces a website membership", async () => {
    const env = envWith();
    seed(env, ME, { status: "active", tier: "personal_local", feed_token: "f".repeat(32), sub_id: "sub_web" });
    const r = await buy(env, T.personal);
    expect(r).toMatchObject({ status: 409, body: { error: "web_membership_active" } });
    expect(memberOf(env)).toMatchObject({ tier: "personal_local", sub_id: "sub_web" });
    expect(memberOf(env)!.billing).toBeUndefined();
  });

  it("keeps the feed address when a lapsed web member buys in the app", async () => {
    const env = envWith();
    const feed = "e".repeat(32);
    seed(env, ME, { status: "cancelled", tier: "personal", feed_token: feed, sub_id: "sub_old",
      customer_id: "cus_1", shows: ["spacex", "tesla"] });
    expect((await buy(env, T.pnn)).status).toBe(200);
    expect(memberOf(env)).toMatchObject({ status: "active", tier: "personal_local", billing: "apple",
      feed_token: feed, sub_id: "", shows: ["spacex", "tesla"] });
  });

  it("shows when access ends once renewal is off, and marks a free trial", async () => {
    const env = envWith();
    await buy(env, T.personal, ME, { renewal: R.off });
    expect(memberOf(env)!.ends_at).toBe(new Date(NOW + 30 * 86_400_000).toISOString().slice(0, 10));
    // Renewal data for another subscription is not believed.
    const env2 = envWith();
    await buy(env2, T.personal, ME, { renewal: R.other_sub_off });
    expect(memberOf(env2)!.ends_at).toBeUndefined();
    const env3 = envWith();
    await buy(env3, T.trial);
    expect(memberOf(env3)!.trial_ends_at).toBe(new Date(NOW + 7 * 86_400_000).toISOString().slice(0, 10));
  });
});

describe("POST /api/apple/notifications", () => {
  async function member(env = envWith()) {
    expect((await buy(env, T.personal)).status).toBe(200);
    return env;
  }

  it("refuses anything Apple did not sign", async () => {
    const env = await member();
    expect(await notify(env, N.forged)).toBe(400);
    expect(await notify(env, "not.a.jws")).toBe(400);
    expect(memberOf(env)!.status).toBe("active");
  });

  it.each(["expired", "refund", "fail"])("ends the membership on %s", async (key) => {
    const env = await member();
    const feed = memberOf(env)!.feed_token!;
    expect(await notify(env, N[key])).toBe(200);
    expect(memberOf(env)).toMatchObject({ status: "cancelled", billing: "apple", feed_token: feed });
    expect(kvOf(env).store.has(`feedtok:${feed}`)).toBe(false);
  });

  it("keeps access through a grace period", async () => {
    const env = await member();
    expect(await notify(env, N.fail_grace)).toBe(200);
    expect(memberOf(env)!.status).toBe("active");
  });

  it("moves the paid period on a renewal and the tier on an upgrade", async () => {
    const env = await member();
    await notify(env, N.renewed);
    expect(memberOf(env)!.apple_expires_at).toBe(new Date(NOW + 60 * 86_400_000).toISOString());
    await notify(env, N.upgraded);
    expect(memberOf(env)!.tier).toBe("personal_local");
  });

  it("records a cancelled renewal and its return", async () => {
    const env = await member();
    await notify(env, N.renewal_off);
    expect(memberOf(env)!.ends_at).toBe(new Date(NOW + 30 * 86_400_000).toISOString().slice(0, 10));
    expect(memberOf(env)!.status).toBe("active");
    await notify(env, N.renewal_on);
    expect(memberOf(env)!.ends_at).toBeUndefined();
  });

  it("restores a member who resubscribes, with the same feed address", async () => {
    const env = await member();
    const feed = memberOf(env)!.feed_token!;
    await notify(env, N.expired);
    await notify(env, N.renewed);
    expect(memberOf(env)).toMatchObject({ status: "active", feed_token: feed });
    expect(kvOf(env).store.get(`feedtok:${feed}`)).toBe(ME);
  });

  it("links a purchase by the account it was named for", async () => {
    const env = envWith();
    kvOf(env).store.set(`iapacct:${FX.account_token}`, ME);
    expect(await notify(env, N.subscribed_named)).toBe(200);
    expect(memberOf(env)).toMatchObject({ status: "active", billing: "apple", apple_otid: OTID });
  });

  it("does nothing for an unlinked subscription, another app, or a test ping", async () => {
    const env = envWith();
    for (const key of ["unlinked", "wrong_bundle", "test"]) {
      expect(await notify(env, N[key])).toBe(200);
    }
    expect([...kvOf(env).store.keys()]).toEqual([]);
  });

  it("does not end a membership the website now bills", async () => {
    const env = await member();
    // The member moved to the website: Stripe is the biller now.
    seed(env, ME, { ...memberOf(env)!, billing: "stripe", sub_id: "sub_web" });
    await notify(env, N.expired);
    expect(memberOf(env)).toMatchObject({ status: "active", billing: "stripe" });
  });
});

describe("the rest of the Worker knows who bills", () => {
  async function stripeEvent(env: Env, event: unknown) {
    const payload = JSON.stringify(event);
    const t = Math.floor(Date.now() / 1000);
    const key = await crypto.subtle.importKey("raw", new TextEncoder().encode("whsec_test"),
      { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const mac = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`${t}.${payload}`));
    const v1 = [...new Uint8Array(mac)].map((b) => b.toString(16).padStart(2, "0")).join("");
    return handleStripeWebhook(new Request("https://api.example.com/api/stripe/webhook", {
      method: "POST", body: payload, headers: { "Stripe-Signature": `t=${t},v1=${v1}` },
    }), env);
  }

  it("ignores an old Stripe subscription ending for an App Store member", async () => {
    const env = envWith({ STRIPE_WEBHOOK_SECRET: "whsec_test" });
    seed(env, ME, { status: "cancelled", tier: "personal", feed_token: "e".repeat(32), sub_id: "sub_old" });
    kvOf(env).store.set("sub:sub_old", ME);
    await buy(env, T.personal);
    for (const type of ["customer.subscription.deleted", "customer.subscription.updated"]) {
      const res = await stripeEvent(env, { type, data: { object: { id: "sub_old", status: "canceled" } } });
      expect(res.status).toBe(200);
      expect(memberOf(env)).toMatchObject({ status: "active", billing: "apple" });
    }
    // A checkout that only names the same email does not take it over.
    const res = await stripeEvent(env, { type: "checkout.session.completed", data: { object: {
      metadata: { tier: "personal" }, customer_details: { email: ME }, subscription: "sub_new",
      customer: "cus_new" } } });
    expect(res.status).toBe(200);
    expect(memberOf(env)).toMatchObject({ billing: "apple", sub_id: "" });
  });

  it("tells the account page who bills, and never offers the Stripe portal for Apple", async () => {
    const env = envWith({ STRIPE_SECRET_KEY: "rk_test" });
    seed(env, ME, { status: "cancelled", tier: "personal", feed_token: "e".repeat(32),
      sub_id: "sub_old", customer_id: "cus_1" });
    await buy(env, T.personal);
    const auth = await bearer(ME);
    const acct = await (await handleAccount(
      new Request("https://api.example.com/api/account", { headers: auth }), env)).json() as any;
    expect(acct.member).toMatchObject({ status: "active", billing: "apple", billing_portal: false });
    const portal = await handlePortal(post("/api/account/portal", {}, auth), env);
    expect(portal.status).toBe(409);
    expect((await portal.json() as any).error).toBe("billed_by_apple");
  });

  it("stops new editions a week past an unrenewed paid period, and deletes nothing", async () => {
    const env = envWith();
    await buy(env, T.personal);
    const rec = memberOf(env)!;
    const end = Date.parse(rec.apple_expires_at!);
    expect(appleLapsed(rec, end + APPLE_LAPSE_GRACE_MS - 1)).toBe(false);
    expect(appleLapsed(rec, end + APPLE_LAPSE_GRACE_MS + 1)).toBe(true);
    expect(appleLapsed({ ...rec, billing: "stripe" }, end + 10 * APPLE_LAPSE_GRACE_MS)).toBe(false);
    // Today it is inside its period, so the export carries it.
    const fresh = await (await handleAdminSpecs(new Request("https://api.example.com/api/admin/personal-specs",
      { headers: { Authorization: "Bearer admin-token" } }), env)).json() as any;
    expect(fresh.specs).toHaveLength(1);
    // Long past it: left out, counted, record untouched.
    seed(env, ME, { ...rec, apple_expires_at: "2020-01-01T00:00:00.000Z" });
    const stale = await (await handleAdminSpecs(new Request("https://api.example.com/api/admin/personal-specs",
      { headers: { Authorization: "Bearer admin-token" } }), env)).json() as any;
    expect(stale).toMatchObject({ specs: [], apple_lapsed: 1 });
    expect(memberOf(env)!.status).toBe("active");
    // The export never carries an address or the purchase ids.
    expect(JSON.stringify(fresh)).not.toContain(ME);
    expect(JSON.stringify(fresh)).not.toContain(OTID);
  });

  it("deletes an Apple-billed account and says where to cancel", async () => {
    const env = envWith();
    await handleIapToken(post("/api/app/iap/token", {}, await bearer(ME)), env);
    const token = memberOf(env)!.iap_token!;
    await buy(env, T.personal);
    const res = await handleAccountDelete(post("/api/account/delete", { confirm: "delete" }, await bearer(ME)), env);
    const body = await res.json() as any;
    expect(res.status).toBe(200);
    expect(body.billing).toBe("apple");
    expect(body.message).toMatch(/cancel it in your iPhone/);
    expect(memberOf(env)).toBeNull();
    expect(kvOf(env).store.has(`aotx:${OTID}`)).toBe(false);
    expect(kvOf(env).store.has(`iapacct:${token}`)).toBe(false);
  });
});

describe("logs", () => {
  it("never print an email or a whole transaction id", async () => {
    const lines: string[] = [];
    const orig = { log: console.log, warn: console.warn };
    console.log = (...a: unknown[]) => { lines.push(a.join(" ")); };
    console.warn = (...a: unknown[]) => { lines.push(a.join(" ")); };
    try {
      const env = envWith();
      await buy(env, T.personal);
      await buy(env, T.untrusted_root, OTHER);
      await notify(env, N.renewal_off);
      await notify(env, N.expired);
      await notify(env, N.unlinked);
    } finally {
      console.log = orig.log;
      console.warn = orig.warn;
    }
    const all = lines.join("\n");
    expect(all).toContain("iap:");
    expect(all).not.toContain(ME);
    expect(all).not.toContain(OTHER);
    expect(all).not.toMatch(/20000000000000\d\d/);
  });
});
