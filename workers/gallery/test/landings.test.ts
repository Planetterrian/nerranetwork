/**
 * First-party landing + signup counts (Dec 8 2026). GA4 in Consent Mode
 * never shows a first visit that did not press Accept, so the email ask's
 * clicks were invisible. These counters hold integers under date+campaign
 * keys only.
 */
import { describe, expect, it, vi } from "vitest";
import {
  handleLanding,
  handleLandingCounts,
  landingKey,
  signupKey,
} from "../src/landings";
import { handleSubscribe, utcDateString } from "../src/handlers";
import type { ButtondownClient, Env, HandlerDeps, ResendClient } from "../src/types";

class FakeKV {
  store = new Map<string, string>();
  async get(k: string) { return this.store.get(k) ?? null; }
  async put(k: string, v: string) { this.store.set(k, String(v)); }
  async delete(k: string) { this.store.delete(k); }
  async list({ prefix = "" }: { prefix?: string } = {}) {
    const keys = [...this.store.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name }));
    return { keys, list_complete: true, cursor: "" };
  }
}

function env(extra: Partial<Env> = {}): Env {
  return {
    JWT_SECRET: "test-secret-not-for-production-use",
    BUTTONDOWN_API_KEY: "bd",
    RESEND_API_KEY: "rs",
    RESEND_FROM_EMAIL: "x@nerranetwork.com",
    RATE_LIMIT_KV: new FakeKV() as unknown as KVNamespace,
    PERSONAL_DEMAND_TOKEN: "demand-token",
    ...extra,
  } as unknown as Env;
}

function beacon(body: unknown, origin = "https://nerranetwork.com"): Request {
  return new Request("https://api.nerranetwork.com/api/land", {
    method: "POST",
    body: typeof body === "string" ? body : JSON.stringify(body),
    headers: { "Content-Type": "text/plain;charset=UTF-8", Origin: origin },
  });
}

const kvOf = (e: Env) => e.RATE_LIMIT_KV as unknown as FakeKV;

describe("landingKey", () => {
  it("keeps our campaigns with their placement", () => {
    expect(landingKey({ campaign: "nn-tesla-en-long-ep700-email", content: "description" }))
      .toBe("nn-tesla-en-long-ep700-email~description");
    expect(landingKey({ campaign: "NERRA_X_LW", content: "" })).toBe("nerra_x_lw");
  });
  it("refuses anything that is not our shape", () => {
    expect(landingKey({ campaign: "black_friday" })).toBe("");
    expect(landingKey({ campaign: "nn-x-en-long-ep1-email", content: "a@b.c" }))
      .toBe("nn-x-en-long-ep1-email");
    expect(landingKey({ spoken: "/somewhere" })).toBe("");
    expect(landingKey("nope")).toBe("");
  });
  it("counts a spoken address", () => {
    expect(landingKey({ spoken: "/nerra-daily" })).toBe("spoken:/nerra-daily");
    expect(landingKey({ spoken: "/join/" })).toBe("spoken:/join");
  });
});

describe("signupKey", () => {
  it("uses the first touch's campaign, else a typed spoken address", () => {
    expect(signupKey({ first_touch_campaign: "nn-spacex-en-episode-ep185-email",
                       first_touch_content: "shownotes" }))
      .toBe("nn-spacex-en-episode-ep185-email~shownotes");
    expect(signupKey({ first_touch_landing: "/nerra-daily" })).toBe("spoken:/nerra-daily");
    expect(signupKey({ first_touch_landing: "/nerra-daily", first_touch_referrer: "google.com" })).toBe("");
    expect(signupKey({ first_touch_landing: "/nerra-daily.html" })).toBe("");
  });
});

describe("POST /api/land", () => {
  it("adds one under date and campaign, and keeps nothing else", async () => {
    const e = env();
    const r = await handleLanding(beacon({ campaign: "nn-tesla-en-long-ep700-email", content: "description", hand: 1 }), e);
    expect(r.status).toBe(204);
    await handleLanding(beacon({ campaign: "nn-tesla-en-long-ep700-email", content: "description", hand: 1 }), e);
    const key = `landh:${utcDateString()}:nn-tesla-en-long-ep700-email~description`;
    expect(kvOf(e).store.get(key)).toBe("2");
    expect([...kvOf(e).store.keys()].every((k) => k.startsWith("landh:"))).toBe(true);
  });
  it("counts nothing for a page that was loaded and never touched", async () => {
    // Dec 16 2026: 69 links opened once or twice each by something that runs
    // JavaScript and never scrolls. A beacon without hand: 1 is that visitor
    // (or a cached copy of the page script from before the gate).
    const e = env();
    const r = await handleLanding(beacon({ campaign: "nn-tesla-en-long-ep700-email", content: "description" }), e);
    expect(r.status).toBe(204);
    await handleLanding(beacon({ campaign: "nn-tesla-en-long-ep700-email", content: "description", hand: "1" }), e);
    await handleLanding(beacon({ spoken: "/nerra-daily", hand: 0 }), e);
    expect(kvOf(e).store.size).toBe(0);
  });
  it("counts nothing for a page that only scrolled itself to its anchor", async () => {
    // Dec 23 2026: our links end in #show-nerra_daily-hero-newsletter, so
    // the browser scrolls on load. The Dec 17 script sent touch: 1 for that
    // scroll, and the scanner kept counting, 33 to 46 a day.
    const e = env();
    await handleLanding(beacon({ campaign: "nn-tesla-en-long-ep700-email", content: "description", touch: 1 }), e);
    await handleLanding(beacon({ spoken: "/nerra-daily", touch: 1 }), e);
    expect(kvOf(e).store.size).toBe(0);
  });
  it("never reads the counts kept before the gate", async () => {
    const e = env();
    await kvOf(e).put(`land:${utcDateString()}:nn-tesla-en-long-ep700-email~description`, "125");
    await kvOf(e).put(`landt:${utcDateString()}:nn-tesla-en-long-ep700-email~description`, "46");
    await handleLanding(beacon({ spoken: "/join", hand: 1 }), e);
    const resp = await handleLandingCounts(new Request("https://api.nerranetwork.com/api/land-counts?days=7", {
      headers: { Authorization: "Bearer demand-token" },
    }), e);
    const data = await resp.json() as { landings: Record<string, Record<string, number>> };
    expect(data.landings[utcDateString()]).toEqual({ "spoken:/join": 1 });
  });
  it("ignores other sites, junk and oversize bodies", async () => {
    const e = env();
    await handleLanding(beacon({ campaign: "nn-a-en-long-ep1", hand: 1 }, "https://evil.example"), e);
    await handleLanding(beacon("{not json"), e);
    await handleLanding(beacon({ campaign: "x".repeat(700), hand: 1 }), e);
    await handleLanding(beacon({ campaign: "spring_sale", hand: 1 }), e);
    expect(kvOf(e).store.size).toBe(0);
  });
});

describe("a new subscriber is counted under their first touch", () => {
  it("writes landsub:<day>:<campaign> only for a NEW address", async () => {
    for (const already of [false, true]) {
      const e = env();
      const buttondown: ButtondownClient = {
        subscribe: vi.fn(async () => ({ ok: true, alreadySubscribed: already, status: 201 })),
        isSubscribed: vi.fn(async () => ({ ok: true, exists: true, status: 200 })),
      };
      const resend: ResendClient = { sendEmail: vi.fn(async () => ({ ok: true, id: "m", status: 200 })) };
      const deps: HandlerDeps = { buttondown, resend };
      const req = new Request("https://api.nerranetwork.com/api/subscribe", {
        method: "POST",
        headers: { "Content-Type": "application/json", Origin: "https://nerranetwork.com" },
        body: JSON.stringify({
          email: "reader@example.com", list: "member", source: "src-youtube",
          first_touch: { first_touch_source: "youtube", first_touch_medium: "long",
                         first_touch_campaign: "nn-tesla-en-long-ep700-email",
                         first_touch_content: "comment",
                         first_touch_landing: "/nerra-daily.html",
                         first_touch_at: "2026-12-08T10:00:00Z" },
        }),
      });
      const resp = await handleSubscribe(req, e, deps);
      expect(resp.status).toBe(200);
      const k = `landsub:${utcDateString()}:nn-tesla-en-long-ep700-email~comment`;
      expect(kvOf(e).store.get(k)).toBe(already ? undefined : "1");
      expect(JSON.stringify([...kvOf(e).store.entries()].filter(([key]) => key.startsWith("land")))).not.toContain("@");
    }
  });
});

describe("GET /api/land-counts", () => {
  it("needs the counts token and returns integers by day and key", async () => {
    const e = env();
    await handleLanding(beacon({ spoken: "/nerra-daily", hand: 1 }), e);
    const anon = await handleLandingCounts(new Request("https://api.nerranetwork.com/api/land-counts"), e);
    expect(anon.status).toBe(401);
    const ok = await handleLandingCounts(new Request("https://api.nerranetwork.com/api/land-counts?days=3", {
      headers: { Authorization: "Bearer demand-token" },
    }), e);
    expect(ok.status).toBe(200);
    const body = await ok.json() as { landings: Record<string, Record<string, number>>; days: number };
    expect(body.days).toBe(3);
    expect(body.landings[utcDateString()]).toEqual({ "spoken:/nerra-daily": 1 });
  });
});
