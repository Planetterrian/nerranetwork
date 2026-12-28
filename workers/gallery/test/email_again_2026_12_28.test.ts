/**
 * Somebody already on the list signs up again (subscriptions review, Dec 28
 * 2026).
 *
 * Every lookup asked Buttondown for `/subscribers?email=`, a filter it does
 * not have: it answers with the whole list, so a second sign-up put its tags
 * on whoever came first. And an address that had unsubscribed was told "You're
 * on the list" by every form, and never got an email again.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import { DAILY_OFF_TAG } from "../src/email";
import { signJwt } from "../src/jwt";
import type { Env } from "../src/types";

const FAN = "fan@example.com";

interface Person { id: string; email_address: string; tags: string[]; type: string }

/** Buttondown as it answers: `?email=` changes nothing, a path names one
 *  person. `refuse` is the status a change of `type` gets instead. */
function buttondown(people: Partial<Person>[], refuse = 0) {
  const list = people.map((p, i): Person =>
    ({ id: `sub_${i + 1}`, email_address: FAN, tags: [], type: "regular", ...p }));
  const reminded: string[] = [];
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const [who, action] = new URL(url).pathname.replace(/^\/v1\/subscribers\/?/, "")
      .split("/").map(decodeURIComponent);
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    const at = (address: string) => list.find((p) => p.email_address.toLowerCase() === address.toLowerCase());
    if (!who && init?.method === "POST") {
      // Not one of the words the Worker used to look for.
      if (at(body.email_address)) return json({ code: "subscriber_suppressed" }, 400);
      list.push({ id: `sub_${list.length + 1}`, type: "regular", ...body });
      return json({}, 201);
    }
    if (!who) return json({ results: list });
    const person = at(who) ?? list.find((p) => p.id === who);
    if (!person) return json({}, 404);
    if (action === "send-reminder") reminded.push(person.email_address);
    if (init?.method === "PATCH") {
      if (body.type && refuse) return json({}, refuse);
      Object.assign(person, body);
    }
    return json(person);
  }));
  return { list, reminded };
}

function environment(): Env {
  const kv = new Map<string, string>();
  return {
    JWT_SECRET: "test-secret-test-secret-test-secret!",
    BUTTONDOWN_API_KEY: "bd-key",
    RATE_LIMIT_KV: {
      get: async (k: string) => kv.get(k) ?? null,
      put: async (k: string, v: string) => { kv.set(k, v); },
      delete: async (k: string) => { kv.delete(k); },
    },
  } as unknown as Env;
}

async function send(env: Env, path: string, body: unknown, headers: Record<string, string> = {}) {
  const resp = await worker.fetch(new Request(`https://api.nerranetwork.com${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(body),
  }), env, { waitUntil: () => {} } as any);
  return { status: resp.status, body: await resp.json() as any };
}

const signUp = (body: object = {}, env = environment()) =>
  send(env, "/api/subscribe", { email: FAN, list: "member", ...body });

/** My Nerra saves the email's settings, signed in from an emailed link. */
async function save(body: object) {
  const env = environment();
  const token = await signJwt(
    { sub: FAN, scope: "gallery-subscriber", v: 1, ttlSeconds: 3600 }, env.JWT_SECRET);
  return send(env, "/api/account/email", body, { Authorization: `Bearer ${token}` });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("a form filled in by somebody already on the list", () => {
  it("tags that person, however the address was typed, and nobody else", async () => {
    const { list } = buttondown([
      { email_address: "first@example.com", type: "blocked" },
      { email_address: "Fan@Example.com", tags: ["SpaceX Daily"] },
    ]);
    const { body } = await signUp({ email: "FAN@example.com" });
    expect(body).toEqual({ ok: true, alreadySubscribed: true });
    expect(list[0].tags).toEqual([]);
    expect(list[1].tags).toEqual(["SpaceX Daily", "nerra-member", "gallery-subscriber"]);
  });

  it("asks one that had unsubscribed to confirm by email, and says so", async () => {
    const log = vi.spyOn(console, "log").mockImplementation(() => {});
    const { list } = buttondown([{ type: "unsubscribed" }]);
    const { status, body } = await signUp();
    expect(status).toBe(200);
    expect(body.standing).toBe("confirm");
    // Never straight back on the list: anybody can type an address.
    expect(list[0].type).toBe("unactivated");
    const line = log.mock.calls.map((c) => String(c[0])).find((l) => l.includes("subscribe_ok"))!;
    expect(JSON.parse(line)).toMatchObject({ already: true, standing: "confirm" });
  });

  it("sends the link again to one that never opened it, once a day", async () => {
    const { reminded } = buttondown([{ type: "unactivated" }]);
    const env = environment();
    expect((await signUp({}, env)).body.standing).toBe("confirm");
    expect((await signUp({}, env)).body.standing).toBe("confirm");
    expect(reminded).toEqual([FAN]);
  });

  it("does not send a second link on the day of the first", async () => {
    const { reminded } = buttondown([{ type: "unsubscribed" }]);
    const env = environment();
    await signUp({}, env);
    expect((await signUp({}, env)).body.standing).toBe("confirm");
    expect(reminded).toEqual([]);
  });

  it("tells an address we cannot send to that we cannot", async () => {
    for (const type of ["undeliverable", "blocked", "complained", "removed"]) {
      const { list } = buttondown([{ type }]);
      expect((await signUp()).body).toMatchObject({ ok: true, standing: "stopped" });
      expect(list[0].type).toBe(type);
    }
    buttondown([{ type: "unsubscribed" }], 400);
    expect((await signUp()).body.standing).toBe("stopped");
  });

  it("fails when the reader could not be asked, so they try again", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    for (const refused of [403, 429, 503]) {
      buttondown([{ type: "unsubscribed" }], refused);
      expect((await signUp()).status).toBe(502);
    }
  });

  it("starts nothing for an account that did not ask for the email", async () => {
    const { list } = buttondown([{ type: "unsubscribed" }]);
    expect((await signUp({ list: "account" })).body).toEqual({ ok: true, alreadySubscribed: true });
    expect(list[0].type).toBe("unsubscribed");
  });
});

describe("the email settings on My Nerra", () => {
  it("start the email for a member who had unsubscribed, or was never on the list", async () => {
    const { list } = buttondown([{ type: "unsubscribed", tags: ["nerra-member", DAILY_OFF_TAG] }]);
    const back = await save({ frequency: "daily", shows: ["tesla"], subscribe: true });
    expect(back.body.email).toEqual({ subscribed: true, frequency: "daily", shows: ["tesla"] });
    expect(list[0]).toMatchObject({ type: "regular", tags: ["nerra-member", "Tesla Shorts Time"] });

    const { list: empty } = buttondown([]);
    const fresh = await save({ frequency: "weekly", shows: [], subscribe: true });
    expect(fresh.body.email).toMatchObject({ subscribed: true, frequency: "weekly" });
    expect(empty[0].tags).toContain("nerra-member");
  });

  it("start nothing unless the page says so: the app sends a frequency with every save", async () => {
    const { list } = buttondown([{ type: "unsubscribed" }]);
    expect((await save({ frequency: "daily", shows: [] })).body.email.subscribed).toBe(false);
    expect(list[0].type).toBe("unsubscribed");
  });

  it("save Never, on the list or not", async () => {
    const { list } = buttondown([{ type: "unsubscribed" }]);
    expect((await save({ frequency: "off", subscribe: true })).status).toBe(200);
    expect(list[0].type).toBe("unsubscribed");
    buttondown([]);
    expect((await save({ frequency: "off" })).body).toMatchObject({ ok: true, email: { subscribed: false } });
  });

  it("say Never to an address on no list the email goes to, and put it on one", async () => {
    const { list } = buttondown([{ tags: ["personal-interest"] }]);
    const kept = await save({ shows: [] });
    expect(kept.body.email).toEqual({ subscribed: true, frequency: "off", shows: [] });
    const asked = await save({ shows: [], frequency: "daily" });
    expect(asked.body.email).toEqual({ subscribed: true, frequency: "daily", shows: [] });
    expect(list[0].tags).toEqual(["personal-interest", "nerra-member"]);
  });

  it("say when we cannot send to the address", async () => {
    const { list } = buttondown([{ type: "undeliverable" }]);
    const { body } = await save({ frequency: "daily", subscribe: true });
    expect(body.email).toMatchObject({ subscribed: false, stopped: true });
    expect(list[0].type).toBe("undeliverable");
  });
});
