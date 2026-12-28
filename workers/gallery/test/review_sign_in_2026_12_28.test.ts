/**
 * App Review's sign-in in the iPhone and iPad app (Dec 28 2026,
 * src/review_sign_in.ts): one address with a fixed code, so the code can
 * stand in Apple's review notes before the review starts.
 *
 * What these pin: it is off without both secrets, it can only ever open an
 * "appreview" address at our own domain, the website's sign-in does not take
 * it, wrong codes count, a revocation ends it, nothing is emailed to it, and
 * neither value reaches a log line.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import FIXTURES from "./fixtures/iap_fixtures.json";
import {
  handleLogin, handleLoginCode, LOGIN_CODE_FAILURES_PER_EMAIL_HOUR,
} from "../src/handlers";
import { handleIap } from "../src/iap";
import { signJwt } from "../src/jwt";
import { handleAccount, sessionFromCookie } from "../src/personal";
import { reviewSignIn } from "../src/review_sign_in";
import type { Env, HandlerDeps } from "../src/types";

const SECRET = "test-secret-test-secret-test-secret!";
const REVIEWER = "appreview-k7m2q9@nerranetwork.com";
const CODE = "730418";
const ON = { APP_REVIEW_EMAIL: REVIEWER, APP_REVIEW_CODE: CODE };

class FakeKV {
  store = new Map<string, string>();
  async get(key: string) { return this.store.get(key) ?? null; }
  async put(key: string, value: string) { this.store.set(key, value); }
  async delete(key: string) { this.store.delete(key); }
}

const kvOf = (e: Env) => e.RATE_LIMIT_KV as unknown as FakeKV;

function env(over: Record<string, unknown> = {}): Env {
  return {
    JWT_SECRET: SECRET, BUTTONDOWN_API_KEY: "", RESEND_API_KEY: "rs",
    RESEND_FROM_EMAIL: "hello@nerranetwork.com",
    RATE_LIMIT_KV: new FakeKV() as unknown as KVNamespace,
    PERSONAL_BUCKET: { head: async () => null, put: async () => undefined } as unknown as R2Bucket,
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

let connection = 0;
/** Each request from a connection of its own, so only the per-address limit counts. */
const post = (path: string, body: unknown, headers: Record<string, string> = {}) =>
  new Request(`https://api.nerranetwork.com${path}`, {
    method: "POST", body: JSON.stringify(body),
    headers: { "Content-Type": "application/json",
      "CF-Connecting-IP": `198.51.100.${++connection % 250}`, ...headers },
  });

const signIn = (e: Env, body: Record<string, unknown> = {}) => handleLoginCode(
  post("/api/login-code", { email: REVIEWER, code: CODE, client: "app", ...body }), e, deps());

afterEach(() => vi.restoreAllMocks());

describe("App Review's sign-in", () => {
  it("is off until both secrets are set", async () => {
    for (const over of [{}, { APP_REVIEW_EMAIL: REVIEWER }, { APP_REVIEW_CODE: CODE },
      { ...ON, APP_REVIEW_CODE: "" }, { ...ON, APP_REVIEW_CODE: "12345" },
      { ...ON, APP_REVIEW_CODE: "let-me-in" }]) {
      expect(reviewSignIn(env(over))).toBeNull();
      expect((await signIn(env(over))).status).toBe(401);
    }
  });

  it("can never put a fixed code on anyone else's account", async () => {
    for (const address of ["listener@example.com", "hello@nerranetwork.com",
      "appreview@example.com", "appreview@nerranetwork.com.example.com",
      "x-appreview@nerranetwork.com", "appreview@nerranetwork.com, listener@example.com"]) {
      const e = env({ APP_REVIEW_EMAIL: address, APP_REVIEW_CODE: CODE });
      expect(reviewSignIn(e)).toBeNull();
      expect((await signIn(e, { email: address })).status).not.toBe(200);
    }
    // Switched on, the code opens its own address only.
    const e = env(ON);
    expect((await signIn(e, { email: "listener@example.com" })).status).toBe(401);
  });

  it("opens the reviewer's account in the app, as often as it is asked", async () => {
    const e = env(ON);
    for (let i = 0; i < 2; i++) {
      const res = await signIn(e, { email: ` ${REVIEWER.toUpperCase()} ` });
      expect(res.status).toBe(200);
      const { token } = await res.json() as { token: string };
      const request = new Request("https://api.nerranetwork.com/api/account",
        { headers: { Authorization: `Bearer ${token}` } });
      expect(await sessionFromCookie(request, e)).toMatchObject({ email: REVIEWER, verified: true });
      const account = await (await handleAccount(request, e)).json() as any;
      expect(account.member.status).toBe("none");
    }
  });

  it("is not a sign-in on the website", async () => {
    const res = await signIn(env(ON), { client: undefined });
    expect(res.status).toBe(401);
    expect(res.headers.get("Set-Cookie")).toBeNull();
  });

  it("counts wrong codes like anybody's", async () => {
    const e = env(ON);
    for (let i = 0; i < LOGIN_CODE_FAILURES_PER_EMAIL_HOUR; i++) {
      expect((await signIn(e, { code: "000000" })).status).toBe(401);
    }
    expect((await signIn(e)).status).toBe(429);
  });

  it("ends with a revocation", async () => {
    const e = env(ON);
    kvOf(e).store.set(`revoke:${REVIEWER}`, "2026-12-28");
    expect((await signIn(e)).status).toBe(403);
  });

  it("asks for no mailbox: the sign-in email is not sent, and the answer is the usual one", async () => {
    const d = deps();
    const res = await handleLogin(post("/api/login", { email: REVIEWER }), env(ON), d);
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ ok: true });
    expect(d.resend.sendEmail).not.toHaveBeenCalled();
    // Off, or for anybody else, the email goes out as before.
    await handleLogin(post("/api/login", { email: "listener@example.com" }), env(ON), d);
    await handleLogin(post("/api/login", { email: REVIEWER }), env(), d);
    expect(d.resend.sendEmail).toHaveBeenCalledTimes(2);
  });

  it("buys a plan without the plan's welcome email", async () => {
    vi.spyOn(console, "log").mockImplementation(() => {});
    const buy = async (email: string) => {
      const e = env({ ...ON, APPLE_IAP: "on" });
      const mail = deps();
      const session = await signJwt(
        { sub: email, scope: "gallery-subscriber", ttlSeconds: 3600, v: 1 }, SECRET);
      const res = await handleIap(
        post("/api/app/iap", { transaction: (FIXTURES as any).transactions.sandbox },
          { Authorization: `Bearer ${session}` }),
        e, { jws: { roots: [FIXTURES.root_sha256], now: FIXTURES.now }, mail });
      expect(res.status).toBe(200);
      expect(JSON.parse(kvOf(e).store.get(`member:${email}`)!).status).toBe("active");
      return (mail.resend.sendEmail as any).mock.calls.length;
    };
    expect(await buy("listener@example.com")).toBe(1);
    expect(await buy(REVIEWER)).toBe(0);
  });

  it("keeps the address and the code out of the log", async () => {
    const lines: string[] = [];
    for (const level of ["log", "warn", "error"] as const) {
      vi.spyOn(console, level).mockImplementation((...args) => { lines.push(args.join(" ")); });
    }
    const e = env(ON);
    await handleLogin(post("/api/login", { email: REVIEWER }), e, deps());
    await signIn(e, { code: "000000" });
    await signIn(e);
    expect(lines.join("\n")).not.toMatch(new RegExp(`${REVIEWER}|${CODE}`));
  });
});
