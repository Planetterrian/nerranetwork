/**
 * Entry point for the Nerra Network gallery Worker.
 *
 * Routes:
 *
 *   POST /api/subscribe   - email gate enrolment
 *   GET  /api/subscribe-counts - durable daily subscribe totals (x-counts-key)
 *   POST /api/land        - one beacon per tagged or spoken landing (no PII)
 *   GET  /api/land-counts - landings + new signups by campaign (counts token)
 *   GET|POST /api/login   - request a magic-link email (POST: address in the body)
 *   GET  /api/magic       - consume a magic-link token
 *   POST /api/login-code  - the sign-in email's six-digit code (installed app)
 *   POST /api/logout      - clear the session cookie
 *   GET  /api/books/<vol>/<file> - PNN members' EPUB library (session + tier gated)
 *   POST /api/account/checkout-ref - opaque ref to attach a checkout to this account
 *   POST /api/account/portal       - Stripe customer portal session (switch plan / cancel)
 *   POST /api/account/rebuild      - build / rebuild today's edition now (dispatches the batch repo)
 *   GET|POST /api/account/email    - the Nerra Daily email's shows and frequency (Buttondown tags)
 *   GET  /api/download    - stream a private R2 object
 *   GET  /api/podcasts/search|top, POST /api/podcasts/resolve - other podcasts for Nerra Personal
 *   POST /api/account/ai-consent - may xAI's model read this member's details (Dec 20 2026)
 *   POST /api/account/delete - delete the account (iPhone/iPad app and site, Dec 20 2026)
 *   POST /api/app/push    - register an app device for notifications
 *   POST /api/admin/push-send - send an app notification to a topic (admin token)
 *   POST /api/app/play    - count an app play start or finish (no ids)
 *   GET  /api/app/play-counts - those counts (x-counts-key)
 *   GET  /api/admin/push-targets - devices for a notification topic (admin token)
 *   POST /api/app/iap/token, POST /api/app/iap - Nerra Personal bought in the app (iap.ts, Dec 21 2026)
 *   POST /api/apple/notifications - App Store Server Notifications V2 (Apple-signed)
 *   GET  /api/health      - liveness ping (no auth)
 *
 * Everything else falls through to 404.
 */

import * as buttondown from "./buttondown";
import { corsHeaders, handlePreflight, jsonResponse } from "./cors";
import {
  handleDownload,
  handleLogout,
  handleLogin,
  handleMagic,
  handleLoginCode,
  handleSubscribe,
  handleSubscribeCounts,
} from "./handlers";
import {
  handleAccount,
  handleBookDownload,
  handleEmailPrefs,
  handleEmailSync,
  handleCheckoutRef,
  handlePortal,
  handleAdminSpecs,
  handleShowDemand,
  handleFeedHealth,
  handlePersonalFeed,
  handlePreferences,
  handleStoryVote,
  handleAiConsent,
  handleSilentMembers,
  handleWeeklySpecs,
  handleRebuild,
  handleReconcileBilling,
  handleStripeWebhook,
  sessionFromCookie,
} from "./personal";
import * as resend from "./resend";
import { handleRetiredMarkets, handleStockNews } from "./stocknews";
import {
  handlePodcastResolve,
  handlePodcastSearch,
  handlePodcastTop,
} from "./podcasts";
import { handleLanding, handleLandingCounts } from "./landings";
import {
  handleAccountDelete,
  handlePlay,
  handlePlayCounts,
  handlePushRegister,
  handlePushTargets,
} from "./app";
import { handlePushSend } from "./push";
import { handleAppleNotification, handleIap, handleIapToken } from "./iap";
import type { Env, HandlerDeps } from "./types";

const DEPS: HandlerDeps = { buttondown, resend };

async function signedIn(request: Request, env: Env): Promise<boolean> {
  return (await sessionFromCookie(request, env)) !== null;
}

// /api/feed/<token>/<file> — the one wildcard route (private feeds).
const FEED_PATH_RE = /^\/api\/feed\/([a-f0-9]{16,64})\/([A-Za-z0-9_.-]+)$/;
const BOOK_PATH_RE = /^\/api\/books\/([^/]+)\/([^/]+)$/;


export default {
  async fetch(
    request: Request,
    env: Env,
    ctx: ExecutionContext,
  ): Promise<Response> {
    if (request.method === "OPTIONS") {
      return handlePreflight(request);
    }
    const url = new URL(request.url);
    const route = `${request.method} ${url.pathname}`;
    try {
      // HEAD too (Oct 28 2026): podcast apps check an enclosure with HEAD
      // before streaming it, and Apple validates a feed's audio that way.
      const feedMatch = (request.method === "GET" || request.method === "HEAD")
        ? url.pathname.match(FEED_PATH_RE)
        : null;
      if (feedMatch) {
        return await handlePersonalFeed(
          request, env, feedMatch[1], feedMatch[2]);
      }
      const bookMatch = request.method === "GET"
        ? url.pathname.match(BOOK_PATH_RE)
        : null;
      if (bookMatch) {
        return await handleBookDownload(
          request, env, bookMatch[1], bookMatch[2]);
      }
      switch (route) {
        case "POST /api/subscribe":
          return await handleSubscribe(request, env, DEPS, ctx);
        case "GET /api/subscribe-counts":
          return await handleSubscribeCounts(request, env);
        case "POST /api/land":
          return await handleLanding(request, env, ctx);
        case "GET /api/land-counts":
          return await handleLandingCounts(request, env);
        case "GET /api/login":
        case "POST /api/login":
          return await handleLogin(request, env, DEPS);
        case "GET /api/magic":
          return await handleMagic(request, env, DEPS);
        case "POST /api/login-code":
          // Oct 29 2026: the sign-in email's code, for the installed app.
          return await handleLoginCode(request, env, DEPS);
        case "POST /api/logout":
          return handleLogout(request);
        case "GET /api/download":
          return await handleDownload(request, env, DEPS);
        case "GET /api/account":
          return await handleAccount(request, env);
        case "POST /api/account/preferences":
          return await handlePreferences(request, env);
        case "POST /api/account/story-vote":
          // Dec 15 2026: more/less like this on My Nerra's story cards.
          return await handleStoryVote(request, env);
        case "POST /api/account/ai-consent":
          // Dec 20 2026: the app's AI-data permission (guideline 5.1.2(i)).
          return await handleAiConsent(request, env);
        case "POST /api/account/checkout-ref":
          return await handleCheckoutRef(request, env);
        case "POST /api/account/portal":
          return await handlePortal(request, env);
        case "POST /api/account/rebuild":
          return await handleRebuild(request, env);
        case "GET /api/account/email":
        case "POST /api/account/email":
          return await handleEmailPrefs(request, env);
        case "POST /api/stripe/webhook":
          return await handleStripeWebhook(request, env, DEPS);
        case "GET /api/admin/personal-specs":
          return await handleAdminSpecs(request, env);
        case "POST /api/admin/sync-email-tags":
          return await handleEmailSync(request, env);
        case "POST /api/admin/reconcile-billing":
          // Dec 28 2026: every membership against Stripe, nightly.
          return await handleReconcileBilling(request, env, DEPS);
        case "GET /api/admin/show-demand":
          return await handleShowDemand(request, env);
        case "GET /api/admin/personal-feed-health":
          return await handleFeedHealth(request, env);
        case "GET /api/admin/weekly-specs":
          // Dec 15 2026: the free accounts' Sunday edition.
          return await handleWeeklySpecs(request, env);
        case "GET /api/admin/personal-silent":
          // Dec 15 2026: who to write to when an edition goes unplayed.
          return await handleSilentMembers(request, env);
        case "GET /api/markets":
          // Dec 25 2026: no licence for prices, so no quote is served. The
          // route still answers for pages and app builds that ask it.
          return handleRetiredMarkets(request);
        case "GET /api/account/stock-news":
          return await handleStockNews(request, env);
        // Dec 15 2026: other podcasts in Nerra Personal (podcasts.ts).
        case "GET /api/podcasts/search":
          return await handlePodcastSearch(request, env, signedIn);
        case "GET /api/podcasts/top":
          return await handlePodcastTop(request, env);
        case "POST /api/podcasts/resolve":
          return await handlePodcastResolve(request, env, signedIn);
        // Dec 20 2026: the iPhone and iPad app (app.ts).
        case "POST /api/account/delete":
          return await handleAccountDelete(request, env);
        case "POST /api/app/push":
          return await handlePushRegister(request, env);
        case "POST /api/app/play":
          return await handlePlay(request, env, ctx);
        case "GET /api/app/play-counts":
          return await handlePlayCounts(request, env);
        case "GET /api/admin/push-targets":
          return await handlePushTargets(request, env);
        case "POST /api/admin/push-send":
          // Dec 20 2026: app notifications; 503 until the APNs key is set.
          return await handlePushSend(request, env);
        // Dec 21 2026: memberships bought in the app; 503 until APPLE_IAP is on.
        case "POST /api/app/iap/token":
          return await handleIapToken(request, env);
        case "POST /api/app/iap":
          return await handleIap(request, env, { mail: DEPS });
        case "POST /api/apple/notifications":
          return await handleAppleNotification(request, env, { mail: DEPS });
        case "GET /api/health":
          return jsonResponse(request, 200, { ok: true });
        default:
          return jsonResponse(request, 404, { ok: false, error: "not found" });
      }
    } catch (e) {
      console.error("unhandled error", route, (e as Error).message);
      return jsonResponse(request, 500, {
        ok: false,
        error: "internal error",
      });
    }
  },
};
