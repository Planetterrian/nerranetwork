import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker, { mergeSessionLog } from "../src/index";

// Dec 8 2026 — the webhooks merge only their own keys into grok_session_log,
// inside the database, so a take /voices/upload-done appends in the same
// moment (voices_append_take) is never written over by a stale copy.

const RUN = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
type Call = { method: string; url: string; body: any };

function env(): any {
  return { SUPABASE_URL: "https://sb.test", SUPABASE_SERVICE_KEY: "svc", ADMIN_TOKEN: "admin-token-admin-token",
           VOICES_WEBHOOK_SECRET: "" };
}

function fakeFetch(respond: (c: Call) => Response | any) {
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
    const r = respond(call);
    if (r instanceof Response) return r;
    return new Response(JSON.stringify(r ?? []), { status: 200 });
  });
  return { fn, calls };
}
const sbTable = (url: string) => url.replace("https://sb.test/rest/v1/", "").split("?")[0];

beforeEach(() => { vi.restoreAllMocks(); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("mergeSessionLog", () => {
  it("sends only the caller's keys to the RPC", async () => {
    const { fn, calls } = fakeFetch(() => ({}));
    vi.stubGlobal("fetch", fn);
    await mergeSessionLog(env(), RUN, { probe_record_url: "https://r/p.mp3" });
    expect(calls).toHaveLength(1);
    expect(calls[0].method).toBe("POST");
    expect(calls[0].url).toBe("https://sb.test/rest/v1/rpc/voices_merge_session_log");
    expect(calls[0].body).toEqual({ p_run: RUN, p_patch: { probe_record_url: "https://r/p.mp3" } });
  });

  it("an empty patch writes nothing", async () => {
    const { fn, calls } = fakeFetch(() => ({}));
    vi.stubGlobal("fetch", fn);
    await mergeSessionLog(env(), RUN, {});
    expect(calls).toHaveLength(0);
  });

  it("without the function it falls back to a read-and-write that keeps every key", async () => {
    vi.spyOn(console, "log").mockImplementation(() => {});
    const { fn, calls } = fakeFetch((c) => {
      if (c.url.includes("/rpc/")) return new Response("missing", { status: 404 });
      if (c.method === "GET") return [{ grok_session_log: { local_takes: { guest: [{ manifest: "m1" }] } } }];
      return [];
    });
    vi.stubGlobal("fetch", fn);
    await mergeSessionLog(env(), RUN, { aborted_attempts: 1 });
    const patch = calls.find((c) => c.method === "PATCH");
    expect(patch?.body.grok_session_log).toEqual({ local_takes: { guest: [{ manifest: "m1" }] }, aborted_attempts: 1 });
  });
});

describe("no webhook writes the whole log back", () => {
  it("a guest leg leaving merges only the record url", async () => {
    const { fn, calls } = fakeFetch((c) => {
      if (c.method === "GET" && sbTable(c.url) === "interview_runs") {
        return [{ id: RUN, guest_joined_at: "x", host_joined_at: null, host_left_at: null,
                  recording_guest_url: null, recording_host_url: null,
                  grok_session_log: { local_takes: { guest: [{ manifest: "stale-copy" }] } } }];
      }
      return [];
    });
    vi.stubGlobal("fetch", fn);
    // leg-event is signed; this test drives the handler through route() with
    // the signature check satisfied the way hardening.test.ts does when the
    // secret is unset.
    const resp = await worker.route(new Request("https://api.nerranetwork.com/voices/leg-event", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ run_id: RUN, role: "guest", event: "left", record_url: "https://r/g.mp3" }) }), env());
    expect(resp.status).toBe(200);
    const merge = calls.find((c) => c.url.endsWith("/rpc/voices_merge_session_log"));
    expect(merge?.body.p_patch).toEqual({ voximplant_record_url: "https://r/g.mp3" });
    for (const c of calls.filter((x) => x.method === "PATCH")) {
      expect(c.body.grok_session_log).toBeUndefined();
    }
  });
});

