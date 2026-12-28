/**
 * A free account's Sunday edition reaches the person it is made for
 * (Dec 28 2026, subscriptions review).
 *
 * Read that day: six welcome emails sent, no free reader ever signed in with
 * a link, no edition ever made. My Nerra promised one to everybody who had
 * signed up on a form, the welcome email led to a sign-in form, and the feed
 * could not be added before the first Sunday.
 */
import { describe, expect, it, vi } from "vitest";
import { handleMagic, handleSubscribe } from "../src/handlers";
import { signJwt, verifyJwt } from "../src/jwt";
import {
  handleAccount, handlePersonalFeed, handlePreferences, handleWeeklySpecs, welcomeFeedXml,
} from "../src/personal";
import { REPLY_TO, sendEmail } from "../src/resend";
import type { Env, HandlerDeps } from "../src/types";
import { WELCOME_HTML, WELCOME_TEXT } from "../src/welcome-email.generated";

const SECRET = "test-secret-not-for-production-use";
const READER = "reader@example.com";
const ACCOUNT = "https://nerranetwork.com/account.html";

class FakeKV {
  store = new Map<string, string>();
  async get(key: string) { return this.store.get(key) ?? null; }
  async put(key: string, value: string) { this.store.set(key, value); }
  async delete(key: string) { this.store.delete(key); }
  async list(opts: { prefix: string }) {
    const keys = [...this.store.keys()].filter((k) => k.startsWith(opts.prefix))
      .map((name) => ({ name }));
    return { keys, list_complete: true, cursor: undefined };
  }
}

class FakeBucket {
  objects = new Map<string, string>();
  down = false;
  async head(key: string) {
    if (this.down) throw new Error("R2 is down");
    return this.objects.has(key) ? { size: this.objects.get(key)!.length } : null;
  }
  async get(key: string) {
    const body = this.objects.get(key);
    if (this.down || body === undefined) return null;
    return { body, size: body.length, httpEtag: '"e"', text: async () => body,
             writeHttpMetadata: (_h: Headers) => {} };
  }
  async put(key: string, value: string) { this.objects.set(key, value); }
}

function world() {
  const kv = new FakeKV();
  const bucket = new FakeBucket();
  const env = {
    JWT_SECRET: SECRET, BUTTONDOWN_API_KEY: "x", RESEND_API_KEY: "x",
    RESEND_FROM_EMAIL: "x@example.com", WELCOME_EMAIL: "on", PERSONAL_ADMIN_TOKEN: "admin",
    RATE_LIMIT_KV: kv, PERSONAL_BUCKET: bucket,
  } as unknown as Env;
  const sent: { to: string; html: string; text?: string }[] = [];
  const deps = {
    buttondown: {
      subscribe: vi.fn(async () => ({ ok: true, alreadySubscribed: false, status: 201 })),
      isSubscribed: vi.fn(async () => ({ ok: true, exists: true, status: 200 })),
    },
    resend: { sendEmail: vi.fn(async (_k: string, _f: string, mail: any) => {
      sent.push(mail);
      return { ok: true, status: 200 };
    }) },
  } as unknown as HandlerDeps;
  return { kv, bucket, env, deps, sent };
}

const cookieOf = (res: Response) => /nn_gallery=[^;]+/.exec(res.headers.get("Set-Cookie") || "")![0];

/** A reader signs up on a form; the welcome email is sent before it answers. */
async function signUp(w: ReturnType<typeof world>) {
  const waits: Promise<unknown>[] = [];
  const res = await handleSubscribe(new Request("https://api.nerranetwork.com/api/subscribe", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: READER, list: "member" }),
  }), w.env, w.deps, { waitUntil: (p: Promise<unknown>) => waits.push(p) } as unknown as ExecutionContext);
  await Promise.all(waits);
  return cookieOf(res);
}

const account = async (w: ReturnType<typeof world>, cookie: string) =>
  await (await handleAccount(new Request("https://api.nerranetwork.com/api/account",
    { headers: { Cookie: cookie } }), w.env)).json() as any;

const open = (w: ReturnType<typeof world>, url: string) =>
  handleMagic(new Request(url), w.env, w.deps);

const specs = async (w: ReturnType<typeof world>) =>
  (await (await handleWeeklySpecs(new Request("https://api.nerranetwork.com/api/admin/weekly-specs",
    { headers: { Authorization: "Bearer admin" } }), w.env)).json() as any).specs as any[];

const emailLinks = (html: string) => [...html.matchAll(/href="([^"]*\/api\/magic[^"]*)"/g)]
  .map((m) => m[1].replace(/&amp;/g, "&"));

describe("signing up on a form and opening the welcome email", () => {
  it("goes from the form to a feed with something in it", async () => {
    const w = world();
    const formCookie = await signUp(w);

    // Signed in by the form alone: the page is told what is missing, and
    // nothing is promised or made for an address nobody has confirmed.
    expect((await account(w, formCookie)).member.weekly)
      .toEqual({ on: true, needs_link: true, feed_url: null, latest: null });
    expect(await specs(w)).toHaveLength(0);

    // One tap in the welcome email.
    expect(w.sent.map((m) => m.to)).toEqual([READER]);
    const res = await open(w, emailLinks(w.sent[0].html)[0]);
    const cookie = cookieOf(res);
    const weekly = (await account(w, cookie)).member.weekly;
    expect(weekly).toMatchObject({ on: true, needs_link: false, latest: null });
    expect(await specs(w)).toHaveLength(1);

    // The feed answers now, not after the first Sunday.
    const token = /\/api\/feed\/([0-9a-f]{32})\/feed\.rss$/.exec(weekly.feed_url)![1];
    const feed = await handlePersonalFeed(new Request(weekly.feed_url), w.env, token, "feed.rss");
    expect(feed.status).toBe(200);
    const xml = await feed.text();
    expect(xml).toContain("<title>Your Nerra Sunday</title>");
    expect(xml).toContain("first Sunday edition is on its way");
    expect(xml).toContain('type="audio/mpeg"');
    expect(xml).not.toContain("subscription");
  });

  it("keeps the shows picked before the address was confirmed", async () => {
    const w = world();
    const formCookie = await signUp(w);
    await handlePreferences(new Request("https://api.nerranetwork.com/api/account/preferences", {
      method: "POST", headers: { Cookie: formCookie, "Content-Type": "application/json" },
      body: JSON.stringify({ shows: ["tesla", "mag7"], first_name: "Ann" }),
    }), w.env);
    expect((await account(w, formCookie)).member.weekly.needs_link).toBe(true);
    const cookie = cookieOf(await open(w, emailLinks(w.sent[0].html)[0]));
    const got = await account(w, cookie);
    expect(got.member.preferences.shows).toEqual(["tesla", "mag7"]);
    expect((await specs(w))[0].shows).toEqual(["tesla", "mag7"]);
    expect([...w.bucket.objects.values()][0]).toContain("Ann's Nerra Sunday");
  });

  it("every My Nerra link in the email signs in, and lands where the plain one did", async () => {
    const w = world();
    await signUp(w);
    const plain = [...WELCOME_HTML.matchAll(/href="(https:\/\/nerranetwork\.com\/account\.html[^"]*)"/g)]
      .map((m) => m[1].replace(/&amp;/g, "&"));
    expect(plain.length).toBeGreaterThanOrEqual(3);
    const { html, text } = w.sent[0];
    expect(html).not.toContain(ACCOUNT);
    expect(text).not.toContain(ACCOUNT);
    const landed: string[] = [];
    for (const url of emailLinks(html)) {
      const res = await open(w, url);
      expect(res.status).toBe(302);
      const claims = (await verifyJwt(decodeURIComponent(cookieOf(res).split("=")[1]), SECRET)).claims;
      expect(claims).toMatchObject({ sub: READER, v: 1 });
      landed.push(res.headers.get("Location")!);
    }
    expect(landed).toEqual(plain);
    const inText = [...text!.matchAll(/https:\/\/api\.nerranetwork\.com\/api\/magic[^\s)]*/g)].map((m) => m[0]);
    expect(inText).toHaveLength((WELCOME_TEXT.match(/account\.html/g) || []).length);
    expect((await open(w, inText[0])).headers.get("Location")).toBe(plain[0]);
  });

  it("the link outlives a weekend and then leads to the sign-in page", async () => {
    const w = world();
    await signUp(w);
    const token = new URL(emailLinks(w.sent[0].html)[0]).searchParams.get("token")!;
    const { exp, iat } = (await verifyJwt(token, SECRET)).claims as any;
    expect(exp - iat).toBe(72 * 3600);
    const old = await signJwt({ sub: READER, scope: "magic-login", ttlSeconds: 60 }, SECRET, iat - 3600);
    const res = await open(w, `https://api.nerranetwork.com/api/magic?token=${old}&next=%23customize`);
    expect(res.headers.get("Location")).toBe("https://nerranetwork.com/login.html?link=expired");
    expect(res.headers.get("Set-Cookie")).toBeNull();
  });
});

describe("a sign-in link never leads off the account page", () => {
  it("follows campaign tags and an anchor, and nothing else", async () => {
    const w = world();
    const token = await signJwt({ sub: READER, scope: "magic-login", ttlSeconds: 600 }, SECRET);
    const land = async (next: string) => (await open(w,
      `https://api.nerranetwork.com/api/magic?token=${token}&next=${encodeURIComponent(next)}`))
      .headers.get("Location");
    expect(await land("#email")).toBe(`${ACCOUNT}#email`);
    expect(await land("?utm_source=newsletter&utm_content=body")).toBe(
      `${ACCOUNT}?utm_source=newsletter&utm_content=body`);
    for (const bad of ["https://evil.example", "//evil.example", ".evil.example", "@evil.example",
                       "?joined=1", "?utm_source=x\r\nSet-Cookie: a=b", "#a b", "#<script>"]) {
      expect(await land(bad)).toBe(ACCOUNT);
    }
  });
});

describe("the feed before the first Sunday", () => {
  async function verified(w: ReturnType<typeof world>) {
    const token = await signJwt({ sub: READER, scope: "gallery-subscriber", v: 1, ttlSeconds: 600 }, SECRET);
    return `nn_gallery=${encodeURIComponent(token)}`;
  }

  it("never writes over an edition the builder made", async () => {
    const w = world();
    const cookie = await verified(w);
    const url = (await account(w, cookie)).member.weekly.feed_url as string;
    const base = `personal/${url.split("/").at(-2)}`;
    w.bucket.objects.set(`${base}/feed.rss`, "<rss>real</rss>");
    w.bucket.objects.set(`${base}/episodes.json`, JSON.stringify({ episodes: [{ date: "2027-01-03" }] }));
    expect((await account(w, cookie)).member.weekly)
      .toEqual({ on: true, needs_link: false, feed_url: url, latest: "2027-01-03" });
    expect(w.bucket.objects.get(`${base}/feed.rss`)).toBe("<rss>real</rss>");
  });

  it("opens the account page without the feed when storage is down", async () => {
    const w = world();
    w.bucket.down = true;
    const got = await account(w, await verified(w));
    expect(got.ok).toBe(true);
    expect(got.member.weekly).toMatchObject({ needs_link: false, feed_url: null });
  });

  it("offers nothing once the reader turned it off", async () => {
    const w = world();
    const cookie = await verified(w);
    await account(w, cookie);
    const [key] = [...w.kv.store.keys()].filter((k) => k.startsWith("member:"));
    w.kv.store.set(key, JSON.stringify({ ...JSON.parse(w.kv.store.get(key)!), weekly_off: true }));
    expect((await account(w, cookie)).member.weekly)
      .toEqual({ on: false, needs_link: false, feed_url: null, latest: null });
  });

  it("says Sunday, and the paid feed still says Daily", () => {
    const token = "a".repeat(32);
    const sunday = welcomeFeedXml(token, "Ann", true);
    expect(sunday).toContain("Ann's Nerra Sunday");
    expect(sunday).not.toContain("Nerra Daily");
    expect(sunday).toContain("<itunes:block>yes</itunes:block>");
    const daily = welcomeFeedXml(token, "Ann");
    expect(daily).toContain("Ann's Nerra Daily");
    expect(daily).toContain("Welcome to Nerra Personal");
  });
});

describe("a reply to any of our emails", () => {
  it("goes to the address the site gives, unless the email names another", async () => {
    const bodies: any[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
      bodies.push(JSON.parse(String(init.body)));
      return new Response("{}", { status: 200 });
    }));
    try {
      const mail = { to: READER, subject: "s", html: "h" };
      await sendEmail("key", "x@example.com", mail);
      await sendEmail("key", "x@example.com", { ...mail, replyTo: "other@example.org" });
    } finally {
      vi.unstubAllGlobals();
    }
    expect(bodies.map((b) => b.reply_to)).toEqual([REPLY_TO, "other@example.org"]);
    expect(REPLY_TO).toBe("hello@nerranetwork.com");
  });
});
