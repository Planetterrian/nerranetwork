import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker, {
  EDIT_REACHES_YOU_DAYS, LATE_GRACE_DAYS, cutLengths, suggestedNoteToGuest,
} from "../src/index";

// Dec 27 2026. Five interviews were cut again for a listener and waited for
// Patrick at gate 1: a 42-minute talk became 22 minutes, and four of the five
// guests were eleven days to five weeks past the day Mira had told them their
// episode would arrive. The mail his approval sends said neither. The gate-1 page
// now starts the note with both, from what is on record, and the guest's own
// page says how long the talk and the episode are and how to have something
// put back.

const IV = "11111111-1111-1111-1111-111111111111";
const PKG = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const RUN = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const DAY = 864e5;
const NOW = Date.parse("2026-12-27T18:00:00Z");

const run = (talk: number | null, episode: number | null) => ({
  id: RUN, recording_mixed_url: null, duration_sec: talk,
  grok_session_log: { tracks: episode === null ? {} : { edit: { url: "https://r/edit.mp3", duration_sec: episode } } },
});

function env(): any {
  return {
    SUPABASE_URL: "https://sb.test", SUPABASE_SERVICE_KEY: "svc", GITHUB_DISPATCH_TOKEN: "gh",
    ADMIN_TOKEN: "admin-token-admin-token", RESEND_API_KEY: "re", VOICES_FROM_EMAIL: "mira@nerranetwork.com",
    CALCOM_BOOKING_URL: "https://cal.test/book",
  };
}

const sbTable = (url: string) => url.replace("https://sb.test/rest/v1/", "").split("?")[0];

function stub(pkg: Record<string, unknown>, theRun: any) {
  const mails: any[] = [];
  let current: any = { id: PKG, interview_id: IV, interview_run_id: RUN, guest_review_token: "tok",
    guest_redaction_windows: [], edit_transcript: "[00:01] Mira: a line", ...pkg };
  vi.stubGlobal("fetch", vi.fn(async (input: any, init?: any) => {
    const url = typeof input === "string" ? input : input.url;
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body && typeof init.body === "string" ? JSON.parse(init.body) : null;
    if (url.startsWith("https://api.resend.com/")) { mails.push(body); return new Response("{}", { status: 200 }); }
    const t = sbTable(url);
    let r: any = [];
    if (t === "editorial_packages") {
      if (method === "PATCH") current = { ...current, ...body };
      r = [current];
    } else if (t === "interview_runs") r = [theRun];
    else if (t === "interviews") r = [{ id: IV, application_id: "app", show: "nerra_voices" }];
    else if (t === "guest_applications") r = [{ id: "app", name: "Ada Guest", email: "g@x.y" }];
    return new Response(JSON.stringify(r), { status: 200 });
  }));
  return mails;
}

const adminPage = async () => (await worker.route(new Request(
  `https://api.nerranetwork.com/voices/admin/review/${PKG}?token=${env().ADMIN_TOKEN}`), env())).text();
const guestPage = async () => (await worker.route(new Request(
  "https://api.nerranetwork.com/voices/review/tokentokentokentoken"), env())).text();
const noteBox = (html: string) => html.match(/<textarea id="to_guest"[^>]*>([\s\S]*?)<\/textarea>/)?.[1] ?? null;

beforeEach(() => { vi.restoreAllMocks(); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("the lengths that are worth a word", () => {
  it("says so only when the episode is clearly the shorter", () => {
    expect(cutLengths(run(2534, 1324.9))).toEqual({ talk: 42, episode: 22 });
    expect(cutLengths(run(2700, 2560))).toBeNull();
  });
  it("never guesses a length nobody measured", () => {
    for (const r of [run(null, 1300), run(2534, null), run(0, 1300), {}, null]) expect(cutLengths(r)).toBeNull();
  });
});

describe("the first draft of the word to the guest", () => {
  it("is sorry for the wait and names the day they were told", () => {
    const note = suggestedNoteToGuest({ thanks_sent_at: "2026-11-13T19:09:39Z" }, run(2534, 2500), NOW);
    expect(note).toContain("November 20");
    expect(note).toContain("sorry for the wait");
    expect(note).not.toContain("minutes");
  });
  it("says why it is shorter and how to have something put back", () => {
    const note = suggestedNoteToGuest({ thanks_sent_at: "2026-12-26T15:48:59Z" }, run(2732, 855), NOW);
    expect(note).toContain("We talked for 46 minutes and the episode runs 14.");
    expect(note).toContain("should go back in");
    expect(note).not.toContain("sorry");
  });
  it("does not apologise inside the promise or a day or two past it", () => {
    const at = new Date(NOW - (EDIT_REACHES_YOU_DAYS + LATE_GRACE_DAYS) * DAY + 60000).toISOString();
    expect(suggestedNoteToGuest({ thanks_sent_at: at }, run(2700, 2690), NOW)).toBe("");
  });
  it("is empty for a guest who was never told a day and hears the whole talk", () => {
    expect(suggestedNoteToGuest({}, run(2700, 2690), NOW)).toBe("");
    expect(suggestedNoteToGuest(null, null, NOW)).toBe("");
  });
});

describe("the pages", () => {
  const long = new Date(Date.now() - 40 * DAY).toISOString();

  it("the gate-1 page starts the note, and says so", async () => {
    stub({ status: "in_review", thanks_sent_at: long }, run(2534, 1324.9));
    const page = await adminPage();
    expect(noteBox(page)).toContain("sorry for the wait");
    expect(noteBox(page)).toContain("the episode runs 22");
    expect(page).toContain("clear it for the standard note alone");
  });

  it("the box is empty once the guest has been written to", async () => {
    stub({ status: "in_review", thanks_sent_at: long, guest_reviewed_at: long, patrick_reviewed_at: long,
      guest_redactions: [{ kind: "removal", note: "the part about my brother", resolved: false, at: long }] },
    run(2534, 1324.9));
    const page = await adminPage();
    expect(noteBox(page)).toBe("");
    expect(page).toContain("Leave it empty for the standard note.");
  });

  it("what is in the box when Patrick approves leads the guest's mail", async () => {
    const mails = stub({ status: "in_review", thanks_sent_at: long }, run(2534, 1324.9));
    const note = suggestedNoteToGuest({ thanks_sent_at: long }, run(2534, 1324.9));
    const resp = await worker.route(new Request(
      `https://api.nerranetwork.com/voices/editorial-decision?token=${env().ADMIN_TOKEN}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ package_id: PKG, decision: "approve", note_to_guest: note }) }), env());
    expect(resp.status).toBe(200);
    const mail = mails.find((m) => m.to[0] === "g@x.y");
    expect(mail.html.indexOf("sorry for the wait")).toBeGreaterThan(0);
    expect(mail.html.indexOf("sorry for the wait")).toBeLessThan(mail.html.indexOf("Your episode is edited and ready"));
  });

  it("the guest's page says how long both are and how to ask for something back", async () => {
    stub({ status: "approved_by_patrick" }, run(2534, 1324.9));
    const page = await guestPage();
    expect(page).toContain("The talk ran 42 minutes and this edit runs 22");
    expect(page).toContain("Something should come out, go back in, or be redone.");
  });

  it("but points at no choice while their request is with Patrick", async () => {
    stub({ status: "in_review", guest_reviewed_at: long, patrick_reviewed_at: long,
      guest_redactions: [{ kind: "removal", note: "the part about my brother", resolved: false, at: long }] },
    run(2534, 1324.9));
    const page = await guestPage();
    expect(page).toContain("The talk ran 42 minutes and this edit runs 22");
    expect(page).toContain("there is nothing to choose here right now");
    expect(page).not.toContain("should go back in");
  });

  it("and nothing about length when the episode is the talk", async () => {
    stub({ status: "approved_by_patrick" }, run(2700, 2690));
    expect(await guestPage()).not.toContain("The talk ran");
  });
});
