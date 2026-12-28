/**
 * App Review's own sign-in (Dec 28 2026).
 *
 * The app signs in with a code sent by email, and Apple's reviewer reads no
 * inbox of ours. Apple wants such a code written in the review notes in
 * advance; without it "a call may be required to continue the review",
 * three to five business days later
 * (https://developer.apple.com/help/app-review/before-submitting-for-review/complete-review).
 *
 * So ONE address may sign in with a fixed code, in the app only, while BOTH
 * secrets are set on this Worker:
 *
 *   wrangler secret put APP_REVIEW_EMAIL   # appreview-<random letters>@nerranetwork.com
 *   wrangler secret put APP_REVIEW_CODE    # six random digits
 *
 * Rules that bind:
 *   - Off without both. Deleting either one turns it off again.
 *   - The address must be an "appreview" address at our own domain, so a
 *     mistyped secret can never put a fixed code on a listener's account.
 *   - The limits on wrong codes and the revocation list apply to it as they
 *     do to everybody.
 *   - It needs no mailbox: the sign-in email and the plan's welcome email
 *     are not sent to it.
 *   - Neither value is ever in this repository or in a log line.
 *
 * Guards: test/review_sign_in_2026_12_28.test.ts.
 */

import type { Env } from "./types";

const REVIEW_ADDRESS_RE = /^appreview[a-z0-9._-]*@nerranetwork\.com$/;
const REVIEW_CODE_RE = /^[0-9]{6}$/;

/** The reviewer's address and code, or null while the sign-in is off. */
export function reviewSignIn(env: Env): { email: string; code: string } | null {
  const email = (env.APP_REVIEW_EMAIL ?? "").trim().toLowerCase();
  const code = (env.APP_REVIEW_CODE ?? "").trim();
  return REVIEW_ADDRESS_RE.test(email) && REVIEW_CODE_RE.test(code) ? { email, code } : null;
}

/** Whether a normalised address is the reviewer's, while the sign-in is on. */
export function isReviewAddress(env: Env, email: string): boolean {
  return reviewSignIn(env)?.email === email;
}
