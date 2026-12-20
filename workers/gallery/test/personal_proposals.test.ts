/**
 * Nerra Personal review proposals (Dec 15 2026): more/less like this (G),
 * the free weekly edition (B) and the silent-feed list (H).
 */

import { describe, expect, it } from "vitest";
import {
  applyStoryVote,
  ensureWeeklyRecord,
  cleanStoryVotes,
  handlePersonalFeed,
  handleSilentMembers,
  handleWeeklySpecs,
  STORY_VOTES_MAX,
  weeklyEligible,
  type MemberRecord,
} from "../src/personal";
import { audioFetchKey } from "../src/build";
import type { Env } from "../src/types";

class FakeKV {
  store = new Map<string, string>();
  async get(key: string) { return this.store.get(key) ?? null; }
  async put(key: string, value: string) { this.store.set(key, value); }
  async delete(key: string) { this.store.delete(key); }
  async list(opts: { prefix: string; cursor?: string }) {
    const keys = [...this.store.keys()]
      .filter((k) => k.startsWith(opts.prefix))
      .map((name) => ({ name }));
    return { keys, list_complete: true, cursor: undefined };
  }
}

class FakeBucket {
  objects = new Map<string, string>();
  async get(key: string) {
    const body = this.objects.get(key);
    if (body === undefined) return null;
    return {
      body, size: body.length, httpEtag: '"e"',
      text: async () => body,
      writeHttpMetadata: (_h: Headers) => {},
    };
  }
  async head(key: string) { return this.objects.has(key) ? { size: this.objects.get(key)!.length } : null; }
}

const rec = (over: Partial<MemberRecord>): string => JSON.stringify({
  shows: ["tesla", "spacex"], first_name: "Ann", city: "", tier: "none",
  status: "none", updated_at: "", ...over,
});

function envWith(kv: FakeKV, bucket = new FakeBucket()): Env {
  return { RATE_LIMIT_KV: kv, PERSONAL_BUCKET: bucket,
           PERSONAL_ADMIN_TOKEN: "admin-token", PERSONAL_DEMAND_TOKEN: "demand-token" } as unknown as Env;
}

const admin = (path: string, auth = "Bearer admin-token") =>
  new Request(`https://api.example.com${path}`, { headers: { Authorization: auth } });

describe("story votes (G)", () => {
  it("cleans titles, one vote per title, capped", () => {
    const got = cleanStoryVotes([
      { t: "Zephyr  expands", v: 1, d: "2026-12-15" },
      { t: "zephyr expands", v: -1 },
      { t: "<b>", v: 1 }, { t: "x", v: 2 }, "nope",
    ]);
    expect(got).toEqual([{ t: "Zephyr expands", v: 1, d: "2026-12-15" }]);
    const many = Array.from({ length: 50 }, (_, i) => ({ t: `Story ${i}`, v: 1 }));
    expect(cleanStoryVotes(many)).toHaveLength(STORY_VOTES_MAX);
  });

  it("a vote moves its title first; 0 takes it away", () => {
    let list = applyStoryVote([], "A story", 1, "2026-12-15");
    list = applyStoryVote(list, "B story", -1, "2026-12-15");
    expect(list.map((x) => x.t)).toEqual(["B story", "A story"]);
    list = applyStoryVote(list, "a story", -1, "2026-12-16");
    expect(list[0]).toEqual({ t: "a story", v: -1, d: "2026-12-16" });
    expect(list).toHaveLength(2);
    expect(applyStoryVote(list, "B story", 0, "2026-12-16").map((x) => x.t)).toEqual(["a story"]);
  });
});

describe("free weekly edition (B)", () => {
  it("eligible: no active plan, verified record, not turned off", () => {
    expect(weeklyEligible(JSON.parse(rec({})))).toBe(true);
    expect(weeklyEligible(JSON.parse(rec({ status: "active" })))).toBe(false);
    expect(weeklyEligible(JSON.parse(rec({ weekly_off: true })))).toBe(false);
    expect(weeklyEligible(JSON.parse(rec({ created_iat: 123 })))).toBe(false);
  });

  it("mints one token, exports no email or paid field, refuses the demand token", async () => {
    const kv = new FakeKV();
    kv.store.set("member:free@example.com", rec({ topics: ["Nvidia"], tickers: ["NVDA"],
                                                  story_votes: [{ t: "Story", v: 1, d: "" }] }));
    kv.store.set("member:paid@example.com", rec({ status: "active", feed_token: "a".repeat(32) }));
    kv.store.set("member:form@example.com", rec({ created_iat: 5 }));
    const env = envWith(kv);
    expect((await handleWeeklySpecs(admin("/api/admin/weekly-specs", "Bearer demand-token"), env)).status).toBe(401);
    const body = await (await handleWeeklySpecs(admin("/api/admin/weekly-specs"), env)).json() as any;
    expect(body.specs).toHaveLength(1);
    const spec = body.specs[0];
    expect(spec.token).toMatch(/^[a-f0-9]{32}$/);
    expect(JSON.stringify(body)).not.toContain("example.com");
    expect(spec.topics).toBeUndefined();
    expect(spec.tickers).toBeUndefined();
    expect(spec.story_votes).toHaveLength(1);
    expect(kv.store.get(`weeklytok:${spec.token}`)).toBe("free@example.com");
    const again = await (await handleWeeklySpecs(admin("/api/admin/weekly-specs"), env)).json() as any;
    expect(again.specs[0].token).toBe(spec.token);
  });

  it("serves the weekly feed for its own record, never once turned off", async () => {
    const kv = new FakeKV();
    const bucket = new FakeBucket();
    const tok = "c".repeat(32);
    kv.store.set("member:free@example.com", rec({ weekly_token: tok }));
    kv.store.set(`weeklytok:${tok}`, "free@example.com");
    bucket.objects.set(`personal/${tok}/feed.rss`, "<rss/>");
    const env = envWith(kv, bucket);
    const get = () => handlePersonalFeed(
      new Request(`https://api.example.com/api/feed/${tok}/feed.rss`), env, tok, "feed.rss");
    expect((await get()).status).toBe(200);
    kv.store.set("member:free@example.com", rec({ weekly_token: tok, weekly_off: true }));
    expect((await get()).status).toBe(404);
    kv.store.set("member:free@example.com", rec({ weekly_token: "d".repeat(32) }));
    expect((await get()).status).toBe(404);
  });
});

describe("weekly token on first verified sign-in (Dec 20)", () => {
  it("mints a record and token for a newsletter signup with no record", async () => {
    const kv = new FakeKV();
    const env = envWith(kv);
    const got = await ensureWeeklyRecord(env, "new@example.com", null);
    expect(got?.weekly_token).toMatch(/^[0-9a-f]{32}$/);
    expect(kv.store.get(`weeklytok:${got!.weekly_token}`)).toBe("new@example.com");
    const saved = JSON.parse(kv.store.get("member:new@example.com")!);
    expect(weeklyEligible(saved)).toBe(true);
    const body = await (await handleWeeklySpecs(admin("/api/admin/weekly-specs"), env)).json() as any;
    expect(body.specs.map((s: any) => s.token)).toEqual([got!.weekly_token]);
  });

  it("clears an unverified marker, never re-mints, leaves off and paid alone", async () => {
    const kv = new FakeKV();
    const env = envWith(kv);
    const first = await ensureWeeklyRecord(env, "a@example.com", JSON.parse(rec({ created_iat: 5 })));
    expect(first?.created_iat).toBeUndefined();
    const again = await ensureWeeklyRecord(env, "a@example.com", first);
    expect(again?.weekly_token).toBe(first?.weekly_token);
    const off = JSON.parse(rec({ weekly_off: true }));
    expect(await ensureWeeklyRecord(env, "b@example.com", off)).toBe(off);
    const paid = JSON.parse(rec({ status: "active", feed_token: "f".repeat(32) }));
    expect(await ensureWeeklyRecord(env, "c@example.com", paid)).toBe(paid);
    expect(kv.store.has("member:b@example.com")).toBe(false);
    expect(kv.store.has("member:c@example.com")).toBe(false);
  });
});

describe("silent members (H)", () => {
  it("lists active members with no fetch in the window, admin token only", async () => {
    const kv = new FakeKV();
    kv.store.set("member:a@example.com", rec({ status: "active", feed_token: "a".repeat(32), first_name: "Ann" }));
    kv.store.set("member:b@example.com", rec({ status: "active", feed_token: "b".repeat(32), first_name: "Bo" }));
    kv.store.set("member:c@example.com", rec({ status: "cancelled", feed_token: "e".repeat(32) }));
    kv.store.set(audioFetchKey("a".repeat(32)), "2026-12-14");
    kv.store.set(audioFetchKey("b".repeat(32)), "2026-12-01");
    const env = envWith(kv);
    const now = new Date("2026-12-15T18:00:00Z");
    expect((await handleSilentMembers(admin("/api/admin/personal-silent", "Bearer demand-token"), env, now)).status).toBe(401);
    const body = await (await handleSilentMembers(admin("/api/admin/personal-silent"), env, now)).json() as any;
    expect(body.silent).toEqual([{ first_name: "Bo", email: "b@example.com", last_fetched: "2026-12-01" }]);
  });
});
