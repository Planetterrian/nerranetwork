/**
 * Nerra Personal bought in the iPhone and iPad app (Dec 21 2026).
 *
 * The app sells the same two memberships the website does, through Apple's
 * in-app purchase. Apple bills; this Worker only records what Apple's own
 * signed data says, and never trusts the device:
 *
 *   POST /api/app/iap/token        a UUID for this account, which the app
 *                                  hands StoreKit as `appAccountToken` so a
 *                                  purchase names the account it was made for
 *   POST /api/app/iap              {transaction, renewal?}: the signed
 *                                  StoreKit transaction, after a purchase and
 *                                  on launch while one is current
 *   POST /api/apple/notifications  App Store Server Notifications V2: every
 *                                  renewal, lapse, refund and cancellation
 *
 * Rules that bind:
 *   - Only a payload that verifies to Apple's root (apple.ts) changes a
 *     record. The bundle id and the product id are checked against the
 *     closed lists below; an unknown product changes nothing.
 *   - One subscription, one account. The first account to present a
 *     subscription keeps it (`aotx:<originalTransactionId>`); another
 *     account presenting the same one is refused.
 *   - One biller at a time. An active membership paid on the web is never
 *     replaced by an App Store one, and Stripe events never end an App Store
 *     membership (personal.ts).
 *   - The feed address never changes: a member who moves between the web and
 *     the app keeps the URL their podcast app already holds.
 *   - Off until the operator sets APPLE_IAP = "on": every route answers 503
 *     before that, so merging this changes nothing.
 *   - Logs carry a truncated transaction id and a product, never an email
 *     and never a whole token.
 *
 * The remove-ads purchase lives on the device (StoreKit's own entitlement);
 * the Worker acknowledges it and stores nothing.
 *
 * Guards: test/iap_2026_12_21.test.ts.
 */

import { verifyAppleJws, type AppleJwsOptions } from "./apple";
import { dispatchPersonalBuild, todayIso } from "./build";
import { jsonResponse } from "./cors";
import { applyEmailChange } from "./email";
import { requireJsonBody } from "./handlers";
import {
  loadMember,
  randomToken,
  saveMember,
  sendWelcomeEmail,
  sessionFromCookie,
  writeWelcomeFeedIfAbsent,
  type MemberRecord,
} from "./personal";
import { isReviewAddress } from "./review_sign_in";
import type { Env, HandlerDeps } from "./types";

export const APPLE_BUNDLE_ID = "com.planetterrianventures.nerra";

/** Product id -> membership tier. The app's product list mirrors this. */
export const IAP_PRODUCT_TIERS: Record<string, "personal" | "personal_local"> = {
  "com.planetterrianventures.nerra.personal.monthly": "personal",
  "com.planetterrianventures.nerra.personal_local.monthly": "personal_local",
};

/** Device-only purchase: acknowledged, never stored. */
export const IAP_REMOVE_ADS = "com.planetterrianventures.nerra.removeads";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const OTID_RE = /^[0-9]{6,32}$/;

/** Notification types that end the paid period now. */
const ENDING_TYPES = new Set(["EXPIRED", "GRACE_PERIOD_EXPIRED", "REFUND", "REVOKE"]);
/** Notification types that (re)state a paid period. */
const PAID_TYPES = new Set([
  "SUBSCRIBED", "DID_RENEW", "OFFER_REDEEMED", "DID_CHANGE_RENEWAL_PREF",
  "RENEWAL_EXTENDED", "REFUND_REVERSED",
]);

function enabled(env: Env): boolean {
  return Boolean(env.RATE_LIMIT_KV) && env.APPLE_IAP === "on";
}

function notConfigured(request: Request): Response {
  return jsonResponse(request, 503, { ok: false, error: "in-app purchase not configured" });
}

function bundleId(env: Env): string {
  return env.APPLE_BUNDLE_ID || APPLE_BUNDLE_ID;
}

/** Sandbox purchases (TestFlight, App Review) cost nothing and are needed
 *  for Apple's review; APPLE_IAP_SANDBOX = "off" refuses them. */
function environmentAllowed(env: Env, value: unknown): boolean {
  if (value === "Production") return true;
  return value === "Sandbox" && env.APPLE_IAP_SANDBOX !== "off";
}

function iso(ms: unknown): string | undefined {
  const n = Number(ms);
  return Number.isFinite(n) && n > 0 ? new Date(n).toISOString() : undefined;
}

function short(id: string): string {
  return id.slice(-6);
}

function blankRecord(): MemberRecord {
  return {
    shows: [], first_name: "", city: "", tier: "none", status: "none",
    updated_at: "",
  };
}

export interface IapDeps {
  /** Test seam: the trusted roots and the clock. Production passes none. */
  jws?: AppleJwsOptions;
  mail?: HandlerDeps;
  host?: string;
}

// ---------------------------------------------------------------------------
// POST /api/app/iap/token
// ---------------------------------------------------------------------------

export async function handleIapToken(request: Request, env: Env): Promise<Response> {
  if (!enabled(env)) return notConfigured(request);
  const sess = await sessionFromCookie(request, env);
  if (!sess) return jsonResponse(request, 401, { ok: false, error: "auth required" });
  // Billing is never open to a session that has not read the inbox.
  if (!sess.verified) {
    return jsonResponse(request, 403, { ok: false, error: "verify_required",
      message: "Sign in with the code we email you before buying a membership." });
  }
  const kv = env.RATE_LIMIT_KV!;
  const member = (await loadMember(env, sess.email)) || blankRecord();
  let token = member.iap_token && UUID_RE.test(member.iap_token) ? member.iap_token : "";
  if (!token) {
    token = crypto.randomUUID().toLowerCase();
    await saveMember(env, sess.email, {
      ...member, iap_token: token, updated_at: new Date().toISOString(),
    });
  }
  await kv.put(`iapacct:${token}`, sess.email);
  return jsonResponse(request, 200, { ok: true, app_account_token: token },
    { "Cache-Control": "no-store" });
}

// ---------------------------------------------------------------------------
// Shared: what a verified transaction does to a record
// ---------------------------------------------------------------------------

type ApplyResult =
  | { ok: true; tier: string; expires_at: string; activated: boolean }
  | { ok: false; status: number; error: string; message?: string };

function endsAtFor(renewal: Record<string, any> | null, expiresIso: string,
                   previous: string | undefined): string | undefined {
  // autoRenewStatus 0: the member turned renewal off; the page then says
  // when access ends. Without renewal data the previous answer stands.
  if (!renewal) return previous;
  return Number(renewal.autoRenewStatus) === 0 ? expiresIso.slice(0, 10) : undefined;
}

/**
 * Record a verified, unexpired subscription transaction on one account.
 * `email` is already decided by the caller (a session, or the mapping a
 * notification resolved); every refusal here leaves the record untouched.
 */
async function applyPaidTransaction(
  env: Env,
  email: string,
  tx: Record<string, any>,
  renewal: Record<string, any> | null,
  deps: IapDeps,
): Promise<ApplyResult> {
  const kv = env.RATE_LIMIT_KV!;
  const now = deps.jws?.now ?? Date.now();
  const tier = IAP_PRODUCT_TIERS[String(tx.productId || "")];
  if (!tier) return { ok: false, status: 400, error: "unknown_product" };
  const otid = String(tx.originalTransactionId || "");
  if (!OTID_RE.test(otid)) return { ok: false, status: 400, error: "bad_transaction" };
  const expiresIso = iso(tx.expiresDate);
  if (!expiresIso || Number(tx.expiresDate) <= now || tx.revocationDate) {
    return { ok: false, status: 409, error: "expired",
      message: "That subscription is no longer current." };
  }

  // One subscription, one account.
  const owner = await kv.get(`aotx:${otid}`);
  if (owner && owner !== email) {
    return { ok: false, status: 409, error: "other_account",
      message: "This App Store subscription belongs to a different Nerra account. Sign in with that account's email." };
  }
  const existing = (await loadMember(env, email)) || blankRecord();
  // A purchase made for a named account is only ever that account's.
  const named = typeof tx.appAccountToken === "string" ? tx.appAccountToken.toLowerCase() : "";
  if (named && UUID_RE.test(named)) {
    const namedEmail = existing.iap_token === named ? email : await kv.get(`iapacct:${named}`);
    if (namedEmail && namedEmail !== email) {
      return { ok: false, status: 409, error: "other_account",
        message: "This purchase was made for a different Nerra account. Sign in with that account's email." };
    }
  }
  // One biller at a time: the web membership stays the membership.
  if (existing.status === "active" && existing.billing !== "apple") {
    return { ok: false, status: 409, error: "web_membership_active",
      message: "This account already has Nerra Personal from the website. Cancel the App Store subscription in your iPhone's settings so you are not charged twice." };
  }

  const wasActive = existing.status === "active";
  const token = existing.feed_token || randomToken();
  const trial = Number(tx.offerType) === 1 && tx.offerDiscountType === "FREE_TRIAL";
  const rec: MemberRecord = {
    ...existing,
    tier,
    status: "active",
    billing: "apple",
    feed_token: token,
    // The Stripe subscription, if one ever existed, no longer describes
    // this member (personal.ts ignores its events while billing is apple).
    sub_id: "",
    apple_otid: otid,
    apple_product: String(tx.productId),
    apple_expires_at: expiresIso,
    apple_env: String(tx.environment || ""),
    ends_at: endsAtFor(renewal, expiresIso, wasActive ? existing.ends_at : undefined),
    trial_ends_at: trial ? expiresIso.slice(0, 10) : undefined,
    // A paid record is never tied to an unverified session (mayUseRecord).
    created_iat: undefined,
    acquisition: existing.acquisition ?? {
      last_touch_source: "ios_app", last_touch_medium: "in_app_purchase",
      paid_at: new Date(now).toISOString(),
    },
    updated_at: new Date(now).toISOString(),
  };
  await saveMember(env, email, rec);
  await kv.put(`feedtok:${token}`, email);
  await kv.put(`aotx:${otid}`, email);
  console.log("iap: active", tier, "tx", short(otid), rec.apple_env,
    wasActive ? "(renewed)" : "(new)");

  if (!wasActive) {
    await applyEmailChange(env, email, { paid: true });
    // The same first-edition steps a web purchase gets, all best-effort.
    const r = await dispatchPersonalBuild(env, token, {
      date: todayIso(), replace: false, reason: "activation",
    });
    if (!r.ok) console.log("iap: first-edition dispatch skipped:", r.error);
    try {
      await writeWelcomeFeedIfAbsent(env, token, rec.first_name || "");
    } catch (e) {
      console.warn("iap: welcome feed skipped:", (e as Error).message);
    }
    // App Review buys with an address that has no mailbox (Dec 28 2026).
    if (deps.mail && deps.host && !isReviewAddress(env, email)) {
      try {
        await sendWelcomeEmail(env, deps.mail, deps.host, email, rec, r.ok);
      } catch (e) {
        console.warn("iap: welcome email skipped:", (e as Error).message);
      }
    }
  }
  return { ok: true, tier, expires_at: expiresIso, activated: !wasActive };
}

/** End an App Store membership: the feed stops now, the record stays. */
async function endAppleMembership(env: Env, email: string, member: MemberRecord, why: string) {
  if (member.feed_token) {
    await env.RATE_LIMIT_KV!.delete(`feedtok:${member.feed_token}`);
  }
  await saveMember(env, email, {
    ...member, status: "cancelled", ends_at: undefined, trial_ends_at: undefined,
    updated_at: new Date().toISOString(),
  });
  await applyEmailChange(env, email, { paid: false });
  console.log("iap: ended", why, "tx", short(member.apple_otid || ""));
}

// ---------------------------------------------------------------------------
// POST /api/app/iap
// ---------------------------------------------------------------------------

export async function handleIap(
  request: Request,
  env: Env,
  deps: IapDeps = {},
): Promise<Response> {
  if (!enabled(env)) return notConfigured(request);
  const sess = await sessionFromCookie(request, env);
  if (!sess) return jsonResponse(request, 401, { ok: false, error: "auth required" });
  if (!sess.verified) {
    return jsonResponse(request, 403, { ok: false, error: "verify_required",
      message: "Sign in with the code we email you to link this purchase." });
  }
  const notJson = requireJsonBody(request);
  if (notJson) return notJson;
  let body: Record<string, unknown> | null = null;
  try {
    body = await request.json();
  } catch {
    body = null;
  }
  if (!body || typeof body.transaction !== "string") {
    return jsonResponse(request, 400, { ok: false, error: "transaction required" });
  }
  const verified = await verifyAppleJws(body.transaction, deps.jws);
  if (!verified.ok) {
    console.warn("iap: transaction refused:", verified.reason);
    return jsonResponse(request, 400, { ok: false, error: "not_verified" });
  }
  const tx = verified.payload;
  if (tx.bundleId !== bundleId(env)) {
    return jsonResponse(request, 400, { ok: false, error: "wrong_app" });
  }
  if (!environmentAllowed(env, tx.environment)) {
    return jsonResponse(request, 400, { ok: false, error: "environment_refused" });
  }
  if (tx.productId === IAP_REMOVE_ADS) {
    return jsonResponse(request, 200, { ok: true, kind: "remove_ads" });
  }
  // Renewal data is optional and only ever narrows what is shown (the end
  // date of a cancelled renewal); one that does not verify, or names a
  // different subscription, is dropped.
  let renewal: Record<string, any> | null = null;
  if (typeof body.renewal === "string" && body.renewal) {
    const rn = await verifyAppleJws(body.renewal, deps.jws);
    if (rn.ok && rn.payload.originalTransactionId === tx.originalTransactionId) {
      renewal = rn.payload;
    }
  }
  const result = await applyPaidTransaction(env, sess.email, tx, renewal, {
    ...deps, host: deps.host ?? new URL(request.url).host,
  });
  if (!result.ok) {
    return jsonResponse(request, result.status, {
      ok: false, error: result.error, ...(result.message ? { message: result.message } : {}),
    });
  }
  return jsonResponse(request, 200, {
    ok: true, kind: "membership", tier: result.tier, status: "active",
    expires_at: result.expires_at,
  }, { "Cache-Control": "no-store" });
}

// ---------------------------------------------------------------------------
// POST /api/apple/notifications   (App Store Server Notifications V2)
// ---------------------------------------------------------------------------

export async function handleAppleNotification(
  request: Request,
  env: Env,
  deps: IapDeps = {},
): Promise<Response> {
  // 503 before the switch is on: Apple retries, and nothing is lost.
  if (!enabled(env)) return notConfigured(request);
  let body: Record<string, unknown> | null = null;
  try {
    body = await request.json();
  } catch {
    body = null;
  }
  const outer = await verifyAppleJws(body?.signedPayload, deps.jws);
  if (!outer.ok) {
    console.warn("iap: notification refused:", outer.reason);
    return jsonResponse(request, 400, { ok: false, error: "not_verified" });
  }
  const note = outer.payload;
  const type = String(note.notificationType || "");
  const subtype = String(note.subtype || "");
  const data = note.data && typeof note.data === "object" ? note.data : {};
  const done = () => jsonResponse(request, 200, { ok: true });
  if (data.bundleId !== bundleId(env) || !environmentAllowed(env, data.environment)) {
    console.log("iap: notification for another app or environment ignored", type);
    return done();
  }
  if (!data.signedTransactionInfo) {
    console.log("iap: notification without a transaction", type);
    return done();
  }
  const inner = await verifyAppleJws(data.signedTransactionInfo, deps.jws);
  if (!inner.ok) {
    console.warn("iap: notification transaction refused:", inner.reason);
    return jsonResponse(request, 400, { ok: false, error: "not_verified" });
  }
  const tx = inner.payload;
  if (tx.bundleId !== bundleId(env) || !IAP_PRODUCT_TIERS[String(tx.productId || "")]) {
    return done();
  }
  let renewal: Record<string, any> | null = null;
  if (data.signedRenewalInfo) {
    const rn = await verifyAppleJws(data.signedRenewalInfo, deps.jws);
    if (rn.ok && rn.payload.originalTransactionId === tx.originalTransactionId) {
      renewal = rn.payload;
    }
  }
  const kv = env.RATE_LIMIT_KV!;
  const otid = String(tx.originalTransactionId || "");
  if (!OTID_RE.test(otid)) return done();
  const named = typeof tx.appAccountToken === "string" ? tx.appAccountToken.toLowerCase() : "";
  const email = (await kv.get(`aotx:${otid}`))
    || (UUID_RE.test(named) ? await kv.get(`iapacct:${named}`) : null);
  if (!email) {
    // Bought, but the app has not linked it to an account yet. The app
    // presents the transaction itself when it next opens signed in.
    console.log("iap: notification for an unlinked subscription", type, "tx", short(otid));
    return done();
  }
  const member = await loadMember(env, email);
  const mine = !!member && member.billing === "apple" && member.apple_otid === otid;

  if (ENDING_TYPES.has(type) || (type === "DID_FAIL_TO_RENEW" && subtype !== "GRACE_PERIOD")) {
    if (mine && member!.status === "active") {
      await endAppleMembership(env, email, member!, type);
    }
    return done();
  }
  if (type === "DID_CHANGE_RENEWAL_STATUS") {
    if (mine && member!.status === "active") {
      const end = (iso(tx.expiresDate) || member!.apple_expires_at || "").slice(0, 10);
      const endsAt = subtype === "AUTO_RENEW_DISABLED" && end ? end : undefined;
      if (endsAt !== member!.ends_at) {
        await saveMember(env, email, {
          ...member!, ends_at: endsAt, updated_at: new Date().toISOString(),
        });
        console.log("iap: renewal", subtype, "tx", short(otid));
      }
    }
    return done();
  }
  if (PAID_TYPES.has(type) || (type === "DID_FAIL_TO_RENEW" && subtype === "GRACE_PERIOD")) {
    // A grace period keeps access while Apple retries the card; the record
    // simply stays active until EXPIRED or GRACE_PERIOD_EXPIRED says so.
    if (type === "DID_FAIL_TO_RENEW") return done();
    const r = await applyPaidTransaction(env, email, tx, renewal, {
      ...deps, host: deps.host ?? new URL(request.url).host,
    });
    if (!r.ok) console.log("iap: notification not applied:", type, r.error, "tx", short(otid));
    return done();
  }
  return done();
}
