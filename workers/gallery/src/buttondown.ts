/**
 * Buttondown API client (the subset the gallery Worker needs).
 *
 * Buttondown's API base is https://api.buttondown.email/v1/. Auth is
 * a bearer token in the `Authorization` header (the same key used by
 * the Python newsletter pipeline lives in the `BUTTONDOWN_API_KEY`
 * Worker secret — no new key needs to be provisioned).
 *
 * The operations:
 *
 *   subscribe({email, tag})  - POST /subscribers
 *                              Idempotent on the API side: a duplicate
 *                              email returns a 4xx with a recognisable
 *                              body ("already subscribed"). We treat
 *                              that as success.
 *
 *   isSubscribed(email)      - GET /subscribers/{email}
 *                              Used by the magic-link login endpoint
 *                              to confirm the visitor exists before
 *                              we mail them anything.
 *
 * Dec 28 2026: every lookup asked for `/subscribers?email=`, which is not a
 * filter Buttondown has. It ignores it and lists everybody, blocked addresses
 * first, so a second sign-up put its tags on a stranger, and an address past
 * the first page could not have signed in. `lookUp` is the one lookup now.
 *
 * Failures are surfaced as `BUTTONDOWN_DOWN` / `BUTTONDOWN_HTTP_<code>`
 * error codes so the handler can map them to user-facing 502s without
 * leaking the upstream error body.
 */

import type { TagRules } from "./types";

const BUTTONDOWN_BASE = "https://api.buttondown.email/v1";


export interface SubscribeResult {
  ok: boolean;
  alreadySubscribed: boolean;
  error?: string;
  status?: number;
  /** Redacted upstream body, for the Worker log only — never returned
   *  to the client. Without it a Buttondown 400 is unreadable: the code
   *  alone cannot tell "duplicate" from "tag rejected" from "plan
   *  limit", which cost an afternoon on 2026-08-26 when signup broke
   *  and the log said only BUTTONDOWN_HTTP_400. */
  detail?: string;
  /** On an already-subscribed address: the tags this request ADDED, or
   *  `null` when the merge could not be attempted. `[]` means the
   *  subscriber already carried every tag we would have set. */
  tagsMerged?: string[] | null;
  /** On an address that is on file and gets no email, when this sign-up asks
   *  for one (`rules.wantsEmail`). Absent = it will be sent the email. */
  standing?: Standing;
}

/** Why an address on file gets no email.
 *  - "confirm": it had unsubscribed. Buttondown has just emailed it a link,
 *    and it is back on the list once that is opened.
 *  - "unconfirmed": it was sent such a link before and never opened it.
 *  - "stopped": email to it bounced, or it is blocked. Nothing here can
 *    put it back. */
export type Standing = "confirm" | "unconfirmed" | "stopped";

/** One person on the list, as Buttondown has them. */
export interface Subscriber {
  id: string;
  tags: string[];
  /** "regular", "unsubscribed", "undeliverable"… "" when it was not given. */
  type: string;
}

/** Buttondown's types that no email goes to and no sign-up can change. */
export const STOPPED_TYPES = new Set(["blocked", "complained", "removed", "undeliverable"]);

const jsonHeaders = (apiKey: string) => ({
  Authorization: `Token ${apiKey}`,
  "Content-Type": "application/json",
  Accept: "application/json",
});


/** Strip anything email-shaped before an upstream body reaches a log. */
export function redact(body: string): string {
  return body
    .replace(/[\w.+-]+@[\w-]+\.[\w.-]+/g, "<email>")
    .slice(0, 300);
}

export async function subscribe(
  apiKey: string,
  email: string,
  tag: string | string[],
  metadata?: Record<string, string>,
  rules: TagRules = {},
): Promise<SubscribeResult> {
  if (!apiKey) return { ok: false, alreadySubscribed: false, error: "no api key" };
  // July 2026: accepts multiple tags so one signup can carry both the
  // list it joined AND the surface that sent it (`src-youtube-ru`), which
  // is what makes a capture attributable in api/funnel.json. A bare
  // string keeps every existing caller working unchanged.
  const tags = (Array.isArray(tag) ? tag : [tag]).filter(
    (t) => typeof t === "string" && t.trim().length > 0,
  );
  // Optional subscriber metadata (Sep 2026 Soft Personal first_name).
  // Only string values, capped keys — never pass through client objects.
  const meta: Record<string, string> = {};
  if (metadata && typeof metadata === "object") {
    for (const [k, v] of Object.entries(metadata).slice(0, 8)) {
      if (typeof k === "string" && typeof v === "string" && k && v) {
        meta[k.slice(0, 40)] = v.slice(0, 80);
      }
    }
  }
  const payload: Record<string, unknown> = {
    email_address: email,
    tags: [...tags, ...(rules.onCreate ?? [])],
    type: "regular",
  };
  if (Object.keys(meta).length > 0) {
    payload.metadata = meta;
  }
  let resp: Response;
  try {
    resp = await fetch(`${BUTTONDOWN_BASE}/subscribers`, {
      method: "POST",
      headers: jsonHeaders(apiKey),
      body: JSON.stringify(payload),
    });
  } catch (e) {
    return {
      ok: false,
      alreadySubscribed: false,
      error: `BUTTONDOWN_DOWN: ${(e as Error).message ?? "fetch failed"}`,
    };
  }

  if (resp.status === 201 || resp.status === 200) {
    return { ok: true, alreadySubscribed: false, status: resp.status };
  }

  // Buttondown answers 400 for an address it already has. A repeat signup is
  // not a failure: treat it as success, flagged so the caller can log it as
  // an idempotent re-subscribe. The address is looked up rather than read off
  // the body's words, which differ for one that unsubscribed or is blocked.
  const body = await safeText(resp);
  if (resp.status === 400) {
    const found = await lookUp(apiKey, email);
    const sub = found.ok ? found.sub : null;
    if (sub || /already|exists|present/i.test(body)) {
      return { status: resp.status, ...(await onFile(apiKey, sub, tags, rules)) };
    }
  }

  return {
    ok: false,
    alreadySubscribed: false,
    status: resp.status,
    error: `BUTTONDOWN_HTTP_${resp.status}`,
    detail: redact(body),
  };
}


/** A sign-up for an address already on the list (`null` = its record could
 *  not be read).
 *
 * Tags were applied on CREATE only until Sep 2026, so an address already in
 * Buttondown when the tagged path shipped could never acquire `nerra-member`,
 * a show tag, or a `src-*` source however many times they resubmitted the
 * form, which is why all five subscribers read untagged and
 * `capture.by_source` was empty. */
async function onFile(
  apiKey: string,
  sub: Subscriber | null,
  tags: string[],
  rules: TagRules,
): Promise<SubscribeResult> {
  const tagsMerged = sub ? await mergeTags(apiKey, sub, tags, rules.drop) : null;
  const existing = { alreadySubscribed: true, tagsMerged };
  if (!sub || !rules.wantsEmail) return { ok: true, ...existing };
  try {
    const standing = await askBack(apiKey, sub);
    return { ok: true, ...existing, ...(standing ? { standing } : {}) };
  } catch (e) {
    // It gets no email and could not be asked back: a failed sign-up.
    return { ok: false, ...existing, error: `BUTTONDOWN_DOWN: ${(e as Error).message}` };
  }
}

export interface IsSubscribedResult {
  ok: boolean;
  exists: boolean;
  error?: string;
  status?: number;
}

export async function isSubscribed(
  apiKey: string,
  email: string,
): Promise<IsSubscribedResult> {
  if (!apiKey) return { ok: false, exists: false, error: "no api key" };
  const found = await lookUp(apiKey, email);
  if (!found.ok) return { ...found, exists: false };
  return { ok: true, exists: found.sub !== null, status: 200 };
}

type LookUp =
  | { ok: true; sub: Subscriber | null }
  | { ok: false; error: string; status?: number };

/** The one person with exactly this address, whatever their standing. */
async function lookUp(apiKey: string, email: string): Promise<LookUp> {
  let resp: Response;
  try {
    resp = await fetch(`${BUTTONDOWN_BASE}/subscribers/${encodeURIComponent(email)}`, {
      method: "GET",
      headers: { Authorization: `Token ${apiKey}`, Accept: "application/json" },
    });
  } catch (e) {
    return { ok: false, error: `BUTTONDOWN_DOWN: ${(e as Error).message ?? "fetch failed"}` };
  }
  if (resp.status === 404) return { ok: true, sub: null };
  if (resp.status !== 200) {
    return { ok: false, status: resp.status, error: `BUTTONDOWN_HTTP_${resp.status}` };
  }
  const row = (await resp.json().catch(() => null)) as any;
  // Never somebody else's record, whatever the answer holds.
  if (String(row?.email_address ?? "").toLowerCase() !== email.toLowerCase()) {
    return { ok: false, status: 200, error: "BUTTONDOWN_BAD_ANSWER" };
  }
  return { ok: true, sub: asSubscriber(row) };
}

function asSubscriber(row: any): Subscriber {
  return {
    id: typeof row?.id === "string" ? row.id : "",
    tags: Array.isArray(row?.tags) ? row.tags.filter((t: unknown) => typeof t === "string") : [],
    type: String(row?.type || row?.subscriber_type || ""),
  };
}

/** `lookUp` for a caller that treats an unreadable list as an error. */
export async function findSubscriber(apiKey: string, email: string): Promise<Subscriber | null> {
  const found = await lookUp(apiKey, email);
  if (!found.ok) throw new Error(found.error);
  return found.sub?.id ? found.sub : null;
}

/** Put someone who unsubscribed straight back on the list. Only for a person
 *  who has proved the inbox is theirs (a signed-in member). */
export async function resubscribe(apiKey: string, sub: Subscriber): Promise<void> {
  if (sub.type !== "unsubscribed" && sub.type !== "unactivated") return;
  const resp = await setType(apiKey, sub, "regular");
  if (!resp.ok) throw new Error(`BUTTONDOWN_HTTP_${resp.status}`);
}

function setType(apiKey: string, sub: Subscriber, type: string): Promise<Response> {
  return fetch(`${BUTTONDOWN_BASE}/subscribers/${encodeURIComponent(sub.id)}`, {
    method: "PATCH",
    headers: jsonHeaders(apiKey),
    body: JSON.stringify({ type }),
  });
}

/** A form asks for email for an address that is already on file.
 *
 * One that had unsubscribed stays unsubscribed however often it signs up, and
 * the forms told it "You're on the list". Anyone can type an address into a
 * form, so the address itself is asked: "unactivated" makes Buttondown email
 * it a link, and opening that puts it back. Throws when it can't be asked. */
async function askBack(apiKey: string, sub: Subscriber): Promise<Standing | undefined> {
  if (STOPPED_TYPES.has(sub.type)) return "stopped";
  if (sub.type === "unactivated") return "unconfirmed";
  if (sub.type !== "unsubscribed" || !sub.id) return undefined;
  const resp = await setType(apiKey, sub, "unactivated");
  if (resp.ok) return "confirm";
  // Refused for this address; anything else is our own trouble, or theirs.
  if ([400, 409, 422].includes(resp.status)) return "stopped";
  throw new Error(`BUTTONDOWN_HTTP_${resp.status}`);
}

/** Send the confirmation link again to an address that never opened it. */
export async function remindToConfirm(apiKey: string, email: string): Promise<boolean> {
  try {
    const resp = await fetch(
      `${BUTTONDOWN_BASE}/subscribers/${encodeURIComponent(email)}/send-reminder`,
      { method: "POST", headers: jsonHeaders(apiKey) },
    );
    return resp.ok;
  } catch {
    return false;
  }
}

/** Add `wanted` to an existing subscriber's tags, keeping what they have
 * except `unwanted` (the "no Nerra Daily" tag, when they now ask for it).
 *
 * Buttondown's PATCH REPLACES the tag array, so this sends the union with
 * the current tags. Sending `wanted` alone would silently strip a member's
 * show subscriptions the first time they re-used the footer form — a data loss
 * that would look exactly like a working signup.
 *
 * Best-effort by contract: every failure returns `null` and the caller still
 * reports the subscribe as successful, because the visitor IS on the list and
 * an attribution tag is not worth a 502 on their signup.
 */
async function mergeTags(
  apiKey: string,
  sub: Subscriber,
  wanted: string[],
  unwanted: string[] = [],
): Promise<string[] | null> {
  if (!wanted.length && !unwanted.length) return [];
  if (!sub.id) return null;
  const have = new Set(sub.tags.map((t) => t.toLowerCase()));
  const added = wanted.filter((t) => !have.has(t.toLowerCase()));
  const out = new Set(unwanted.map((t) => t.toLowerCase()));
  const kept = sub.tags.filter((t) => !out.has(t.toLowerCase()));
  if (!added.length && kept.length === sub.tags.length) return [];
  try {
    const patch = await fetch(`${BUTTONDOWN_BASE}/subscribers/${encodeURIComponent(sub.id)}`, {
      method: "PATCH",
      headers: jsonHeaders(apiKey),
      body: JSON.stringify({ tags: [...kept, ...added] }),
    });
    return patch.ok ? added : null;
  } catch {
    return null;
  }
}

async function safeText(resp: Response): Promise<string> {
  try {
    return await resp.text();
  } catch {
    return "";
  }
}
