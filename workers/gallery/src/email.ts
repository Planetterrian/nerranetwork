/**
 * The Nerra Daily email's preferences (Nov 1 2026).
 *
 * The network sends ONE email, Nerra Daily (engine/nerra_daily_email.py).
 * Buttondown renders it per subscriber from their TAGS: a show's newsletter
 * tag means "carry this show", `nerra-daily-weekly` means "Sundays only",
 * `nerra-daily-off` means "an account, and no Nerra Daily" (Dec 28 2026: the
 * app asks about the email separately from the account), `personal-paid`
 * hides the Personal pitch from a paying member. This module is the only
 * place the Worker changes those tags after signup:
 *
 *   - saving a lineup on My Nerra adds the new shows to the email and drops
 *     the ones the member removed from the lineup (a show followed from a
 *     show page and never in the lineup is left alone);
 *   - `POST /api/account/email` sets the email's shows and frequency
 *     directly (My Nerra's "Your Nerra Daily email" section), and starts the
 *     email again for a member who had unsubscribed (`subscribe`);
 *   - Stripe activation and cancellation set and clear `personal-paid`.
 *
 * Every Buttondown call is best-effort: a failure is logged and the
 * caller's own result (a saved lineup, an activated membership) stands.
 * Buttondown's PATCH REPLACES the tag array, so every change reads the
 * subscriber first and writes the full new set.
 */

import { findSubscriber, resubscribe, STOPPED_TYPES, subscribe } from "./buttondown";
import type { Env } from "./types";

const BUTTONDOWN_BASE = "https://api.buttondown.email/v1";

export const MEMBER_TAG = "nerra-member";
/** A sign-up on the gallery page. */
export const GALLERY_TAG = "gallery-subscriber";
export const PAID_TAG = "personal-paid";
export const WEEKLY_ONLY_TAG = "nerra-daily-weekly";
/** An account that gets no Nerra Daily: a sign-up in the app that left the
 * email off, or "Never" in the email's settings. The address stays on the
 * list, because the list IS the account; the day's send leaves this tag out
 * (engine.nerra_daily_email.audience_filter). */
export const DAILY_OFF_TAG = "nerra-daily-off";

/** slug -> the show's newsletter tag, for every show a reader can follow in
 * the email: public English shows that are sections of Nerra Daily. MUST
 * mirror engine.nerra_daily_email.email_show_tags() (drift-guarded by
 * tests/test_nerra_daily_email_2026_11_01.py). The members-only desks are
 * not here: the email's archive copy is public. */
export const EMAIL_SHOW_TAGS: Record<string, string> = {
  spacex: "SpaceX Daily",
  tesla: "Tesla Shorts Time",
  planetterrian: "Planetterrian Daily",
  models_agents: "Models & Agents",
  fascinating_frontiers: "Fascinating Frontiers",
  omni_view_world: "Omni View Top World News",
  mag7: "MAG 7 Daily",
  modern_investing: "Modern Investing Techniques",
  longevity: "Longevity Weekly",
  peptides: "Peptides Weekly",
  offshore_north: "Offshore North",
  ai_chips: "AI Chips & Data Centres Daily",
  first_principles: "First Principles Daily",
  unintended_consequences: "Unintended Consequences",
  prediction_markets: "Prediction Markets Daily",
  models_agents_beginners: "Models & Agents for Beginners",
  collingwood: "Collingwood Weekly",
  env_intel: "Environmental Intelligence",
  dp_pod: "DP Pod",
  omni_view: "Omni View",
  vancouver: "Vancouver Daily News",
  age_of_ai: "The Age of AI",
  nerra_voices: "Nerra Voices",
};

const SHOW_TAG_SET = new Set(
  Object.values(EMAIL_SHOW_TAGS).map((t) => t.toLowerCase()),
);

/** Does this tag put a show in Nerra Daily? */
export function isEmailShowTag(tag: string): boolean {
  return SHOW_TAG_SET.has(tag.toLowerCase());
}

/** How often Nerra Daily comes: every morning, Sundays only, or never. */
export type EmailFrequency = "daily" | "weekly" | "off";

export function isEmailFrequency(value: unknown): value is EmailFrequency {
  return value === "daily" || value === "weekly" || value === "off";
}

export interface EmailChange {
  /** Shows (slugs) to carry from now on. `undefined` = leave as is. */
  shows?: string[];
  /** Slugs to add (lineup save). */
  addShows?: string[];
  /** Slugs to drop (lineup save: removed from the lineup). */
  dropShows?: string[];
  /** "daily" | "weekly" | "off". `undefined` = leave as is. */
  frequency?: EmailFrequency;
  /** Set or clear `personal-paid`. `undefined` = leave as is. */
  paid?: boolean;
  /** Start the email for an address that gets none: it had unsubscribed, or
   *  was never on the list. Only ever a signed-in member's own request. */
  subscribe?: boolean;
}

/** The tag array after `change`, from the subscriber's current `existing`
 * tags. Pure (unit-tested): tags this module does not own are never
 * touched, and the result keeps the existing order with additions last. */
export function nextTags(existing: string[], change: EmailChange): string[] {
  const lower = (t: string) => t.toLowerCase();
  let tags = existing.filter((t) => typeof t === "string" && t);
  const tagFor = (slug: string) => EMAIL_SHOW_TAGS[slug];
  const add = (t: string) => {
    if (!tags.some((x) => lower(x) === lower(t))) tags.push(t);
  };
  const drop = (t: string) => {
    tags = tags.filter((x) => lower(x) !== lower(t));
  };
  if (change.shows !== undefined) {
    const want = new Set(
      change.shows.map(tagFor).filter((t): t is string => !!t).map(lower),
    );
    tags = tags.filter((t) => !SHOW_TAG_SET.has(lower(t)) || want.has(lower(t)));
    for (const slug of change.shows) {
      const t = tagFor(slug);
      if (t) add(t);
    }
  }
  for (const slug of change.dropShows ?? []) {
    const t = tagFor(slug);
    if (t) drop(t);
  }
  for (const slug of change.addShows ?? []) {
    const t = tagFor(slug);
    if (t) add(t);
  }
  if (change.frequency !== undefined) {
    // One of the two at most: each choice replaces the one before it.
    for (const [tag, on] of [
      [WEEKLY_ONLY_TAG, change.frequency === "weekly"],
      [DAILY_OFF_TAG, change.frequency === "off"],
    ] as const) {
      if (on) add(tag);
      else drop(tag);
    }
    // Asking for the email puts an address where the email goes.
    if (change.frequency !== "off") add(MEMBER_TAG);
  }
  if (change.paid === true) add(PAID_TAG);
  if (change.paid === false) drop(PAID_TAG);
  return tags;
}

/** What My Nerra shows: the email's shows and frequency, from the tags.
 * Nerra Daily goes to the free account, a gallery sign-up or a followed show
 * (engine.nerra_daily_email.audience_filter); an address with none of those,
 * a Personal interest sign-up say, gets no email and reads "off". */
export function emailStateFromTags(tags: string[], subscribed: boolean) {
  const have = new Set(tags.map((t) => t.toLowerCase()));
  const shows = Object.entries(EMAIL_SHOW_TAGS)
    .filter(([, tag]) => have.has(tag.toLowerCase()))
    .map(([slug]) => slug);
  const reached = have.has(MEMBER_TAG) || have.has(GALLERY_TAG) || shows.length > 0;
  const frequency: EmailFrequency = !reached || have.has(DAILY_OFF_TAG) ? "off"
    : have.has(WEEKLY_ONLY_TAG) ? "weekly" : "daily";
  return { subscribed, frequency, shows };
}

/** Apply `change` to the subscriber. Returns their new tags, or null when the
 * address is not on the list or Buttondown could not be reached. */
export async function applyEmailChange(
  env: Env,
  email: string,
  change: EmailChange,
): Promise<string[] | null> {
  const apiKey = env.BUTTONDOWN_API_KEY;
  if (!apiKey || !email) return null;
  try {
    const sub = await findSubscriber(apiKey, email);
    if (!sub) {
      if (!change.subscribe) return null;
      const first = nextTags([MEMBER_TAG], change);
      return (await subscribe(apiKey, email, first)).ok ? first : null;
    }
    if (change.subscribe) await resubscribe(apiKey, sub);
    const next = nextTags(sub.tags, change);
    const same = next.length === sub.tags.length &&
      next.every((t, i) => t === sub.tags[i]);
    if (same) return next;
    const patch = await fetch(`${BUTTONDOWN_BASE}/subscribers/${encodeURIComponent(sub.id)}`, {
      method: "PATCH",
      headers: {
        Authorization: `Token ${apiKey}`,
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({ tags: next }),
    });
    if (!patch.ok) {
      console.warn("email: tag update refused", patch.status);
      return null;
    }
    return next;
  } catch (e) {
    console.warn("email: tag update skipped:", (e as Error).message);
    return null;
  }
}

/** The email state for My Nerra, or null when Buttondown cannot be read.
 *  `stopped`: email to this address bounced or was blocked, and nothing the
 *  member can choose here starts it again. */
export async function readEmailState(env: Env, email: string) {
  const apiKey = env.BUTTONDOWN_API_KEY;
  if (!apiKey || !email) return null;
  try {
    const sub = await findSubscriber(apiKey, email);
    if (!sub) return emailStateFromTags([], false);
    const subscribed = !sub.type || sub.type === "regular" || sub.type === "premium";
    return {
      ...emailStateFromTags(sub.tags, subscribed),
      ...(STOPPED_TYPES.has(sub.type) ? { stopped: true } : {}),
    };
  } catch (e) {
    console.warn("email: state read skipped:", (e as Error).message);
    return null;
  }
}
