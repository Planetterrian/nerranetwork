/**
 * Endpoint-level tests with fake Buttondown + Resend clients and a
 * tiny in-memory R2 bucket. Exercises the full request/response
 * surface without hitting the network.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  handleDownload,
  handleLogin,
  handleMagic,
  handleLoginCode,
  LOGIN_CODE_TRIES,
  handleSubscribe,
  handleSubscribeCounts,
  isSafeKey,
  normaliseEmail,
  resolveSubscribeTags,
  subCountKey,
  utcDateString,
} from "../src/handlers";
import { signJwt } from "../src/jwt";
import { handleLogout } from "../src/handlers";
import type { ButtondownClient, Env, HandlerDeps, ResendClient } from "../src/types";

const SECRET = "test-secret-not-for-production-use";

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    GALLERY_BUCKET: makeBucket(),
    JWT_SECRET: SECRET,
    BUTTONDOWN_API_KEY: "fake-bd",
    RESEND_API_KEY: "fake-rs",
    RESEND_FROM_EMAIL: "gallery@nerranetwork.com",
    ...overrides,
  };
}

function makeBucket(contents: Record<string, Uint8Array | null> = {}): R2Bucket {
  return {
    async get(key: string) {
      const data = contents[key];
      if (data === undefined || data === null) return null;
      return {
        body: new Response(data).body,
        httpEtag: '"fake"',
        writeHttpMetadata(headers: Headers) {
          headers.set("Content-Type", "image/jpeg");
        },
      } as unknown as R2ObjectBody;
    },
  } as unknown as R2Bucket;
}

function makeDeps(overrides: Partial<HandlerDeps> = {}): HandlerDeps {
  const buttondown: ButtondownClient = {
    subscribe: vi.fn(async () => ({ ok: true, alreadySubscribed: false, status: 201 })),
    isSubscribed: vi.fn(async () => ({ ok: true, exists: true, status: 200 })),
  };
  const resend: ResendClient = {
    sendEmail: vi.fn(async () => ({ ok: true, id: "msg_1", status: 200 })),
  };
  return { buttondown, resend, ...overrides };
}

function makeRequest(method: string, url: string, init: RequestInit = {}): Request {
  const headers = new Headers(init.headers);
  headers.set("Origin", "https://nerranetwork.com");
  return new Request(url, { method, ...init, headers });
}


beforeEach(() => {
  vi.restoreAllMocks();
});

afterEach(() => {
  // Restore console spies (and any other mocks) immediately after each
  // test so a leftover spy cannot leak into a later file's suite.
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

describe("normaliseEmail", () => {
  it("lowercases and trims", () => {
    expect(normaliseEmail("  Alice@Example.COM ")).toBe("alice@example.com");
  });
  it("rejects garbage", () => {
    expect(normaliseEmail("")).toBeNull();
    expect(normaliseEmail("not-an-email")).toBeNull();
    expect(normaliseEmail("a@b")).toBeNull();
    expect(normaliseEmail(null)).toBeNull();
    expect(normaliseEmail(undefined)).toBeNull();
    expect(normaliseEmail(42)).toBeNull();
  });
});

describe("isSafeKey", () => {
  it("accepts the bucket layout", () => {
    expect(isSafeKey("tesla/2026-05-24/ep042/abc123def456.jpeg")).toBe(true);
    expect(isSafeKey("models_agents_beginners/2026-05-24/ep017/img.thumb.webp")).toBe(true);
  });
  it("rejects traversal + absolute paths + empties", () => {
    expect(isSafeKey("")).toBe(false);
    expect(isSafeKey("/etc/passwd")).toBe(false);
    expect(isSafeKey("../escape")).toBe(false);
    expect(isSafeKey("a//b")).toBe(false);
    expect(isSafeKey("a/../b")).toBe(false);
    expect(isSafeKey("a b")).toBe(false);
    expect(isSafeKey("a?b")).toBe(false);
  });
});

// ---------------------------------------------------------------------------
// /api/subscribe
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Subscribe lists + source attribution (July 2026 funnel instrumentation)
// ---------------------------------------------------------------------------

describe("resolveSubscribeTags", () => {
  it("defaults to the gallery list when no list is named", () => {
    expect(resolveSubscribeTags(undefined, undefined))
      .toEqual({ tags: ["gallery-subscriber"], list: "gallery", source: "" });
  });

  it("resolves a known list and appends an allow-listed source tag", () => {
    expect(resolveSubscribeTags("ru-spacex", "src-youtube-ru"))
      .toEqual({
        tags: ["ru-spacex", "src-youtube-ru"],
        list: "ru-spacex",
        source: "src-youtube-ru",
      });
  });

  it("keeps the RU pilot OFF the English daily tag", () => {
    // Adding these subscribers to "SpaceX Daily" would send a Russian
    // audience a daily English email they never asked for.
    const { tags } = resolveSubscribeTags("ru-spacex", "src-youtube-ru");
    expect(tags).not.toContain("SpaceX Daily");
  });

  it("ignores an unknown list instead of trusting the client", () => {
    expect(resolveSubscribeTags("everyone", undefined).list).toBe("gallery");
  });

  it("drops a source tag that is not on the allow-list", () => {
    // The client cannot invent Buttondown segments — including via
    // prototype keys, which a plain object lookup would otherwise hit.
    expect(resolveSubscribeTags("gallery", "src-anything").tags)
      .toEqual(["gallery-subscriber"]);
    expect(resolveSubscribeTags("gallery", "src-anything").source).toBe("");
    expect(resolveSubscribeTags("constructor", "toString").list)
      .toBe("gallery");
  });

  it("never duplicates a tag", () => {
    const { tags } = resolveSubscribeTags("ru-spacex", "SRC-YOUTUBE-RU");
    expect(tags).toEqual(["ru-spacex", "src-youtube-ru"]);
  });

  it("resolves the weekly SpaceX email as Nerra Daily tags, Sundays only", () => {
    // Nov 25 2026: the SpaceX week is a tag set on the one email, never a
    // second email.
    expect(resolveSubscribeTags("spacex-weekly", "src-nerranetwork").tags).toEqual([
      "nerra-member", "gallery-subscriber", "SpaceX Daily", "nerra-daily-weekly",
      "src-nerranetwork",
    ]);
  });

  it("resolves the Soft Personal interest list without forcing newsletter", () => {
    // ENG-SPEC / Soft Personal SoT: exact tag `personal-interest` +
    // allow-listed source. Do NOT force gallery-subscriber — that made
    // brand-qa look like a gallery signup while the interest segment
    // stayed empty. Network newsletter is opt-in via the checkbox only.
    expect(resolveSubscribeTags("personal-interest", "src-nerranetwork"))
      .toEqual({
        tags: ["personal-interest", "src-nerranetwork"],
        list: "personal-interest",
        source: "src-nerranetwork",
      });
  });

  it("adds nerra-member + SpaceX Daily when Soft Personal opts into newsletter", () => {
    const { tags } = resolveSubscribeTags(
      "personal-interest", "src-nerranetwork", ["SpaceX Daily"],
      { networkNewsletter: true });
    expect(tags).toEqual([
      "personal-interest",
      "src-nerranetwork",
      "SpaceX Daily",
      "nerra-member",
    ]);
    expect(tags).not.toContain("gallery-subscriber");
  });
});


describe("POST /api/subscribe", () => {
  it("carries the named list and source through to Buttondown", async () => {
    const deps = makeDeps();
    const env = makeEnv();
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "boris@example.com",
        list: "ru-spacex",
        source: "src-youtube-ru",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, env, deps);
    expect(resp.status).toBe(200);
    expect(deps.buttondown.subscribe).toHaveBeenCalledWith(
      "fake-bd", "boris@example.com", ["ru-spacex", "src-youtube-ru"],
      undefined, { wantsEmail: true },
    );
  });

  it("subscribes and sets the cookie on success", async () => {
    const deps = makeDeps();
    const env = makeEnv();
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({ email: "Alice@Example.com" }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, env, deps);
    expect(resp.status).toBe(200);
    // No `list` in the body → the gallery list, i.e. exactly the tag
    // this endpoint sent before subscribe lists existed.
    expect(deps.buttondown.subscribe).toHaveBeenCalledWith(
      "fake-bd", "alice@example.com", ["gallery-subscriber"],
      undefined, { drop: ["nerra-daily-off"], wantsEmail: true },
    );
    const setCookie = resp.headers.get("Set-Cookie");
    expect(setCookie).toMatch(/^nn_gallery=/);
    expect(setCookie).toContain("HttpOnly");
    expect(setCookie).toContain("Secure");
    expect(setCookie).toContain("SameSite=Lax");
    expect(setCookie).toContain("Path=/");
    expect(resp.headers.get("Access-Control-Allow-Origin"))
      .toBe("https://nerranetwork.com");
    expect(resp.headers.get("Access-Control-Allow-Credentials")).toBe("true");
  });

  it("400s on invalid JSON", async () => {
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: "not json",
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), makeDeps());
    expect(resp.status).toBe(400);
  });

  it("400s on bad email", async () => {
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({ email: "garbage" }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), makeDeps());
    expect(resp.status).toBe(400);
  });

  it("502s when Buttondown fails — without leaking detail", async () => {
    const deps = makeDeps({
      buttondown: {
        subscribe: vi.fn(async () => ({ ok: false, alreadySubscribed: false, error: "BUTTONDOWN_HTTP_500" })),
        isSubscribed: vi.fn(),
      },
    });
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({ email: "alice@example.com" }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), deps);
    expect(resp.status).toBe(502);
    const body = await resp.json();
    expect(body).toEqual({ ok: false, error: "subscribe failed" });
    // Must not leak upstream error code to the client.
    expect(JSON.stringify(body)).not.toContain("BUTTONDOWN");
  });

  it("treats already-subscribed as success", async () => {
    const deps = makeDeps({
      buttondown: {
        subscribe: vi.fn(async () => ({ ok: true, alreadySubscribed: true, status: 400 })),
        isSubscribed: vi.fn(),
      },
    });
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({ email: "alice@example.com" }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), deps);
    expect(resp.status).toBe(200);
    const body = await resp.json() as { alreadySubscribed: boolean };
    expect(body.alreadySubscribed).toBe(true);
    expect(resp.headers.get("Set-Cookie")).toMatch(/^nn_gallery=/);
  });

  it("discards honeypot submissions without calling Buttondown", async () => {
    const deps = makeDeps();
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "bot@example.com",
        list: "personal-interest",
        company: "Acme Spam Co",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), deps);
    expect(resp.status).toBe(200);
    const body = await resp.json() as { ok: boolean; discarded?: boolean };
    expect(body.ok).toBe(true);
    expect(body.discarded).toBe(true);
    expect(deps.buttondown.subscribe).not.toHaveBeenCalled();
  });

  it("forwards Soft Personal first_name as Buttondown metadata", async () => {
    const deps = makeDeps();
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "pat@example.com",
        list: "personal-interest",
        source: "src-nerranetwork",
        first_name: "Pat",
        tags: ["SpaceX Daily"],
        newsletter: true,
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), deps);
    expect(resp.status).toBe(200);
    expect(deps.buttondown.subscribe).toHaveBeenCalledWith(
      "fake-bd",
      "pat@example.com",
      ["personal-interest", "src-nerranetwork",
       "SpaceX Daily", "nerra-member"],
      { first_name: "Pat" },
      { drop: ["nerra-daily-off"], wantsEmail: true },
    );
  });

  it("Soft Personal without newsletter checkbox does not add nerra-member", async () => {
    const deps = makeDeps();
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "quiet@example.com",
        list: "personal-interest",
        source: "src-nerranetwork",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), deps);
    expect(resp.status).toBe(200);
    expect(deps.buttondown.subscribe).toHaveBeenCalledWith(
      "fake-bd",
      "quiet@example.com",
      ["personal-interest", "src-nerranetwork"],
      undefined,
      undefined,
    );
  });
});

// ---------------------------------------------------------------------------
// N-PR0: subscribe_ok structured observability log (no PII)
// ---------------------------------------------------------------------------

/** Lines whose JSON parses to event === "subscribe_ok". */
function subscribeOkLines(spy: ReturnType<typeof vi.spyOn>): string[] {
  return spy.mock.calls
    .map((args: any[]) => (typeof args[0] === "string" ? args[0] : ""))
    .filter((line: string) => {
      try {
        return (JSON.parse(line) as { event?: string }).event === "subscribe_ok";
      } catch {
        return false;
      }
    });
}

describe("POST /api/subscribe subscribe_ok log (N-PR0)", () => {
  it("emits exactly one subscribe_ok JSON line with list + source, already:false, and no email", async () => {
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const email = "soft-success@example.com";
    const deps = makeDeps();
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email,
        list: "personal-interest",
        source: "src-nerranetwork",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), deps);
    expect(resp.status).toBe(200);

    const lines = subscribeOkLines(logSpy);
    expect(lines).toHaveLength(1);
    const payload = JSON.parse(lines[0]) as {
      event: string;
      list: string;
      source: string;
      ts: string;
      already: boolean;
    };
    expect(payload.event).toBe("subscribe_ok");
    expect(payload.list).toBe("personal-interest");
    expect(payload.source).toBe("src-nerranetwork");
    expect(payload.already).toBe(false);
    expect(payload.ts).toMatch(/^\d{4}-\d{2}-\d{2}T/);
    // No PII anywhere in the line (email, or fragments of it).
    expect(lines[0].toLowerCase()).not.toContain(email.toLowerCase());
    expect(lines[0]).not.toMatch(/@/);
    expect(lines[0]).not.toContain("first_name");
    expect(Object.keys(payload).sort()).toEqual(
      ["already", "event", "first_touch_campaign", "list", "source", "standing", "ts"],
    );
  });

  it("logs already:true when Buttondown reports already-subscribed", async () => {
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const deps = makeDeps({
      buttondown: {
        subscribe: vi.fn(async () => ({
          ok: true,
          alreadySubscribed: true,
          status: 400,
        })),
        isSubscribed: vi.fn(),
      },
    });
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "returning@example.com",
        list: "personal-interest",
        source: "src-nerranetwork",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), deps);
    expect(resp.status).toBe(200);
    const lines = subscribeOkLines(logSpy);
    expect(lines).toHaveLength(1);
    const payload = JSON.parse(lines[0]) as { already: boolean; event: string };
    expect(payload.event).toBe("subscribe_ok");
    expect(payload.already).toBe(true);
    expect(lines[0].toLowerCase()).not.toContain("returning@example.com");
  });

  it("allowlist fallback: bogus list → gallery, evil source → empty string", async () => {
    // Unknown list falls back to DEFAULT_LIST ("gallery"); a source that
    // is not in SOURCE_TAGS (even if it looks like an email) is logged
    // as "" and never reaches Buttondown as a tag.
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const deps = makeDeps();
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "allowlist@example.com",
        list: "bogus",
        source: "x@evil.com",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), deps);
    expect(resp.status).toBe(200);
    expect(deps.buttondown.subscribe).toHaveBeenCalledWith(
      "fake-bd", "allowlist@example.com", ["gallery-subscriber"], undefined,
      { drop: ["nerra-daily-off"], wantsEmail: true },
    );
    const lines = subscribeOkLines(logSpy);
    expect(lines).toHaveLength(1);
    const payload = JSON.parse(lines[0]) as {
      list: string;
      source: string;
      already: boolean;
    };
    expect(payload.list).toBe("gallery");
    expect(payload.source).toBe("");
    expect(payload.already).toBe(false);
    expect(lines[0]).not.toContain("x@evil.com");
    expect(lines[0]).not.toContain("bogus");
  });

  it("honeypot path: zero subscribe_ok lines, same discarded response", async () => {
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const deps = makeDeps();
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "bot@example.com",
        list: "personal-interest",
        source: "src-nerranetwork",
        company: "Acme Spam Co",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), deps);
    expect(resp.status).toBe(200);
    const body = await resp.json() as { ok: boolean; discarded?: boolean };
    expect(body).toEqual({ ok: true, discarded: true });
    expect(deps.buttondown.subscribe).not.toHaveBeenCalled();
    expect(subscribeOkLines(logSpy)).toHaveLength(0);
  });

  it("Buttondown failure: zero subscribe_ok lines", async () => {
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const warnSpy = vi.spyOn(console, "warn").mockImplementation(() => {});
    const deps = makeDeps({
      buttondown: {
        subscribe: vi.fn(async () => ({
          ok: false,
          alreadySubscribed: false,
          error: "BUTTONDOWN_HTTP_500",
        })),
        isSubscribed: vi.fn(),
      },
    });
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "fail@example.com",
        list: "member",
        source: "src-youtube",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv(), deps);
    expect(resp.status).toBe(502);
    expect(subscribeOkLines(logSpy)).toHaveLength(0);
    expect(warnSpy).toHaveBeenCalled();
  });
});

// ---------------------------------------------------------------------------
// Durable subscribe counters (SUB_COUNTS KV) + GET /api/subscribe-counts
// ---------------------------------------------------------------------------

function makeKv(store: Record<string, string> = {}): KVNamespace {
  return {
    async get(key: string) {
      return store[key] ?? null;
    },
    async put(key: string, value: string) {
      store[key] = String(value);
    },
    async delete(key: string) {
      delete store[key];
    },
    async list() {
      return { keys: [], list_complete: true, cursor: "" };
    },
    async getWithMetadata() {
      return { value: null, metadata: null };
    },
  } as unknown as KVNamespace;
}

type FakeCtx = ExecutionContext & { pending: Promise<unknown>[] };

function makeCtx(): FakeCtx {
  const pending: Promise<unknown>[] = [];
  return {
    pending,
    waitUntil(p: Promise<unknown>) {
      pending.push(p);
    },
    passThroughOnException() {},
    props: {},
  } as FakeCtx;
}

async function flushCtx(ctx: FakeCtx): Promise<void> {
  await Promise.all(ctx.pending);
}

describe("POST /api/subscribe SUB_COUNTS counter", () => {
  it("increments only when already=false (new Soft Personal signup)", async () => {
    const store: Record<string, string> = {};
    const kv = makeKv(store);
    const ctx = makeCtx();
    const deps = makeDeps();
    const env = makeEnv({ SUB_COUNTS: kv });
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "new@example.com",
        list: "personal-interest",
        source: "src-nerranetwork",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, env, deps, ctx);
    expect(resp.status).toBe(200);
    await flushCtx(ctx);
    const key = subCountKey("personal-interest", utcDateString());
    expect(store[key]).toBe("1");
    // Counter value is an integer string — never an email or IP.
    expect(Object.keys(store).every((k) => k.startsWith("subs:"))).toBe(true);
    expect(JSON.stringify(store)).not.toContain("@");
    expect(JSON.stringify(store)).not.toContain("new@example.com");
  });

  it("does not increment when alreadySubscribed=true", async () => {
    const store: Record<string, string> = {};
    const kv = makeKv(store);
    const ctx = makeCtx();
    const deps = makeDeps({
      buttondown: {
        subscribe: vi.fn(async () => ({
          ok: true,
          alreadySubscribed: true,
          status: 400,
        })),
        isSubscribed: vi.fn(),
      },
    });
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "returning@example.com",
        list: "personal-interest",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv({ SUB_COUNTS: kv }), deps, ctx);
    expect(resp.status).toBe(200);
    await flushCtx(ctx);
    expect(store).toEqual({});
  });

  it("does not increment on honeypot discard", async () => {
    const store: Record<string, string> = {};
    const kv = makeKv(store);
    const ctx = makeCtx();
    const deps = makeDeps();
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "bot@example.com",
        list: "personal-interest",
        company: "Acme Spam Co",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv({ SUB_COUNTS: kv }), deps, ctx);
    expect(resp.status).toBe(200);
    await flushCtx(ctx);
    expect(deps.buttondown.subscribe).not.toHaveBeenCalled();
    expect(store).toEqual({});
  });

  it("does not increment on Buttondown failure", async () => {
    const store: Record<string, string> = {};
    const kv = makeKv(store);
    const ctx = makeCtx();
    vi.spyOn(console, "warn").mockImplementation(() => {});
    const deps = makeDeps({
      buttondown: {
        subscribe: vi.fn(async () => ({
          ok: false,
          alreadySubscribed: false,
          error: "BUTTONDOWN_HTTP_500",
        })),
        isSubscribed: vi.fn(),
      },
    });
    const req = makeRequest("POST", "https://api.nerranetwork.com/api/subscribe", {
      body: JSON.stringify({
        email: "fail@example.com",
        list: "personal-interest",
      }),
      headers: { "Content-Type": "application/json" },
    });
    const resp = await handleSubscribe(req, makeEnv({ SUB_COUNTS: kv }), deps, ctx);
    expect(resp.status).toBe(502);
    await flushCtx(ctx);
    expect(store).toEqual({});
  });
});

describe("GET /api/subscribe-counts", () => {
  const COUNTS_KEY = "test-counts-key-not-for-production";

  it("returns 401 without x-counts-key", async () => {
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/subscribe-counts?list=personal-interest&days=7",
    );
    const resp = await handleSubscribeCounts(
      req,
      makeEnv({ COUNTS_KEY, SUB_COUNTS: makeKv() }),
    );
    expect(resp.status).toBe(401);
    expect(resp.headers.get("Cache-Control")).toBe("no-store");
    // CORS: allow-listed origin only — never *.
    expect(resp.headers.get("Access-Control-Allow-Origin"))
      .toBe("https://nerranetwork.com");
    expect(resp.headers.get("Access-Control-Allow-Origin")).not.toBe("*");
  });

  it("returns 401 with a wrong x-counts-key", async () => {
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/subscribe-counts?list=personal-interest&days=7",
      { headers: { "x-counts-key": "wrong" } },
    );
    const resp = await handleSubscribeCounts(
      req,
      makeEnv({ COUNTS_KEY, SUB_COUNTS: makeKv() }),
    );
    expect(resp.status).toBe(401);
  });

  it("returns correct daily totals with the key", async () => {
    const today = utcDateString();
    const yesterdayDate = new Date();
    yesterdayDate.setUTCDate(yesterdayDate.getUTCDate() - 1);
    const yesterday = utcDateString(yesterdayDate);
    const store: Record<string, string> = {
      [subCountKey("personal-interest", today)]: "3",
      [subCountKey("personal-interest", yesterday)]: "2",
      // Different list must not bleed into the total.
      [subCountKey("gallery", today)]: "99",
    };
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/subscribe-counts?list=personal-interest&days=2",
      { headers: { "x-counts-key": COUNTS_KEY } },
    );
    const resp = await handleSubscribeCounts(
      req,
      makeEnv({ COUNTS_KEY, SUB_COUNTS: makeKv(store) }),
    );
    expect(resp.status).toBe(200);
    expect(resp.headers.get("Cache-Control")).toBe("no-store");
    const body = await resp.json() as {
      list: string;
      days: { date: string; count: number }[];
      total: number;
    };
    expect(body).toEqual({
      list: "personal-interest",
      days: [
        { date: yesterday, count: 2 },
        { date: today, count: 3 },
      ],
      total: 5,
    });
    // Shape only — no emails / ok / error fields.
    expect(Object.keys(body).sort()).toEqual(["days", "list", "total"]);
    expect(JSON.stringify(body)).not.toContain("@");
  });

  it("reads the shared namespace the counters are written to when SUB_COUNTS is unbound", async () => {
    const store = { [subCountKey("personal-interest", utcDateString())]: "4" };
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/subscribe-counts?list=personal-interest&days=1",
      { headers: { "x-counts-key": COUNTS_KEY } },
    );
    const resp = await handleSubscribeCounts(
      req,
      makeEnv({ COUNTS_KEY, SUB_COUNTS: undefined, RATE_LIMIT_KV: makeKv(store) }),
    );
    expect(((await resp.json()) as { total: number }).total).toBe(4);
  });

  it("answers 503, never zeros, when no namespace is bound", async () => {
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/subscribe-counts?list=personal-interest&days=1",
      { headers: { "x-counts-key": COUNTS_KEY } },
    );
    const resp = await handleSubscribeCounts(
      req,
      makeEnv({ COUNTS_KEY, SUB_COUNTS: undefined, RATE_LIMIT_KV: undefined }),
    );
    expect(resp.status).toBe(503);
  });
});

// ---------------------------------------------------------------------------
// /api/login
// ---------------------------------------------------------------------------

describe("GET /api/login", () => {
  it("emails a magic link when the address is subscribed", async () => {
    const deps = makeDeps();
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/login?email=alice%40example.com",
    );
    const resp = await handleLogin(req, makeEnv(), deps);
    expect(resp.status).toBe(200);
    expect(deps.resend.sendEmail).toHaveBeenCalledOnce();
    const args = (deps.resend.sendEmail as any).mock.calls[0];
    expect(args[2].to).toBe("alice@example.com");
    expect(args[2].subject).toMatch(/sign in/i);
    expect(args[2].html).toContain("https://api.nerranetwork.com/api/magic?token=");
  });

  it("returns the same 200 when the address is NOT subscribed (enumeration-safe)", async () => {
    const deps = makeDeps({
      buttondown: {
        subscribe: vi.fn(),
        isSubscribed: vi.fn(async () => ({ ok: true, exists: false, status: 200 })),
      },
    });
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/login?email=ghost%40example.com",
    );
    const resp = await handleLogin(req, makeEnv(), deps);
    expect(resp.status).toBe(200);
    expect(deps.resend.sendEmail).not.toHaveBeenCalled();
    const body = await resp.json();
    expect(body).toEqual({ ok: true });
  });

  it("400s on invalid email", async () => {
    const req = makeRequest("GET", "https://api.nerranetwork.com/api/login?email=garbage");
    const resp = await handleLogin(req, makeEnv(), makeDeps());
    expect(resp.status).toBe(400);
  });

  it("still returns 200 when the upstream lookup errors (no enumeration via timing)", async () => {
    const deps = makeDeps({
      buttondown: {
        subscribe: vi.fn(),
        isSubscribed: vi.fn(async () => ({ ok: false, exists: false, error: "BUTTONDOWN_DOWN" })),
      },
    });
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/login?email=alice%40example.com",
    );
    const resp = await handleLogin(req, makeEnv(), deps);
    expect(resp.status).toBe(200);
    expect(deps.resend.sendEmail).not.toHaveBeenCalled();
  });
});

// ---------------------------------------------------------------------------
// /api/magic
// ---------------------------------------------------------------------------

describe("GET /api/magic", () => {
  it("302s to /account.html (the member dashboard) and sets the subscriber cookie", async () => {
    const env = makeEnv();
    const token = await signJwt(
      { sub: "alice@example.com", scope: "magic-login", ttlSeconds: 600 },
      SECRET,
    );
    const req = makeRequest(
      "GET",
      `https://api.nerranetwork.com/api/magic?token=${encodeURIComponent(token)}`,
    );
    const resp = await handleMagic(req, env, makeDeps());
    expect(resp.status).toBe(302);
    expect(resp.headers.get("Location")).toBe("https://nerranetwork.com/account.html");
    const setCookie = resp.headers.get("Set-Cookie");
    expect(setCookie).toMatch(/^nn_gallery=/);
    expect(setCookie).toContain("HttpOnly");
    expect(setCookie).toContain("Secure");
    expect(setCookie).toContain("Max-Age=7776000"); // 90 d
  });

  // Dec 28 2026: a link that no longer works lands on the sign-in page,
  // which says so and sends a new one. It was a line of plain text.
  const expectSignInPage = (resp: Response) => {
    expect(resp.status).toBe(302);
    expect(resp.headers.get("Location")).toBe("https://nerranetwork.com/login.html?link=expired");
    expect(resp.headers.get("Set-Cookie")).toBeNull();
  };

  it("sends a missing token to the sign-in page", async () => {
    const req = makeRequest("GET", "https://api.nerranetwork.com/api/magic");
    expectSignInPage(await handleMagic(req, makeEnv(), makeDeps()));
  });

  it("sends an expired token to the sign-in page", async () => {
    const env = makeEnv();
    const now = Math.floor(Date.now() / 1000);
    const token = await signJwt(
      { sub: "alice@example.com", scope: "magic-login", ttlSeconds: 60 },
      SECRET,
      now - 3600,
    );
    const req = makeRequest(
      "GET",
      `https://api.nerranetwork.com/api/magic?token=${encodeURIComponent(token)}`,
    );
    expectSignInPage(await handleMagic(req, env, makeDeps()));
  });

  it("never signs in on a token of another scope (cookie token replayed as magic)", async () => {
    const env = makeEnv();
    const cookieToken = await signJwt(
      { sub: "alice@example.com", scope: "gallery-subscriber", ttlSeconds: 600 },
      SECRET,
    );
    const req = makeRequest(
      "GET",
      `https://api.nerranetwork.com/api/magic?token=${encodeURIComponent(cookieToken)}`,
    );
    expectSignInPage(await handleMagic(req, env, makeDeps()));
  });
});

// ---------------------------------------------------------------------------
// /api/download
// ---------------------------------------------------------------------------

describe("GET /api/download", () => {
  it("streams the R2 object when the JWT cookie is valid", async () => {
    const bytes = new Uint8Array([0xde, 0xad, 0xbe, 0xef]);
    const env = makeEnv({
      GALLERY_BUCKET: makeBucket({
        "tesla/2026-05-24/ep042/abc.jpeg": bytes,
      }),
    });
    const cookie = await signJwt(
      { sub: "alice@example.com", scope: "gallery-subscriber", ttlSeconds: 600 },
      SECRET,
    );
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/download?key=tesla/2026-05-24/ep042/abc.jpeg",
      { headers: { Cookie: `nn_gallery=${cookie}` } },
    );
    const resp = await handleDownload(req, env, makeDeps());
    expect(resp.status).toBe(200);
    expect(resp.headers.get("Content-Disposition")).toContain("attachment");
    expect(resp.headers.get("Content-Disposition")).toContain("abc.jpeg");
    const body = new Uint8Array(await resp.arrayBuffer());
    expect(Array.from(body)).toEqual(Array.from(bytes));
  });

  it("401s when no cookie present", async () => {
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/download?key=tesla/2026-05-24/ep042/abc.jpeg",
    );
    const resp = await handleDownload(req, makeEnv(), makeDeps());
    expect(resp.status).toBe(401);
  });

  it("401s when cookie token has the wrong scope", async () => {
    const env = makeEnv();
    const magicToken = await signJwt(
      { sub: "alice@example.com", scope: "magic-login", ttlSeconds: 600 },
      SECRET,
    );
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/download?key=tesla/2026-05-24/ep042/abc.jpeg",
      { headers: { Cookie: `nn_gallery=${magicToken}` } },
    );
    const resp = await handleDownload(req, env, makeDeps());
    expect(resp.status).toBe(401);
  });

  it("400s on traversal attempt", async () => {
    const cookie = await signJwt(
      { sub: "x@y.z", scope: "gallery-subscriber", ttlSeconds: 600 },
      SECRET,
    );
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/download?key=../etc/passwd",
      { headers: { Cookie: `nn_gallery=${cookie}` } },
    );
    const resp = await handleDownload(req, makeEnv(), makeDeps());
    expect(resp.status).toBe(400);
  });

  it("404s when the object is missing from R2", async () => {
    const cookie = await signJwt(
      { sub: "x@y.z", scope: "gallery-subscriber", ttlSeconds: 600 },
      SECRET,
    );
    const req = makeRequest(
      "GET",
      "https://api.nerranetwork.com/api/download?key=tesla/2026-05-24/ep042/missing.jpeg",
      { headers: { Cookie: `nn_gallery=${cookie}` } },
    );
    const resp = await handleDownload(req, makeEnv(), makeDeps());
    expect(resp.status).toBe(404);
  });
});

describe("POST /api/logout", () => {
  it("clears the session cookie", () => {
    const res = handleLogout(new Request("https://api.example.com/api/logout", { method: "POST" }));
    expect(res.status).toBe(200);
    const sc = res.headers.get("Set-Cookie") || "";
    expect(sc).toContain("nn_gallery=;");
    expect(sc).toContain("Max-Age=0");
    expect(sc).toContain("HttpOnly");
  });
});

// ---------------------------------------------------------------------------
// /api/login-code (Oct 29 2026): the sign-in email's code, for the installed
// app, which keeps its own cookies (an emailed link opens in the browser).
// ---------------------------------------------------------------------------

describe("POST /api/login-code", () => {
  async function emailCode(env: Env) {
    const deps = makeDeps();
    await handleLogin(makeRequest("GET",
      "https://api.nerranetwork.com/api/login?email=alice%40example.com"), env, deps);
    const html = (deps.resend.sendEmail as any).mock.calls[0][2].html as string;
    const text = (deps.resend.sendEmail as any).mock.calls[0][2].text as string;
    const m = /Type this code there instead: (\d{6})/.exec(text);
    expect(m).not.toBeNull();
    expect(html).toContain(m![1].slice(0, 3) + " " + m![1].slice(3));
    return m![1];
  }
  const post = (body: object) => new Request("https://api.nerranetwork.com/api/login-code", {
    method: "POST", headers: { "Content-Type": "application/json", Origin: "https://nerranetwork.com" },
    body: JSON.stringify(body),
  });

  it("the emailed code signs in once, with a verified cookie", async () => {
    const env = makeEnv({ RATE_LIMIT_KV: makeKv() });
    const code = await emailCode(env);
    const ok = await handleLoginCode(post({ email: "Alice@example.com", code }), env, makeDeps());
    expect(ok.status).toBe(200);
    expect(ok.headers.get("Set-Cookie")).toMatch(/nn_gallery=/);
    const again = await handleLoginCode(post({ email: "alice@example.com", code }), env, makeDeps());
    expect(again.status).toBe(401);
  });

  it("five wrong guesses and the code is gone", async () => {
    const store: Record<string, string> = {};
    const env = makeEnv({ RATE_LIMIT_KV: makeKv(store) });
    const code = await emailCode(env);
    const wrong = code === "000000" ? "111111" : "000000";
    for (let i = 0; i < LOGIN_CODE_TRIES; i++) {
      const r = await handleLoginCode(post({ email: "alice@example.com", code: wrong }), env, makeDeps());
      expect(r.status).toBe(401);
    }
    expect(Object.keys(store).some((k) => k.startsWith("login-code:"))).toBe(false);
    const late = await handleLoginCode(post({ email: "alice@example.com", code }), env, makeDeps());
    expect(late.status).not.toBe(200);   // gone (401), or this address's IP is rate limited (429)
  });

  it("is stored hashed, never as the code", async () => {
    const store: Record<string, string> = {};
    const env = makeEnv({ RATE_LIMIT_KV: makeKv(store) });
    const code = await emailCode(env);
    expect(JSON.stringify(store)).not.toContain(code);
  });
});
