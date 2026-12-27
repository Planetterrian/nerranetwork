// Mira's table read (Dec 2 2026): a rehearsal room with no voice in it.
//
// Runs the REAL interview scenario (voximplant/scenarios/age_of_ai_interview.js)
// in a node vm, exactly as Voximplant would: the room session is started by
// a CallAlerting event, it fetches its run row, opens, admits the guest leg,
// creates its Voice Agent and drives every turn through its own code
// (decideTurn, requestTurn, the plan, the closing round, holds, time checks,
// hand-overs). The only things replaced are the two voices:
//
//   - Mira's Voice Agent is a fake client. When the room asks for a turn
//     (responseCreate), her words come from a TEXT model call carrying the
//     same session instructions, the same per-turn instructions and the same
//     conversation items the voice session would have had. The words are then
//     delivered back through the real event listeners (ResponseCreated, the
//     transcript delta and done, ResponseDone).
//   - The fixture guest is a text model call carrying the fixture scenario's
//     OWN instructions() and beatNote() (loaded from
//     voximplant/scenarios/age_of_ai_fixture_guest.js), so the persona and
//     the scheduled behaviours are the ones the voice rehearsal plays.
//
// The room's own text calls (its line writer, Dec 26 2026) are real calls: the
// answer reaches the room on the simulated clock as long after it asked as the
// call really took. A line it then hands her to say is said as written, with
// no model call; whether her voice does that is a voice room's question.
//
// Time is simulated: speech lasts as long as its words take to say, and the
// room's timers run on that clock, so a 15-minute room reads in a couple of
// minutes of wall time and costs text tokens, not Voice Agent minutes.
//
// What this CANNOT see (docs/age_of_ai_rehearsal.md, "The table read"): the
// voice model's own wording habits (a text model stands in for it), talking
// over, end-of-turn timing and the VAD, audio restarts and cancelled-reply
// audio, dropped sessions, the recorder, and how anything sounds.
//
// Usage: node table_read_room.js <input.json> <output.json>
// input:  { scenario, fixture_scenario, config, fixture: {persona, memory, guest_name,
//           speaks_first, minutes, beats}, llm: {mode: "xai"|"fake", mira_model,
//           guest_model, reasoning_effort, max_calls}, seed }
// output: { utterances: [{role, start, end, text}], trace: [...], usage, events }
"use strict";
const fs = require("fs");
const vm = require("vm");

const [, , inPath, outPath] = process.argv;
const input = JSON.parse(fs.readFileSync(inPath, "utf8"));
const llmCfg = input.llm || {};
const fixture = input.fixture || {};
const config = input.config || {};
const RUN_ID = String(config.id || "tableread");
config.id = RUN_ID;

// --- numbers the simulation runs on -----------------------------------------
const MIRA_MS_PER_WORD = 330;        // ~180 wpm; the room's own estimate is 320
const GUEST_MS_PER_WORD = 400;       // ~150 wpm, an ordinary speaking pace
const MIRA_LATENCY_MS = 900;         // from the room's request to her first sound
const TRANSCRIPT_LAG_MS = 300;       // the final transcription after the pause
const PAUSE_MID_THOUGHT_MS = 2000;   // the fixture's cue says two full seconds
const LET_ME_THINK_MS = 1500;
const COUGH_MS = 400;
const MAX_CALLS = Number(llmCfg.max_calls || 420);
const ROOM_CALL_MIN_MS = 500;        // no text model answers the room sooner than this
const ROOM_CALL_FAKE_MS = 1300;      // the offline stand-in's answer time

// A seeded generator, so a run is reproducible given the same model replies.
let seed = (Number(input.seed) || 1) >>> 0;
function rand() { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; }
function gapMs() { return 600 + Math.round(rand() * 800); }   // the guest's reaction time

// --- the clock ----------------------------------------------------------------
const startMs = Number(input.start_ms) || Date.now();
let now = startMs;
let timerSeq = 0;
const timers = new Map();
function addTimer(fn, ms, every) {
  const id = ++timerSeq;
  timers.set(id, { at: now + Math.max(0, Number(ms) || 0), fn: fn, every: every ? Math.max(1, Number(ms) || 1) : 0 });
  return id;
}
function nextTimer() {
  let best = null;
  for (const [id, t] of timers) if (!best || t.at < best[1].at || (t.at === best[1].at && id < best[0])) best = [id, t];
  return best;
}
class FakeDate extends Date {
  constructor(...a) { if (a.length) super(...a); else super(now); }
  static now() { return now; }
}
const events = [];   // what the driver saw, for the record
function note(kind, detail) { events.push({ t: (now - startMs) / 1000, kind: kind, detail: detail || "" }); }

// --- the stub platform --------------------------------------------------------
const trace = [];
const handlers = {};       // VoxEngine-level
function on(map, name, fn) { (map[name] = map[name] || []).push(fn); }
function nameMap(names) { const o = {}; names.forEach(function (n) { o[n] = n; }); return o; }
const AGENT_EVENTS = nameMap(["ConversationCreated", "SessionUpdated", "InputAudioBufferSpeechStopped",
  "InputAudioBufferSpeechStarted", "ResponseOutputAudioTranscriptDone",
  "ConversationItemInputAudioTranscriptionCompleted", "Unknown", "ResponseOutputAudioTranscriptDelta",
  "ResponseCreated", "ResponseDone", "ResponseFunctionCallArgumentsDone", "WebSocketError"]);
const CALL_EVENTS = nameMap(["Connected", "Disconnected", "Failed", "MicStatusChange", "MessageReceived",
  "RecordStarted", "PlaybackFinished"]);

const agents = [];
let liveAgent = null;
function makeAgent() {
  const a = {
    listeners: {}, session: null, history: [], pending: null, active: null, generation: agents.length + 1,
    closed: false,
    addEventListener(name, fn) { on(this.listeners, name, fn); },
    sessionUpdate(body) {
      const first = !this.session;
      this.session = (body && body.session) || {};
      if (first) addTimer(() => emit(a, "SessionUpdated", {}), 150);
    },
    conversationItemCreate(body) {
      const item = (body && body.item) || {};
      const text = item.content && item.content[0] && (item.content[0].text || item.content[0].transcript);
      // Words the platform speaks without the model: the item IS the turn.
      if (item.type === "force_message") { this.pending = { instructions: "", words: String(text || "") }; return; }
      if (text) this.history.push({ role: item.role === "user" ? "user" : "system", content: String(text) });
    },
    conversationItemTruncate(msg) { truncate(this, msg); },
    responseCreate(body) {
      this.pending = { instructions: (body && body.response && body.response.instructions) || "" };
    },
    responseCancel() {
      if (this.pending) { this.pending = null; note("cancel", "a requested turn"); }
      if (this.active) { this.active.cancelled = true; note("cancel", "her turn in progress"); }
    },
    send(raw) {
      let msg = {};
      try { msg = JSON.parse(raw); } catch (e) { return; }
      if (msg.type === "response.cancel") this.responseCancel();
      if (msg.type === "conversation.item.truncate") truncate(this, msg);
    },
    clearMediaBuffer() {},
    sendMediaTo() {},
    close() { this.closed = true; },
  };
  agents.push(a);
  return a;
}
function truncate(agent, msg) {
  // The room cut a cancelled reply from her context: drop it from the history.
  const id = msg && msg.item_id;
  for (let i = agent.history.length - 1; i >= 0; i--) {
    if (agent.history[i].item_id === id) { agent.history.splice(i, 1); note("truncate", id); return; }
  }
}
function emit(agent, name, payload) {
  (agent.listeners[name] || []).forEach(function (fn) {
    try { fn(payload ? { data: { payload: payload } } : {}); }
    catch (err) { note("listener_error", name + ": " + err.message); }
  });
}

function makeCall() {
  const c = {
    listeners: {}, answered: false,
    addEventListener(name, fn) { on(this.listeners, name, fn); },
    answer() { this.answered = true; addTimer(() => fireCall(c, "Connected", {}), 400); },
    hangup() {}, reject() {}, sendMessage() {}, handleMicStatus() {},
    record() {}, sendMediaTo() {},
  };
  return c;
}
function fireCall(call, name, ev) {
  (call.listeners[name] || []).forEach(function (fn) {
    try { fn(ev || {}); } catch (err) { note("listener_error", "call " + name + ": " + err.message); }
  });
}

let terminated = false;
const recorder = { addEventListener() {}, stop() {} };
const ctx = {
  console: { log() {}, warn() {}, error() {}, info() {} },
  JSON, Math, Object, Array, String, Number, Boolean, RegExp, Promise, Error, Map, Set, Symbol,
  parseInt, parseFloat, isFinite, isNaN, encodeURIComponent, decodeURIComponent, escape, unescape,
  Date: FakeDate,
  setTimeout: function (fn, ms) { return addTimer(fn, ms, false); },
  clearTimeout: function (id) { timers.delete(id); },
  setInterval: function (fn, ms) { return addTimer(fn, ms, true); },
  clearInterval: function (id) { timers.delete(id); },
  Logger: {
    write(line) {
      const m = /\] trace ([^:]+)(?:: (.*))?$/.exec(String(line));
      if (m) trace.push({ t: new FakeDate().toISOString(), e: m[1], d: m[2] || "" });
    },
  },
  require() {}, Modules: { Grok: "Grok", Recorder: "Recorder", Conference: "Conference", Player: "Player" },
  VoxEngine: {
    addEventListener(name, fn) { on(handlers, name, fn); },
    terminate() { terminated = true; note("terminate", ""); },
    customData() { return "{}"; },
    createConference() { return { addEventListener() {}, stop() {} }; },
    createRecorder() { return recorder; },
    sendMediaBetween() {},
    callConference() { return makeCall(); },
    createURLPlayer() { return { addEventListener() {}, sendMediaTo() {}, stop() {} }; },
    createToneScriptPlayer() { return { addEventListener() {}, sendMediaTo() {}, stop() {} }; },
  },
  AppEvents: nameMap(["Started", "CallAlerting", "Terminating"]),
  CallEvents: CALL_EVENTS,
  PlayerEvents: nameMap(["PlaybackFinished", "Started"]),
  RecorderEvents: nameMap(["Started", "Stopped"]),
  ConferenceEvents: nameMap(["ConferenceError", "Started", "Stopped", "EndpointAdded", "EndpointRemoved"]),
  Grok: {
    VoiceAgentAPIEvents: AGENT_EVENTS,
    createVoiceAgentAPIClient() {
      const a = makeAgent();
      liveAgent = a;
      note("session", "Mira session " + a.generation);
      addTimer(() => emit(a, "ConversationCreated", {}), 300);
      return Promise.resolve(a);
    },
  },
  Net: {
    httpRequestAsync(url, opts) {
      const method = (opts && opts.method) || "GET";
      if (method === "GET" && String(url).indexOf("/rest/v1/interview_runs?id=eq.") >= 0) {
        return Promise.resolve({ code: 200, text: JSON.stringify([config]) });
      }
      if (method === "POST" && String(url).indexOf("/v1/chat/completions") >= 0) return roomTextCall(url, opts);
      return Promise.resolve({ code: 200, text: "[]" });
    },
  },
};
vm.createContext(ctx);

// --- the room's own text calls ------------------------------------------------
const roomCalls = [];    // asked for, not yet answered on the simulated clock
function roomTextCall(url, opts) {
  const call = { askedAt: now, at: null, result: null, settle: null, real: null };
  const promise = new Promise(function (resolve) { call.settle = resolve; });
  const body = JSON.parse((opts && opts.postData) || "{}");
  usage.writer_calls = (usage.writer_calls || 0) + 1;
  if ((llmCfg.mode || "xai") === "fake") {
    call.at = now + ROOM_CALL_FAKE_MS;
    call.result = { code: 200, text: JSON.stringify({ choices: [{ message: { content: fakeWriterReply(body) } }], usage: {} }) };
  } else {
    const headers = {};
    ((opts && opts.headers) || []).forEach(function (h) { const i = h.indexOf(":"); headers[h.slice(0, i)] = h.slice(i + 1).trim(); });
    headers.Authorization = "Bearer " + process.env.XAI_API_KEY;
    const began = Date.now();
    call.real = fetch(url, { method: "POST", headers: headers, body: JSON.stringify(body) }).then(async function (res) {
      const text = await res.text();
      call.at = call.askedAt + Math.max(ROOM_CALL_MIN_MS, Date.now() - began);
      call.result = { code: res.status, text: text };
      try { countTokens(body.model, JSON.parse(text).usage || {}); } catch (e) { /* an error page has no usage */ }
    }).catch(function (err) {
      call.at = call.askedAt + Math.max(ROOM_CALL_MIN_MS, Date.now() - began);
      call.result = { code: 0, text: String(err && err.message) };
    });
  }
  roomCalls.push(call);
  return promise;
}
/** The first room call due by ``target``, once its answer is really in. */
async function roomCallDue(target) {
  for (const c of roomCalls) if (c.at === null && c.askedAt + ROOM_CALL_MIN_MS <= target) await c.real;
  let first = null;
  roomCalls.forEach(function (c) { if (c.at !== null && c.at <= target && (!first || c.at < first.at)) first = c; });
  return first;
}

function deploySubstitute(source) {
  return source
    .replace(/"__SUPABASE_URL__"/g, '"https://tableread.invalid"')
    .replace(/"__SUPABASE_SERVICE_KEY__"/g, '"tableread"')
    .replace(/"__XAI_API_KEY__"/g, '"tableread"')
    .replace(/"__VOICES_WEBHOOK_SECRET__"/g, '"tableread"');
}
vm.runInContext(deploySubstitute(fs.readFileSync(input.scenario, "utf8")), ctx,
  { filename: "age_of_ai_interview.js" });
const run = (code) => vm.runInContext(code, ctx);

// --- the fixture guest's own instructions and cues ---------------------------
// Loaded from the fixture scenario in a context of its own, so the persona and
// the cue wording are byte-for-byte what the voice rehearsal's guest is given.
const fctx = Object.assign({}, ctx, {
  VoxEngine: Object.assign({}, ctx.VoxEngine, { addEventListener() {} }),
  setTimeout() { return 0; }, setInterval() { return 0; },
});
vm.createContext(fctx);
vm.runInContext(deploySubstitute(fs.readFileSync(input.fixture_scenario, "utf8")), fctx,
  { filename: "age_of_ai_fixture_guest.js" });
fctx.__custom = { persona: fixture.persona || "", guest_name: fixture.guest_name || "the guest",
  minutes: fixture.minutes, beats: fixture.beats };
vm.runInContext("custom = __custom;", fctx);
// A text guest also remembers their whole published interview (Dec 26 2026).
const guestInstructions = vm.runInContext("instructions()", fctx) + (fixture.memory || "");
const fixtureBeats = vm.runInContext(
  "(Array.isArray(custom.beats) && custom.beats.length ? custom.beats : DEFAULT_BEATS)", fctx);
function beatNote(kind) { fctx.__k = kind; return vm.runInContext("beatNote(__k)", fctx) || ""; }
// Dec 26 2026: the voice stand-in hangs up at its own session's 30 minutes, so
// every 45-minute read ended at 31 with no closing round. A text guest has no
// session; they stay until they are thanked, or this long.
const fixtureMinutes = Number(fixture.stays_min) || vm.runInContext("minutes()", fctx);
// How many words their real answers ran to, one entry an answer. Told only in
// general how long to talk, a text guest gave thirty words where the person
// had given 189, and an hour held a hundred questions instead of thirty.
const answerLengths = (fixture.lengths || []).filter((n) => n > 0);
function lengthNote() {
  if (!answerLengths.length) return "";
  const n = Math.max(10, Math.round(answerLengths[Math.floor(rand() * answerLengths.length)] / 10) * 10);
  return "\n[HOW LONG, THIS TIME] If the question gives you something to talk about, talk for about " + n +
    " words, the way you did in your first conversation" + (n >= 80 ? ": what happened, why, how it came out" : "") +
    ". If it asks for one time, one person or one case, give one. If she has asked you the same thing before in" +
    " THIS conversation (look back; your first conversation does not count), or you cannot tell what it means," +
    " say that in one sentence and stop.";
}

// --- the text models ----------------------------------------------------------
const usage = { calls: 0, mira_calls: 0, guest_calls: 0, by_model: {} };
const TEXT_ONLY_MIRA = "[TABLE READ — the room is text this time] Reply with exactly the words" +
  " you would say aloud on this turn and nothing else: no stage directions, no labels, no quotation marks.";
const SILENCE_SINCE = "[silence: nobody has spoken since your last line]";
const TEXT_ONLY_GUEST = "[TABLE READ] Reply with exactly the words you would say aloud and nothing" +
  " else: no stage directions, no labels. If you would say nothing at all, reply [silence].";

function countTokens(model, u) {
  const m = (usage.by_model[model] = usage.by_model[model] ||
    { prompt_tokens: 0, completion_tokens: 0, cached_tokens: 0, reasoning_tokens: 0, total_tokens: 0, calls: 0 });
  m.calls += 1;
  m.total_tokens += u.total_tokens || 0;
  m.prompt_tokens += u.prompt_tokens || 0;
  m.completion_tokens += u.completion_tokens || 0;
  m.cached_tokens += (u.prompt_tokens_details && u.prompt_tokens_details.cached_tokens) || 0;
  m.reasoning_tokens += (u.completion_tokens_details && u.completion_tokens_details.reasoning_tokens) || 0;
}

let lastFinish = "";
async function chat(model, messages, who) {
  usage.calls += 1;
  usage[who + "_calls"] += 1;
  if (usage.calls > MAX_CALLS) throw new Error("call budget reached (" + MAX_CALLS + ")");
  if ((llmCfg.mode || "xai") === "fake") return fakeReply(messages, who);
  const body = { model: model, messages: messages, temperature: who === "guest" ? 0.8 : 0.7, max_tokens: 3000 };
  if (llmCfg.reasoning_effort) body.reasoning_effort = llmCfg.reasoning_effort;
  let lastErr = null;
  for (let attempt = 0; attempt < 4; attempt++) {
    try {
      const res = await fetch("https://api.x.ai/v1/chat/completions", {
        method: "POST",
        // One cache key per voice per room: xAI routes a conversation to the
        // server holding its cached prefix by this header (engine.generator
        // does the same), and every call here extends the last one's prefix.
        headers: { "Content-Type": "application/json", Authorization: "Bearer " + process.env.XAI_API_KEY,
          "x-grok-conv-id": RUN_ID + "-" + who },
        body: JSON.stringify(body),
      });
      if (res.status === 429 || res.status >= 500) throw new Error("HTTP " + res.status);
      const data = await res.json();
      if (!res.ok) throw new Error("HTTP " + res.status + ": " + JSON.stringify(data).slice(0, 300));
      countTokens(model, data.usage || {});
      const choice = (data.choices || [])[0] || {};
      lastFinish = choice.finish_reason || "";
      return String((choice.message || {}).content || "");
    } catch (err) {
      lastErr = err;
      await new Promise((r) => setTimeout(r, 1500 * (attempt + 1)));
    }
  }
  throw lastErr;
}

// The offline stand-ins (tests and a free smoke run): enough shape to walk the
// room through its plan and closing round, never a judgment of Mira's words.
let fakeMiraN = 0, fakeGuestN = 0;
function fakeReply(messages, who) {
  const last = messages.slice(-3).map((m) => m.content).join("\n");
  if (who === "mira") {
    fakeMiraN += 1;
    const sys = messages[0].content.replace(TEXT_ONLY_MIRA, "") + "\n" +
      messages.slice(-1).map((m) => (m.role === "system" ? m.content : "")).join("\n");
    const lines = sys.split("\n").map((l) => l.trim()).filter(Boolean);
    const qLine = lines.reverse().find((l) => /\?[\u201d"]?$/.test(l)) || "";
    const handed = /[\u201c"]([^\u201c\u201d"]{8,300}\?)[\u201d"]/.exec(qLine) ||
      (qLine && !/^\[/.test(qLine) ? [qLine, qLine] : null);
    if (/goodbye|Say goodbye/i.test(last) && /over/i.test(last)) return "Goodbye, and thank you.";
    if (/thank them warmly|that's the end of the recording|end of the recording/i.test(last)) {
      return "Thank you so much for this. That's the end of the recording, you can hang up now.";
    }
    if (handed) return "That makes sense. " + handed[1];
    return "That's a real turn in the story. What happened " + (fakeMiraN % 2 ? "next" : "after that") + "?";
  }
  fakeGuestN += 1;
  if (/hang up now|goodbye/i.test(last)) return "Thank you, goodbye.";
  return "Well, the honest answer is that it started with one stubborn customer in Detroit and a" +
    " spreadsheet nobody trusted, and we spent a year " + (fakeGuestN % 2 ? "fixing that." : "learning why.");
}

/** The offline line writer: a question nobody has asked yet, in its JSON. */
let fakeWriterN = 0;
function fakeWriterReply(body) {
  fakeWriterN += 1;
  const system = ((body.messages || [])[0] || {}).content || "";
  if (/"answered"/.test(system)) return JSON.stringify({ answered: true, before: "" });
  if (/"finished"/.test(system)) {
    return JSON.stringify({ finished: ["how the shop began"], covered: [], open: ["a customer in Detroit who never paid"],
      lacks: "story", point: fakeWriterN % 3 ? "what the first winter cost" : "", go: 0, door: "the winter", aim: "who kept faith", careful: "" });
  }
  const asks = ["Who was that customer in Detroit?", "What did the spreadsheet get wrong?", "Why did nobody trust it?",
    "How did a whole year go by?", "What made that person so stubborn?", "Which number did you stop believing first?",
    "Who told you to give up?", "How much money was left by winter?", "What would your brother say about that year?",
    "Where were you standing when the phone rang?", "How did your partner take the news?", "What did you sell instead?",
    "Who fixed the broken column?", "Why keep going after the second refusal?", "What does a normal Monday hold now?",
    "How did the rent get paid?", "What did the factory floor sound like?", "Who still calls you from those days?",
    "Which promise turned out hardest to keep?", "How would a rival tell this story?", "What was written on the whiteboard?",
    "Why Detroit and not Chicago?", "Who taught you to read a balance sheet?", "What broke on launch morning?"];
  return JSON.stringify({ detail: "one stubborn customer in Detroit", ideas: [], move: ["moment", "gap", "why", "how"][fakeWriterN % 4],
    before: "", ask: asks[(fakeWriterN - 1) % asks.length] });
}

function clean(text) {
  return String(text || "")
    .replace(/<think>[\s\S]*?<\/think>/g, " ")
    .replace(/^\s*(?:Mira|Guest|Host)\s*:\s*/i, "")
    .replace(/\*[^*]{1,60}\*/g, " ")
    .replace(/\[(?:pause|laughs?|silence)\]/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
}
function wordCount(t) { return (String(t || "").match(/\S+/g) || []).length; }

// --- what each side hears ------------------------------------------------------
const utterances = [];          // the room's record, both speakers
const guestHistory = [];        // the guest's side: Mira is "user", the guest is "assistant"
let itemSeq = 0;

function miraMessages(agent, instructions) {
  // A response's instructions REPLACE the session's for that one response in
  // the Voice Agent API, so on a turn the room directs (a round question, a
  // shape, a steer) her system message is base + the room's note, exactly
  // what the voice model reads. Sent as a trailing system message instead,
  // the text model answered the note itself ("Understood.") on the Dec 2
  // run, a fault no voice room shows.
  const base = (agent.session && agent.session.instructions) || config.mira_system_prompt || "";
  const system = (instructions || base) + "\n\n" + TEXT_ONLY_MIRA;
  const msgs = [{ role: "system", content: system }];
  agent.history.forEach(function (h) { msgs.push({ role: h.role, content: h.content }); });
  // Her last line, and nobody has spoken since: the voice model hears the
  // silence; a text model given two assistant turns in a row copies the last
  // one word for word (Dec 2 run: "Of course." three times). Say the silence.
  const lastSpoken = agent.history.filter((h) => h.role !== "system").slice(-1)[0];
  if (lastSpoken && lastSpoken.role === "assistant") msgs.push({ role: "user", content: SILENCE_SINCE });
  // The room's directions for this one turn, said again after the
  // conversation. A text model reads a long transcript's own pattern over a
  // line at the top of its system message: run 6 (Dec 2) asked a question of
  // its own in place of the handed round question on 17 of 30 round turns,
  // far beyond any voice room. Phrased as what her next words do, so it is
  // never answered as a note.
  const turn = turnDirections(instructions, base);
  if (turn) {
    msgs.push({ role: "system", content: "Your next words, spoken to the guest now, follow these" +
      " directions for this one turn (never mention or acknowledge them):\n" + turn });
  }
  return msgs;
}

/** What the room added to her brief for this one turn, or "" when nothing. */
function turnDirections(instructions, base) {
  if (!instructions || instructions === base) return "";
  let n = 0;
  const max = Math.min(instructions.length, base.length);
  while (n < max && instructions.charCodeAt(n) === base.charCodeAt(n)) n++;
  if (n < 200) return "";   // a whole brief of its own (the hold check-in): it is the system message
  return instructions.slice(n).trim().slice(-2500);
}

async function miraTurn(agent) {
  const req = agent.pending;
  agent.pending = null;
  const handed = req.words || "";      // spoken by the platform as they stand; anything else is hers to say
  const msgs = handed ? [] : miraMessages(agent, req.instructions);
  const raw = handed || await chat(llmCfg.mira_model || "grok-4.3", msgs, "mira");
  // What the room told her for this one turn (the per-turn instructions and
  // any notes since her last line), kept beside her words for the reader.
  const told = [];
  for (let i = msgs.length - 1; i > 0 && msgs[i].role === "system"; i--) told.unshift(msgs[i].content);
  const base = (agent.session && agent.session.instructions) || "";
  if (handed) told.push("[WRITTEN] " + handed);
  else if (req.instructions && req.instructions.indexOf(base) === 0) told.push(req.instructions.slice(base.length).trim());
  else if (req.instructions) told.push(req.instructions.slice(-1500));
  let text = clean(raw);
  now += MIRA_LATENCY_MS;
  if (!text) {
    // An empty reply is a response with no audio: the room hears silence,
    // never a filler word the voice would not have said (run 4's "Mm.").
    note("mira_empty_reply", lastFinish);
    agent.active = { cancelled: false };
    emit(agent, "ResponseCreated", {});
    await flush();
    emit(agent, "ResponseDone", {});
    agent.active = null;
    return;
  }
  const itemId = "mira-" + (++itemSeq);
  agent.active = { cancelled: false };
  emit(agent, "ResponseCreated", {});
  await flush();
  if (agent.active.cancelled) {
    emit(agent, "ResponseDone", {});
    agent.active = null;
    note("mira_cancelled_before_speaking", text.slice(0, 80));
    return;
  }
  // Words arrive as she speaks them; the room may cancel a sign-off mid-line.
  const words = text.split(" ");
  let spoken = words.length;
  for (let i = 0; i < words.length; i += 6) {
    emit(agent, "ResponseOutputAudioTranscriptDelta", { delta: (i ? " " : "") + words.slice(i, i + 6).join(" "), item_id: itemId });
    if (agent.active.cancelled) { spoken = Math.min(words.length, i + 6); break; }
  }
  const said = words.slice(0, spoken).join(" ");
  emit(agent, "ResponseOutputAudioTranscriptDone", { transcript: said, item_id: itemId });
  agent.history.push({ role: "assistant", content: said, item_id: itemId });
  const start = now;
  const end = start + wordCount(said) * MIRA_MS_PER_WORD;
  utterances.push({ role: "mira", start: (start - startMs) / 1000, end: (end - startMs) / 1000, text: said,
    cut: spoken < words.length, written: !!handed, room_said: told.join("\n").slice(0, 1500) });
  if (spoken < words.length) note("mira_cut_mid_line", said);
  guestHistory.push({ role: "user", content: said });
  emit(agent, "ResponseDone", {});
  agent.active = null;
  guest.nextAt = end + gapMs();
}

// --- the guest ----------------------------------------------------------------
const guest = {
  call: null, in: false, nextAt: null, leaveAt: null, said: 0, cues: [], pauseOwed: false, thinkOwed: false,
  leftAfterGoodbye: false,
};

async function guestTurn() {
  guest.nextAt = null;
  const msgs = [{ role: "system", content: guestInstructions }].concat(guestHistory);
  msgs.push({ role: "system", content: TEXT_ONLY_GUEST + lengthNote() });
  let text = clean(await chat(llmCfg.guest_model || llmCfg.mira_model || "grok-4.3", msgs, "guest"));
  if (!text || /^\[?silence\]?\.?$/i.test(text)) { note("guest_silent", ""); return; }
  guestHistory.push({ role: "assistant", content: text });
  // The cues that shape the delivery, not the words.
  let segments = [text];
  let gap = 0;
  if (guest.thinkOwed && /^let me think\b[,.!]?/i.test(text)) {
    const m = /^let me think\b[,.!]?/i.exec(text);
    segments = [m[0], text.slice(m[0].length).trim()].filter(Boolean);
    gap = LET_ME_THINK_MS; guest.thinkOwed = false;
  } else if (guest.pauseOwed && wordCount(text) >= 12) {
    const w = text.split(" ");
    const cut = Math.floor(w.length / 2);
    segments = [w.slice(0, cut).join(" ").replace(/[.,;:!?]+$/, ""), w.slice(cut).join(" ")];
    gap = PAUSE_MID_THOUGHT_MS; guest.pauseOwed = false;
  }
  const itemId = "guest-" + (++itemSeq);
  let heard = "";
  const vad = vadMs();
  for (let s = 0; s < segments.length; s++) {
    const heardBefore = s > 0 && gap >= vad;   // the VAD saw a stop before this piece
    if (s > 0) {
      // The pause inside the answer: the VAD reports it only once it has
      // lasted the end-of-turn silence (speak() already waited that long).
      await stepTo(now + Math.max(0, gap - (heardBefore ? vad : 0)), !heardBefore);
      if (liveAgent && (liveAgent.pending || liveAgent.active)) {
        note("room_took_the_pause", "after: " + heard.slice(-80));
        guestHistory[guestHistory.length - 1].content = heard;
        break;
      }
    }
    const last = s === segments.length - 1;
    await speak(segments[s], itemId, heard, s === 0 || heardBefore, last || gap >= vad);
    heard = (heard ? heard + " " : "") + segments[s];
  }
  guest.said += 1;
}

function vadMs() {
  const td = config.turn_detection || {};
  const v = Number(td.silence_duration_ms);
  return isFinite(v) && v > 0 ? v : 900;
}

/** Their words while they are still speaking, one copy of the whole item each
 *  time. A session that asked for the live transcription model gets them the
 *  way xAI sends them (an event the connector has no name for). */
function liveCopy(agent, transcript, itemId) {
  const audio = (agent.session && agent.session.audio && agent.session.audio.input) || {};
  if (audio.transcription && audio.transcription.model) {
    emit(agent, "Unknown", { type: "conversation.item.input_audio_transcription.updated", transcript: transcript, item_id: itemId });
  } else emit(agent, "ConversationItemInputAudioTranscriptionCompleted", { transcript: transcript, item_id: itemId });
}

/** One stretch of the guest's speech. The VAD's start and stop events come as
 *  the live API sends them: stop only after the end-of-turn silence. */
async function speak(text, itemId, before, startEvent, stopEvent) {
  const agent = liveAgent;
  if (!agent || !guest.in) return;
  const t0 = now;
  if (startEvent) emit(agent, "InputAudioBufferSpeechStarted", {});
  const words = text.split(" ");
  const ms = Math.max(600, words.length * GUEST_MS_PER_WORD);
  const steps = Math.max(1, Math.floor(ms / 1000));
  for (let i = 1; i <= steps; i++) {
    await stepTo(t0 + Math.round(ms * i / steps), true);
    const part = words.slice(0, Math.ceil(words.length * i / steps)).join(" ");
    liveCopy(agent, (before ? before + " " : "") + part, itemId);
  }
  const full = (before ? before + " " : "") + text;
  utterances.push({ role: "guest", start: (t0 - startMs) / 1000, end: (now - startMs) / 1000, text: text });
  const lastItem = agent.history.length ? agent.history[agent.history.length - 1] : null;
  if (lastItem && lastItem.item_id === itemId) lastItem.content = full;
  else agent.history.push({ role: "user", content: full, item_id: itemId });
  if (!stopEvent) return;
  await stepTo(now + vadMs(), true);
  emit(agent, "InputAudioBufferSpeechStopped", {});
  await stepTo(now + TRANSCRIPT_LAG_MS, true);
  emit(agent, "ConversationItemInputAudioTranscriptionCompleted", { transcript: full, item_id: itemId });
}

async function cough() {
  const agent = liveAgent;
  if (!agent || !guest.in) return;
  emit(agent, "InputAudioBufferSpeechStarted", {});
  await stepTo(now + COUGH_MS, true);
  emit(agent, "InputAudioBufferSpeechStopped", {});
  note("cough", "");
}

function deliverCues() {
  const elapsedMin = (now - (guest.joinedAt || now)) / 60000;
  while (guest.cues.length && guest.cues[0].at_min <= elapsedMin) {
    const beat = guest.cues.shift();
    note("cue", beat.kind);
    if (beat.kind === "cough") { guest.coughOwed = true; continue; }
    if (beat.kind === "pause_mid_thought") guest.pauseOwed = true;
    if (beat.kind === "let_me_think") guest.thinkOwed = true;
    const text = beatNote(beat.kind);
    if (text) guestHistory.push({ role: "system", content: "[CUE — do not read aloud] " + text });
  }
}

function guestLeaves(why) {
  if (!guest.in) return;
  guest.in = false;
  guest.nextAt = null;
  note("guest_left", why);
  fireCall(guest.call, "Disconnected", {});
}

// --- the loop -----------------------------------------------------------------
async function flush() { for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r)); }

/** Run the room's timers up to ``target``. With ``through`` false, stop early
 *  the moment the room asks Mira for a turn. */
async function stepTo(target, through) {
  for (;;) {
    await flush();
    if (!through && liveAgent && liveAgent.pending) return;
    const n = nextTimer();
    const answered = await roomCallDue(n ? Math.min(n[1].at, target) : target);
    if (answered) {
      now = Math.max(now, answered.at);
      roomCalls.splice(roomCalls.indexOf(answered), 1);
      answered.settle(answered.result);
      continue;
    }
    if (!n || n[1].at > target) break;
    const [id, t] = n;
    now = Math.max(now, t.at);
    if (t.every) t.at = now + t.every; else timers.delete(id);
    try { t.fn(); } catch (err) { note("timer_error", err.message); }
  }
  now = Math.max(now, target);
  await flush();
}

function roomOver() {
  try { return terminated || run("roomEnded"); } catch (e) { return terminated; }
}

async function main() {
  // The guest's leg dials the room, exactly as the participant session does.
  guest.call = makeCall();
  (handlers.CallAlerting || []).forEach(function (fn) {
    fn({ destination: "room-" + RUN_ID, headers: { "X-Run-Id": RUN_ID, "X-Role": "guest" }, call: guest.call });
  });
  guest.in = true;
  guest.joinedAt = now;
  guest.cues = (fixtureBeats || []).slice().sort((a, b) => a.at_min - b.at_min)
    .filter((b) => b.at_min * 60 * 1000 <= fixtureMinutes * 60 * 1000);
  guest.leaveAt = now + fixtureMinutes * 60 * 1000;
  if (fixture.leaves_at_min) guest.leaveAt = Math.min(guest.leaveAt, now + fixture.leaves_at_min * 60 * 1000);
  if (fixture.speaks_first) guest.nextAt = now + 2500;
  const deadline = now + (Number(config.planned_minutes || 15) + 15) * 60 * 1000;
  let goodbyeSeenAt = 0;

  while (!roomOver() && now < deadline) {
    await flush();
    deliverCues();
    if (liveAgent && liveAgent.pending) {
      if (!guest.in && !guest.everJoinedAgain) { liveAgent.pending = null; }
      else { await miraTurn(liveAgent); continue; }
    }
    if (guest.in && now >= guest.leaveAt) { guestLeaves("the fixture's length"); continue; }
    if (guest.in && guest.coughOwed && guest.nextAt === null) { guest.coughOwed = false; await cough(); continue; }
    if (guest.in && guest.nextAt !== null && now >= guest.nextAt) {
      await guestTurn();
      // After her goodbye the guest says theirs and leaves, as a person would.
      let closed = false;
      try { closed = run("closingThanksSent"); } catch (e) { closed = false; }
      if (closed && !goodbyeSeenAt) goodbyeSeenAt = now;
      if (goodbyeSeenAt && now - goodbyeSeenAt > 15000) guestLeaves("said goodbye");
      continue;
    }
    if (!guest.in && goodbyeSeenAt === 0 && timers.size === 0) break;
    const targets = [deadline, now + 30000];
    if (guest.in) targets.push(guest.leaveAt);
    if (guest.nextAt !== null) targets.push(guest.nextAt);
    if (guest.cues.length) targets.push(guest.joinedAt + guest.cues[0].at_min * 60000);
    await stepTo(Math.min.apply(null, targets), false);
    if (!guest.in && now - guest.leaveAt > 6 * 60 * 1000) break;   // the room's own teardown is long; we have what we need
  }
}

main().then(function () {
  write(null);
}).catch(function (err) {
  write(err);
});

function write(err) {
  const out = {
    ok: !err, error: err ? String(err.message || err) : null,
    start: new Date(startMs).toISOString(),
    sim_minutes: Math.round((now - startMs) / 600) / 100,
    utterances: utterances, trace: trace, events: events, usage: usage,
    sessions: agents.length, fixture_minutes: fixtureMinutes,
  };
  fs.writeFileSync(outPath, JSON.stringify(out, null, 1));
  process.exit(0);
}
