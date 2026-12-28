/**
 * A service that refused this Worker, remembered for the daily check
 * (Dec 28 2026).
 *
 * Three answers a visitor gets are the same whether the work was done or
 * not, or lead nowhere: "check your inbox" (sign-in never says who has an
 * account), "your first edition is on its way", and a sign-up form that says
 * to try again. When the key behind one of them is refused, the only trace
 * was a log line nobody reads. The last refusal is kept here until the same
 * service works again, and the daily audit fails on it.
 */

import type { Env } from "./types";

export type Service = "sign_in_email" | "first_edition" | "email_list";
const SERVICES: Service[] = ["sign_in_email", "first_edition", "email_list"];

const keyFor = (service: Service) => `refused:${service}`;
/** Long enough for a daily check to see it many times over. */
const KEEP_SECONDS = 30 * 24 * 3600;

/** Record what `service` answered. Only a refusal is worth a page: a rate
 *  limit or an outage passes on its own, and one bad address is not a fault
 *  of ours. Never throws: this is bookkeeping, not the work itself. */
export async function noteAnswer(
  env: Env,
  service: Service,
  answer: { ok: boolean; status?: number },
  refusedStatuses: readonly number[] = [401, 403],
): Promise<void> {
  const kv = env.RATE_LIMIT_KV;
  if (!kv) return;
  try {
    if (answer.ok) {
      if (await kv.get(keyFor(service))) await kv.delete(keyFor(service));
    } else if (refusedStatuses.includes(answer.status ?? 0)) {
      await kv.put(keyFor(service),
        `${new Date().toISOString().slice(0, 10)} HTTP ${answer.status}`,
        { expirationTtl: KEEP_SECONDS });
    }
  } catch (e) {
    console.warn("refusals: not recorded", service, (e as Error).message);
  }
}

/** The services whose last answer was a refusal, e.g.
 *  `{"sign_in_email": "2026-12-28 HTTP 403"}`. */
export async function readRefusals(env: Env): Promise<Record<string, string>> {
  const out: Record<string, string> = {};
  for (const service of SERVICES) {
    const seen = await env.RATE_LIMIT_KV?.get(keyFor(service));
    if (seen) out[service] = seen;
  }
  return out;
}
