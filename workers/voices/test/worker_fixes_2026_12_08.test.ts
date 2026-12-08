import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker, { reminderFallback } from "../src/index";

// Dec 8 2026 — code-health pass on the Voices Worker: route() catches a
// rejected handler, a failed reminder send releases its claim, the manage
// link only moves a live booking, and studio-echo checks its ids.

const IV = "11111111-1111-1111-1111-111111111111";
type Call = { method: string; url: string; body: any };

function env(): any {
  return {
    SUPABASE_URL: "https://sb.test", SUPABASE_SERVICE_KEY: "svc",
    ADMIN_TOKEN: "admin-token-admin-token", RESEND_API_KEY: "re",
  };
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
    if (url.startsWith("https://api.resend.com/")) return new Response("{}", { status: 200 });
    if (url.startsWith("https://hooks.slack.com/")) return new Response("ok", { status: 200 });
    return new Response(JSON.stringify(r ?? []), { status: 200 });
  });
  return { fn, calls };
}
const sbTable = (url: string) => url.replace("https://sb.test/rest/v1/", "").split("?")[0];

beforeEach(() => { vi.restoreAllMocks(); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("route() catches a rejected handler", () => {
  it("answers JSON 500, not an uncaught exception", async () => {
    const { fn } = fakeFetch(() => new Response("boom", { status: 503 }));
    vi.stubGlobal("fetch", fn);
    vi.spyOn(console, "error").mockImplementation(() => {});
    const req = new Request(`https://api.nerranetwork.com/voices/studio-state?interview=${IV}`);
    const resp = await worker.route(req, env());
    expect(resp.status).toBe(500);
    expect(await resp.json()).toEqual({ error: "internal error" });
  });
});

describe("studio-echo checks its ids", () => {
  it("refuses a run_id that is not a uuid", async () => {
    const { fn, calls } = fakeFetch(() => []);
    vi.stubGlobal("fetch", fn);
    const req = new Request("https://api.nerranetwork.com/voices/studio-echo", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ verdict: "speakers", interview: IV, run_id: "x&status=eq.done" }) });
    const resp = await worker.route(req, env());
    expect(resp.status).toBe(400);
    expect(calls.length).toBe(0);
  });
});

describe("the manage link only moves a live booking", () => {
  const submit = (action: string) => {
    const fd = new FormData();
    if (action) fd.set("action", action);
    return new Request("https://api.nerranetwork.com/voices/manage/abcdefghijklmnopqrst", { method: "POST", body: fd });
  };
  const db = (status: string) => fakeFetch((c) => {
    const t = sbTable(c.url);
    if (c.method === "GET" && t === "interviews") return [{ id: IV, status, application_id: "a1", show: "age_of_ai" }];
    if (c.method === "GET" && t === "guest_applications") return [{ id: "a1", name: "Ada Guest" }];
    return [];
  });

  it("a published interview is never cancelled", async () => {
    const { fn, calls } = db("published");
    vi.stubGlobal("fetch", fn);
    const resp = await worker.route(submit("reschedule"), env());
    expect(resp.status).toBe(409);
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
  });

  it("an unreadable choice changes nothing", async () => {
    const { fn, calls } = db("scheduled");
    vi.stubGlobal("fetch", fn);
    const resp = await worker.route(submit(""), env());
    expect(resp.status).toBe(400);
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
  });

  it("a live booking still reschedules", async () => {
    const { fn, calls } = db("scheduled");
    vi.stubGlobal("fetch", fn);
    const resp = await worker.route(submit("reschedule"), env());
    expect(resp.status).toBe(200);
    expect(calls.some((c) => c.method === "PATCH" && sbTable(c.url) === "interviews")).toBe(true);
  });
});

describe("the reminder fallback releases its claim when the send fails", () => {
  it("puts reminder_sent_at back to null on a Resend error", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { fn, calls } = fakeFetch((c) => {
      if (c.url.startsWith("https://api.resend.com/")) return new Response("rate", { status: 429 });
      const t = sbTable(c.url);
      if (c.method === "GET" && t === "interviews") {
        return [{ id: IV, application_id: "a1", scheduled_at: new Date(Date.now() + 80 * 60000).toISOString(),
                  show: "age_of_ai", guest_timezone: "America/Vancouver", manage_token: "tok" }];
      }
      if (c.method === "PATCH" && t === "interviews" && c.url.includes("reminder_sent_at=is.null")) return [{ id: IV }];
      // A placeholder recipient: the send is answered 429 above either way.
      if (c.method === "GET" && t === "guest_applications") return [{ name: "Ada Guest", email: "guest-placeholder" }];
      return [];
    });
    vi.stubGlobal("fetch", fn);
    const sent = await reminderFallback(env());
    expect(sent).toBe(0);
    expect(calls.some((c) => c.url.startsWith("https://api.resend.com/"))).toBe(true);
    const release = calls.find((c) => c.method === "PATCH" && c.url.includes("reminder_sent_at=eq."));
    expect(release?.body).toEqual({ reminder_sent_at: null });
  });
});
