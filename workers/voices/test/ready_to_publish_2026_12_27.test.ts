import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker, {
  PUBLISH_URL, guestReviewState, operatorReviewState, publishHtml,
} from "../src/index";

// Dec 27 2026. Five interviews were about to go to their guests, and eight of
// the first 24 guests had never answered within their week. Each of those
// episodes counted as approved without a word to Patrick: it was said on
// Slack, which is not set up. The guest's page said "You approved this
// episode" about a silence, and the mail for a real yes pointed at a command
// line.

const IV = "11111111-1111-1111-1111-111111111111";
const PKG = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const RUN = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const DAY = 864e5;
const HOUSEKEEPING = Date.parse("2026-12-27T17:00:00Z");

const CUT = { id: RUN, grok_session_log: { tracks: { edit: { url: "https://r/edit.mp3" } } } };
const NO_CUT = { id: RUN, grok_session_log: { tracks: {} } };

function env(): any {
  return {
    SUPABASE_URL: "https://sb.test", SUPABASE_SERVICE_KEY: "svc", GITHUB_DISPATCH_TOKEN: "gh",
    ADMIN_TOKEN: "admin-token-admin-token", RESEND_API_KEY: "re", VOICES_FROM_EMAIL: "mira@nerranetwork.com",
    OPERATOR_EMAIL: "operator@x.y", CALCOM_BOOKING_URL: "https://cal.test/book",
  };
}

const sbTable = (url: string) => url.replace("https://sb.test/rest/v1/", "").split("?")[0];

/** One package waiting for its guest, held in memory. */
function stub(pkg: Record<string, unknown>, opts: {
  interview?: string; run?: any; failMail?: boolean; failDispatch?: boolean;
} = {}) {
  const mails: any[] = [], events: any[] = [], patches: any[] = [];
  let current: any = { id: PKG, interview_id: IV, interview_run_id: RUN, status: "approved_by_patrick",
    guest_review_token: "tok", guest_redaction_windows: [], guest_reviewed_at: null, ...pkg };
  vi.stubGlobal("fetch", vi.fn(async (input: any, init?: any) => {
    const url = typeof input === "string" ? input : input.url;
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body && typeof init.body === "string" ? JSON.parse(init.body) : null;
    if (url.startsWith("https://api.resend.com/")) {
      mails.push(body);
      return opts.failMail ? new Response("down", { status: 500 }) : new Response("{}", { status: 200 });
    }
    if (url.endsWith("/dispatches")) {
      events.push(body.event_type);
      return new Response(null, { status: opts.failDispatch ? 500 : 204 });
    }
    const t = sbTable(url);
    let r: any = [];
    if (method === "PATCH") patches.push({ table: t, body });
    if (method === "POST" && t === "cron_ticks") r = [{ slot: body.slot, source: body.source }];
    if (t === "editorial_packages") {
      if (method === "PATCH") current = { ...current, ...body };
      r = method === "GET" && url.includes("status=eq.approved_by_patrick") && current.status !== "approved_by_patrick"
        ? [] : [current];
    } else if (t === "interview_runs") r = opts.run === undefined ? [CUT] : [opts.run];
    // Asked for by id only: the tick's other jobs look for booked rooms.
    else if (t === "interviews") r = url.includes(`id=eq.${IV}`)
      ? [{ id: IV, application_id: "app", show: "nerra_voices", status: opts.interview ?? "guest_review" }] : [];
    else if (t === "guest_applications") r = [{ id: "app", name: "Ada Guest", email: "g@x.y" }];
    return new Response(JSON.stringify(r), { status: 200 });
  }));
  return { mails, events, patches, pkg: () => current };
}

const housekeeping = () => worker.scheduled({ scheduledTime: HOUSEKEEPING } as any, env());
/** Patrick's mail about this episode (a tick has other jobs that write to them). */
const ready = (mails: any[]) => mails.filter((m) => m.to[0] === "operator@x.y" && /ready to publish$/.test(m.subject));
const decided = (mails: any[]) => mails.filter((m) => m.to[0] === "operator@x.y" && /approved the episode$/.test(m.subject));
const guestPage = async () => (await worker.route(new Request(
  "https://api.nerranetwork.com/voices/review/tokentokentokentoken"), env())).text();
const adminPage = async () => (await worker.route(new Request(
  `https://api.nerranetwork.com/voices/admin/review/${PKG}?token=${env().ADMIN_TOKEN}`), env())).text();

const PASSED = "2026-12-20T18:00:00Z";
const passed = { guest_review_deadline: PASSED };

beforeEach(() => {
  vi.restoreAllMocks();
  vi.useFakeTimers({ now: HOUSEKEEPING });
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("a week that passes without an answer", () => {
  it("tells Patrick the episode is theirs to publish, and how", async () => {
    const s = stub(passed);
    await housekeeping();
    expect(s.pkg().status).toBe("approved_by_guest");
    const mail = ready(s.mails);
    expect(mail.length).toBe(1);
    expect(mail[0].subject).toContain("Ada Guest's episode is ready to publish");
    expect(mail[0].html).toContain("did not answer by");
    expect(mail[0].html).toContain("December 20");
    expect(mail[0].html).toContain(PUBLISH_URL);
    expect(mail[0].html).toContain(IV);
    expect(mail[0].html).toContain(`/voices/admin/review/${PKG}/`);
    expect(s.mails.filter((m) => m.to[0] === "g@x.y").length).toBe(0);
  });

  it("is never written down as a yes the guest gave", async () => {
    const s = stub(passed);
    await housekeeping();
    const approved = s.patches.find((p) => p.table === "editorial_packages" && p.body.status === "approved_by_guest");
    expect(approved.body.guest_reviewed_at).toBeNull();
    const theirs = await guestPage();
    expect(theirs).toContain("This episode goes ahead as sent.");
    expect(theirs).toContain("We had not heard from you by");
    expect(theirs).not.toContain("You approved");
    expect(theirs).not.toContain("What you chose");
    const patricks = await adminPage();
    expect(patricks).toContain("Ada Guest did not answer by");
    expect(patricks).toContain(PUBLISH_URL);
  });

  it("stands when the mail about it fails", async () => {
    const s = stub(passed, { failMail: true });
    await housekeeping();
    expect(s.pkg().status).toBe("approved_by_guest");
    expect(s.events).toContain("interview-approved-by-guest");
  });

  it("says nothing before the hand-over has gone through", async () => {
    const s = stub(passed, { failDispatch: true });
    await housekeeping();
    expect(ready(s.mails).length).toBe(0);
    expect(s.pkg().status).toBe("approved_by_patrick");
  });

  it("is mailed once: the next day's run finds nothing to do", async () => {
    const s = stub(passed);
    await housekeeping();
    vi.setSystemTime(HOUSEKEEPING + DAY);
    await worker.scheduled({ scheduledTime: HOUSEKEEPING + DAY } as any, env());
    expect(ready(s.mails).length).toBe(1);
  });
});

describe("a guest's yes", () => {
  const approve = () => worker.route(new Request("https://api.nerranetwork.com/voices/review/tokentokentokentoken", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ decision: "approve" }) }), env());

  it("reaches Patrick with the link, not a command", async () => {
    const s = stub({ guest_review_deadline: "2027-01-02T18:00:00Z" });
    expect((await approve()).status).toBe(200);
    const mail = decided(s.mails);
    expect(mail.length).toBe(1);
    expect(mail[0].html).toContain(PUBLISH_URL);
    expect(mail[0].html).toContain(IV);
    expect(mail[0].html).not.toContain("gh workflow run");
    expect(await adminPage()).toContain("Ada Guest approved on");
    expect(await guestPage()).toContain("You approved this episode on");
  });

  it("says it cannot be published yet when the hand-over failed, and says so again when it can", async () => {
    const s = stub({ guest_review_deadline: "2027-01-02T18:00:00Z" }, { failDispatch: true });
    await approve();
    expect(decided(s.mails)[0].html).toContain("cannot be published yet");
    expect(decided(s.mails)[0].html).not.toContain(PUBLISH_URL);
    // The next day's run: the interview is already marked, GitHub answers.
    const later = stub({ ...s.pkg() }, { interview: "approved" });
    vi.setSystemTime(HOUSEKEEPING + DAY);
    await worker.scheduled({ scheduledTime: HOUSEKEEPING + DAY } as any, env());
    const mail = ready(later.mails);
    expect(mail.length).toBe(1);
    expect(mail[0].html).toContain("approved the episode on");
    expect(mail[0].html).toContain(PUBLISH_URL);
    expect(later.pkg().guest_reviewed_at).toBe(s.pkg().guest_reviewed_at);
  });

  it("never publishes anything by itself", async () => {
    const s = stub({ guest_review_deadline: "2027-01-02T18:00:00Z" });
    await approve();
    const t = stub(passed);
    await housekeeping();
    expect([...s.events, ...t.events]).not.toContain("interview-publish");
  });
});

describe("what publishing needs", () => {
  it("an interview with no finished cut is still being built", () => {
    const text = publishHtml({ interview_id: IV }, NO_CUT);
    expect(text).toContain("no finished cut");
    expect(text).not.toContain(PUBLISH_URL);
    expect(publishHtml({ interview_id: IV }, CUT)).toContain(PUBLISH_URL);
    // A run that could not be read gets the usual answer: every one is cut.
    expect(publishHtml({ interview_id: IV }, null)).toContain(PUBLISH_URL);
  });

  it("the two pages agree on who approved", () => {
    const yes = { status: "approved_by_guest", guest_reviewed_at: "2026-12-22T19:00:00Z", guest_review_deadline: PASSED };
    const silence = { ...yes, guest_reviewed_at: null };
    expect(guestReviewState(yes)).toMatchObject({ code: "approved" });
    expect(guestReviewState(yes).headline).toMatch(/^You approved this episode on .*December 22\.$/);
    expect(guestReviewState(silence)).toMatchObject({ code: "approved", headline: "This episode goes ahead as sent." });
    expect(operatorReviewState(yes, "Ada Guest", "").headline).toMatch(/^Ada Guest approved on .*ready to publish\.$/);
    expect(operatorReviewState(silence, "Ada Guest", "").headline).toMatch(/^Ada Guest did not answer by .*counts as approved/);
  });
});
