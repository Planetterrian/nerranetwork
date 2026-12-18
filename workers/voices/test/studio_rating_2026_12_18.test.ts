import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker, { studioRating } from "../src/index";

// Dec 18 2026 — the guest's 1-5 as the room ends. One survey answer had come
// back from fifteen guests by email a day later; the studio asks while the
// page is still in front of them.

const IV = "11111111-1111-1111-1111-111111111111";
const RUN = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
type Call = { method: string; url: string; body: any };

const env = (): any => ({ SUPABASE_URL: "https://sb.test", SUPABASE_SERVICE_KEY: "svc",
  ADMIN_TOKEN: "admin-token-admin-token" });

function fakeFetch(respond: (c: Call) => any) {
  const calls: Call[] = [];
  const fn = vi.fn(async (input: any, init?: any) => {
    const url = typeof input === "string" ? input : input.url;
    const method = (init?.method ?? "GET").toUpperCase();
    let body: any = null;
    if (init?.body && typeof init.body === "string") {
      try { body = JSON.parse(init.body); } catch { body = init.body; }
    }
    const call = { method, url, body };
    calls.push(call);
    return new Response(JSON.stringify(respond(call) ?? []), { status: 200 });
  });
  return { fn, calls };
}

const post = (body: unknown) => new Request("https://api.nerranetwork.com/voices/studio-rating", {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const table = (url: string) => url.replace("https://sb.test/rest/v1/", "").split("?")[0];

beforeEach(() => { vi.restoreAllMocks(); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("studioRating", () => {
  it("keeps a whole 1 to 5 and a capped note", () => {
    expect(studioRating({ rating: 4 })).toEqual({ rating: 4, note: null });
    expect(studioRating({ rating: "5", note: "  good  " })).toEqual({ rating: 5, note: "good" });
    expect(studioRating({ rating: 3, note: "x".repeat(2000) })!.note!.length).toBe(600);
  });
  it("refuses anything else", () => {
    for (const bad of [{}, { rating: 0 }, { rating: 6 }, { rating: "yes" }, null]) {
      expect(studioRating(bad)).toBeNull();
    }
  });
});

describe("/voices/studio-rating", () => {
  const room = (run: Record<string, unknown> | null, pkg: Record<string, unknown> | null = null) =>
    fakeFetch((c) => {
      const t = table(c.url);
      if (c.method === "GET" && t === "interview_runs") {
        return run ? [{ id: RUN, guest_joined_at: "2026-12-22T17:01:00Z", ...run }] : [];
      }
      if (c.method === "GET" && t === "editorial_packages") return pkg ? [pkg] : [];
      return [];
    });

  it("refuses a bad id or a missing rating before any read", async () => {
    const { fn, calls } = room({});
    vi.stubGlobal("fetch", fn);
    expect((await worker.route(post({ interview: "nope", rating: 4 }), env())).status).toBe(400);
    expect((await worker.route(post({ interview: IV, rating: 9 }), env())).status).toBe(400);
    expect(calls.length).toBe(0);
  });

  it("writes nothing for a room the guest never joined", async () => {
    for (const run of [null, { guest_joined_at: null }]) {
      const { fn, calls } = room(run);
      vi.stubGlobal("fetch", fn);
      expect((await worker.route(post({ interview: IV, rating: 4 }), env())).status).toBe(404);
      expect(calls.every((c) => c.method === "GET")).toBe(true);
    }
  });

  it("keeps the answer on the run and fills an unanswered package", async () => {
    const { fn, calls } = room({}, { id: "p1", survey_answered_at: null });
    vi.stubGlobal("fetch", fn);
    const resp = await worker.route(post({ interview: IV, rating: 5, note: "felt heard" }), env());
    expect(resp.status).toBe(200);
    const writes = calls.filter((c) => c.method !== "GET");
    expect(JSON.stringify(writes[0].body)).toContain("guest_rating");
    const patch = writes.find((c) => table(c.url) === "editorial_packages")!;
    expect(patch.body).toMatchObject({ survey_rating: 5, survey_change: "felt heard" });
    expect(patch.body.survey_answered_at).toBeTruthy();
  });

  it("never overwrites an answer the guest already gave", async () => {
    const { fn, calls } = room({}, { id: "p1", survey_answered_at: "2026-12-23T00:00:00Z" });
    vi.stubGlobal("fetch", fn);
    expect((await worker.route(post({ interview: IV, rating: 1 }), env())).status).toBe(200);
    expect(calls.some((c) => c.method === "PATCH" && table(c.url) === "editorial_packages")).toBe(false);
  });
});
