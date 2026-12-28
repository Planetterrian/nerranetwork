/**
 * Endpoint handlers for the gallery Worker.
 *
 * Pure functions of `(request, env, deps)` — the `deps` argument
 * gives tests a seam to inject fake Buttondown / Resend clients
 * without touching the network. In production, `index.ts` wires the
 * real `buttondown.ts` / `resend.ts` modules in.
 *
 * Endpoint behaviour:
 *
 *   POST /api/subscribe
 *     Body: { email }
 *     - Validate email.
 *     - Subscribe via Buttondown with tag `gallery-subscriber`.
 *     - Issue a 90-day HttpOnly Secure SameSite=Lax JWT cookie.
 *     - 200 { ok: true }.
 *
 *   GET /api/login?email=...   (the site)
 *   POST /api/login {email}    (the iPhone and iPad app, Dec 28 2026: an
 *                               address in a query string ends up in logs)
 *     - Validate email.
 *     - Look up the address in Buttondown.
 *     - If subscribed, sign a 15-minute magic-login JWT and email
 *       a link to /api/magic?token=... via Resend.
 *     - Always 200 { ok: true } regardless of whether the email
 *       exists, to avoid enumeration.
 *
 *   GET /api/magic?token=...
 *     - Verify the magic-login JWT.
 *     - On success: issue the 90-day cookie and 302 to /gallery.html.
 *     - On failure: 400.
 *
 *   GET /api/download?key=<r2_object_key>
 *     - Verify the gallery-subscriber cookie.
 *     - Check per-email revocation KV blacklist (Item 3).
 *     - Validate the key is well-formed (no traversal / absolute paths).
 *     - Fetch the R2 object via the bound bucket.
 *     - Stream it back with Content-Disposition: attachment.
 *
 * Revocation (Item 3, May 2026): operator sets a KV key under the
 * RATE_LIMIT_KV binding ("revoke:email@ex.com" = timestamp). All
 * download + magic flows check it after JWT validation and refuse
 * access (403/401). Stateless JWTs remain lightweight; revocation is
 * immediate without rotating secrets.
 *
 * Spec deviation note: the project spec calls for "generates
 * short-lived signed R2 URL, 302 redirects" on /api/download. We
 * proxy the bytes through the Worker instead because:
 *   - it re-validates the JWT on every request (revocation works);
 *   - signed URLs would be cacheable in browser history & shareable;
 *   - no SigV4 plumbing or third-party deps are required.
 * For the low-traffic gallery this costs negligible Worker bandwidth
 * (under the free tier). Documented in docs/gallery_storage.md.
 */

import { SIGN_IN_HOURS } from "./billing";
import { countSignup, countsKv } from "./landings";
import { corsHeaders, jsonResponse } from "./cors";
import { DAILY_OFF_TAG, GALLERY_TAG as SUBSCRIBER_TAG, isEmailShowTag, MEMBER_TAG } from "./email";
import { signJwt, verifyJwt } from "./jwt";
import { buildMagicLinkEmail } from "./magic-email";
import { noteAnswer } from "./refusals";
import { isReviewAddress, reviewSignIn } from "./review_sign_in";
import { WELCOME_HTML, WELCOME_SUBJECT, WELCOME_TEXT } from "./welcome-email.generated";
import type {
  ButtondownClient,
  Env,
  HandlerDeps,
  ResendClient,
  TagRules,
} from "./types";


// ---------------------------------------------------------------------------
// Tunables
// ---------------------------------------------------------------------------

const COOKIE_NAME = "nn_gallery";

// ---------------------------------------------------------------------------
// Subscribe lists (July 2026 — funnel instrumentation)
// ---------------------------------------------------------------------------
// A caller names a LIST, not a tag. The server owns the tag set, so a
// visitor can never add themselves (or anyone else) to an arbitrary
// Buttondown segment by editing the request body — the reason this is a
// server-side map and not a passthrough field.
//
// `gallery` is the pre-existing behaviour and stays the default, so the
// gallery gate's requests are byte-identical to before.
//
// `ru-spacex` deliberately does NOT include the English "SpaceX Daily"
// tag: these subscribers asked for a Russian weekly, and quietly adding
// them to a daily English send is the fastest way to turn the pilot's
// only asset into unsubscribes.
const SUBSCRIBE_LISTS: Record<string, string[]> = {
  gallery: [SUBSCRIBER_TAG],
  "ru-spacex": ["ru-spacex"],
  // Aug 15 2026: Tesla RU funnel (second rollout of the pilot shape).
  // Same isolation rule as ru-spacex: these subscribers asked for a
  // Russian weekly («Хроника Tesla»), never the English daily sends.
  "ru-tesla": ["ru-tesla"],
  // Aug 2026: the Nerra Account join flow (join.html). A member signup
  // IS a newsletter signup IS a gallery unlock — one identity. The
  // gallery tag rides along so the existing download gate recognises
  // members without a second enrolment.
  member: ["nerra-member", SUBSCRIBER_TAG],
  // Dec 28 2026: the same free account with the email left off (the app's
  // sign-up asks about Nerra Daily on its own switch, off until it is turned
  // on). See dailyEmailRules: a new address starts with DAILY_OFF_TAG.
  account: ["nerra-member", SUBSCRIBER_TAG],
  // Sep 2026 Soft Personal (/personal-interest.html) — ENG-SPEC.
  // Tag SoT: exact Buttondown segment `personal-interest` ONLY.
  // Do NOT force `gallery-subscriber` here — Soft Personal interest is a
  // tips/reminder segment, not a gallery unlock; forcing that tag made
  // brand-qa look like a successful gallery signup while the interest
  // segment stayed empty. Network newsletter (`nerra-member`) and show
  // tags (e.g. SpaceX Daily) are NOT automatic — the form's newsletter
  // checkbox opts in via resolveSubscribeTags(..., { networkNewsletter }).
  // Session cookie (nn_gallery) is still issued so "your account" works
  // for the browser that just subscribed; magic-login looks up the
  // address, not the tag. Never creates a paid Personal subscription.
  "personal-interest": ["personal-interest"],
  // Nov 25 2026 (market review item 8): "SpaceX, once a week". The weekly
  // SpaceX email is a Nerra Daily TAG set, never a second email: the free
  // account, the SpaceX Daily follow and the Sunday-only tag, so this reader
  // gets the Sunday edition with the whole SpaceX week
  // (engine.nerra_daily_email.FULL_WEEK_SLUGS). WEEKLY_ONLY_TAG in email.ts.
  "spacex-weekly": ["nerra-member", SUBSCRIBER_TAG, "SpaceX Daily", "nerra-daily-weekly"],
};
const DEFAULT_LIST = "gallery";

// Attribution tags. Same allow-list rule: the client picks from a closed
// set, the server decides what that means. Values mirror
// `engine.funnel.source_tag()` — keep the two in sync.
const SOURCE_TAGS = new Set([
  "src-youtube",
  "src-youtube-ru",
  "src-youtube-fr",
  "src-podcast",
  "src-newsletter",
  "src-x",
  "src-nerranetwork",
  // Sep 2026 — a READER passing one of our pages on. The blog share row now
  // tags each destination through engine.funnel, so a signup that came from
  // someone forwarding an episode is distinguishable from our own posting.
  // Earned reach is the one acquisition channel this network cannot buy, and
  // it was indistinguishable from direct traffic.
  "src-facebook",
  "src-linkedin",
  "src-whatsapp",
  "src-telegram",
  "src-email-share",
  // Nov 3 2026 — a PAID click. The Google Ads final URLs are tagged through
  // engine.funnel.ad_link (utm_source=google_ads), so a signup that arrived
  // from an ad is distinguishable from one that typed the address. Before
  // this every paid session read as Direct under denied ad_storage.
  "src-google-ads",
  // Dec 15 2026 — the network's own posts on the open social platforms
  // (engine/social_pack.py): utm_source=bluesky | threads | mastodon.
  "src-bluesky",
  "src-threads",
  "src-mastodon",
  // Dec 28 2026: a sign-up made inside the iPhone and iPad app. The Worker
  // sets it from the app's own request header (engine.funnel.SOURCE_APP).
  "src-app",
]);

/** The header every request from the iPhone and iPad app carries. */
const APP_CLIENT_RE = /^Nerra-iOS\b/i;

// Per-show newsletter tags a member may opt into from the join/footer
// forms (Aug 2026: the footer form moved off Buttondown's direct embed so
// every newsletter signup creates a Nerra account). Same closed-set rule
// as everything else here: values mirror each show YAML's
// ``newsletter.tag`` (rendered as ``newsletter_tag`` in NETWORK_SHOWS) —
// keep in sync when a show is added.
const SHOW_NEWSLETTER_TAGS = new Set([
  "Tesla Shorts Time",
  "Omni View",
  "Fascinating Frontiers",
  "Planetterrian Daily",
  "Environmental Intelligence",
  "Models & Agents",
  "Models & Agents for Beginners",
  "Finansy Prosto",
  "Privet Russian",
  "Modern Investing Techniques",
  "Unintended Consequences",
  "First Principles Daily",
  "The DP Pod: The Do Positive Podcast",
  "SpaceX Daily",
  "The Age of AI",
  "Offshore North",
  "Nerra Daily",
  // September 2026 launch cohort (added 2026-10-01 — every show page had
  // been offering a subscribe tag this Set silently dropped).
  "AI Chips & Data Centres Daily",
  "MAG 7 Daily",
  "Peptides Weekly",
  "Longevity Weekly",
  "Vancouver Daily News",
  "Collingwood Weekly",
  "Prediction Markets Daily",
  "Omni View Top World News",
  "Omni View North America",
  "Omni View Europe",
  "Omni View Asia Pacific",
  "Omni View Africa & Middle East",
  "Omni View Central & South America",
  // Two tags the show YAMLs had carried all along that this Set never
  // did: DP Pod's short tag (the YAML's, which the tagging script writes)
  // and Nerra Voices.
  "DP Pod",
  "Nerra Voices",
]);

/** Resolve the client's `list` + `source` (+ optional show newsletter
 * `tags`) into the tags we will send.
 *
 * Soft Personal (ENG-SPEC): pass ``networkNewsletter: true`` when the
 * form's newsletter checkbox is on — that adds the existing network
 * newsletter segment (`nerra-member`, same as Ask C / join free), never
 * a paid Personal charge.
 */
export function resolveSubscribeTags(
  list: unknown,
  source: unknown,
  showTags?: unknown,
  opts?: { networkNewsletter?: boolean },
): { tags: string[]; list: string; source: string } {
  const listKey =
    typeof list === "string" && Object.prototype.hasOwnProperty.call(
      SUBSCRIBE_LISTS, list,
    )
      ? list
      : DEFAULT_LIST;
  const tags = [...SUBSCRIBE_LISTS[listKey]];
  // Allow-listed source only — empty when omitted or outside SOURCE_TAGS.
  const src = typeof source === "string" ? source.trim().toLowerCase() : "";
  const sourceTag = SOURCE_TAGS.has(src) ? src : "";
  if (sourceTag && !tags.includes(sourceTag)) {
    tags.push(sourceTag);
  }
  if (Array.isArray(showTags)) {
    for (const raw of showTags.slice(0, 20)) {
      const tag = typeof raw === "string" ? raw.trim() : "";
      if (SHOW_NEWSLETTER_TAGS.has(tag) && !tags.includes(tag)) {
        tags.push(tag);
      }
    }
  }
  if (opts?.networkNewsletter && !tags.includes("nerra-member")) {
    tags.push("nerra-member");
  }
  return { tags, list: listKey, source: sourceTag };
}

/** What a sign-up says about the Nerra Daily email (Dec 28 2026).
 *
 * `account` asks for a free account and nothing else: a new address starts
 * with the email off, and one already on the list keeps the choice it made.
 * A sign-up that asks for Nerra Daily takes an earlier "never" back. The
 * Russian lists ask for their own email and say nothing about this one; the
 * Soft Personal form without its newsletter box asks for none. Canada's
 * anti-spam rules want this question asked apart from the account itself
 * (CRTC 2012-548, paragraph 16).
 */
export function dailyEmailRules(
  list: string,
  tags: string[],
  opts?: { networkNewsletter?: boolean },
): TagRules | undefined {
  const asksForShows = tags.some(isEmailShowTag);
  if (list === "account" && !asksForShows && !opts?.networkNewsletter) {
    return { onCreate: [DAILY_OFF_TAG] };
  }
  if (asksForShows || tags.includes(MEMBER_TAG) || tags.includes(SUBSCRIBER_TAG)) {
    return { drop: [DAILY_OFF_TAG], wantsEmail: true };
  }
  return list.startsWith("ru-") ? { wantsEmail: true } : undefined;
}

/** The seven first-touch fields (Planetterrian attribution convention v1,
 * planetterrian.com docs/attribution-convention.md). Dec 1 2026: a signup
 * carried only its `src-*` tag, from the CURRENT page's utm_source, so a
 * visitor who arrived from a YouTube description and signed up two pages
 * later read as `src-nerranetwork`, and no signup could ever be traced to a
 * show, an episode or a surface. The browser (footer-subscribe.js) keeps
 * the first visit's fields for 90 days and sends them with the signup;
 * this keeps them as Buttondown metadata on a NEW subscriber. Nothing here
 * identifies a person: tags, a referrer host, a path, a time. */
export const FIRST_TOUCH_FIELDS = [
  "first_touch_source",
  "first_touch_medium",
  "first_touch_campaign",
  "first_touch_content",
  "first_touch_referrer",
  "first_touch_landing",
  "first_touch_at",
] as const;

/** Clean a client-sent first touch into at most seven short strings.
 * Unknown keys are dropped; every value is re-cleaned to the convention's
 * slug shape (never trusted as sent), a referrer to a host, the landing to
 * a path with no query, the time to an ISO instant. */
export function sanitizeFirstTouch(raw: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out;
  const r = raw as Record<string, unknown>;
  const str = (k: string): string =>
    typeof r[k] === "string" ? (r[k] as string).trim() : "";
  const slug = (v: string): string =>
    v.toLowerCase().replace(/[^a-z0-9_.()-]+/g, "_").slice(0, 80);
  for (const k of ["first_touch_source", "first_touch_medium",
                   "first_touch_campaign", "first_touch_content"]) {
    const v = slug(str(k));
    if (v) out[k] = v;
  }
  const ref = str("first_touch_referrer").toLowerCase();
  if (/^[a-z0-9.-]{1,80}$/.test(ref)) out.first_touch_referrer = ref;
  const landing = str("first_touch_landing").split(/[?#]/)[0];
  if (landing.startsWith("/") && /^[A-Za-z0-9/_.~%-]{1,200}$/.test(landing)) {
    out.first_touch_landing = landing.slice(0, 80);
  }
  const at = str("first_touch_at");
  const t = Date.parse(at);
  if (at && Number.isFinite(t)) out.first_touch_at = new Date(t).toISOString();
  return out;
}

const SUBSCRIBER_TTL_SECONDS = 90 * 24 * 60 * 60;   // 90 days
const MAGIC_TTL_SECONDS = 15 * 60;                  // 15 minutes
const MAGIC_TTL_MINUTES = 15;

// Email shape — loose RFC compliance is fine here; the upstream
// (Buttondown) and the SMTP path will reject obvious garbage.
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

// R2 key safety — every gallery key looks like
// "<slug>/<YYYY-MM-DD>/<episode>/<imageid>.<ext>" so we only allow
// alphanumerics, dashes, underscores, dots, and slashes, and we
// explicitly reject anything that contains a path traversal segment
// or starts with a slash (which would be an absolute path).
const KEY_SAFE_RE = /^[A-Za-z0-9_./-]+$/;

// Aug 30 2026: magic links land on the member dashboard, not the gallery
// — signing in is an account action now that accounts are the product
// (the gallery stays one click away from the dashboard's quick actions).
const REDIRECT_AFTER_MAGIC = "https://nerranetwork.com/account.html";
/** What a sign-in link may add to that address: an email's own campaign tags
 *  and a place on the page. Anything else is dropped, so a link can never be
 *  made to lead off the account page. */
const AFTER_MAGIC_RE = /^(?:\?utm_[A-Za-z0-9_=&.%-]{1,300})?(?:#[a-z-]{1,30})?$/;
/** An expired or damaged link: the sign-in page says so and sends a new one
 *  (Dec 28 2026; it was one line of plain text with no way on). */
const REDIRECT_EXPIRED_MAGIC = "https://nerranetwork.com/login.html?link=expired";

// Simple KV-based rate limiting (medium item).
// 5 attempts per 10 minutes per IP on subscribe + login routes.
// This protects Buttondown/Resend quotas and Worker resources.
const RATE_LIMIT_ATTEMPTS = 5;
const RATE_LIMIT_WINDOW_SECONDS = 10 * 60;

// Per-email revocation (Item 3 of May 2026 review).
// Operator revokes via wrangler KV CLI (or dashboard) using the same
// RATE_LIMIT_KV binding:  wrangler kv key put --binding RATE_LIMIT_KV "revoke:email@ex.com" "2026-05-24"
// The value is the revocation timestamp (human readable). Download/login
// paths check this after JWT validation and hard-fail with 403/401.
const REVOCATION_PREFIX = "revoke:";

async function checkRateLimit(
  env: Env,
  route: "subscribe" | "login" | "login-code",
  ip: string,
): Promise<{ allowed: boolean; retryAfter?: number }> {
  if (!env.RATE_LIMIT_KV) {
    // No KV binding configured yet — fail open (don't block legitimate traffic).
    return { allowed: true };
  }

  const key = `rl:${route}:${rateLimitSubject(ip)}`;
  const now = Math.floor(Date.now() / 1000);
  const windowStart = now - (now % RATE_LIMIT_WINDOW_SECONDS);

  const current = await env.RATE_LIMIT_KV.get(key);
  const count = current ? parseInt(current, 10) : 0;

  if (count >= RATE_LIMIT_ATTEMPTS) {
    const retryAfter = RATE_LIMIT_WINDOW_SECONDS - (now % RATE_LIMIT_WINDOW_SECONDS);
    return { allowed: false, retryAfter };
  }

  // Increment (best-effort, fire-and-forget)
  await env.RATE_LIMIT_KV.put(key, String(count + 1), {
    expirationTtl: RATE_LIMIT_WINDOW_SECONDS + 60,
  });

  return { allowed: true };
}


/** Dec 1 2026: the per-IP limit keys an IPv6 client on its /64. One
 *  subscriber line is handed a whole /64, so keying on the full address
 *  let a single client rotate through 2^64 fresh buckets. IPv4 is as is. */
export function rateLimitSubject(ip: string): string {
  if (!ip.includes(":")) return ip;
  const bare = ip.replace(/^\[|\]$/g, "").split("%")[0].toLowerCase();
  const [head, tail = ""] = bare.split("::");
  const left = head ? head.split(":") : [];
  const right = bare.includes("::") && tail ? tail.split(":") : [];
  if (right.some((h) => h.includes(".")) || left.some((h) => h.includes("."))) {
    // An IPv4-mapped / embedded form: the trailing dotted quad is the client.
    return bare;
  }
  const fill = bare.includes("::") ? Math.max(0, 8 - left.length - right.length) : 0;
  const groups = [...left, ...Array(fill).fill("0"), ...right];
  if (groups.length !== 8 || !groups.every((g) => /^[0-9a-f]{1,4}$/.test(g))) return bare;
  return groups.slice(0, 4).map((g) => g.replace(/^0+(?=.)/, "")).join(":") + "::/64";
}

/** Dec 1 2026: per-ADDRESS limits beside the per-IP one, so rotating IPs
 *  cannot mail one inbox without end or keep guessing its six-digit code
 *  across reissued codes. A fixed one-hour count under one KV key. With no
 *  RATE_LIMIT_KV binding these fail open, like checkRateLimit. */
export const LOGIN_SENDS_PER_EMAIL_HOUR = 5;
export const LOGIN_CODE_FAILURES_PER_EMAIL_HOUR = 10;
const EMAIL_LIMIT_TTL_SECONDS = 60 * 60;

async function emailCount(env: Env, key: string): Promise<number> {
  if (!env.RATE_LIMIT_KV) return 0;
  const raw = await env.RATE_LIMIT_KV.get(key);
  const n = raw ? parseInt(raw, 10) : 0;
  return Number.isFinite(n) ? n : 0;
}

async function bumpEmailCount(env: Env, key: string, current: number): Promise<void> {
  if (!env.RATE_LIMIT_KV) return;
  await env.RATE_LIMIT_KV.put(key, String(current + 1), { expirationTtl: EMAIL_LIMIT_TTL_SECONDS });
}

/** Dec 1 2026: state-changing JSON routes take only a JSON body. A
 *  cross-site form can post text/plain or urlencoded without a CORS
 *  preflight; it cannot post application/json. Every caller on the site
 *  (gallery.js, footer-subscribe.js, the account and interest pages) sends
 *  Content-Type: application/json; none uses sendBeacon or a form post. */
export function requireJsonBody(request: Request): Response | null {
  const type = (request.headers.get("Content-Type") || "").split(";")[0].trim().toLowerCase();
  if (type === "application/json") return null;
  return jsonResponse(request, 415, { ok: false, error: "content-type must be application/json" });
}

async function isEmailRevoked(env: Env, email: string): Promise<boolean> {
  if (!env.RATE_LIMIT_KV) {
    return false; // fail-open for revocation (no lockout on misconfig)
  }
  const key = REVOCATION_PREFIX + email;
  const val = await env.RATE_LIMIT_KV.get(key);
  return !!val; // presence = revoked (value is the timestamp for audit)
}


// ---------------------------------------------------------------------------
// Handlers
// ---------------------------------------------------------------------------

/** What the welcome step did, for the one structured log line. */
export type WelcomeOutcome = "off" | "no_kv" | "already_sent" | "sent" | "send_failed" | "error";

/** KV key that marks an address as welcomed: a hash, never the address. */
export async function welcomeKey(email: string): Promise<string> {
  return `welcome:${await sha256Hex(email.trim().toLowerCase())}`;
}

const ACCOUNT_LINK_RE = /https:\/\/nerranetwork\.com\/account\.html([^\s"<)]*)/g;

/**
 * The welcome email's links to My Nerra, signed in (Dec 28 2026).
 *
 * The plain links opened a sign-in form on any device but the one the reader
 * signed up on, and there an account whose address nobody had confirmed,
 * which gets no Sunday edition (personal.ts weeklyEligible). By Dec 28 six
 * welcome emails had gone out and no free reader had ever signed in. A link
 * that reached the inbox proves the address, as in the paid welcome. It keeps
 * the campaign tags and the place on the page the plain link had.
 */
async function signedInLinks(
  env: Env, host: string, email: string,
): Promise<{ html: string; text: string }> {
  const token = await signJwt(
    { sub: email, scope: "magic-login", ttlSeconds: SIGN_IN_HOURS * 3600 },
    env.JWT_SECRET,
  );
  const link = (after: string) =>
    `https://${host}/api/magic?token=${encodeURIComponent(token)}`
    + (after ? `&next=${encodeURIComponent(after)}` : "");
  return {
    html: WELCOME_HTML.replace(ACCOUNT_LINK_RE, (_all, after: string) =>
      link(after.replace(/&amp;/g, "&")).replace(/&/g, "&amp;")),
    text: WELCOME_TEXT.replace(ACCOUNT_LINK_RE, (_all, after: string) => link(after)),
  };
}

/**
 * Send the Nerra Daily welcome email once to a new subscriber (Dec 1 2026).
 *
 * Off unless `WELCOME_EMAIL === "on"`. The address is claimed in KV BEFORE
 * the send, so two signups racing each other send at most once and a
 * failed send is never retried into a second email. Without the KV
 * binding nothing is sent: once-only cannot be promised without it. The
 * log line carries the outcome only, never the address.
 */
export async function sendWelcomeEmail(
  env: Env,
  deps: HandlerDeps,
  host: string,
  email: string,
): Promise<WelcomeOutcome> {
  const outcome = await (async (): Promise<WelcomeOutcome> => {
    if ((env.WELCOME_EMAIL || "").trim() !== "on") return "off";
    const kv = env.RATE_LIMIT_KV;
    if (!kv) return "no_kv";
    const key = await welcomeKey(email);
    if (await kv.get(key)) return "already_sent";
    const copy = await signedInLinks(env, host, email);
    await kv.put(key, new Date().toISOString());
    const send = await deps.resend.sendEmail(env.RESEND_API_KEY, env.RESEND_FROM_EMAIL, {
      to: email,
      subject: WELCOME_SUBJECT,
      ...copy,
      ...(env.WELCOME_REPLY_TO ? { replyTo: env.WELCOME_REPLY_TO.trim() } : {}),
    });
    if (!send.ok) {
      console.warn("subscribe: welcome send failed", send.error, send.status);
      return "send_failed";
    }
    return "sent";
  })();
  console.log(JSON.stringify({ event: "welcome_email", outcome, ts: new Date().toISOString() }));
  return outcome;
}

/** A confirmation link is sent again at most once a day, so a form cannot
 *  be used to fill somebody's inbox. */
const CONFIRM_AGAIN_SECONDS = 24 * 60 * 60;

/** What the form tells an address on file that gets no email (Dec 28 2026).
 *  "confirm": a link is in its inbox and opening it starts the email.
 *  "stopped": we cannot send to it. Until then both read "You're on the
 *  list", and nothing ever came. */
async function askedToConfirm(
  env: Env,
  deps: HandlerDeps,
  email: string,
  standing: "confirm" | "unconfirmed" | "stopped" | undefined,
): Promise<"confirm" | "stopped" | undefined> {
  if (!standing || standing === "stopped") return standing;
  const again = standing === "unconfirmed";
  try {
    const kv = env.RATE_LIMIT_KV;
    const key = `confirm:${await sha256Hex(email)}`;
    if (again && (!kv || (await kv.get(key)))) return "confirm";
    await kv?.put(key, new Date().toISOString(), { expirationTtl: CONFIRM_AGAIN_SECONDS });
    if (again) await deps.buttondown.remindToConfirm?.(env.BUTTONDOWN_API_KEY, email);
  } catch (e) {
    console.warn("subscribe: no reminder to confirm:", (e as Error).message);
  }
  return "confirm";
}

export async function handleSubscribe(
  request: Request,
  env: Env,
  deps: HandlerDeps,
  ctx?: ExecutionContext,
): Promise<Response> {
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";

  const rate = await checkRateLimit(env, "subscribe", ip);
  if (!rate.allowed) {
    return jsonResponse(
      request,
      429,
      { ok: false, error: "rate limited", retryAfter: rate.retryAfter },
      { "Retry-After": String(rate.retryAfter || 600) }
    );
  }

  const notJson = requireJsonBody(request);
  if (notJson) return notJson;
  let body: any;
  try {
    body = await request.json();
  } catch {
    return jsonResponse(request, 400, { ok: false, error: "invalid json" });
  }

  // Honeypot (Soft Personal interest + future forms): bots that fill
  // every field trip `company`. Answer success without writing anything
  // so the trap is invisible and Buttondown stays clean.
  const honeypot = typeof body?.company === "string" ? body.company.trim() : "";
  if (honeypot) {
    console.log("subscribe: honeypot tripped");
    return jsonResponse(request, 200, { ok: true, discarded: true });
  }

  const email = normaliseEmail(body?.email);
  if (!email) {
    return jsonResponse(request, 400, { ok: false, error: "invalid email" });
  }

  // Optional first name (Soft Personal): capped, stored as Buttondown
  // subscriber metadata so founders can see it beside the tag. Never
  // required; empty string is omitted rather than written.
  const rawName = typeof body?.first_name === "string" ? body.first_name : "";
  const firstName = rawName.trim().slice(0, 40);
  // First touch (Dec 1 2026): seven fields at most, so with first_name the
  // metadata stays inside buttondown.subscribe's eight-key cap. Buttondown
  // takes metadata on CREATE only, so a returning address keeps its own.
  const firstTouch = sanitizeFirstTouch(body?.first_touch);
  const metaAll: Record<string, string> = { ...firstTouch };
  if (firstName) metaAll.first_name = firstName;
  const metadata = Object.keys(metaAll).length > 0 ? metaAll : undefined;

  const fromApp = APP_CLIENT_RE.test(request.headers.get("X-Nerra-Client") || "");
  const asked = { networkNewsletter: body?.newsletter === true };
  const { tags, list, source } = resolveSubscribeTags(
    body?.list, body?.source ?? (fromApp ? "src-app" : undefined), body?.tags, asked);
  const rules = dailyEmailRules(list, tags, asked);
  const result = await deps.buttondown.subscribe(
    env.BUTTONDOWN_API_KEY,
    email,
    tags,
    metadata,
    rules,
  );

  await noteAnswer(env, "email_list", result);
  if (!result.ok) {
    // Don't leak upstream detail to the client; logged in the Worker tail.
    console.warn("subscribe: buttondown failure", result.error,
                 result.status, result.detail ?? "");
    return jsonResponse(request, 502, { ok: false, error: "subscribe failed" });
  }
  const standing = await askedToConfirm(env, deps, email, result.standing);

  // N-PR0: exactly one structured success line for Workers Observability
  // dashboards (Soft Personal / funnel counts). `already` lets dashboards
  // exclude re-subscribes that would inflate new-signup counts. No email,
  // IP, UA, names, or any other PII.
  console.log(JSON.stringify({
    event: "subscribe_ok",
    list,
    source,
    // The campaign id names a show, an episode and a surface, never a
    // person (engine.funnel); null when the first visit was untagged.
    first_touch_campaign: firstTouch.first_touch_campaign ?? null,
    ts: new Date().toISOString(),
    already: result.alreadySubscribed === true,
    // Set when the address gets no email yet: "confirm" or "stopped".
    standing: standing ?? null,
  }));

  // Durable daily counter (PII-free): only brand-new subscribes
  // (already=false). Fire via waitUntil so a KV blip never breaks the
  // response. KV read-modify-write is not atomic — fine at this volume.
  // Dec 8 2026: the counters use the shared namespace when SUB_COUNTS was
  // never provisioned (it never was), so they actually count.
  const subCounts = countsKv(env);
  if (result.alreadySubscribed !== true && subCounts) {
    const day = utcDateString();
    const bump = incrementSubCount(subCounts, list, day).catch((e) => {
      console.warn("subscribe: count increment failed", (e as Error).message);
    });
    if (ctx) {
      ctx.waitUntil(bump);
    } else {
      // Unit tests that omit ExecutionContext still exercise the path.
      void bump;
    }
  }

  // Dec 8 2026: a brand-new subscriber is counted under the tagged link or
  // the spoken address that first brought them (landings.ts), so a signup
  // is attributable whatever the visitor's analytics consent.
  if (result.alreadySubscribed !== true) {
    const counted = countSignup(env, firstTouch);
    if (ctx) ctx.waitUntil(counted);
    else void counted;
  }

  // The welcome email (Dec 1 2026): brand-new subscribers only, off
  // unless WELCOME_EMAIL is "on". Never blocks or changes the response.
  // It welcomes a reader to Nerra Daily, so never one who left it off.
  if (result.alreadySubscribed !== true && !rules?.onCreate) {
    const welcome = sendWelcomeEmail(env, deps, new URL(request.url).host, email).catch((e) => {
      console.warn("subscribe: welcome email failed", (e as Error).message);
      return "error" as WelcomeOutcome;
    });
    if (ctx) {
      ctx.waitUntil(welcome);
    } else {
      void welcome;
    }
  }

  const token = await signJwt(
    {
      sub: email,
      scope: "gallery-subscriber",
      ttlSeconds: SUBSCRIBER_TTL_SECONDS,
    },
    env.JWT_SECRET,
  );

  return jsonResponse(
    request,
    200,
    { ok: true, alreadySubscribed: result.alreadySubscribed, ...(standing ? { standing } : {}) },
    { "Set-Cookie": cookieFor(token, SUBSCRIBER_TTL_SECONDS) },
  );
}


// ---------------------------------------------------------------------------
// GET /api/subscribe-counts — durable Soft Personal / funnel counters
// ---------------------------------------------------------------------------
//
// Query: ?list=personal-interest&days=28
// Auth:  header `x-counts-key` must match secret COUNTS_KEY (constant-time).
// Body:  { list, days: [{ date, count }], total } — integers only, no PII.
// Cache: no-store. CORS: same allow-list as every other endpoint (no *).

const SUB_COUNT_KEY_PREFIX = "subs:";
const DEFAULT_COUNT_DAYS = 28;
const MAX_COUNT_DAYS = 90;

/** UTC calendar day `YYYY-MM-DD`. */
export function utcDateString(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10);
}

/** KV key for a list's daily counter. List is already allow-listed. */
export function subCountKey(list: string, day: string): string {
  return `${SUB_COUNT_KEY_PREFIX}${list}:${day}`;
}

/**
 * Read-modify-write increment. Not atomic under concurrent writers —
 * acceptable at Soft Personal volume (tens/day, not thousands).
 */
export async function incrementSubCount(
  kv: KVNamespace,
  list: string,
  day: string,
): Promise<void> {
  const key = subCountKey(list, day);
  const raw = await kv.get(key);
  const prev = raw ? parseInt(raw, 10) : 0;
  const next = Number.isFinite(prev) && prev >= 0 ? prev + 1 : 1;
  await kv.put(key, String(next));
}

/** Constant-time string compare (same shape as personal.ts bearerEquals). */
export function countsKeyEquals(a: string, b: string): boolean {
  const enc = new TextEncoder();
  const aa = enc.encode(a);
  const bb = enc.encode(b);
  if (aa.length !== bb.length) return false;
  let diff = 0;
  for (let i = 0; i < aa.length; i++) diff |= aa[i] ^ bb[i];
  return diff === 0;
}

export async function handleSubscribeCounts(
  request: Request,
  env: Env,
): Promise<Response> {
  const provided = request.headers.get("x-counts-key") ?? "";
  const expected = env.COUNTS_KEY ?? "";
  if (!expected || !countsKeyEquals(provided, expected)) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" }, {
      "Cache-Control": "no-store",
    });
  }

  const url = new URL(request.url);
  const listRaw = url.searchParams.get("list") ?? "";
  if (
    !listRaw
    || !Object.prototype.hasOwnProperty.call(SUBSCRIBE_LISTS, listRaw)
  ) {
    return jsonResponse(request, 400, { ok: false, error: "invalid list" }, {
      "Cache-Control": "no-store",
    });
  }

  let days = DEFAULT_COUNT_DAYS;
  const daysRaw = url.searchParams.get("days");
  if (daysRaw !== null && daysRaw !== "") {
    const n = parseInt(daysRaw, 10);
    if (!Number.isFinite(n) || n < 1) {
      return jsonResponse(request, 400, { ok: false, error: "invalid days" }, {
        "Cache-Control": "no-store",
      });
    }
    days = Math.min(n, MAX_COUNT_DAYS);
  }

  // Same namespace the counters are written to (countsKv). With none bound
  // there is no count to report, and a row of zeros would read as "nobody".
  const kv = countsKv(env);
  if (!kv) {
    return jsonResponse(request, 503, { ok: false, error: "not configured" }, {
      "Cache-Control": "no-store",
    });
  }

  const dayList: { date: string; count: number }[] = [];
  let total = 0;
  const today = new Date();
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(Date.UTC(
      today.getUTCFullYear(),
      today.getUTCMonth(),
      today.getUTCDate() - i,
    ));
    const date = utcDateString(d);
    let count = 0;
    const raw = await kv.get(subCountKey(listRaw, date));
    if (raw) {
      const n = parseInt(raw, 10);
      count = Number.isFinite(n) && n >= 0 ? n : 0;
    }
    dayList.push({ date, count });
    total += count;
  }

  // Explicit Cache-Control even though jsonResponse already sets no-store.
  return jsonResponse(
    request,
    200,
    { list: listRaw, days: dayList, total },
    { "Cache-Control": "no-store" },
  );
}


export async function handleLogin(
  request: Request,
  env: Env,
  deps: HandlerDeps,
): Promise<Response> {
  const url = new URL(request.url);
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";

  const rate = await checkRateLimit(env, "login", ip);
  if (!rate.allowed) {
    return jsonResponse(
      request,
      429,
      { ok: false, error: "rate limited", retryAfter: rate.retryAfter },
      { "Retry-After": String(rate.retryAfter || 600) }
    );
  }

  let asked: unknown = url.searchParams.get("email");
  if (request.method === "POST") {
    const notJson = requireJsonBody(request);
    if (notJson) return notJson;
    try {
      asked = ((await request.json()) as any)?.email;
    } catch {
      asked = null;
    }
  }
  const email = normaliseEmail(asked);
  if (!email) {
    return jsonResponse(request, 400, { ok: false, error: "invalid email" });
  }

  // Dec 28 2026: App Review's address has a fixed code and no mailbox.
  if (isReviewAddress(env, email)) return jsonResponse(request, 200, { ok: true });

  // Always-200 contract: don't disclose whether the address is in
  // the list. Internal failures still 200 — the operator can spot
  // them in Worker logs / Resend dashboard.
  // Dec 1 2026: at most LOGIN_SENDS_PER_EMAIL_HOUR requests per address
  // an hour, counted whether or not it is on the list (so the cap says
  // nothing about membership); past it the answer is still 200.
  const sendKey = `rl:login-email:${email}`;
  const sends = await emailCount(env, sendKey);
  if (sends >= LOGIN_SENDS_PER_EMAIL_HOUR) {
    console.warn("login: per-address send limit reached");
    return jsonResponse(request, 200, { ok: true });
  }
  await bumpEmailCount(env, sendKey, sends);
  try {
    const check = await deps.buttondown.isSubscribed(
      env.BUTTONDOWN_API_KEY,
      email,
    );
    await noteAnswer(env, "email_list", check);
    // Oct 28 2026: a member who paid straight from the join page has a
    // KV member record and may never have been on the Buttondown list —
    // they were told "check your inbox" and nothing came. Either source
    // of truth is enough to send the link.
    const isMember = env.RATE_LIMIT_KV
      ? Boolean(await env.RATE_LIMIT_KV.get(`member:${email}`))
      : false;
    if ((check.ok && check.exists) || isMember) {
      const token = await signJwt(
        { sub: email, scope: "magic-login", ttlSeconds: MAGIC_TTL_SECONDS },
        env.JWT_SECRET,
      );
      const magicUrl = `https://${url.host}/api/magic?token=${encodeURIComponent(token)}`;
      // Oct 29 2026: a one-time code beside the link, for the installed
      // app (it keeps its own cookies, and an emailed link opens in the
      // browser). Stored hashed, for the link's lifetime, a few tries.
      const code = env.RATE_LIMIT_KV ? await issueLoginCode(env, email) : undefined;
      const mail = buildMagicLinkEmail({
        magicUrl,
        ttlMinutes: MAGIC_TTL_MINUTES,
        code,
      });
      const send = await deps.resend.sendEmail(
        env.RESEND_API_KEY,
        env.RESEND_FROM_EMAIL,
        { to: email, subject: mail.subject, html: mail.html, text: mail.text },
      );
      await noteAnswer(env, "sign_in_email", send);
      if (!send.ok) {
        console.warn("login: resend failure", send.error, send.status);
      }
    } else if (!check.ok) {
      console.warn("login: buttondown lookup failure", check.error, check.status);
    }
  } catch (e) {
    console.warn("login: unexpected error", (e as Error).message);
  }

  return jsonResponse(request, 200, { ok: true });
}


// ---------------------------------------------------------------------------
// POST /api/login-code  {email, code}
//
// Oct 29 2026: the code from the sign-in email, typed into the installed
// app. Six digits, one per sign-in email, kept hashed in KV for the
// magic link's lifetime, LOGIN_CODE_TRIES wrong guesses and it is gone.
// A right code sets the same verified cookie the magic link sets.
// ---------------------------------------------------------------------------

export const LOGIN_CODE_TRIES = 5;
const LOGIN_CODE_PREFIX = "login-code:";

async function sha256Hex(text: string): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function issueLoginCode(env: Env, email: string): Promise<string> {
  const n = crypto.getRandomValues(new Uint32Array(1))[0] % 1_000_000;
  const code = String(n).padStart(6, "0");
  const hash = await sha256Hex(`${env.JWT_SECRET}:${email}:${code}`);
  await env.RATE_LIMIT_KV!.put(LOGIN_CODE_PREFIX + email,
    JSON.stringify({ hash, tries: 0 }), { expirationTtl: MAGIC_TTL_SECONDS });
  return code;
}

/** Dec 28 2026: App Review's fixed code in the shape of an emailed one, or
 *  null for every other address (review_sign_in.ts). It is never used up. */
async function reviewCodeRecord(env: Env, email: string): Promise<string | null> {
  const review = reviewSignIn(env);
  if (review?.email !== email) return null;
  const hash = await sha256Hex(`${env.JWT_SECRET}:${email}:${review.code}`);
  return JSON.stringify({ hash, tries: 0 });
}

export async function handleLoginCode(
  request: Request,
  env: Env,
  _deps: HandlerDeps,
): Promise<Response> {
  if (!env.RATE_LIMIT_KV) {
    return jsonResponse(request, 503, { ok: false, error: "not configured" });
  }
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";
  const rate = await checkRateLimit(env, "login-code", ip);
  if (!rate.allowed) {
    return jsonResponse(request, 429, { ok: false, error: "rate limited", retryAfter: rate.retryAfter },
      { "Retry-After": String(rate.retryAfter || 600) });
  }
  const notJson = requireJsonBody(request);
  if (notJson) return notJson;
  let body: any;
  try { body = await request.json(); } catch { body = null; }
  const email = normaliseEmail(body?.email);
  const code = String(body?.code ?? "").replace(/\D/g, "");
  if (!email || code.length !== 6) {
    return jsonResponse(request, 400, { ok: false, error: "email and six-digit code required" });
  }
  // Dec 1 2026: wrong codes are also counted per address across reissued
  // codes, so a fresh email does not hand out five more guesses for ever.
  const failKey = `rl:login-code-fail:${email}`;
  const failures = await emailCount(env, failKey);
  if (failures >= LOGIN_CODE_FAILURES_PER_EMAIL_HOUR) {
    return jsonResponse(request, 429, { ok: false, error: "too many wrong codes; try again in an hour",
      retryAfter: EMAIL_LIMIT_TTL_SECONDS }, { "Retry-After": String(EMAIL_LIMIT_TTL_SECONDS) });
  }
  const key = LOGIN_CODE_PREFIX + email;
  const raw = (body?.client === "app" ? await reviewCodeRecord(env, email) : null)
    ?? await env.RATE_LIMIT_KV.get(key);
  let rec: { hash: string; tries: number } | null = null;
  try { rec = raw ? JSON.parse(raw) : null; } catch { rec = null; }
  if (!rec) {
    return jsonResponse(request, 401, { ok: false, error: "code expired; request a new email" });
  }
  const hash = await sha256Hex(`${env.JWT_SECRET}:${email}:${code}`);
  if (hash !== rec.hash) {
    await bumpEmailCount(env, failKey, failures);
    const tries = (rec.tries || 0) + 1;
    if (tries >= LOGIN_CODE_TRIES) {
      await env.RATE_LIMIT_KV.delete(key);
    } else {
      await env.RATE_LIMIT_KV.put(key, JSON.stringify({ hash: rec.hash, tries }),
        { expirationTtl: MAGIC_TTL_SECONDS });
    }
    return jsonResponse(request, 401, { ok: false, error: "wrong code",
      tries_left: Math.max(0, LOGIN_CODE_TRIES - tries) });
  }
  await env.RATE_LIMIT_KV.delete(key);
  if (await isEmailRevoked(env, email)) {
    return jsonResponse(request, 403, { ok: false, error: "revoked" });
  }
  const cookieToken = await signJwt(
    { sub: email, scope: "gallery-subscriber", v: 1, ttlSeconds: SUBSCRIBER_TTL_SECONDS },
    env.JWT_SECRET,
  );
  // Dec 20 2026: the native app cannot read an HttpOnly cookie, so it asks
  // for the same session JWT in the body and keeps it in the Keychain
  // (sent back as `Authorization: Bearer`, personal.ts sessionFromCookie).
  // Only this route hands it out: it is reached only with the emailed code.
  const forApp = body?.client === "app";
  return jsonResponse(request, 200,
    forApp ? { ok: true, token: cookieToken, expires_in: SUBSCRIBER_TTL_SECONDS } : { ok: true },
    { "Set-Cookie": cookieFor(cookieToken, SUBSCRIBER_TTL_SECONDS), "Cache-Control": "no-store" });
}

export async function handleMagic(
  request: Request,
  env: Env,
  _deps: HandlerDeps,
): Promise<Response> {
  const url = new URL(request.url);
  const token = url.searchParams.get("token") ?? "";
  const verify = await verifyJwt(token, env.JWT_SECRET, {
    expectedScope: "magic-login",
  });
  if (!verify.ok || !verify.claims) {
    return new Response(null, {
      status: 302,
      headers: { Location: REDIRECT_EXPIRED_MAGIC, "Cache-Control": "no-store" },
    });
  }

  // Item 3: block magic login for revoked emails (prevents fresh long-lived cookie)
  const magicEmail = (verify.claims.sub || "").toLowerCase();
  if (magicEmail && await isEmailRevoked(env, magicEmail)) {
    return new Response(
      "This subscription has been revoked. Please contact support if you believe this is an error.",
      { status: 403, headers: { "Content-Type": "text/plain; charset=utf-8" } },
    );
  }

  const cookieToken = await signJwt(
    {
      sub: verify.claims.sub,
      scope: "gallery-subscriber",
      // The link reached this inbox: a verified session (jwt.ts `v`).
      v: 1,
      ttlSeconds: SUBSCRIBER_TTL_SECONDS,
    },
    env.JWT_SECRET,
  );
  const after = url.searchParams.get("next") ?? "";
  return new Response(null, {
    status: 302,
    headers: {
      Location: REDIRECT_AFTER_MAGIC + (AFTER_MAGIC_RE.test(after) ? after : ""),
      "Set-Cookie": cookieFor(cookieToken, SUBSCRIBER_TTL_SECONDS),
      "Cache-Control": "no-store",
    },
  });
}


export async function handleDownload(
  request: Request,
  env: Env,
  _deps: HandlerDeps,
): Promise<Response> {
  const url = new URL(request.url);
  const key = url.searchParams.get("key") ?? "";
  if (!isSafeKey(key)) {
    return jsonResponse(request, 400, { ok: false, error: "invalid key" });
  }
  const cookieToken = readCookie(request.headers.get("Cookie"), COOKIE_NAME);
  if (!cookieToken) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }
  const verify = await verifyJwt(cookieToken, env.JWT_SECRET, {
    expectedScope: "gallery-subscriber",
  });
  if (!verify.ok) {
    return jsonResponse(request, 401, { ok: false, error: "auth required" });
  }

  // Item 3: per-email revocation check (after JWT, before streaming bytes)
  const claimsEmail = (verify.claims?.sub || "").toLowerCase();
  if (claimsEmail && await isEmailRevoked(env, claimsEmail)) {
    return jsonResponse(request, 403, { ok: false, error: "subscription revoked" });
  }

  const object = await env.GALLERY_BUCKET.get(key);
  if (!object) {
    return jsonResponse(request, 404, { ok: false, error: "not found" });
  }
  const headers = new Headers(corsHeaders(request));
  object.writeHttpMetadata(headers);
  headers.set("etag", object.httpEtag);
  // Force a download dialog rather than inline display; the
  // filename strips the bucket path prefix so the browser saves
  // the image as "<image_id>.jpeg" not the full key.
  const filename = key.split("/").pop() ?? "image";
  headers.set(
    "Content-Disposition",
    `attachment; filename="${filename}"`,
  );
  headers.set("Cache-Control", "private, max-age=60");
  return new Response(object.body, { status: 200, headers });
}


// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

export function normaliseEmail(raw: unknown): string | null {
  if (typeof raw !== "string") return null;
  const s = raw.trim().toLowerCase();
  if (!EMAIL_RE.test(s)) return null;
  if (s.length > 254) return null;
  return s;
}

export function isSafeKey(key: string): boolean {
  if (!key || key.length > 256) return false;
  if (key.startsWith("/")) return false;
  if (key.includes("..")) return false;
  if (key.includes("//")) return false;
  return KEY_SAFE_RE.test(key);
}

/** POST /api/logout — clear the session cookie. The JWT itself stays
 *  valid until it expires (90 days) but no browser holds it any more;
 *  that's the trade every stateless-cookie site makes, and revocation
 *  exists for the cases that matter (revoke: prefix). */
export function handleLogout(request: Request): Response {
  return jsonResponse(request, 200, { ok: true },
    { "Set-Cookie": cookieFor("", 0) });
}

export function cookieFor(token: string, ttlSeconds: number): string {
  // Domain not set — defaults to the Worker's host. The frontend
  // calls the Worker cross-origin with credentials:'include', so the
  // browser sends the cookie back as long as SameSite=None... but
  // SameSite=None requires Secure (which we have) AND allows the
  // cookie cross-site, which we don't want. Keep SameSite=Lax and
  // route the frontend through fetch(credentials:'include'); the
  // CORS Allow-Credentials header on the response is what lets the
  // browser persist the cookie set by a cross-origin response.
  return [
    `${COOKIE_NAME}=${token}`,
    "Path=/",
    "HttpOnly",
    "Secure",
    "SameSite=Lax",
    `Max-Age=${ttlSeconds}`,
  ].join("; ");
}

function readCookie(header: string | null, name: string): string | null {
  if (!header) return null;
  const parts = header.split(/;\s*/);
  for (const part of parts) {
    const eq = part.indexOf("=");
    if (eq === -1) continue;
    if (part.slice(0, eq) === name) {
      return decodeURIComponent(part.slice(eq + 1));
    }
  }
  return null;
}
