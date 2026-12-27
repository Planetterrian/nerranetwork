// The line writer's own functions, callable from Python (Dec 26 2026).
//
// Loads the interview scenario in a node vm with the platform stubbed and
// runs the PURE functions the live room runs (writerMessages, readWriterReply,
// writerLine, and the producer's producerMessages, readProducerNote and
// withProducer), so the line bench measures exactly what a room would send,
// accept and say. No network, no room, no timers.
//
// Usage: node line_writer_cli.js <scenario.js> < jobs.json > results.json
// jobs:  [{op: "messages", brief, said, state, note} |
//         {op: "line", text, answer, asked, said, state} |
//         {op: "producer", brief, said, state} |
//         {op: "note", text, planned} |
//         {op: "hurt", text} |
//         {op: "const"}]
"use strict";
const fs = require("fs");
const vm = require("vm");

const source = fs.readFileSync(process.argv[2], "utf8");
const names = new Proxy({}, { get: function (t, k) { return String(k); } });
const quiet = function () {};
const ctx = {
  console, JSON, Math, Object, Array, String, Number, Boolean, RegExp, Promise, Error, Date,
  parseInt, parseFloat, isFinite, encodeURIComponent,
  setTimeout: function () { return 0; }, clearTimeout: quiet,
  setInterval: function () { return 0; }, clearInterval: quiet,
  Logger: { write: quiet }, require: quiet, Modules: names,
  VoxEngine: { addEventListener: quiet, terminate: quiet, customData: function () { return "{}"; } },
  AppEvents: names, CallEvents: names, PlayerEvents: names, RecorderEvents: names, ConferenceEvents: names,
  Grok: { VoiceAgentAPIEvents: names },
  Net: { httpRequestAsync: function () { return Promise.resolve({ code: 0, text: "" }); } },
};
vm.createContext(ctx);
vm.runInContext(source, ctx, { filename: "age_of_ai_interview.js" });

const jobs = JSON.parse(fs.readFileSync(0, "utf8"));
ctx.__jobs = jobs;
const out = vm.runInContext(`
  __jobs.map(function (j) {
    if (j.op === "messages") {
      return writerMessages(j.brief, j.said, withProducer(Object.assign({ emptied: writerAnswers(j.said).emptied }, j.state), j.note));
    }
    if (j.op === "producer") return producerMessages(j.brief, j.said, j.state);
    if (j.op === "note") return readProducerNote(j.text, j.planned);
    if (j.op === "hurt") return writerHurt(j.text);
    if (j.op === "line") {
      const reply = readWriterReply(j.text);
      const back = j.said ? writerAnswers(j.said) : null;
      const heard = back ? { heard: writerHeard(j.said), emptied: back.emptied, no_one: back.no_one, recent: back.recent, asked_again: back.asked_again, asks_her: back.asks_her, befores: writerBefores(j.said) } : { heard: "" };
      const got = writerLine(reply, j.answer, j.asked, Object.assign(heard, j.state));
      got.reply = reply;
      return got;
    }
    if (j.op === "const") {
      return { ask_max: WRITER_ASK_MAX_WORDS, before_max: WRITER_BEFORE_MAX_WORDS, moves: WRITER_MOVES,
        fronts: WRITER_FRONTS, lacks: Object.keys(PRODUCER_LACKS) };
    }
    return null;
  })`, ctx);
process.stdout.write(JSON.stringify(out));
