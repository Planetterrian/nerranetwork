"""Phase 2 co-host (Sept 2026) — Worker + studio-page contracts.

String-level drift guards on workers/voices/src/index.ts, wrangler.toml and
age-of-ai-studio.html (the pattern tests/test_voices_worker_routing.py
uses), pinned to docs/cohost_phase2_contract.md as amended by the room
model (Sept 9 2026): every role signs in as the shared guest studio user
and places the same call (no admin token on the co-host link), the
participant sessions' leg events carry the per-person recording URLs onto
interview_runs, the completion webhook merges instead of overwriting, and
local browser recordings stream to the VOICES_R2 bucket under
<r2_prefix>/local/<run>/<role>/.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WORKER = (ROOT / "workers" / "voices" / "src" / "index.ts").read_text(encoding="utf-8")
WRANGLER = (ROOT / "workers" / "voices" / "wrangler.toml").read_text(encoding="utf-8")
README = (ROOT / "workers" / "voices" / "README.md").read_text(encoding="utf-8")
STUDIO = (ROOT / "age-of-ai-studio.html").read_text(encoding="utf-8")
SCENARIO = (ROOT / "voximplant" / "scenarios" / "age_of_ai_interview.js").read_text(encoding="utf-8")


def _fn(name: str) -> str:
    """Body of one top-level function in index.ts (up to the next one)."""
    assert name in WORKER, f"{name} missing from index.ts"
    return WORKER.split(name)[1].split("\nasync function")[0].split("\nfunction ")[0]


# ---------------------------------------------------------------------------
# Worker: env, SHOWS, routes
# ---------------------------------------------------------------------------

def test_env_has_host_creds_r2_and_operator_phone():
    env = WORKER.split("export interface Env {")[1].split("\n}")[0]
    assert "VOX_HOST_USER?: string" in env
    assert "VOX_HOST_PASSWORD?: string" in env
    assert "OPERATOR_PHONE?: string" in env
    assert "VOICES_R2: R2Bucket" in env


def test_shows_map_carries_r2_prefix():
    block = re.search(r"export const SHOWS: Record<ShowSlug, Show> = \{(.*?)\n\};", WORKER, re.S)
    assert block, "SHOWS map missing"
    assert 'r2Prefix: "age_of_ai"' in block.group(1)
    assert 'r2Prefix: "nerra_voices"' in block.group(1)
    assert "r2Prefix: string" in WORKER.split("export interface Show {")[1].split("\n}")[0]


@pytest.mark.parametrize("method,path,handler", [
    ("POST", "/voices/leg-event", "handleLegEvent"),
    ("POST", "/voices/upload-chunk", "handleUploadChunk"),
    ("POST", "/voices/upload-done", "handleUploadDone"),
    ("GET", "/voices/host-link", "handleHostLink"),
    ("POST", "/voices/studio-auth", "handleStudioAuth"),
    ("GET", "/voices/studio-state", "handleStudioState"),
])
def test_routes_present(method, path, handler):
    assert f'req.method === "{method}" && path === "{path}"' in WORKER, f"route {method} {path}"
    assert f"return {handler}(req, env)" in WORKER


def test_scenario_and_worker_agree_on_leg_event_url():
    assert 'API_BASE + "/leg-event"' in SCENARIO
    assert 'JSON.stringify({ run_id: runId, role: role, event: event })' in SCENARIO


# ---------------------------------------------------------------------------
# Worker: studio-auth / studio-state
# ---------------------------------------------------------------------------

def test_studio_auth_issues_shared_guest_creds_for_every_role():
    body = _fn("async function handleStudioAuth")
    assert 'body?.role === "host"' in body
    # Room model: no token gate, no host user — the role rides in X-Role.
    assert "adminTokenOk(" not in body
    assert 'studioUser(env, "host")' not in body
    # Sept 9 2026: passwords are derived from ADMIN_TOKEN on both sides,
    # never read from VOX_*_PASSWORD (a hand-typed mismatch hung Dan
    # Perra's live studio join).
    assert "await studioPassword(env, user)" in body
    assert "VOX_HOST_PASSWORD" not in body and "VOX_GUEST_PASSWORD" not in body
    assert '"studio auth not configured (ADMIN_TOKEN)" }, 503' in body
    assert 'studioUser(env, "guest")' in body
    assert "return json({ token, user, role })" in body
    ok = _fn("function adminTokenOk")
    # Oct 16 2026: constant-time compare (tokenEquals) replaced bare ===.
    assert "tokenEquals(t, expected)" in ok and '(env.ADMIN_TOKEN || "").trim()' in ok


def test_studio_state_reports_presence_and_joinable_run_for_every_role():
    body = _fn("async function handleStudioState")
    for field in ("host_mode: hostMode", "guest_joined: Boolean(latest?.guest_joined_at)",
                  "host_joined: Boolean(latest?.host_joined_at) && !latest?.host_left_at",
                  "live_run_id:", "run_status:"):
        assert field in body, field
    # Room model: the newest run is joinable while awaiting_guest/in_progress,
    # for guests, the co-host and anyone rejoining — no token, no host_user.
    assert "JOINABLE_RUN_STATUSES.has(String(latest.status))" in body
    assert "adminTokenOk(" not in body and "host_user" not in body
    joinable = WORKER.split("const JOINABLE_RUN_STATUSES = new Set([")[1].split("])")[0]
    for st in ("awaiting_guest", "in_progress"):
        assert f'"{st}"' in joinable
    # Existing fields survive.
    for field in ("ready: Boolean(run)", "run_id: run?.id ?? null", "show: show.slug",
                  "show_name: show.name", "interview_status: iv.status"):
        assert field in body, field


# ---------------------------------------------------------------------------
# Worker: leg-event, upload-chunk, upload-done, host-link, interview-complete
# ---------------------------------------------------------------------------

def test_leg_event_sets_first_join_and_host_left():
    body = _fn("async function handleLegEvent")
    assert "requireAdmin" not in body, "the scenario posts without a token"
    assert '["joined", "left"].includes(event)' in body
    assert 'if (!run) return json({ error: "run not found" }, 404)' in body
    assert "!run.guest_joined_at) patch.guest_joined_at = now" in body
    assert "if (!run.host_joined_at) patch.host_joined_at = now" in body
    assert 'event === "left") patch.host_left_at = now' in body
    assert "host_attempts" not in body, "attempts come from the webhook, not leg-event"


def test_upload_chunk_contract():
    body = _fn("async function handleUploadChunk")
    assert "LOCAL_CHUNK_MAX_BYTES" in body and "10 * 1024 * 1024" in WORKER
    assert "req.arrayBuffer()" in body
    assert "env.VOICES_R2.put(key, body, { httpMetadata: { contentType } })" in body
    assert "return json({ ok: true, key, size: body.byteLength })" in body
    # Oct 28 2026: the extension follows the take (an audio take is always
    # .webm; Safari's camera records MP4).
    assert '`${String(seq).padStart(5, "0")}.${ext}`' in body
    assert "const ext = chunkExt(kind, contentType);" in body
    key = _fn("function localKey")
    # Sept 10 2026: a per-join take id keeps a rejoin from overwriting the
    # first half's chunks. Absent (old clients), the layout is unchanged.
    # Oct 28 2026: a video take has its own lane beside the audio take.
    assert "`${show.r2Prefix}/local/${runId}/${lane}/${take}${name}`" in key
    assert 'const lane = kind === "video" ? `${role}-video` : role;' in key
    assert 'const take = sid ? `${sid}/` : "";' in key
    gate = _fn("async function localUploadGate")
    assert "adminTokenOk(" not in gate, "room model: host uploads need no token"
    assert "!GUEST_UPLOAD_STATUSES.has(String(run.status))" in gate
    statuses = WORKER.split("const GUEST_UPLOAD_STATUSES = new Set([")[1].split("])")[0]
    for st in ("fired", "in_progress", "awaiting_guest", "completed"):
        assert f'"{st}"' in statuses, f"guest uploads must be allowed while {st}"


def test_upload_done_writes_manifest_key_and_reports_missing():
    body = _fn("async function handleUploadDone")
    assert "env.VOICES_R2.head(key)" in body
    assert "missing.push(key)" in body
    assert 'localKey(gate.show, runId, gate.role, "manifest.json", sid, kind)' in body
    for field in ("mime:", "started_at:", "duration_ms:", "completed_at:", "chunks: keys", "missing,"):
        assert field in body, field
    assert "[`local_${gate.role}_url`]: manifestKey" in body, "store the KEY, not a URL"
    assert "return json({ ok: true, key: manifestKey, chunks: keys.length, missing" in body


def test_interview_complete_merges_and_never_nulls_per_leg_urls():
    body = _fn("async function handleInterviewComplete")
    # Room model: per-person URLs arrive via leg-event; the completion
    # payload merges into grok_session_log and only sets what it carries.
    # Dec 8 2026: only its own keys, merged in the database, never the stale
    # copy written back (that erased takes upload-done appended meanwhile).
    assert "grok_session_log: {\n" not in body and "grok_session_log: { ...existingLog" not in body
    assert "mergeSessionLog(env, payload.run_id, logPatch)" in body
    assert "payload.voximplant_mira_record_url ? { recording_mira_url:" in body
    assert "payload.voximplant_host_record_url ? { recording_host_url:" in body
    assert "payload.host_joined_at ? { host_joined_at:" in body
    assert "host_attempts: Number(payload.host_attempts ?? 0) || 0" in body
    assert "payload.audio_path ? { audio_path:" in body
    assert 'dispatch(env, "interview-complete", { run_id: payload.run_id })' in body
    # The room session actually sends those keys.
    for key in ("voximplant_mira_record_url", "host_joined_at", "host_left_at",
                "host_attempts", "audio_path"):
        assert f"{key}:" in SCENARIO, f"scenario webhook payload lacks {key}"


def test_leg_event_left_carries_recording_urls():
    body = _fn("async function handleLegEvent")
    assert "patch.recording_host_url = recordUrl" in body
    assert "patch.recording_guest_url = recordUrl" in body
    assert "logPatch.voximplant_record_url = recordUrl" in body
    assert "logPatch.voximplant_video_url = videoUrl" in body
    assert "mergeSessionLog(env, runId, logPatch)" in body
    assert "extra_guest_record_urls" in body
    # Participant sessions send them.
    assert 'event: "left"' in SCENARIO and "record_url: pRecordUrl, video_url: pVideoUrl" in SCENARIO


def test_host_link_and_guest_studio_url_roles():
    assert '&role=${role}' in WORKER
    assert 'studioUrl(show, interviewId, "guest")' in _fn("async function handleCalComBooked")
    link = _fn("function hostStudioUrl")
    assert 'studioUrl(show, interviewId, "host")' in link
    assert "token" not in link.split("{")[1], "room model: the co-host link carries no token"
    body = _fn("async function handleHostLink")
    assert "requireAdmin(req, env)" in body
    assert "url: hostStudioUrl(env, show, interviewId)" in body


def test_health_reports_host_password_and_r2():
    body = _fn("async function handleHealth")
    assert "studio_passwords_derived: !!env.ADMIN_TOKEN" in body
    assert "voices_r2: !!env.VOICES_R2" in body


# ---------------------------------------------------------------------------
# wrangler.toml + README
# ---------------------------------------------------------------------------

def test_wrangler_has_r2_binding_and_documents_vars():
    assert "[[r2_buckets]]" in WRANGLER
    assert 'binding = "VOICES_R2"' in WRANGLER
    assert 'bucket_name = "podcast-audio"' in WRANGLER
    for var in ("VOX_HOST_USER", "VOX_HOST_PASSWORD", "OPERATOR_PHONE"):
        assert var in WRANGLER, f"wrangler.toml must document {var}"
    for text in ("/voices/leg-event", "/voices/upload-chunk", "/voices/upload-done",
                 "/voices/host-link", "NO studio passwords here"):
        assert text in README


# ---------------------------------------------------------------------------
# Studio page
# ---------------------------------------------------------------------------

def test_studio_reads_role_without_token():
    assert 'params.get("role") === "host" ? "host" : "guest"' in STUDIO
    assert "Co-host studio" in STUDIO
    assert "hold on" in STUDIO
    assert 'role: role' in STUDIO and "authBody.token" not in STUDIO
    assert "missing its token" not in STUDIO, "room model: no token gate on the co-host link"
    assert '"&role=" + role' in STUDIO, "studio-state poll must carry the role"


def test_studio_every_role_places_the_same_call():
    # Room model: nobody waits to be called; the host is a participant.
    assert "IncomingCall" not in STUDIO and "armHost" not in STUDIO
    assert 'extraHeaders: { "X-Run-Id": runId, "X-Role": role }' in STUDIO
    # Oct 23 2026: only a rehearsal invite (room=candidate) dials the draft room.
    assert 'number: candidateRoom ? "mira-candidate" : "mira"' in STUDIO
    assert 'var candidateRoom = params.get("room") === "candidate";' in STUDIO
    # The guest sends video, the host never does (the first try; a refused
    # camera retries audio-only, test_studio_camera_fallback_2026_10_23).
    assert "placeCall(!isHost && camOn)" in STUDIO
    # Oct 28 2026: when the studio records the camera itself (video_take),
    # the call carries no video at all.
    assert "video: { sendVideo: callSentVideo, receiveVideo: false }" in STUDIO
    assert "callSentVideo = sendVideo && !videoTake;" in STUDIO
    assert "call.on(VoxImplant.CallEvents.Connected, onCallConnected)" in STUDIO
    assert "call.on(VoxImplant.CallEvents.Disconnected, onCallEnded)" in STUDIO
    assert "Rejoin the room" in STUDIO


def test_studio_local_recording_contract():
    assert 'var LOCAL_MIME = "audio/webm;codecs=opus"' in STUDIO
    assert "MediaRecorder.isTypeSupported(LOCAL_MIME)" in STUDIO
    assert "new MediaRecorder(stream, { mimeType: LOCAL_MIME, audioBitsPerSecond: 192000 })" in STUDIO
    assert "recorder.start(5000)" in STUDIO
    assert "echoCancellation: false, noiseSuppression: false, autoGainControl: false" in STUDIO
    assert "channelCount: 1, sampleRate: 48000" in STUDIO
    assert '"/upload-chunk?run_id="' in STUDIO and '"&seq=" + seq' in STUDIO
    assert 'API + "/upload-done"' in STUDIO
    assert "attempt < 3" in STUDIO, "three retries per chunk"
    assert "navigator.sendBeacon(" in STUDIO
    assert '"local recording: "' in STUDIO
    # Chunks are queued sequentially and the final chunk is awaited before upload-done.
    assert "rec.queue = rec.queue.then(" in STUDIO
    assert "return rec.queue;" in STUDIO


# ---------------------------------------------------------------------------
# Sept 9 2026: studio passwords are derived, never typed
# ---------------------------------------------------------------------------

def test_studio_password_derivation_matches_worker():
    """The Python side (deploy workflow → SetUserInfo) and the Worker
    (studio-auth) must derive the same value. Vector cross-checked against
    WebCrypto HMAC-SHA256 in Node on Sept 9 2026."""
    from voximplant.api_clients.voximplant_client import derive_studio_password
    assert derive_studio_password("guest", "test-token-123") == "dda8f5612e27fc0ac143d61551fe6005Aa1"
    assert derive_studio_password("host", "test-token-123") == "34e7304da61872d19937e6226167f2bcAa1"
    assert derive_studio_password("guest", " test-token-123\n") == derive_studio_password("guest", "test-token-123")


def test_studio_password_requires_admin_token(monkeypatch):
    from voximplant.api_clients import voximplant_client as vc
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    import pytest as _pytest
    with _pytest.raises(vc.VoximplantError):
        vc.derive_studio_password("guest")


def test_sync_studio_users_updates_or_creates(monkeypatch):
    from voximplant.api_clients import voximplant_client as vc
    calls = []
    monkeypatch.setenv("ADMIN_TOKEN", "test-token-123")
    monkeypatch.setattr(vc, "list_users", lambda app: [{"user_name": "guest"}])
    monkeypatch.setattr(vc, "_call", lambda method, **kw: calls.append((method, kw)) or {"result": 1})
    out = vc.sync_studio_users()
    assert out == {"guest": "updated", "host": "created"}
    methods = [m for m, _ in calls]
    assert methods == ["SetUserInfo", "AddUser"]
    assert calls[0][1]["user_name"] == "guest"
    assert calls[0][1]["user_password"] == "dda8f5612e27fc0ac143d61551fe6005Aa1"
    assert calls[1][1]["user_name"] == "host"
    assert calls[1][1]["user_password"] == "34e7304da61872d19937e6226167f2bcAa1"
    assert calls[1][1]["user_display_name"] == "Patrick (co-host)"


def test_worker_derives_and_workflow_syncs():
    import yaml
    ts = (ROOT / "workers/voices/src/index.ts").read_text()
    assert "async function studioPassword" in ts
    assert 'enc.encode(`nerra-studio:${user}`)' in ts
    assert 'hex.slice(0, 32) + "Aa1"' in ts
    assert "const password = await studioPassword(env, user);" in ts
    # the hand-typed secrets are no longer consulted for the hash
    auth = ts[ts.index("async function handleStudioAuth"):ts.index("// Phase 2 co-host endpoints")]
    assert "VOX_GUEST_PASSWORD" not in auth and "VOX_HOST_PASSWORD" not in auth
    wf = yaml.safe_load((ROOT / ".github/workflows/nerra_voices_deploy_scenario.yml").read_text())
    steps = {s.get("name"): s for s in wf["jobs"]["deploy"]["steps"]}
    sync = steps["Sync studio users (guest, host)"]
    assert "sync_studio_users" in sync["run"]
    assert sync["env"]["ADMIN_TOKEN"] == "${{ secrets.ADMIN_TOKEN }}"


def test_studio_page_names_every_join_step():
    html = (ROOT / "age-of-ai-studio.html").read_text()
    for name in ('step("init"', 'step("connect"', 'step("onetimekey"', 'step("studio-auth"', 'step("login"'):
        assert name in html
    assert "function explainJoinError" in html
    assert "password on the server does not match" in html
    assert "STEP_TIMEOUT_MS = 15000" in html


def test_studio_signs_in_at_unlock_and_retries_the_key():
    html = (ROOT / "age-of-ai-studio.html").read_text()
    assert "function preLogin()" in html and "preLogin();" in html
    assert "async function studioLogin()" in html and "async function requestKey(" in html
    assert 'step("connect", "Reconnecting to Voximplant…"' in html
    assert 'id="studioStatus"' in html
    assert "the studio opens 15 minutes before your slot" in html


def test_session_logs_workflow():
    import yaml
    wf = yaml.safe_load((ROOT / ".github/workflows/nerra_voices_session_logs.yml").read_text())
    step = [s for s in wf["jobs"]["logs"]["steps"] if s.get("name") == "Fetch session logs"][0]
    assert "recent_session_logs" in step["run"]
    assert step["env"]["VOXIMPLANT_API_KEY"] == "${{ secrets.VOXIMPLANT_API_KEY }}"
    src = (ROOT / "voximplant/api_clients/voximplant_client.py").read_text()
    assert '"GetCallHistory"' in src and "log_file_url" in src


def test_studio_user_names_are_sanitised_on_both_sides():
    ts = (ROOT / "workers/voices/src/index.ts").read_text()
    assert 'function studioUser(env: Env, role: "guest" | "host")' in ts
    assert '.trim().replace(/[^A-Za-z0-9_.-]/g, "")' in ts
    html = (ROOT / "age-of-ai-studio.html").read_text()
    assert "function cleanUser(u)" in html
    assert 'cleanUser("guest") + VOX_APP_SUFFIX' in html


def test_platform_faults_reopen_the_studio_without_counting_a_join():
    # Sept 10 2026: a room that ended because the Grok connector closed
    # (code 1011) is not a failed guest join — never auto-flip to PSTN.
    ts = (ROOT / "workers/voices/src/index.ts").read_text()
    faults = ts.split("const PLATFORM_FAULT_REASONS = new Set([")[1].split("])")[0]
    for reason in ("grok_dropped", "agent_startup_failed", "media_bridge_failed"):
        assert f'"{reason}"' in faults
    body = _fn("async function handleInterviewComplete")
    assert "PLATFORM_FAULT_REASONS.has(String(payload.disconnect_reason" in body
    assert body.index("platform_fault: true") < body.index("aborted_attempts")
    assert 'endRoom("grok_dropped")' in SCENARIO and 'endRoom("agent_startup_failed")' in SCENARIO


def test_room_trace_survives_a_reopened_room():
    assert "config.scenario_trace.slice(-100)" in SCENARIO
    assert "---- new room session ----" in SCENARIO
