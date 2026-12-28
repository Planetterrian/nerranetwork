/**
 * The Nerra Daily welcome email (Dec 1 2026): off by default, once per
 * address, brand-new subscribers only, never in the way of the signup.
 */
import { describe, expect, it, vi } from "vitest";
import { handleSubscribe, sendWelcomeEmail, welcomeKey } from "../src/handlers";
import { WELCOME_HTML, WELCOME_SUBJECT, WELCOME_TEXT } from "../src/welcome-email.generated";
import type { ButtondownClient, Env, HandlerDeps, ResendClient } from "../src/types";

const HOST = "api.nerranetwork.com";

function makeKv(): KVNamespace & { store: Map<string, string> } {
  const store = new Map<string, string>();
  return {
    store,
    async get(key: string) { return store.has(key) ? store.get(key)! : null; },
    async put(key: string, value: string) { store.set(key, value); },
    async delete(key: string) { store.delete(key); },
  } as unknown as KVNamespace & { store: Map<string, string> };
}

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    GALLERY_BUCKET: {} as R2Bucket,
    JWT_SECRET: "test-secret-not-for-production-use",
    BUTTONDOWN_API_KEY: "fake-bd",
    RESEND_API_KEY: "fake-rs",
    RESEND_FROM_EMAIL: "Patrick at Nerra <hello@nerranetwork.com>",
    ...overrides,
  };
}

function makeDeps(already = false): HandlerDeps {
  const buttondown: ButtondownClient = {
    subscribe: vi.fn(async () => ({ ok: true, alreadySubscribed: already, status: 201 })),
    isSubscribed: vi.fn(async () => ({ ok: true, exists: true, status: 200 })),
  };
  const resend: ResendClient = {
    sendEmail: vi.fn(async () => ({ ok: true, id: "msg_1", status: 200 })),
  };
  return { buttondown, resend };
}

function subscribeRequest(email: string): Request {
  return new Request("https://gallery.nerranetwork.com/api/subscribe", {
    method: "POST",
    headers: { Origin: "https://nerranetwork.com", "Content-Type": "application/json" },
    body: JSON.stringify({ email, list: "member" }),
  });
}

async function subscribe(env: Env, deps: HandlerDeps, email: string) {
  const waits: Promise<unknown>[] = [];
  const ctx = { waitUntil: (p: Promise<unknown>) => waits.push(p) } as unknown as ExecutionContext;
  const resp = await handleSubscribe(subscribeRequest(email), env, deps, ctx);
  await Promise.all(waits);
  return resp;
}

describe("the welcome email content", () => {
  it("is the generated Nerra Daily welcome", () => {
    expect(WELCOME_SUBJECT).toBe("Welcome to Nerra Daily");
    expect(WELCOME_HTML.startsWith("<!doctype html>")).toBe(true);
    expect(WELCOME_HTML).toContain("Hi There,");
    expect(WELCOME_TEXT).toContain("Sincerely,");
    expect(WELCOME_TEXT).not.toContain("<");
  });
});

describe("sendWelcomeEmail", () => {
  it("is off unless WELCOME_EMAIL is exactly on", async () => {
    for (const v of [undefined, "", "1", "true", "ON", "yes"]) {
      const deps = makeDeps();
      const env = makeEnv({ WELCOME_EMAIL: v as string | undefined, RATE_LIMIT_KV: makeKv() });
      expect(await sendWelcomeEmail(env, deps, HOST, "a@example.com")).toBe("off");
      expect(deps.resend.sendEmail).not.toHaveBeenCalled();
    }
  });

  it("sends nothing without the KV binding", async () => {
    const deps = makeDeps();
    expect(await sendWelcomeEmail(makeEnv({ WELCOME_EMAIL: "on" }), deps, HOST, "a@example.com")).toBe("no_kv");
    expect(deps.resend.sendEmail).not.toHaveBeenCalled();
  });

  it("sends once per address and stores a hash, never the address", async () => {
    const kv = makeKv();
    const deps = makeDeps();
    const env = makeEnv({ WELCOME_EMAIL: "on", RATE_LIMIT_KV: kv });
    expect(await sendWelcomeEmail(env, deps, HOST, "a@example.com")).toBe("sent");
    expect(await sendWelcomeEmail(env, deps, HOST, "A@Example.com ")).toBe("already_sent");
    expect(deps.resend.sendEmail).toHaveBeenCalledOnce();
    const args = (deps.resend.sendEmail as any).mock.calls[0];
    expect(args[2]).toMatchObject({ to: "a@example.com", subject: WELCOME_SUBJECT });
    expect([...kv.store.keys()].some((k) => k.includes("example.com"))).toBe(false);
    expect(kv.store.has(await welcomeKey("a@example.com"))).toBe(true);
    expect(args[2].replyTo).toBeUndefined();
  });

  it("sets a reply-to address only when WELCOME_REPLY_TO is set", async () => {
    const deps = makeDeps();
    const env = makeEnv({ WELCOME_EMAIL: "on", RATE_LIMIT_KV: makeKv(), WELCOME_REPLY_TO: "patrick@example.org" });
    await sendWelcomeEmail(env, deps, HOST, "c@example.com");
    expect((deps.resend.sendEmail as any).mock.calls[0][2].replyTo).toBe("patrick@example.org");
  });

  it("does not retry a failed send into a second email", async () => {
    const kv = makeKv();
    const deps = makeDeps();
    (deps.resend.sendEmail as any).mockResolvedValueOnce({ ok: false, error: "RESEND_HTTP_500", status: 500 });
    const env = makeEnv({ WELCOME_EMAIL: "on", RATE_LIMIT_KV: kv });
    expect(await sendWelcomeEmail(env, deps, HOST, "b@example.com")).toBe("send_failed");
    expect(await sendWelcomeEmail(env, deps, HOST, "b@example.com")).toBe("already_sent");
    expect(deps.resend.sendEmail).toHaveBeenCalledOnce();
  });
});

describe("handleSubscribe and the welcome", () => {
  it("welcomes a brand-new subscriber when on", async () => {
    const deps = makeDeps(false);
    const resp = await subscribe(makeEnv({ WELCOME_EMAIL: "on", RATE_LIMIT_KV: makeKv() }), deps, "new@example.com");
    expect(resp.status).toBe(200);
    expect(deps.resend.sendEmail).toHaveBeenCalledOnce();
  });

  it("never welcomes a returning subscriber", async () => {
    const deps = makeDeps(true);
    await subscribe(makeEnv({ WELCOME_EMAIL: "on", RATE_LIMIT_KV: makeKv() }), deps, "old@example.com");
    expect(deps.resend.sendEmail).not.toHaveBeenCalled();
  });

  it("sends nothing when off, the default", async () => {
    const deps = makeDeps(false);
    const resp = await subscribe(makeEnv({ RATE_LIMIT_KV: makeKv() }), deps, "new@example.com");
    expect(resp.status).toBe(200);
    expect(deps.resend.sendEmail).not.toHaveBeenCalled();
  });

  it("a failing send never fails the signup", async () => {
    const deps = makeDeps(false);
    (deps.resend.sendEmail as any).mockRejectedValueOnce(new Error("boom"));
    const resp = await subscribe(makeEnv({ WELCOME_EMAIL: "on", RATE_LIMIT_KV: makeKv() }), deps, "new@example.com");
    expect(resp.status).toBe(200);
  });
});
