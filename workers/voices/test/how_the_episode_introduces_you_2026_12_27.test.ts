import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker, {
  INTRODUCTION_JS, guestIntroduction, headlineHtml, introductionChanges, introductionHtml, introductionNoteHtml, receiptHtml,
} from "../src/index";
import cases from "../../../tests/fixtures/guest_introduction.json";

// Dec 27 2026. Publishing five waiting interviews on a private copy showed four
// pages that said nothing about who had been talking: the guests had booked
// without applying, so no title, company or link was on file, and the review
// page never showed anybody that. Both review pages carry those facts in
// boxes now, and what is changed there is what the episode's page prints.

const IV = "11111111-1111-1111-1111-111111111111";
const PKG = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const APP = "cccccccc-cccc-cccc-cccc-cccccccccccc";

const onFile = {
  id: APP, name: "Ada Guest", email: "g@x.y", title: "Head of Operations", organization: "Example Robotics",
  links: { website: "https://robotics.example", linkedin: "https://www.linkedin.com/in/ada-example" },
  bio: "Ada has worked on warehouses for nine years.",
};
const bare = { id: APP, name: "Ada Guest", email: "g@x.y", title: null, organization: null, links: null, bio: null };

function env(): any {
  return {
    SUPABASE_URL: "https://sb.test", SUPABASE_SERVICE_KEY: "svc", GITHUB_DISPATCH_TOKEN: "gh",
    ADMIN_TOKEN: "admin-token-admin-token", RESEND_API_KEY: "re", VOICES_FROM_EMAIL: "mira@nerranetwork.com",
    CALCOM_BOOKING_URL: "https://cal.test/book",
  };
}

const sbTable = (url: string) => url.replace("https://sb.test/rest/v1/", "").split("?")[0];

function stub(app: any, pkg: Record<string, unknown> = {}, failSave = false) {
  const mails: any[] = [];
  const order: string[] = [];
  const saved: any[] = [];
  let theApp: any = { ...app };
  let current: any = { id: PKG, interview_id: IV, interview_run_id: null, guest_review_token: "tok", status: "in_review",
    guest_redaction_windows: [], edit_transcript: "[00:01] Mira: Ada runs a floor at Example Robotics.",
    episode_notes: "Ada once stopped a line of forty robots with a broom.",
    social_copy: { titles: ["The broom that stopped forty robots"], hook: "Ada Guest stopped forty robots with a <broom>." }, ...pkg };
  vi.stubGlobal("fetch", vi.fn(async (input: any, init?: any) => {
    const url = typeof input === "string" ? input : input.url;
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body && typeof init.body === "string" ? JSON.parse(init.body) : null;
    if (url.startsWith("https://api.resend.com/")) { mails.push(body); order.push("mail"); return new Response("{}", { status: 200 }); }
    const t = sbTable(url);
    let r: any = [];
    if (t === "editorial_packages") {
      if (method === "PATCH") current = { ...current, ...body };
      r = [current];
    } else if (t === "interviews") r = [{ id: IV, application_id: APP, show: "nerra_voices" }];
    else if (t === "guest_applications") {
      if (method === "PATCH") {
        if (failSave) return new Response("no", { status: 500 });
        saved.push(body); order.push("saved");
        theApp = { ...theApp, ...body };
      }
      r = [theApp];
    }
    return new Response(JSON.stringify(r), { status: 200 });
  }));
  return { mails, saved, order };
}

const adminPage = async () => (await worker.route(new Request(
  `https://api.nerranetwork.com/voices/admin/review/${PKG}?token=${env().ADMIN_TOKEN}`), env())).text();
const REVIEW = "https://api.nerranetwork.com/voices/review/tokentokentokentoken";
const guestPage = async () => (await worker.route(new Request(REVIEW), env())).text();
const send = async (body: any) => (await worker.route(new Request(REVIEW, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }), env())).json() as any;
const decide = async (body: any) => (await worker.route(new Request(
  `https://api.nerranetwork.com/voices/editorial-decision?token=${env().ADMIN_TOKEN}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ package_id: PKG, ...body }) }), env())).json() as any;
const valueOf = (html: string, id: string) =>
  html.match(new RegExp(`<input id="${id}"[^>]* value="([^"]*)"`))?.[1]
  ?? html.match(new RegExp(`<textarea id="${id}"[^>]*>([\\s\\S]*?)</textarea>`))?.[1] ?? null;
const script = (html: string) => html.match(/<script>([\s\S]*)<\/script>/)?.[1] ?? "";

beforeEach(() => { vi.restoreAllMocks(); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("the review pages show what the episode's page will print", () => {
  // tests/test_guest_introduction_2026_12_27.py reads the same rows against the
  // publisher, so the two can never say different things about a guest.
  for (const c of cases as any[]) {
    it(c.why, () => {
      const i = guestIntroduction(c.app);
      expect(i.links).toEqual(c.links);
      expect(Boolean(i.bio)).toBe(c.bio_printed);
    });
  }

  it("the guest finds it filled in, with the title and the line under it", async () => {
    stub(onFile, { status: "approved_by_patrick" });
    const html = await guestPage();
    expect(valueOf(html, "introTitle")).toBe("Head of Operations");
    expect(valueOf(html, "introOrg")).toBe("Example Robotics");
    expect(valueOf(html, "introLinks")).toBe("https://robotics.example\nhttps://www.linkedin.com/in/ada-example");
    expect(valueOf(html, "introBio")).toBe("Ada has worked on warehouses for nine years.");
    expect(html).toContain("The broom that stopped forty robots");
    expect(html).toContain("with a &lt;broom&gt;.");
    expect(html).toContain("Ada once stopped a line of forty robots with a broom.");
    expect(html).toContain("how the episode's page introduces you");
  });

  it("a guest who booked without applying is told that nothing is on file, and so is Patrick", async () => {
    stub(bare, { status: "approved_by_patrick" });
    const guest = await guestPage();
    expect(guest).toContain("We have nothing on file that says who you are");
    expect(valueOf(guest, "introTitle")).toBe("");
    stub(bare);
    const patrick = await adminPage();
    expect(patrick).toContain("Nothing is on file that says who they are");
    expect(valueOf(patrick, "introOrg")).toBe("");
  });

  it("a value on file can never break out of its box", () => {
    const html = introductionHtml({ title: 'CEO" onfocus="x', bio: "</textarea><script>1</script> and nine more words to make it a sentence of prose." }, true);
    expect(html).toContain('value="CEO&quot; onfocus=&quot;x"');
    expect(html).not.toContain("<script>1");
  });

  it("while a request waits for Patrick there is nothing to fill in", async () => {
    stub(onFile, { status: "in_review", patrick_reviewed_at: "2026-12-01T00:00:00Z", guest_reviewed_at: "2026-12-02T00:00:00Z",
      guest_redactions: [{ kind: "removal", note: "the bit about my brother", resolved: false }] });
    const html = await guestPage();
    expect(html).not.toContain('id="introTitle"');
    expect(html).toContain("Here is the recording and the transcript");
  });

  it("names what the episode is called and how its page opens, once there is something", () => {
    for (const social_copy of [null, "not json", { titles: [] }]) expect(headlineHtml({ social_copy }, true)).toBe("");
    const pkg = { social_copy: '{"titles": ["Two words", "A title that is long enough"], "hook": "A broom won."}' };
    expect(headlineHtml(pkg, true)).toContain("In podcast apps the episode is called <b>A title that is long enough</b>");
    expect(headlineHtml(pkg, true)).toContain("On its page, under your name: <em>A broom won.</em>");
    expect(headlineHtml(pkg, false)).toContain("under their name");
  });
});

describe("only the boxes somebody changed are sent", () => {
  const read = (boxes: Record<string, [string, string]>, call: string) => new Function("document", `${INTRODUCTION_JS}\nreturn ${call};`)({
    getElementById: (id: string) => boxes[id] ? { defaultValue: boxes[id][0], value: boxes[id][1] } : null });

  it("so a page opened before another one was saved never puts the old words back", () => {
    expect(read({ introTitle: ["COO", "COO"], introOrg: ["", "Example Robotics"], introLinks: ["", ""], introBio: ["", ""] }, "introduction()"))
      .toEqual({ organization: "Example Robotics" });
    expect(read({}, "introduction()")).toEqual({});
  });
  it("a handle or a word where a web address belongs is caught before it is sent", () => {
    expect(read({ introLinks: ["", "https://ada.example\n@adaexample"] }, "badLink()")).toBe("@adaexample");
    expect(read({ introLinks: ["", "ada.example, linkedin.com/in/ada https://x.com/ada\n"] }, "badLink()")).toBe("");
    expect(read({ introLinks: ["odd", "odd"] }, "badLink()")).toBe("");
  });
  it("both pages' scripts still parse", async () => {
    stub(onFile, { status: "approved_by_patrick" });
    const guest = script(await guestPage());
    stub(onFile);
    const patrick = script(await adminPage());
    for (const s of [guest, patrick]) {
      expect(s).toContain("introduction: introduction()");
      expect(() => new Function(s)).not.toThrow();
    }
  });
});

describe("what a change writes", () => {
  it("nothing, when the boxes came back as they were", () => {
    const same = { title: " Head of  Operations", organization: "Example Robotics",
      links: "https://robotics.example/\nlinkedin.com/in/ada-example", bio: "Ada has worked on warehouses for nine years" };
    expect(introductionChanges({ ...onFile, links: { website: "https://robotics.example", linkedin: "linkedin.com/in/ada-example" } }, same).patch).toEqual({});
    for (const sent of [undefined, null, {}, { title: 7 }]) expect(introductionChanges(onFile, sent).changes).toEqual([]);
  });
  it("the one box that changed, and what it said before", () => {
    const { patch, changes } = introductionChanges(onFile, { title: "Chief Operating Officer" });
    expect(patch).toEqual({ title: "Chief Operating Officer" });
    expect(changes).toEqual([["Title", "Head of Operations", "Chief Operating Officer"]]);
  });
  it("an address keeps the key it was given under, and a new one is kept as an address", () => {
    const { patch } = introductionChanges(onFile, { links: "https://www.linkedin.com/in/ada-example\nada.example/book, nonsense" });
    expect(patch).toEqual({ links: { linkedin: "https://www.linkedin.com/in/ada-example", urls: ["https://ada.example/book"] } });
  });
  it("an emptied box takes the line off the page", () => {
    expect(introductionChanges(onFile, { organization: "  ", links: "" }).patch).toEqual({ organization: null, links: null });
  });
  it("a note that was only an address moves into the list with the others", () => {
    expect(introductionChanges({ bio: "ada.example" }, { links: "https://ada.example\nhttps://ada.example/book" }).patch)
      .toEqual({ links: { urls: ["https://ada.example", "https://ada.example/book"] }, bio: null });
  });
  it("words that would break the page's markdown are plain words again, and a sentence gets its full stop", () => {
    const { patch } = introductionChanges(bare, { title: "**CEO**\n# and `founder`", bio: "I write about <b>warehouses</b>\nand night shifts" });
    expect(patch.title).toBe("CEO # and founder");
    expect(patch.bio).toBe("I write about b warehouses /b and night shifts.");
  });
});

describe("a guest corrects how they are introduced", () => {
  const change = { decision: "approve", introduction: { organization: "Example Freight" } };

  it("it is written to their application, read back to them, and shown to Patrick", async () => {
    const { mails, saved } = stub(onFile, { status: "approved_by_patrick" });
    const data = await send(change);
    expect(data).toMatchObject({ ok: true, decision: "approve" });
    expect(saved).toEqual([{ organization: "Example Freight" }]);
    expect(Object.fromEntries(data.recorded)["How the episode introduces you"])
      .toBe("Head of Operations, Example Freight\nhttps://robotics.example\nhttps://www.linkedin.com/in/ada-example");
    const patrick = mails.find((m) => /approved the episode/.test(m.subject)).html;
    expect(patrick).toContain("How the episode introduces them was changed");
    expect(patrick).toContain("Example Freight\nit was: Example Robotics");
    expect(patrick).toContain("The recording still says “Example Robotics”");
    expect(mails.find((m) => /^Got it/.test(m.subject)).html).not.toContain("The recording still says");
  });

  it("a failed save never costs the decision, and Patrick gets the words", async () => {
    const { mails, saved } = stub(onFile, { status: "approved_by_patrick" }, true);
    const data = await send(change);
    expect(data).toMatchObject({ ok: true, decision: "approve" });
    expect(saved).toEqual([]);
    const patrick = mails.find((m) => /approved the episode/.test(m.subject)).html;
    expect(patrick).toContain("Example Freight");
    expect(patrick).toContain("It could not be saved");
  });

  it("the receipt fits a phone: its labels wrap and a long address breaks", async () => {
    const one = receiptHtml([["How the episode introduces you", "https://www.linkedin.com/in/ada-example"]]);
    stub(onFile, { status: "approved_by_patrick" });
    const page = await guestPage();
    for (const html of [one, page]) {
      expect(html).not.toContain("nowrap");
      expect(html).toContain("word-break:break-word");
    }
  });

  it("nothing is written, and nothing is said, when they changed nothing", async () => {
    const { mails, saved } = stub(onFile, { status: "approved_by_patrick" });
    await send({ decision: "approve", introduction: {} });
    expect(saved).toEqual([]);
    expect(mails.find((m) => /approved the episode/.test(m.subject)).html).not.toContain("was changed");
  });

  it("an address Mira reads aloud is named when it is no longer theirs", () => {
    const note = (now: string) => introductionNoteHtml({ app: onFile, saved: true, changes: [["Links", "https://www.ada.example", now]] },
      { edit_transcript: "[20:01] Mira: You can find Ada at ada.example.",
        episode_notes: "Ada stopped a line.\n\nFind Ada Guest:\n- ada.example: https://www.ada.example" });
    expect(note("https://ada-writes.example")).toContain("The recording still says “ada.example”");
    expect(note("https://ada-writes.example")).not.toContain("printed as they stand");   // the publisher writes that list again
    expect(note("https://ada.example/book")).not.toContain("The recording still says");
  });

  it("a company name left in the notes or the headline is named too", () => {
    const note = (pkg: any) => introductionNoteHtml({ app: onFile, saved: true, changes: [["Company", "Example Robotics", "Example Freight"]] }, pkg);
    for (const pkg of [{ episode_notes: "Ada runs a floor at Example Robotics." }, { social_copy: { hook: "At example robotics a broom won." } },
                       { social_copy: '{"titles": ["What Example Robotics learned from a broom"]}' }]) {
      expect(note(pkg)).toContain("The notes or the headline still say “Example Robotics”");
      expect(note(pkg)).not.toContain("The recording still says");
    }
    expect(note({ episode_notes: "Ada runs a floor." })).not.toContain("still say");
    expect(note(null)).toContain("Example Freight");
  });
});

describe("Patrick can fill it in before the guest is written to", () => {
  it("a change is saved with his approval, before the mail goes out", async () => {
    const { mails, saved, order } = stub(bare);
    const data = await decide({ decision: "approve", introduction: { title: "Head of Operations" } });
    expect(saved).toEqual([{ title: "Head of Operations" }]);
    expect(order).toEqual(["saved", "mail"]);
    expect(data.message).toContain("How the page introduces them is saved.");
    expect(mails[0].html).toContain("shows how it introduces you");
  });
  it("killing an episode saves nothing", async () => {
    const { saved } = stub(bare);
    await decide({ decision: "kill", introduction: { title: "Head of Operations" } });
    expect(saved).toEqual([]);
  });
});
