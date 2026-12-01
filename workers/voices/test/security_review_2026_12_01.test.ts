import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker, { filterSafeEmail, ilikeExactEmail, resetStudioTextLimit } from "../src/index";

// Dec 1 2026 — security review of the Voices Worker: the studio-text route,
// PostgREST filters built from an email address, the upload content type,
// and the guest-brief run id.

const IV = "11111111-1111-1111-1111-111111111111";
const RUN = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
type Call = { method: string; url: string; body: any };

function env(extra: Record<string, unknown> = {}): any {
  return {
    SUPABASE_URL: "https://sb.test", SUPABASE_SERVICE_KEY: "svc",
    ADMIN_TOKEN: "admin-token-admin-token", RESEND_API_KEY: "re",
    VOICES_FROM_EMAIL: "mira@nerranetwork.com",
    VOXIMPLANT_ACCOUNT_ID: "acc", VOXIMPLANT_API_KEY: "key", VOXIMPLANT_CALLER_ID: "+16045550000",
    ...extra,
  };
}

function fakeFetch(respond: (c: Call) => any) {
  const calls: Call[] = [];
  const fn = vi.fn(async (input: any, init?: any) => {
    const url = typeof input === "string" ? input : input.url;
    const method = (init?.method ?? "GET").toUpperCase();
    let body: any = null;
    if (init?.body && typeof init.body === "string") {
      try { body = JSON.parse(init.body); } catch { body = init.body; }
    } else if (init?.body instanceof URLSearchParams) {
      body = Object.fromEntries(init.body.entries());
    }
    const call = { method, url, body };
    calls.push(call);
    if (url.startsWith("https://api.resend.com/")) return new Response("{}", { status: 200 });
    if (url.startsWith("https://hooks.slack.com/")) return new Response("ok", { status: 200 });
    if (url.startsWith("https://api.voximplant.com/")) return new Response('{"result":1}', { status: 200 });
    return new Response(JSON.stringify(respond(call) ?? []), { status: 200 });
  });
  return { fn, calls };
}

const post = (path: string, body: unknown) => new Request(`https://api.nerranetwork.com${path}`, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const sbTable = (url: string) => url.replace("https://sb.test/rest/v1/", "").split("?")[0];
const sms = (calls: Call[]) => calls.filter((c) => c.url.startsWith("https://api.voximplant.com/"));
const emails = (calls: Call[]) => calls.filter((c) => c.url.startsWith("https://api.resend.com/"));

beforeEach(() => { vi.restoreAllMocks(); resetStudioTextLimit(); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("/voices/studio-text", () => {
  const guest = (iv: Record<string, unknown> = {}, app: Record<string, unknown> = {}) => fakeFetch((c) => {
    const t = sbTable(c.url);
    if (c.method === "GET" && t === "interviews") {
      return [{ id: IV, status: "briefed", show: "age_of_ai", application_id: "a1", ...iv }];
    }
    if (c.method === "GET" && t === "guest_applications") {
      return [{ id: "a1", name: "Ada Guest", email: "ada@example.com", phone: "+16045551234", ...app }];
    }
    return [];
  });

  it("texts the number on file, never a supplied one, and never rewrites it", async () => {
    const { fn, calls } = guest();
    vi.stubGlobal("fetch", fn);
    const resp = await worker.route(post("/voices/studio-text", { interview: IV, phone: "+15555550199" }), env());
    expect(await resp.json()).toMatchObject({ ok: true, texted: true, phone_last4: "1234" });
    expect(sms(calls).length).toBe(1);
    expect(sms(calls)[0].body.destination).toBe("16045551234");
    expect(calls.some((c) => c.method === "PATCH" && sbTable(c.url) === "guest_applications")).toBe(false);
  });

  it("uses a supplied number only when none is on file, and does not save it", async () => {
    const { fn, calls } = guest({}, { phone: null });
    vi.stubGlobal("fetch", fn);
    const resp = await worker.route(post("/voices/studio-text", { interview: IV, phone: "+1 604 555 0199" }), env());
    expect(await resp.json()).toMatchObject({ ok: true, texted: true, phone_last4: "0199" });
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
  });

  it("refuses an interview that isn't on", async () => {
    for (const status of ["completed", "cancelled", "guest_review"]) {
      const { fn, calls } = guest({ status });
      vi.stubGlobal("fetch", fn);
      const resp = await worker.route(post("/voices/studio-text", { interview: IV }), env());
      expect(resp.status).toBe(409);
      expect(sms(calls).length + emails(calls).length).toBe(0);
    }
  });

  it("sends at most once per window", async () => {
    const { fn, calls } = guest();
    vi.stubGlobal("fetch", fn);
    expect((await worker.route(post("/voices/studio-text", { interview: IV }), env())).status).toBe(200);
    const again = await worker.route(post("/voices/studio-text", { interview: IV }), env());
    expect(again.status).toBe(429);
    expect(sms(calls).length).toBe(1);
  });
});

describe("email filters", () => {
  it("accepts a plain address and refuses filter characters", () => {
    expect(filterSafeEmail(" Ada.Guest+show@Example.co.uk ")).toBe("Ada.Guest+show@Example.co.uk");
    for (const bad of ["*", "*@*", "a*@x.com", "a@x.com,status.eq.approved", "a)@x.com", "a(@x.com",
      "a%@x.com", "a@x", "a b@x.com", "a:b@x.com", '"a"@x.com', "a\\@x.com"]) {
      expect(filterSafeEmail(bad)).toBeNull();
    }
  });

  it("escapes the one ilike wildcard an address can carry", () => {
    expect(ilikeExactEmail("first_last@x.com")).toBe("ilike.first%5C_last%40x.com");
  });

  it("the join page never sends a wildcard to PostgREST", async () => {
    const { fn, calls } = fakeFetch(() => []);
    vi.stubGlobal("fetch", fn);
    const fd = new FormData();
    fd.set("email", "*");
    const resp = await worker.route(new Request("https://api.nerranetwork.com/voices/join", { method: "POST", body: fd }), env());
    expect(await resp.text()).toMatch(/doesn't look like an email/);
    expect(calls.filter((c) => c.url.startsWith("https://sb.test/")).length).toBe(0);
  });

  it("the join page matches each column exactly, with no or=()", async () => {
    const { fn, calls } = fakeFetch(() => []);
    vi.stubGlobal("fetch", fn);
    const fd = new FormData();
    fd.set("email", "Ada@Example.com");
    await worker.route(new Request("https://api.nerranetwork.com/voices/join", { method: "POST", body: fd }), env());
    const apps = calls.filter((c) => sbTable(c.url) === "guest_applications").map((c) => c.url);
    expect(apps.some((u) => u.includes("email=ilike.ada%40example.com"))).toBe(true);
    expect(apps.some((u) => u.includes("publicist_email=ilike.ada%40example.com"))).toBe(true);
    expect(apps.some((u) => u.includes("or="))).toBe(false);
  });

  it("the apply form refuses an address with filter characters", async () => {
    const { fn, calls } = fakeFetch(() => []);
    vi.stubGlobal("fetch", fn);
    const resp = await worker.route(post("/voices/apply", {
      name: "X", email: "*@*", linkedin: "https://www.linkedin.com/in/someone" }), env());
    expect(resp.status).toBe(400);
    expect((await resp.json() as any).field).toBe("email");
    expect(calls.filter((c) => c.url.startsWith("https://sb.test/")).length).toBe(0);
  });
});

describe("upload-chunk content type", () => {
  function bucket() {
    const objects = new Map<string, string>();
    return { objects, async put(k: string, _b: any, o?: any) { objects.set(k, o?.httpMetadata?.contentType ?? ""); },
      async head() { return null; } };
  }
  const live = () => fakeFetch((c) => {
    if (c.method === "GET" && c.url.includes("interview_runs?")) return [{ id: RUN, status: "in_progress", interview_id: IV }];
    if (c.method === "GET" && c.url.includes("interviews?")) return [{ show: "age_of_ai", application_id: null }];
    return [];
  });
  const chunk = (type: string, kind = "audio") => new Request(
    `https://api.nerranetwork.com/voices/upload-chunk?run_id=${RUN}&role=guest&seq=0&kind=${kind}`,
    { method: "POST", headers: { "Content-Type": type }, body: new Uint8Array([1, 2, 3]) });

  it("keeps the recorder's own types", async () => {
    for (const [type, kind] of [["audio/webm", "audio"], ["audio/webm;codecs=opus", "audio"],
      ["video/webm", "video"], ["video/mp4", "video"]]) {
      const { fn } = live();
      vi.stubGlobal("fetch", fn);
      const b = bucket();
      const resp = await worker.route(chunk(type, kind), env({ VOICES_R2: b }));
      expect(resp.status).toBe(200);
    }
  });

  it("refuses anything else, so nothing is stored as text/html", async () => {
    for (const type of ["text/html", "image/svg+xml", "application/javascript"]) {
      const { fn } = live();
      vi.stubGlobal("fetch", fn);
      const b = bucket();
      const resp = await worker.route(chunk(type), env({ VOICES_R2: b }));
      expect(resp.status).toBe(415);
      expect(b.objects.size).toBe(0);
    }
  });
});

describe("/voices/guest-brief", () => {
  it("refuses a run id that is not a UUID", async () => {
    const { fn, calls } = fakeFetch(() => []);
    vi.stubGlobal("fetch", fn);
    const resp = await worker.route(new Request(
      "https://api.nerranetwork.com/voices/guest-brief?run_id=" + encodeURIComponent("x&or=(id.not.is.null)")), env());
    expect(resp.status).toBe(400);
    expect(calls.length).toBe(0);
  });
});
