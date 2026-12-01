/**
 * First touch on a signup (Dec 1 2026; Planetterrian attribution
 * convention v1). The browser sends the first visit's seven fields; the
 * Worker cleans them and keeps them as Buttondown metadata on a new
 * subscriber, and logs only the campaign id (which names an episode and a
 * surface, never a person).
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import {
  FIRST_TOUCH_FIELDS,
  handleSubscribe,
  sanitizeFirstTouch,
} from "../src/handlers";
import type { ButtondownClient, Env, HandlerDeps, ResendClient } from "../src/types";

function makeEnv(): Env {
  return {
    JWT_SECRET: "test-secret-not-for-production-use",
    BUTTONDOWN_API_KEY: "fake-bd",
    RESEND_API_KEY: "fake-rs",
    RESEND_FROM_EMAIL: "gallery@nerranetwork.com",
  } as unknown as Env;
}

function makeDeps(): HandlerDeps {
  const buttondown: ButtondownClient = {
    subscribe: vi.fn(async () => ({ ok: true, alreadySubscribed: false, status: 201 })),
    isSubscribed: vi.fn(async () => ({ ok: true, exists: true, status: 200 })),
  };
  const resend: ResendClient = {
    sendEmail: vi.fn(async () => ({ ok: true, id: "m", status: 200 })),
  };
  return { buttondown, resend };
}

function post(body: unknown): Request {
  return new Request("https://api.nerranetwork.com/api/subscribe", {
    method: "POST",
    body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", Origin: "https://nerranetwork.com" },
  });
}

const TOUCH = {
  first_touch_source: "youtube",
  first_touch_medium: "short",
  first_touch_campaign: "nn-tesla-en-short-ep700-email",
  first_touch_content: "description",
  first_touch_referrer: "www.youtube.com",
  first_touch_landing: "/nerra-daily.html",
  first_touch_at: "2026-12-01T12:00:00.000Z",
};

afterEach(() => vi.restoreAllMocks());

describe("sanitizeFirstTouch", () => {
  it("keeps the seven convention fields as sent when they are clean", () => {
    expect(sanitizeFirstTouch(TOUCH)).toEqual(TOUCH);
    expect(FIRST_TOUCH_FIELDS).toHaveLength(7);
  });

  it("drops unknown keys and re-cleans every value", () => {
    const out = sanitizeFirstTouch({
      ...TOUCH,
      email: "someone@example.com",
      first_touch_campaign: "NN Tesla <script>",
      first_touch_referrer: "https://evil.example/path",
      first_touch_landing: "/blog/tesla/ep700.html?email=a@b.c",
      first_touch_at: "not a date",
    });
    expect(Object.keys(out)).not.toContain("email");
    expect(out.first_touch_campaign).toBe("nn_tesla_script_");
    expect(out.first_touch_referrer).toBeUndefined();
    expect(out.first_touch_landing).toBe("/blog/tesla/ep700.html");
    expect(out.first_touch_at).toBeUndefined();
    expect(JSON.stringify(out)).not.toMatch(/@/);
  });

  it("returns nothing for a missing or malformed value", () => {
    expect(sanitizeFirstTouch(undefined)).toEqual({});
    expect(sanitizeFirstTouch("youtube")).toEqual({});
    expect(sanitizeFirstTouch([TOUCH])).toEqual({});
  });
});

describe("POST /api/subscribe with a first touch", () => {
  it("keeps it as Buttondown metadata beside first_name", async () => {
    const deps = makeDeps();
    const resp = await handleSubscribe(post({
      email: "new@example.com", list: "member", source: "src-youtube",
      first_name: "Pat", first_touch: TOUCH,
    }), makeEnv(), deps);
    expect(resp.status).toBe(200);
    const meta = (deps.buttondown.subscribe as any).mock.calls[0][3];
    expect(meta).toEqual({ ...TOUCH, first_name: "Pat" });
    // buttondown.subscribe keeps at most eight metadata keys.
    expect(Object.keys(meta).length).toBeLessThanOrEqual(8);
  });

  it("logs the campaign id and nothing personal", async () => {
    const spy = vi.spyOn(console, "log").mockImplementation(() => {});
    await handleSubscribe(post({
      email: "log@example.com", list: "member", source: "src-youtube",
      first_touch: TOUCH,
    }), makeEnv(), makeDeps());
    const line = spy.mock.calls.map((a: any[]) => String(a[0]))
      .find((l) => l.includes("subscribe_ok")) as string;
    expect(JSON.parse(line).first_touch_campaign).toBe("nn-tesla-en-short-ep700-email");
    expect(line).not.toMatch(/@/);
    expect(line).not.toContain("youtube.com");
  });

  it("sends no metadata when the browser kept no first touch", async () => {
    const deps = makeDeps();
    await handleSubscribe(post({ email: "x@example.com", list: "member" }),
      makeEnv(), deps);
    expect((deps.buttondown.subscribe as any).mock.calls[0][3]).toBeUndefined();
  });
});
