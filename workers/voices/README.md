# Voices API Worker (The Age of AI + Nerra Voices)

Webhook + tool-endpoint layer for the live-interview pipeline
([`docs/age_of_ai_plan.md`](../../docs/age_of_ai_plan.md)). Thin by design:
handlers update Supabase, send the occasional transactional email, and fire
`repository_dispatch` events that the `nerra_voices_*` GitHub Actions
workflows consume.

## Shows (September 2026)

One Worker, one set of tables, two shows. `guest_applications.show` and
`interviews.show` (migration `20260905_voices_show_routing.sql`, default
`age_of_ai`) say which show a row belongs to, and every Slack prefix, email
subject/sign-off, page title, brand colour and studio URL is looked up from
the `SHOWS` map in `src/index.ts`:

| slug | name | short label | colour | apply page | studio page |
|---|---|---|---|---|---|
| `age_of_ai` | The Age of AI | Age of AI | `#7C3AED` | `age-of-ai-apply.html` | `age-of-ai-studio.html?show=age_of_ai` |
| `nerra_voices` | Nerra Voices | Nerra Voices | `#0F766E` | `nerra-voices-apply.html` | `age-of-ai-studio.html?show=nerra_voices` |

The map mirrors `pipelines/voices/shows.py` (which reads `shows/<slug>.yaml`
`voices:` blocks) — change a value in the yaml and here together. Helpers:
`showFor(row, ...fallbacks)` (row.show → default `age_of_ai`), `isShow(slug)`,
`studioUrl(show, interviewId)`, `bookingUrl(env, show)`.

How the show is decided at each step:

- **Apply** — the form posts `show` (each apply page hardcodes its own slug);
  unknown/missing → `age_of_ai`. If the Nerra Producer inbox job already
  created an `invited` row for the same email, the form completes that row
  (status → `pending`, form fields merged over the stub, `source`/
  `pitched_show`/`email_thread_id`/`publicist_*` kept) instead of inserting
  a duplicate.
- **Triage** — `/voices/admin/triage` groups pending rows by show, shows
  the Producer's provenance fields, and has a per-row "Reassign" control →
  `POST /voices/triage-reassign {application_id, show}`. Approval emails the
  show's booking link (`CALCOM_BOOKING_URL_NERRA_VOICES` for Nerra Voices,
  else `CALCOM_BOOKING_URL`).
- **Cal.com booking** — the event type in the payload (`eventType.slug`,
  `eventTypeId`, `eventTypeSlug`) is matched against
  `CALCOM_EVENT_SLUG_AGE_OF_AI` / `CALCOM_EVENT_SLUG_NERRA_VOICES` when set;
  otherwise a slug containing `voices` → `nerra_voices`, else `age_of_ai`.
  The approved application is looked up with `show=eq.<slug>` first, then
  (logged) any approved application for that email. The interview row is
  written with the application's show and the confirmation links the studio
  with `&show=<slug>`.
- **Everything downstream** (editorial/guest review, gate-2 housekeeping,
  studio-state) resolves the show from the interview row, falling back to
  its application.

**Documented deviation from the pipeline spec §5.6:** the spec sketched
these as Vercel/Next.js routes beside Bill Saved. This repo's API surface
is Cloudflare Workers on `api.nerranetwork.com` (gallery worker precedent),
so they live here — the handler logic ports 1:1 to Next.js route files if
the operator later prefers Vercel. Routing: the gallery worker owns
`api.nerranetwork.com` as a custom domain; this worker claims only
`api.nerranetwork.com/voices/*` via a zone route (more-specific routes win).

## Endpoints

| Route | Purpose |
|---|---|
| `POST /voices/apply` | Public guest application form (both apply pages post here with their `show`) |
| `POST /voices/interview-complete` | Voximplant scenario hangup webhook → `repository_dispatch: interview-complete` (signed, see below). Oct 21 2026: the room's turn-taking counters (`barge_ins`, `server_turns`, `self_answers_blocked`, `closing_round_complete`, `closing_questions_asked`) are kept inside `grok_session_log`; a run whose `session_kind` is `rehearsal` (the rehearsal harness's fixture guest) is stored with `grok_session_log.rehearsal = true` and nothing is dispatched or emailed |
| `POST /voices/cal-com-booked` | Cal.com booking webhook → schedules the interview + confirmation email. A `closing` event type books the closing session; Oct 21 2026: the event type named by `CALCOM_EVENT_SLUG_HELLO` (else a slug or title containing "hello") books the five-minute pre-call hello — its own row with `session_kind` `hello`, `duration_min` 5 and `hello_for_interview_id` = the guest's scheduled interview (migration `20261021_pre_call_hello.sql`) — and the guest gets the usual confirmation with the studio link and no prep brief |
| `GET/POST /voices/review/<token>` | Guest transcript review (gate 2): approve → `repository_dispatch: interview-approved-by-guest`; removal requests → back to Patrick. Oct 21 2026: the page shows `edit_transcript` (the transcript of the edit a listener will hear) when the pipeline wrote one, each timed line is clickable and a click stores `{start_sec, end_sec, line}` in `editorial_packages.guest_redaction_windows`; the production is dispatched BEFORE the package is marked approved (a thrown dispatch leaves the interview at `approved` for housekeeping to retry). Dec 27 2026: the page also shows how the episode introduces the guest (title, company, links, a line about them) in boxes; a box they change goes to `guest_applications`, which is what the publisher prints, and Patrick's email says what it was before |
| `GET/POST /voices/survey/<token>` | Oct 21 2026: Mira's three-question survey a day after the room (1–5 against a human host, one thing to change, recommend to a peer) → `editorial_packages.survey_*`; the pipeline mints `survey_token` and emails the link whether or not the guest opens the review page |
| `GET /voices/admin/triage?token=…` | Patrick's application triage UI (~30 s/app), grouped by show |
| `GET /voices/admin/review/<pkg-id>?token=…` | Patrick's editorial review UI (gate 1): audio + transcript + drafts, approve/kill; and the same boxes about the guest, saved with his Approve |
| `POST /voices/triage-decision` · `POST /voices/triage-reassign` · `POST /voices/editorial-decision` | The admin actions (token-gated); `triage-reassign` moves an application to the other show; a second Approve at gate 1 is a no-op (no second guest email, no new deadline — Oct 21 2026) |
| `POST /voices/lesson-decision` | Promote or retire a proposed Mira lesson. Oct 21 2026: a package's review token decides only the lessons its own interview proposed; a show's standing lesson or a `network` lesson needs `ADMIN_TOKEN` (the review page hides those buttons otherwise) |
| `GET /voices/studio-state?interview=…&role=guest\|host` | Studio page poll: `ready`/`run_id` while the newest run is joinable (`awaiting_guest` or `in_progress` — every role, rejoins included), `show` / `show_name` for branding, `host_mode`, `guest_joined`, `host_joined`, `live_run_id`/`run_status` |
| `POST /voices/studio-auth {key, role?}` | Voximplant one-time-key login → `{token, user, role}`; since the room model (Sept 9 2026) every role signs in as the shared `guest` studio user (derived password) — no admin token |
| `POST /voices/leg-event {run_id, role, event[, record_url, video_url]}` (signed, see below) | The room reports each leg's `joined`/`left` → `guest_joined_at` (first join), `host_joined_at` (first join; a rejoin clears `host_left_at`), `host_left_at`; each participant session's `left` also carries its recording URLs → `recording_guest_url` / `recording_host_url`, `grok_session_log.voximplant_record_url` / `voximplant_video_url` (extra guests → `extra_guest_record_urls`) |
| `POST /voices/upload-chunk?run_id=&role=&seq=[&token=]` | Raw `audio/webm` body (≤ 10 MB) from the studio page's local MediaRecorder → R2 `<r2_prefix>/local/<run_id>/<role>/<seq:05d>.webm`. Uploads (any role) need run status `fired\|in_progress\|awaiting_guest\|completed` (the tail arrives after hangup) |
| `POST /voices/upload-done {run_id, role, chunks, mime, started_at, duration_ms, token?}` | HEADs every chunk, writes `…/<role>/manifest.json` (ordered keys, `missing`, timings) and sets `interview_runs.local_<role>_url` to the manifest **key** (the pipeline reads R2 with its own credentials) |
| `GET /voices/host-link?interview=…&token=…` | Admin: Patrick's co-host studio link (`…&role=host` — no token on the link itself since the room model) |
| `GET /voices/episode-lookup` · `GET /voices/guest-brief` · `POST /voices/fact-check` | Mira's three in-call tools (spec §3.2) |
| `scheduled` (daily 17:00 UTC) | Gate-2 housekeeping: day-4 guest reminder, day-7 auto-approve |
| `scheduled` (every 5 min) | Punctual fire-tick → `repository_dispatch: fire-tick` (GitHub's own 5-minute cron arrives hours late under load). Oct 13 2026: gated on the schedule — `fireTickDue` reads Supabase for an interview at briefed/scheduled/in_progress inside [now-48h, now+140min] or a live run and dispatches only then; any Supabase error dispatches (fail-open) and the :00/:30 ticks always dispatch. 288 no-op jobs a day → ~50. |
| `GET /voices/health` | Deploy verification: which secrets are set (never values — includes `vox_host_password` and the `voices_r2` binding), cron config, and a live read-only GitHub auth probe — `github_status: 401` means the stored token is bad (expired, or pasted with a trailing newline); `repository_dispatch` needs **Contents: Read and write** |

## Signed webhooks (Oct 21 2026)

The room signs what it posts. With `VOICES_WEBHOOK_SECRET` set on the
Worker, `POST /voices/interview-complete`, `/voices/leg-event`,
`/voices/narration-take` and a scenario-sourced `/voices/studio-silence`
must carry `X-Voices-Signature: <lowercase hex HMAC-SHA256 of the raw
request body>` under that secret (a `sha256=` prefix is tolerated); a
missing or wrong header is a 401. The scenario gets the same value at
deploy (`__VOICES_WEBHOOK_SECRET__`, "Deploy Voximplant scenario"). With
the secret unset the Worker accepts unsigned posts and logs once, so the
Worker can be deployed before the scenario without dropping a live room's
hangup. The studio page's own routes (`/studio-check`, `/studio-silence`
from the browser, the uploads) cannot hold a secret and keep their run and
interview gates. Cal.com's booking webhook is verified against
`X-Cal-Signature-256` (hex HMAC-SHA256 of the raw body) when
`CALCOM_WEBHOOK_SECRET` is set. `GET /voices/health` reports both flags.

Oct 27 2026: phone-call interviews were retired; `/voices/studio-phone` and
`/voices/admin/call-guest` now answer 410, and `/voices/studio-reschedule`
emails a stuck guest their move link.

Other hardening (Oct 21): `/voices/studio-phone` dialled only an
interview at `scheduled`, `briefed` or `in_progress` (it could flip a
recorded interview back to `briefed`); gate-2 housekeeping runs each
package in its own try, so one bounced reminder no longer stops the rest,
and it re-dispatches a package whose guest approved while the GitHub
dispatch failed; `/voices/join` opens the studio only for
`?interview=<id>&t=<manage token>` and otherwise emails the link to the
address on the booking (it used to redirect anyone who typed a guest's
address inside the last half hour); the emails say the studio opens
fifteen minutes before, which is what `STUDIO_OPENS_BEFORE_MS` does.

## Tests

```bash
cd workers/voices && npm install && npx vitest run   # test/*.test.ts
npx tsc --noEmit                                      # typecheck
```

`tests/test_voices_worker_hardening_2026_10_21.py` reads the source as
text from Python for the contract lines, so CI guards them without Node.

## Deploys

Pushes to `main` that touch `workers/voices` auto-deploy via Cloudflare
Workers Builds (root `workers/voices`, command `npx wrangler deploy`, no
preview builds). Runtime secrets stay in Wrangler (`wrangler secret put`);
a laptop `wrangler deploy` is no longer needed.

## Deploy

```bash
cd workers/voices
wrangler secret put SUPABASE_URL
wrangler secret put SUPABASE_SERVICE_KEY
wrangler secret put GITHUB_DISPATCH_TOKEN   # fine-grained PAT, Contents: Read and write (repository_dispatch); verify with GET /voices/health
wrangler secret put ADMIN_TOKEN             # long random string; gates /voices/admin/*
wrangler secret put RESEND_API_KEY
wrangler secret put VOICES_FROM_EMAIL
wrangler secret put CALCOM_BOOKING_URL
wrangler secret put SLACK_WEBHOOK           # optional
wrangler secret put VOICES_WEBHOOK_SECRET   # Oct 21 2026: the room's signing key (same value in the scenario deploy)
wrangler secret put CALCOM_WEBHOOK_SECRET   # optional: Cal.com webhook secret → X-Cal-Signature-256 verified
# Oct 19 2026 (optional): the half-hour producer tick dispatches a runner only
# when Gmail holds an unprocessed thread. Paste the SAME values the inbox
# workflow uses; unset = a dispatch every half hour, as before.
wrangler secret put GMAIL_SERVICE_ACCOUNT_JSON  # the service-account JSON (one line)
wrangler secret put GMAIL_DELEGATED_USER        # the delegated mailbox (patrick@avvizo.com in production)
# Nerra Voices (all optional — everything falls back to the Age of AI values):
wrangler secret put CALCOM_BOOKING_URL_NERRA_VOICES   # second Cal.com event; else CALCOM_BOOKING_URL is reused
wrangler secret put CALCOM_EVENT_SLUG_AGE_OF_AI       # Cal.com event-type slug (or numeric id) → routes the booking webhook
wrangler secret put CALCOM_EVENT_SLUG_NERRA_VOICES    # ditto; unset = slug containing "voices" → nerra_voices
wrangler secret put CALCOM_EVENT_SLUG_HELLO           # Oct 21 2026: the five-minute pre-call hello's event type (slug or id); unset = slug/title containing "hello"
# WebRTC studio + Phase 2 co-host (docs/cohost_phase2_contract.md):
#   NO studio passwords here. Since Sept 9 2026 the Worker derives the
#   guest/host passwords from ADMIN_TOKEN and the "Deploy Voximplant
#   scenario" workflow writes the same values onto the Voximplant users.
#   VOX_GUEST_USER / VOX_HOST_USER are optional (default guest / host).
wrangler secret put OPERATOR_PHONE                    # optional, E.164 — the fire step SMSes the host link
wrangler deploy                                       # binds R2 bucket podcast-audio as VOICES_R2 (wrangler.toml)
```

Verify with `GET /voices/health`: `configured.vox_host_password` and
`configured.voices_r2` must both be `true` before the first co-hosted show.

## Co-host studio (Phase 2, Sept 2026)

One studio page, two roles. `age-of-ai-studio.html?interview=…&show=…&role=guest`
is what the booking email sends the guest; `…&role=host&token=<ADMIN_TOKEN>`
(from `GET /voices/host-link`, emailed/SMSed to Patrick at fire time) is the
co-host page. The host page logs in as the Voximplant `host` user and
**waits**: the scenario dials it with `VoxEngine.callUser({username: host,
extraHeaders: {"X-Run-Id", "X-Role": "host"}})` once the guest is on the
line, and the page auto-answers audio-only (it checks `X-Run-Id` against its
own run and ignores anything else). If the leg drops, the scenario re-dials
every 20 s and the page re-arms its `IncomingCall` listener, so Patrick can
simply reload.

Both pages also record their selected microphone locally with
`MediaRecorder` (`audio/webm;codecs=opus`, 48 kHz, 192 kbps, 5 s chunks,
echo cancellation / noise suppression / AGC off) and stream the chunks to
`/voices/upload-chunk` with a sequential retry queue; on hangup they flush
and call `/voices/upload-done`. Failures are non-fatal — the Voximplant
per-leg recordings (`recording_guest_url` / `recording_host_url` /
`recording_mira_url`) remain the fallback, and the manifest's `missing`
array tells the post-interview pipeline when to use them.

Then point the external services at it:

- Voximplant scenario `WEBHOOK_URL` → `https://api.nerranetwork.com/voices/interview-complete` (already set in `voximplant/scenarios/age_of_ai_interview.js`).
- Cal.com event webhook → `https://api.nerranetwork.com/voices/cal-com-booked` (subscribe both event types to the same webhook).
- The public forms (`age-of-ai-apply.html` and `nerra-voices-apply.html` on the main site) post to `/voices/apply` with their `show`.

## Notes

- `fact_check_claim` deliberately returns an instruction that makes the
  agent use its own Grok web-search grounding — the named tool exists so
  fact checks are deliberate and auditable in the session log (spec §3.2),
  without duplicating a search stack in the Worker.
- `episode-lookup` reads the public site search index; if the index shape
  changes, the tool degrades to an empty result (never an error mid-call).
- The Voximplant recordings still move via the GitHub Actions pipelines,
  which have retry-friendly runtimes for multi-hundred-MB files. The only
  thing the Worker writes to R2 (`VOICES_R2`) is the studio pages' local
  recording chunks — small (≤ 10 MB) and uploaded as they are produced.
