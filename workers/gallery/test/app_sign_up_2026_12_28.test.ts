/**
 * An account without the email, and a sign-in request that keeps the address
 * out of the web address (Dec 28 2026, the app's last review before the App
 * Store).
 *
 * Until now a free account made in the iPhone app also signed the listener up
 * for Nerra Daily, with one button for both. The app now asks about the email
 * on its own switch, off until it is turned on; My Nerra has "Never". The
 * address stays on the list either way, because the list is the account.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import { subscribe } from "../src/buttondown";
import { DAILY_OFF_TAG, emailStateFromTags, nextTags, WEEKLY_ONLY_TAG } from "../src/email";
import { dailyEmailRules, handleLogin, handleSubscribe, resolveSubscribeTags } from "../src/handlers";
import { signJwt } from "../src/jwt";
import { handleEmailPrefs } from "../src/personal";
import type { Env, HandlerDeps } from "../src/types";

const API = "https://api.nerranetwork.com";

function env(over: Record<string, unknown> = {}): Env {
  return {
    JWT_SECRET: "test-secret-test-secret-test-secret!",
    BUTTONDOWN_API_KEY: "bd-key",
    RESEND_API_KEY: "rs-key",
    RESEND_FROM_EMAIL: "hello@nerranetwork.com",
    ...over,
  } as unknown as Env;
}

function deps(): HandlerDeps {
  return {
    buttondown: {
      subscribe: vi.fn(async () => ({ ok: true, alreadySubscribed: false, status: 201 })),
      isSubscribed: vi.fn(async () => ({ ok: true, exists: true, status: 200 })),
    },
    resend: { sendEmail: vi.fn(async () => ({ ok: true, id: "m", status: 200 })) },
  };
}

function post(path: string, body: unknown, headers: Record<string, string> = {}): Request {
  return new Request(`${API}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

/** What the sign-up asked the list for: [tags, rules]. */
async function signUp(body: Record<string, unknown>, headers: Record<string, string> = {}) {
  const d = deps();
  const resp = await handleSubscribe(post("/api/subscribe", body, headers), env(), d);
  expect(resp.status).toBe(200);
  const call = (d.buttondown.subscribe as any).mock.calls[0];
  return { tags: call[2] as string[], rules: call[4], deps: d };
}

/** The email list, holding at most one address. Records what it was sent. */
function fakeList(existing: string[] | null) {
  const state = { tags: existing, posts: [] as any[], patches: [] as string[][] };
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    if (method === "POST") {
      const body = JSON.parse(String(init?.body));
      state.posts.push(body);
      if (state.tags) return new Response("subscriber already exists", { status: 400 });
      state.tags = body.tags;
      return new Response("{}", { status: 201 });
    }
    if (method === "PATCH") {
      state.tags = JSON.parse(String(init?.body)).tags;
      state.patches.push(state.tags!);
      return new Response("{}", { status: 200 });
    }
    return new Response(JSON.stringify(
      { id: "sub_1", email_address: "fan@example.com", tags: state.tags ?? [], type: "regular" },
    ), { status: 200 });
  }));
  return state;
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("a free account with the email left off", () => {
  it("is the same account, with one more tag on a new address", async () => {
    const { tags, rules } = await signUp({ email: "fan@example.com", list: "account" });
    expect(tags).toEqual(["nerra-member", "gallery-subscriber"]);
    expect(rules).toEqual({ onCreate: [DAILY_OFF_TAG] });
  });

  it("the switch turned on is the site's own sign-up", async () => {
    const { tags, rules } = await signUp({ email: "fan@example.com", list: "member" });
    expect(tags).toEqual(["nerra-member", "gallery-subscriber"]);
    expect(rules).toEqual({ drop: [DAILY_OFF_TAG], wantsEmail: true });
  });

  it("asking for a show, or for the newsletter, is asking for the email", () => {
    const show = resolveSubscribeTags("account", undefined, ["SpaceX Daily"]).tags;
    const asked = { drop: [DAILY_OFF_TAG], wantsEmail: true };
    expect(dailyEmailRules("account", show)).toEqual(asked);
    expect(dailyEmailRules("account", ["nerra-member"], { networkNewsletter: true })).toEqual(asked);
  });

  it("the Russian lists ask for their own email, the plain interest form for none", () => {
    for (const list of ["ru-spacex", "ru-tesla"]) {
      expect(dailyEmailRules(list, resolveSubscribeTags(list, undefined).tags))
        .toEqual({ wantsEmail: true });
    }
    expect(dailyEmailRules("personal-interest", ["personal-interest"])).toBeUndefined();
    const russianShow = resolveSubscribeTags("personal-interest", undefined, ["Privet Russian"]).tags;
    expect(dailyEmailRules("personal-interest", russianShow)).toBeUndefined();
  });

  it("nobody is welcomed to an email they left off", async () => {
    vi.spyOn(console, "log").mockImplementation(() => {});
    const store = new Map<string, string>();
    const kv = { get: async (k: string) => store.get(k) ?? null,
                 put: async (k: string, v: string) => { store.set(k, v); } };
    const on = env({ WELCOME_EMAIL: "on", RATE_LIMIT_KV: kv });
    const pending: Promise<unknown>[] = [];
    const ctx = { waitUntil: (p: Promise<unknown>) => { pending.push(p); } } as any;
    const d = deps();
    await handleSubscribe(post("/api/subscribe", { email: "a@example.com", list: "account" }), on, d, ctx);
    await Promise.all(pending);
    expect(d.resend.sendEmail).not.toHaveBeenCalled();
    await handleSubscribe(post("/api/subscribe", { email: "b@example.com", list: "member" }), on, d, ctx);
    await Promise.all(pending);
    expect(d.resend.sendEmail).toHaveBeenCalledOnce();
  });
});

describe("the tags an address ends up with", () => {
  const off = { onCreate: [DAILY_OFF_TAG] };
  const on = { drop: [DAILY_OFF_TAG] };

  it("a new account without the email carries the off tag", async () => {
    const list = fakeList(null);
    await subscribe("k", "fan@example.com", ["nerra-member"], undefined, off);
    expect(list.tags).toEqual(["nerra-member", DAILY_OFF_TAG]);
  });

  it("an address already on the list keeps the email it has", async () => {
    const list = fakeList(["nerra-member", "SpaceX Daily"]);
    const result = await subscribe("k", "fan@example.com", ["nerra-member"], undefined, off);
    expect(result.alreadySubscribed).toBe(true);
    expect(list.tags).toEqual(["nerra-member", "SpaceX Daily"]);
    expect(list.patches).toEqual([]);
  });

  it("asking for the email later turns it back on, and touches nothing else", async () => {
    const list = fakeList(["nerra-member", DAILY_OFF_TAG, "src-app"]);
    await subscribe("k", "fan@example.com", ["nerra-member"], undefined, on);
    expect(list.tags).toEqual(["nerra-member", "src-app"]);
  });
});

describe("how often the email comes", () => {
  it("every choice replaces the one before it", () => {
    let tags = nextTags(["nerra-member", "SpaceX Daily"], { frequency: "off" });
    expect(tags).toEqual(["nerra-member", "SpaceX Daily", DAILY_OFF_TAG]);
    expect(emailStateFromTags(tags, true))
      .toEqual({ subscribed: true, frequency: "off", shows: ["spacex"] });
    tags = nextTags(tags, { frequency: "weekly" });
    expect(tags).toEqual(["nerra-member", "SpaceX Daily", WEEKLY_ONLY_TAG]);
    tags = nextTags(tags, { frequency: "off" });
    expect(tags).toEqual(["nerra-member", "SpaceX Daily", DAILY_OFF_TAG]);
    tags = nextTags(tags, { frequency: "daily" });
    expect(tags).toEqual(["nerra-member", "SpaceX Daily"]);
  });

  it("a lineup save adds its shows and leaves Never as it is", () => {
    expect(nextTags(["nerra-member", DAILY_OFF_TAG], { addShows: ["tesla"] }))
      .toEqual(["nerra-member", DAILY_OFF_TAG, "Tesla Shorts Time"]);
  });

  it("Never is saved and read back; an unknown word changes nothing", async () => {
    const list = fakeList(["nerra-member", WEEKLY_ONLY_TAG]);
    const e = env();
    const token = await signJwt(
      { sub: "fan@example.com", scope: "gallery-subscriber", v: 1, ttlSeconds: 3600 }, e.JWT_SECRET);
    const auth = { Authorization: `Bearer ${token}` };
    const saved = await (await handleEmailPrefs(
      post("/api/account/email", { frequency: "off" }, auth), e)).json() as any;
    expect(saved.email.frequency).toBe("off");
    expect(list.tags).toEqual(["nerra-member", DAILY_OFF_TAG]);
    await handleEmailPrefs(post("/api/account/email", { frequency: "hourly" }, auth), e);
    expect(list.tags).toEqual(["nerra-member", DAILY_OFF_TAG]);
  });
});

describe("a sign-up made in the app is counted as one", () => {
  it("by the app's own header, never by the body alone", async () => {
    const app = await signUp({ email: "fan@example.com", list: "account" }, { "X-Nerra-Client": "Nerra-iOS" });
    expect(app.tags).toEqual(["nerra-member", "gallery-subscriber", "src-app"]);
    const site = await signUp({ email: "fan@example.com", list: "member" });
    expect(site.tags).not.toContain("src-app");
  });
});

describe("POST /api/login", () => {
  it("sends the same email as the site's GET, with the address in the body", async () => {
    const d = deps();
    const resp = await handleLogin(post("/api/login", { email: " Alice@Example.com " }), env(), d);
    expect(resp.status).toBe(200);
    expect((d.resend.sendEmail as any).mock.calls[0][2].to).toBe("alice@example.com");
  });

  it("never reads the address from the web address of a POST", async () => {
    const d = deps();
    const resp = await handleLogin(post("/api/login?email=alice%40example.com", {}), env(), d);
    expect(resp.status).toBe(400);
    expect(d.resend.sendEmail).not.toHaveBeenCalled();
  });

  it("refuses a form post and a body that is not JSON", async () => {
    const form = new Request(`${API}/api/login`, {
      method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: "email=alice%40example.com",
    });
    expect((await handleLogin(form, env(), deps())).status).toBe(415);
    expect((await handleLogin(post("/api/login", "nope"), env(), deps())).status).toBe(400);
  });

  it("is a route of the Worker", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 404 })));
    const resp = await worker.fetch(post("/api/login", { email: "ghost@example.com" }), env(), {} as any);
    expect(resp.status).toBe(200);
    expect(await resp.json()).toEqual({ ok: true });
  });
});
