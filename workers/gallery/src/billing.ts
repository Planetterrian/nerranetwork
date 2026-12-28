/**
 * What Stripe says about a membership, and the ways into its billing page
 * (Dec 28 2026, the subscriptions review).
 *
 * One reading of a subscription for everything that needs one: the webhook,
 * GET /api/account and the nightly POST /api/admin/reconcile-billing. The
 * webhook used to be the only reader and it read the event's own copy of the
 * subscription, so three things were invisible: a card saved on the CUSTOMER
 * (where the billing page's "add a card" puts it), a renewal that failed
 * (`past_due`), and anything whose event was missed.
 *
 * This module never touches KV: personal.ts loads and saves the record.
 */

import { signJwt } from "./jwt";
import { buildPaymentFailedEmail, buildTrialEndingEmail } from "./magic-email";
import type { MemberRecord } from "./personal";
import type { Env, HandlerDeps } from "./types";

export const STRIPE_API = "https://api.stripe.com/v1";
/** Where Stripe sends a member back to. `billing=1` makes the page ask for a
 *  live reading instead of the one from up to BILLING_CHECK_SECONDS ago. */
export const ACCOUNT_RETURN_URL = "https://nerranetwork.com/account.html?billing=1";

/** Subscription statuses that mean "stop serving now" — a trial that ended
 *  without a working card lands here (unpaid / canceled) before, or instead
 *  of, the .deleted event, depending on the dunning settings. `past_due` is
 *  not one of them: Stripe is still trying the card. */
export const DEAD_STATUSES = new Set(["canceled", "unpaid", "incomplete_expired"]);

export class StripeError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

async function stripeAnswer(path: string, res: Response): Promise<any> {
  const body: any = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new StripeError(res.status,
      `stripe ${path} ${res.status}: ${body?.error?.message || "?"}`);
  }
  return body;
}

export async function stripePost(
  env: Env,
  path: string,
  form: Record<string, string>,
): Promise<any> {
  return stripeAnswer(path, await fetch(`${STRIPE_API}${path}`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.STRIPE_SECRET_KEY}`,
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: new URLSearchParams(form).toString(),
    signal: AbortSignal.timeout(10_000),
  }));
}

export async function stripeGet(env: Env, path: string): Promise<any> {
  return stripeAnswer(path.split("?")[0], await fetch(`${STRIPE_API}${path}`, {
    headers: { Authorization: `Bearer ${env.STRIPE_SECRET_KEY}` },
    signal: AbortSignal.timeout(6_000),
  }));
}

/** The live subscription WITH its customer, so a card saved on the customer
 *  is seen. A key that may not read customers still gets the subscription. */
export async function readSubscription(env: Env, subId: string): Promise<any> {
  const path = `/subscriptions/${encodeURIComponent(subId)}`;
  try {
    return await stripeGet(env, `${path}?expand[]=customer`);
  } catch (e) {
    if (e instanceof StripeError && e.status === 403) return stripeGet(env, path);
    throw e;
  }
}

/** Every subscription on one price that is not over yet. */
export async function subscriptionsFor(env: Env, price: string): Promise<any[]> {
  const out: any[] = [];
  let after = "";
  do {
    const page = await stripeGet(env,
      `/subscriptions?limit=100&price=${encodeURIComponent(price)}${after}`);
    const rows: any[] = page.data ?? [];
    out.push(...rows);
    after = page.has_more && rows.length
      ? `&starting_after=${encodeURIComponent(rows[rows.length - 1].id)}` : "";
  } while (after);
  return out;
}

export function isoDate(unixSeconds: unknown): string | undefined {
  const n = Number(unixSeconds);
  return n > 0 ? new Date(n * 1000).toISOString().slice(0, 10) : undefined;
}

/** `sub.customer` is an id in an event and an object in an expanded read. */
export function customerIdOf(sub: any): string {
  const c = sub?.customer;
  return typeof c === "string" ? c : String(c?.id || "");
}

/** Whether a subscription has a way to pay when its trial ends. Stripe looks
 *  at the subscription AND its customer, so with only the customer's id in
 *  hand (every webhook event) a subscription without its own card is `null`:
 *  not known, which is not the same as no. */
export function subscriptionHasCard(sub: any): boolean | null {
  if (sub?.default_payment_method || sub?.default_source) return true;
  const c = sub?.customer;
  if (!c || typeof c !== "object") return null;
  return Boolean(c.invoice_settings?.default_payment_method || c.default_source);
}

/** A promotion code is on the subscription, so its next charge is not the
 *  plan's price. `discount` is the older shape of `discounts`. */
export function hasDiscount(sub: any): boolean {
  return Boolean(sub?.discount || (Array.isArray(sub?.discounts) && sub.discounts.length));
}

/** The date a scheduled cancellation takes effect, if any. `cancel_at`
 *  covers every way a subscription can be set to end (the portal at period
 *  end, a chosen date, the flexible-billing helpers that deprecate
 *  `cancel_at_period_end`); the period end is the older shape's fallback. */
export function scheduledEndDate(sub: any): string | undefined {
  const at = isoDate(sub?.cancel_at);
  if (at) return at;
  if (!sub?.cancel_at_period_end) return undefined;
  return isoDate(sub.items?.data?.[0]?.current_period_end ?? sub.current_period_end);
}

export function tierForPrice(env: Env, priceId: string): string | null {
  if (!priceId) return null;
  if (env.STRIPE_PRICE_PERSONAL && priceId === env.STRIPE_PRICE_PERSONAL) {
    return "personal";
  }
  if (env.STRIPE_PRICE_PNN && priceId === env.STRIPE_PRICE_PNN) {
    return "personal_local";
  }
  return null;
}

/** The unpaid invoice a `past_due` subscription is waiting on. */
export function unpaidInvoiceId(sub: any): string {
  const inv = sub?.latest_invoice;
  return typeof inv === "string" ? inv : String(inv?.id || "");
}

/** The fields of a member record a subscription decides. */
const BILLING_FIELDS = ["tier", "customer_id", "ends_at", "trial_ends_at",
  "trial_card", "trial_discount", "past_due_since"] as const;

export function billingChanged(a: MemberRecord, b: MemberRecord): boolean {
  return BILLING_FIELDS.some((k) => a[k] !== b[k]);
}

/** The record as its subscription describes it. Not for a dead one
 *  (DEAD_STATUSES): that ends the membership instead. */
export function recordFromSubscription(
  env: Env,
  member: MemberRecord,
  sub: any,
  now = new Date(),
): MemberRecord {
  const priceId = String(sub.items?.data?.[0]?.price?.id || "");
  const tier = tierForPrice(env, priceId);
  if (!tier && priceId) console.warn("stripe: unmapped price", priceId);
  const trialing = sub.status === "trialing";
  const trialEndsAt = trialing ? isoDate(sub.trial_end) : undefined;
  // Unknown keeps the last thing known about THIS trial.
  const card = subscriptionHasCard(sub)
    ?? (member.trial_ends_at ? member.trial_card : undefined);
  return {
    ...member,
    tier: tier || member.tier,
    customer_id: customerIdOf(sub) || member.customer_id || "",
    ends_at: scheduledEndDate(sub),
    trial_ends_at: trialEndsAt,
    trial_card: trialEndsAt ? card : undefined,
    trial_discount: trialEndsAt && hasDiscount(sub) ? true : undefined,
    past_due_since: sub.status === "past_due"
      ? member.past_due_since || now.toISOString().slice(0, 10) : undefined,
    updated_at: now.toISOString(),
  };
}

// ---------------------------------------------------------------------------
// The billing page
// ---------------------------------------------------------------------------

/** Where a button on the account page leads inside Stripe's billing page:
 *  its home, straight to "add a card", or straight to "cancel". */
export type PortalFlow = "home" | "card" | "cancel";

/** The forms to try, best first. Every one after the first gives something
 *  up, so a billing page we cannot customise still opens. */
export function portalForms(
  customer: string,
  member: MemberRecord,
  want: PortalFlow,
  configuration = "",
): Record<string, string>[] {
  const base = { customer, return_url: ACCOUNT_RETURN_URL };
  const done = {
    "flow_data[after_completion][type]": "redirect",
    "flow_data[after_completion][redirect][return_url]": ACCOUNT_RETURN_URL,
  };
  let flow: Record<string, string> | null = null;
  // "Add a card" saves it on the customer. That pays for a trial with no
  // card; it does not replace a card the subscription already carries, and
  // for a failed payment Stripe's own home page leads with the way to pay.
  if (want === "card" && member.trial_ends_at && member.trial_card !== true) {
    flow = { "flow_data[type]": "payment_method_update", ...done };
  }
  if (want === "cancel" && member.sub_id && !member.ends_at) {
    flow = { "flow_data[type]": "subscription_cancel",
      "flow_data[subscription_cancel][subscription]": member.sub_id, ...done };
  }
  const config: Record<string, string> = configuration ? { configuration } : {};
  const forms: Record<string, string>[] = [];
  if (flow) forms.push({ ...base, ...config, ...flow });
  if (configuration) forms.push({ ...base, ...config });
  forms.push(base);
  return forms;
}

/** A short-lived URL into Stripe's billing page for this customer. */
export async function openPortal(
  env: Env,
  customer: string,
  member: MemberRecord,
  want: PortalFlow,
): Promise<string> {
  const forms = portalForms(customer, member, want, (env.STRIPE_PORTAL_CONFIG || "").trim());
  for (const [i, form] of forms.entries()) {
    try {
      const session = await stripePost(env, "/billing_portal/sessions", form);
      return String(session.url);
    } catch (e) {
      // Only a refused request is worth a plainer one; an outage is not.
      const refused = e instanceof StripeError && (e.status === 400 || e.status === 404);
      if (!refused || i === forms.length - 1) throw e;
      console.warn("portal: opening a plainer page after", (e as Error).message);
    }
  }
  throw new Error("no billing page to open");
}

// ---------------------------------------------------------------------------
// The two billing emails
// ---------------------------------------------------------------------------

/** A sent billing email is remembered this long, so a retried event or the
 *  nightly check never sends it twice. Longer than Stripe keeps retrying. */
const MAIL_TTL_SECONDS = 90 * 24 * 3600;
/** A sign-in link in an email we send unasked (these two, and the Nerra
 *  Daily welcome) waits in an inbox this long. */
export const SIGN_IN_HOURS = 72;

export type MailOutcome = "sent" | "already_sent" | "retry" | "skipped";

const planName = (m: MemberRecord) =>
  m.tier === "personal_local" ? "Personal News Network" : "Nerra Personal";
/** The plan's price as it is set. Stripe can charge it in another currency. */
const planPrice = (m: MemberRecord) => (m.tier === "personal_local" ? "US$8.99" : "US$4.99");

/** Send one billing email once. "retry" is a failure that another try can
 *  fix (rate limit, outage): the webhook answers 500 to it, so Stripe sends
 *  the event again. Before, it answered 200 and the email was simply lost. */
async function sendOnce(
  env: Env,
  deps: HandlerDeps | undefined,
  host: string,
  email: string,
  sentKey: string,
  build: (signInUrl: string, signInHours: number) => { subject: string; html: string; text: string },
): Promise<MailOutcome> {
  const kv = env.RATE_LIMIT_KV;
  if (!kv || !deps || !env.JWT_SECRET) return "skipped";
  if (await kv.get(sentKey)) return "already_sent";
  try {
    const token = await signJwt(
      { sub: email, scope: "magic-login", ttlSeconds: SIGN_IN_HOURS * 3600 },
      env.JWT_SECRET,
    );
    const mail = build(`https://${host}/api/magic?token=${encodeURIComponent(token)}`,
      SIGN_IN_HOURS);
    const send = await deps.resend.sendEmail(
      env.RESEND_API_KEY, env.RESEND_FROM_EMAIL,
      { to: email, subject: mail.subject, html: mail.html, text: mail.text },
    );
    if (!send.ok) {
      console.warn("billing mail failed", sentKey.split(":")[0], send.error, send.status);
      const down = String(send.error || "").startsWith("RESEND_DOWN");
      const again = down || send.status === 429 || (send.status ?? 0) >= 500;
      return again ? "retry" : "skipped";
    }
  } catch (e) {
    console.warn("billing mail failed", sentKey.split(":")[0], (e as Error).message);
    return "retry";
  }
  await kv.put(sentKey, new Date().toISOString(), { expirationTtl: MAIL_TTL_SECONDS });
  console.log("billing mail sent", sentKey.split(":")[0]);
  return "sent";
}

/** Three days before a trial ends, with or without a card. Stripe sends its
 *  own trial-ending notice for a Managed Payments trial only when the trial
 *  is LONGER than 7 days, and ours is exactly 7, so this is the only one. */
export function sendTrialEnding(
  env: Env, deps: HandlerDeps | undefined, host: string, email: string,
  member: MemberRecord, endsOn: string,
): Promise<MailOutcome> {
  return sendOnce(env, deps, host, email, `trialmail:${member.sub_id}`,
    (signInUrl, signInHours) => buildTrialEndingEmail({
      firstName: member.first_name || "", endsOn, plan: planName(member),
      price: planPrice(member), card: member.trial_card ?? null,
      discounted: !!member.trial_discount, signInUrl, signInHours }));
}

/** One email for each invoice that could not be paid. */
export function sendPaymentFailed(
  env: Env, deps: HandlerDeps | undefined, host: string, email: string,
  member: MemberRecord, invoiceId: string,
): Promise<MailOutcome> {
  return sendOnce(env, deps, host, email,
    `pastduemail:${invoiceId || `${member.sub_id}:${member.past_due_since}`}`,
    (signInUrl, signInHours) => buildPaymentFailedEmail({
      firstName: member.first_name || "", plan: planName(member),
      signInUrl, signInHours }));
}
