/**
 * Worker env + dependency types.
 *
 * `Env` matches the bindings declared in wrangler.toml. The R2
 * binding is typed via the `@cloudflare/workers-types` global
 * `R2Bucket`. Secrets are plain strings.
 *
 * `HandlerDeps` decouples handlers from the real Buttondown / Resend
 * modules so tests can supply fakes.
 */

export interface Env {
  GALLERY_BUCKET: R2Bucket;
  JWT_SECRET: string;
  BUTTONDOWN_API_KEY: string;
  RESEND_API_KEY: string;
  RESEND_FROM_EMAIL: string;

  // The Nerra Daily welcome email (Dec 1 2026). OFF unless this var is
  // exactly "on" (wrangler.toml [vars] or the dashboard). Sent once per
  // address, only to a brand-new subscriber, and only when RATE_LIMIT_KV
  // is bound (the once-only key lives there). Content is generated:
  // src/welcome-email.generated.ts from engine/nerra_welcome_email.py.
  WELCOME_EMAIL?: string;
  // Optional reply-to for the welcome ("Reply to this email ... I read
  // every reply"); without it replies go to resend.ts REPLY_TO.
  WELCOME_REPLY_TO?: string;

  // KV binding for rate limiting, revocation, AND (Aug 2026) member
  // accounts — one namespace, prefix-separated (rl:/revoke:/member:/
  // feedtok:/sub:, and since Dec 8 2026 the counters landh: (land: before Dec 17, landt: to Dec 23)/landsub:/subs:
  // when SUB_COUNTS is unbound). Every consumer degrades gracefully when
  // absent.
  RATE_LIMIT_KV?: KVNamespace;

  // Soft Personal / funnel daily counters (Oct 2026). Keys:
  // `subs:<list>:<YYYY-MM-DD>` → integer string. No PII. Optional
  // until Patrick provisions the namespace; increments no-op without it.
  SUB_COUNTS?: KVNamespace;
  // Gate for GET /api/subscribe-counts (`x-counts-key` header).
  COUNTS_KEY?: string;

  // --- Nerra Personal (Aug 2026) — all optional until provisioned; the
  // personal endpoints answer 503 "not configured" without them.
  PERSONAL_BUCKET?: R2Bucket;          // bucket: nerra-personal
  BOOKS_BUCKET?: R2Bucket;             // bucket: nerra-books (private masters;
                                       // PNN members download EPUBs through
                                       // /api/books — Sep 2026)
  STRIPE_WEBHOOK_SECRET?: string;      // wrangler secret put
  PERSONAL_ADMIN_TOKEN?: string;       // wrangler secret put (batch builder)
  PERSONAL_DEMAND_TOKEN?: string;      // wrangler secret put (the routes that answer with counts only)
  MEMBER_BOOK_CODE?: string;           // member perks: book discount code

  // --- Billing (Sep 2026). A restricted Stripe key (customer portal
  // sessions: write; subscriptions: write, account deletion cancels one;
  // customers: read) so the account page can open the billing page and a
  // membership can be read back, and the two price ids that map a plan
  // switch to a tier. All optional: without the key /api/account/portal
  // answers 503 and a subscription is known only from its events. The
  // deploy puts the key here when it is missing (Dec 28 2026,
  // scripts/ensure_account_worker.py).
  STRIPE_SECRET_KEY?: string;
  // Nerra's own billing page (bpc_…), made by the same script: our two
  // plans only, and a plan switch that keeps a free trial running. Without
  // it the Stripe account's default page opens.
  STRIPE_PORTAL_CONFIG?: string;
  STRIPE_PRICE_PERSONAL?: string;      // price_… for Personal ($4.99)
  STRIPE_PRICE_PNN?: string;           // price_… for Personal News Network ($8.99)

  // --- On-demand builds (Sep 2026). Fine-grained PAT scoped to the
  // private batch repo (Actions: Read and write) so activation and the
  // account page's "Build my edition now" can dispatch personal-feeds.yml
  // for one subscriber. Optional: without it those answer 503 and the
  // scheduled sweeps remain the only driver.
  GITHUB_DISPATCH_TOKEN?: string;      // the deploy puts it here when missing
  // Dec 20 2026: app notifications (push.ts). All optional: without the key
  // and its id, POST /api/admin/push-send answers 503 and sends nothing.
  APNS_KEY_P8?: string;                // wrangler secret put (the .p8 PEM)
  APNS_KEY_ID?: string;                // wrangler secret put
  APNS_TEAM_ID?: string;               // default GZ9G6943WH
  APNS_BUNDLE_ID?: string;             // default com.planetterrianventures.nerra
  APNS_HOST?: string;                  // api.sandbox.push.apple.com for Xcode debug builds
  // Dec 21 2026: Nerra Personal bought in the app (iap.ts). No secret: Apple's
  // signed data is verified against its own certificate chain. Off unless
  // APPLE_IAP is exactly "on"; every iap route answers 503 before that.
  APPLE_IAP?: string;
  APPLE_IAP_SANDBOX?: string;          // "off" refuses TestFlight / App Review purchases
  APPLE_BUNDLE_ID?: string;            // default com.planetterrianventures.nerra
  // Dec 28 2026: App Review's sign-in in the app (review_sign_in.ts). Off
  // unless both are set.
  APP_REVIEW_EMAIL?: string;           // wrangler secret put
  APP_REVIEW_CODE?: string;            // wrangler secret put
}

/** What a sign-up does to tags beyond the ones it adds (Dec 28 2026). */
export interface TagRules {
  /** Set on a NEW address only: one already on the list keeps its choice. */
  onCreate?: string[];
  /** Taken off an address that is already on the list. */
  drop?: string[];
  /** This sign-up asks for an email, so an address that unsubscribed is
   *  asked to confirm that it wants one again (buttondown.ts askBack). */
  wantsEmail?: boolean;
}

export interface ButtondownClient {
  subscribe(
    apiKey: string,
    email: string,
    // A single tag (the gallery gate) or the resolved list + source tags
    // a funnel landing page sends. See resolveSubscribeTags in handlers.ts.
    tag: string | string[],
    // Optional subscriber metadata (Soft Personal first_name, etc.).
    metadata?: Record<string, string>,
    rules?: TagRules,
  ): Promise<{
    ok: boolean;
    alreadySubscribed: boolean;
    error?: string;
    status?: number;
    /** Redacted upstream body for the Worker log only (see
     *  buttondown.ts SubscribeResult) — never returned to the client. */
    detail?: string;
    /** Why an address on file gets no email (buttondown.ts Standing). */
    standing?: "confirm" | "unconfirmed" | "stopped";
  }>;
  /** Sends the confirmation link again. Optional: only the live client has it. */
  remindToConfirm?(apiKey: string, email: string): Promise<boolean>;
  isSubscribed(
    apiKey: string,
    email: string,
  ): Promise<{
    ok: boolean;
    exists: boolean;
    error?: string;
    status?: number;
  }>;
}

export interface ResendClient {
  sendEmail(
    apiKey: string,
    fromAddress: string,
    params: { to: string; subject: string; html: string; text?: string; replyTo?: string },
  ): Promise<{ ok: boolean; id?: string; error?: string; status?: number }>;
}

export interface HandlerDeps {
  buttondown: ButtondownClient;
  resend: ResendClient;
}
