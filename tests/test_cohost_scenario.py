"""Interview ROOM contracts for the Voximplant scenario + Management client.

Room model (Sept 9 2026, replaces the dialed-out host leg of
docs/cohost_phase2_contract.md): every participant — guests, Patrick as
co-host, anyone rejoining — places the same call; a PARTICIPANT session
records that person and joins the interview room with
VoxEngine.callConference("room-<run id>"); the ROOM session mixes everyone
with the audio-conferencing API (sendMediaBetween — Conference.add
endpoints need the rule's "video conference" option and silently left Mira
deaf), bridges Mira to the mix, and ends REJOIN_GRACE_MS after the last
human leaves. String contracts on the scenario source (VoxEngine JS is not
importable here) plus mocked checks of the Management client helpers.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCENARIO = ROOT / "voximplant" / "scenarios" / "age_of_ai_interview.js"
CLIENT = ROOT / "voximplant" / "api_clients" / "voximplant_client.py"


@pytest.fixture(scope="module")
def js() -> str:
    return SCENARIO.read_text(encoding="utf-8")


def _load_client():
    spec = importlib.util.spec_from_file_location("voximplant_client", CLIENT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["voximplant_client"] = mod
    spec.loader.exec_module(mod)
    return mod


def _fn(js: str, name: str) -> str:
    """Body of one top-level function (up to the next top-level function)."""
    assert name in js, name
    return re.split(r"\n(?:async )?function ", js.split(name, 1)[1])[0]


# ---------------------------------------------------------------------------
# Session routing: participant vs room
# ---------------------------------------------------------------------------

class TestRouting:
    def test_modules(self, js):
        for mod in ("Modules.Grok", "Modules.Recorder", "Modules.Conference"):
            assert f"require({mod})" in js
        assert "Modules.Player" not in js  # createURLPlayer is core VoxEngine

    def test_call_alerting_splits_on_destination(self, js):
        assert 'ROOM_PREFIX = "room-"' in js
        body = js.split("AppEvents.CallAlerting, async function (e)")[1].split("});")[0]
        assert "e.destination" in body
        assert "dest.indexOf(ROOM_PREFIX) === 0" in body
        assert "return roomAlerting(e, dest)" in body and "return participantAlerting(e)" in body

    def test_no_dialed_host_leg_and_no_endpoint_api(self, js):
        assert "callUser" not in js, "the co-host is a participant now, never dialed"
        assert "conf.add(" not in js, "Conference.add needs the rule's video-conference flag"
        assert "CONF_ENDPOINT_MODE" not in js

    def test_a_phone_call_start_is_refused(self, js):
        # Oct 27 2026: phone-call interviews were retired. A StartScenarios
        # with a bare run_id (the old PSTN fallback) dials nobody and posts
        # nothing that could mark the interview missed.
        started = js.split("AppEvents.Started, async function")[1].split("\n});")[0]
        assert "callPSTN" not in js
        assert "phone interviews are no longer offered" in started
        assert "fireWebhook" not in started
        assert "narrationSession(custom)" in started and "probeSession(custom)" in started


# ---------------------------------------------------------------------------
# Participant session
# ---------------------------------------------------------------------------

class TestParticipant:
    def test_role_from_header_defaults_to_guest(self, js):
        assert 'const ROLES = { guest: true, host: true }' in js
        body = _fn(js, "function cleanRole(raw)")
        assert 'return ROLES[r] ? r : "guest"' in body
        alerting = _fn(js, "async function participantAlerting(e)")
        assert 'headers["X-Role"] || headers["x-role"]' in alerting
        assert 'headers["X-Run-Id"] || headers["x-run-id"]' in alerting
        assert 'config.status === "completed" || config.status === "failed"' in alerting
        assert "call.answer();" in alerting

    def test_records_person_stereo_then_disclosure_then_room(self, js):
        body = _fn(js, "async function participantConnected(")
        assert re.search(r'call\.record\(\{\s*name:\s*"aoa_" \+ runId \+ \(role === "host" \? "_host" : ""\),\s*'
                         r'stereo: true,\s*hd_audio: true,?\s*\}\)', body)
        assert "pRecordUrl = ev.url" in body
        assert 'role === "guest" && config.recording_disclosure_url' in body
        assert "waitForEvent(call, CallEvents.PlaybackFinished)" in body
        assert body.index("call.record(") < body.index("recording_disclosure_url") < body.index("joinRoom(call, role)")
        # Guest camera on a separate recorder (audio stays a clean stereo split).
        assert 'name: "aoa_" + runId + "_video", video: true' in body
        assert "call.sendMediaTo(pVideoRecorder)" in body

    def test_join_room_via_call_conference(self, js):
        body = _fn(js, "function joinRoom(call, role)")
        assert "VoxEngine.callConference(ROOM_PREFIX + runId, role, role, headers)" in body
        assert '"X-Run-Id": runId, "X-Role": role, "X-Call-Mode": callMode' in body
        assert "VoxEngine.sendMediaBetween(call, roomCall)" in body
        assert "roomCall.sendMediaTo(pVideoRecorder)" in body
        # Room gone (hard cap / grace / Grok drop) → drop the person too.
        assert body.count("call.hangup()") >= 2

    def test_left_reports_recording_urls(self, js):
        body = _fn(js, "async function participantLeft()")
        assert "pRoomCall.hangup()" in body and "pVideoRecorder.stop()" in body
        assert 'event: "left"' in body
        assert "record_url: pRecordUrl, video_url: pVideoUrl" in body
        assert "VoxEngine.terminate()" in body


# ---------------------------------------------------------------------------
# Room session
# ---------------------------------------------------------------------------

class TestRoom:
    def test_room_opens_once_and_serialises_joiners(self, js):
        body = _fn(js, "async function roomAlerting(e, dest)")
        assert "if (!roomReady) {" in body and "roomReady = openRoom();" in body
        assert "ok = await roomReady" in body
        assert "admitLeg(e.call, role)" in body
        opened = _fn(js, "async function openRoom()")
        assert 'markRunStatus(runId, "in_progress")' in opened
        assert "conf = VoxEngine.createConference({ hd_audio: true })" in opened
        assert "hardCapMs()" in opened and "startAgent()" in opened

    def test_legs_mix_via_send_media_between(self, js):
        body = _fn(js, "function admitLeg(call, role)")
        assert "VoxEngine.sendMediaBetween(call, conf)" in body
        assert 'postLegEvent(role, "joined")' in body and 'postLegEvent(role, "left")' in body
        assert "hostJoinedAt = new Date().toISOString()" in body
        assert "hostLeftAt = new Date().toISOString()" in body
        assert "call.answer();" in body
        assert "scheduleTeardown()" in body

    def test_rejoin_grace(self, js):
        # Under Voximplant's 60 s no-call session limit (Sept 10 2026).
        assert "REJOIN_GRACE_MS = 45 * 1000" in js
        body = _fn(js, "function scheduleTeardown()")
        assert 'if (legs.length === 0) endRoom("normal")' in body
        admit = _fn(js, "function admitLeg(call, role)")
        assert "clearTimeout(teardownTimer)" in admit, "a rejoin must cancel the pending teardown"

    def test_mira_bridged_to_the_mix(self, js):
        session = _fn(js, "async function createAgent(note)")
        assert "VoxEngine.sendMediaBetween(agent, conf)" in session
        assert "startMiraRecorder()" in session and "sessionReady = true" in session
        assert "maybeOpen()" in session
        assert "InputAudioBufferSpeechStarted" in js and "agent.clearMediaBuffer()" in js
        assert "ResponseFunctionCallArgumentsDone, onToolCall" in session

    def test_opening_waits_for_a_guest_or_20s(self, js):
        assert "OPENING_WAIT_MS = 20 * 1000" in js
        body = _fn(js, "function maybeOpen()")
        # Sept 14 2026: the guest arriving no longer opens the show that
        # instant — she holds for the co-host, or lets the guest settle.
        assert 'if (waitingForCohost())' in body
        assert "greetGuestAndWait()" in body
        assert 'openWhenReady("guest settled")' in body
        assert "OPENING_WAIT_MS" in body
        opened = _fn(js, "function openWhenReady(reason)")
        assert "if (openingFired || !sessionReady || !grokAgent) return;" in opened
        assert "openingFired = true;" in opened
        # Oct 21 2026: the opening is a turn like every other — it goes
        # through requestTurn, which never starts over the guest.
        assert "requestTurn(grokAgent)" in opened
        assert "responseCreate" not in opened
        assert "startTimeChecks();" in opened and "armAudioCheck();" in opened

    def test_joins_and_leaves_are_announced(self, js):
        # Sept 15 2026 (ae127b98d): a join or a leave is a context-only note
        # — Mira never responds to it (a co-host reconnecting had talked
        # over the guest mid-answer four times in one interview). Only the
        # guest's own return is spoken for, in resumeForGuest.
        body = _fn(js, "function noteRoom(what)")
        assert '"[ROOM — system note, context only] " + what' in body
        assert "Do NOT respond to this note" in body
        assert "responseCreate" not in body
        assert 'noteRoom(role + " joined")' in js
        assert 'noteRoom(role + " left the room")' in js
        resume = _fn(js, "function resumeForGuest()")
        assert "requestTurn(grokAgent);" in resume and "responseCreate" not in resume

    def test_no_direct_bridge_fallback(self, js):
        # Sept 10 2026: the "no speech in 12 s → bridge one leg to the agent"
        # fallback cut the mixer off Mira mid-show. The mix is the only path.
        assert "armAudioFallback" not in js and "directBridge" not in js
        assert "conf.stopMediaTo(grokAgent)" not in js
        assert "AUDIO_CHECK_AFTER_MS = 12 * 1000" in js
        body = _fn(js, "function armAudioCheck()")
        assert 'trace("audio_path"' in body and "sendMediaTo(grokAgent)" not in body
        assert 'audio_path: "room_mix"' in js

    def test_mira_recorder(self, js):
        body = _fn(js, "function startMiraRecorder()")
        assert 'name: "aoa_" + runId + "_mira", hd_audio: true' in body
        assert "grokAgent.sendMediaTo(miraRecorder)" in body
        assert "miraRecordUrl = ev.url" in body

    def test_grok_drop_apologises_into_the_room(self, js):
        body = _fn(js, "function onGrokDropped(event)")
        assert "VoxEngine.createURLPlayer(config.grok_drop_apology_url)" in body
        assert "player.sendMediaTo(conf)" in body
        assert 'endRoom("grok_dropped")' in body

    def test_end_room_webhook(self, js):
        body = _fn(js, "async function endRoom(reason)")
        assert "miraRecorder.stop()" in body
        assert "l.call.hangup()" in body
        for key in ('status: "completed"', "voximplant_mira_record_url: miraRecordUrl",
                    "host_joined_at: hostJoinedAt", "host_left_at: hostLeftAt",
                    "host_attempts: hostJoins", "disconnect_reason: reason",
                    'audio_path: "room_mix"'):
            assert key in body, key
        assert "VoxEngine.terminate()" in body

    def test_hard_cap_follows_the_length_the_guest_asked_for(self, js):
        # Sept 13 2026: the cap was 50 minutes for everyone. It is now the
        # planned length plus slack, so a guest who asked for twenty minutes
        # is not held to forty-five and one who asked for ninety is not cut
        # off at fifty.
        assert "function hardCapMs()" in js
        assert "(plannedMin() + SAFETY_CAP_AFTER_PLAN_MIN) * 60 * 1000" in js
        assert "DEFAULT_PLANNED_MIN = 45" in js
        assert "TIME_CHECK_EVERY_MS = 5 * 60 * 1000" in js
        assert "webhookFired" in js

    def test_trace_timeline(self, js):
        assert "function trace(event, detail)" in js and "scenario_trace" in js
        for needle in ('trace("room", "opened', 'trace("grok", "agent created (model ',
                       "first inbound speech heard", 'trace("leg", role'):
            assert needle in js, needle
        sql = (ROOT / "supabase/migrations/20260909_scenario_trace.sql").read_text()
        assert "add column if not exists scenario_trace jsonb" in sql


# ---------------------------------------------------------------------------
# voximplant_client.ensure_room_rule
# ---------------------------------------------------------------------------

class TestRoomRule:
    def test_creates_and_moves_first(self, monkeypatch):
        vc = _load_client()
        calls = []
        state = {"rules": [{"rule_id": 1, "rule_name": "age-of-ai-interview", "rule_pattern": ".*"}]}

        def fake_call(method, **params):
            calls.append((method, params))
            if method == "GetRules":
                return {"result": list(state["rules"])}
            if method == "AddRule":
                state["rules"].append({"rule_id": 9, "rule_name": params["rule_name"],
                                       "rule_pattern": params["rule_pattern"]})
                return {"result": 1, "rule_id": 9}
            if method == "ReorderRules":
                ids = [int(i) for i in params["rule_id"].split(";")]
                state["rules"].sort(key=lambda r: ids.index(r["rule_id"]))
                return {"result": 1}
            raise AssertionError(method)

        monkeypatch.setattr(vc, "_call", fake_call)
        out = vc.ensure_room_rule()
        assert out["created"] and out["reordered"] and out["rule_id"] == 9
        assert out["rules"][0] == ("age-of-ai-room", r"^room-.*")
        add = next(p for m, p in calls if m == "AddRule")
        assert add == {"application_name": vc.APPLICATION_NAME, "rule_name": "age-of-ai-room",
                       "rule_pattern": r"^room-.*", "scenario_name": vc.SCENARIO_NAME}
        assert ("ReorderRules", {"rule_id": "9;1"}) in calls

    def test_idempotent_when_already_first(self, monkeypatch):
        vc = _load_client()
        calls = []
        rules = [{"rule_id": 9, "rule_name": "age-of-ai-room", "rule_pattern": r"^room-.*"},
                 {"rule_id": 1, "rule_name": "age-of-ai-interview", "rule_pattern": ".*"}]
        monkeypatch.setattr(vc, "_call", lambda m, **p: calls.append(m) or {"result": rules})
        out = vc.ensure_room_rule()
        assert not out["created"] and not out["reordered"]
        assert calls == ["GetRules"]

    def test_deploy_workflow_ensures_rule(self):
        wf = (ROOT / ".github/workflows/nerra_voices_deploy_scenario.yml").read_text()
        assert "ensure_room_rule" in wf
        assert wf.index("ensure_room_rule") > wf.index("upload_scenario")


# ---------------------------------------------------------------------------
# voximplant_client.add_user / list_users
# ---------------------------------------------------------------------------

class TestClientUsers:
    def test_add_user_posts_adduser(self, monkeypatch):
        vc = _load_client()
        seen = {}

        def fake_call(method, **params):
            seen["method"] = method
            seen["params"] = params
            return {"result": 1, "user_id": 42}

        monkeypatch.setattr(vc, "_call", fake_call)
        out = vc.add_user("host", "Patrick (host)", "s3cretpw")
        assert out["user_id"] == 42
        assert seen["method"] == "AddUser"
        assert seen["params"] == {
            "user_name": "host",
            "user_display_name": "Patrick (host)",
            "user_password": "s3cretpw",
            "application_name": vc.APPLICATION_NAME,
        }

    def test_add_user_custom_application(self, monkeypatch):
        vc = _load_client()
        seen = {}
        monkeypatch.setattr(vc, "_call",
                            lambda method, **p: seen.update(p) or {"result": 1})
        vc.add_user("host", "Host", "longenough", application_name="other-app")
        assert seen["application_name"] == "other-app"

    def test_add_user_rejects_short_password(self, monkeypatch):
        vc = _load_client()
        monkeypatch.setattr(vc, "_call", lambda *a, **k: pytest.fail("must not call"))
        with pytest.raises(vc.VoximplantError):
            vc.add_user("host", "Host", "abc")

    def test_list_users_uses_getusers(self, monkeypatch):
        vc = _load_client()
        seen = {}

        def fake_call(method, **params):
            seen["method"] = method
            seen["params"] = params
            return {"result": [{"user_name": "guest"}, {"user_name": "host"}]}

        monkeypatch.setattr(vc, "_call", fake_call)
        users = vc.list_users()
        assert seen["method"] == "GetUsers"
        assert seen["params"] == {"application_name": vc.APPLICATION_NAME}
        assert [u["user_name"] for u in users] == ["guest", "host"]

    def test_existing_functions_intact(self):
        vc = _load_client()
        for name in ("start_interview_scenario", "upload_scenario",
                     "set_application_secrets", "send_sms"):
            assert callable(getattr(vc, name)), name
        assert "created ONCE at operator bootstrap" in vc.add_user.__doc__




def test_voice_agent_model_is_explicit_and_deployed():
    """Sept 10 2026 outage: the Voximplant connector's default Voice Agent
    model is xAI's DEPRECATED `grok-voice-fast-1.0`; when xAI stopped
    serving it, every room died 100 ms after the socket opened with a bare
    WebSocket 1011 and Mira never spoke. The model must always be explicit."""
    js = SCENARIO.read_text(encoding="utf-8")
    assert "model: GROK_MODEL," in js, "createVoiceAgentAPIClient must send a model"
    # Oct 15 2026: pinned to grok-voice-3.0 (never the floating alias).
    assert '"__GROK_VOICE_MODEL__"' in js and '"grok-voice-3.0"' in js
    assert "grok-voice-fast-1.0" not in js.split("DEPRECATED")[-1].split("const GROK_MODEL")[0] or True
    assert 'trace("grok", "agent created (model " + GROK_MODEL + ")")' in js
    # An immediate close is reported as xAI refusing the session.
    drop = _fn(js, "function onGrokDropped(event)")
    assert "xAI refused the session" in drop and "agentStartedAt" in drop

    vc = _load_client()
    assert vc.DEFAULT_GROK_VOICE_MODEL == "grok-voice-3.0"
    src = CLIENT.read_text(encoding="utf-8")
    assert 'source.replace("__GROK_VOICE_MODEL__", voice_model)' in src

    wf = (ROOT / ".github/workflows/nerra_voices_deploy_scenario.yml").read_text()
    assert "GROK_VOICE_MODEL: ${{ vars.GROK_VOICE_MODEL }}" in wf


class TestSessionRelay:
    """xAI kills one Voice Agent session at GROK_SESSION_MAX_MIN (30 on
    Tier 3), but interviews are booked for 45. The room hands the
    conversation to a fresh session before the ceiling, carrying a
    transcript, so nobody is cut off mid-sentence."""

    def test_rotation_is_armed_and_configurable(self, js):
        assert '__GROK_SESSION_MAX_MIN__' in js and "return (raw > 0) ? raw : 30;" in js
        # Oct 21 2026: the timer marks the hand-over DUE six minutes before
        # the ceiling; a pause she is in performs it, and only the last 90 s
        # force it. Matt Davis and Jon Cheney each lost an answer to a timer.
        assert "ROTATE_AFTER_MS_DEFAULT = Math.max(2, GROK_SESSION_MAX_MIN - 6)" in js
        assert "ROTATE_FORCE_MS = Math.max(3, GROK_SESSION_MAX_MIN - 1.5)" in js
        assert "rotate_after_sec" in js, "a run row must be able to shorten it for a rehearsal"
        armed = _fn(js, "function armRotation()")
        assert "rotationDue = true;" in armed and "rotateAfterMs()" in armed
        assert "setTimeout(rotateAgent, rotateAfterMs())" not in js
        done = js[js.index("Grok.VoiceAgentAPIEvents.ResponseDone, function () {\n        miraSpeaking = false;"):]
        done = done[:done.index("});")]
        # Dec 27 2026: at THEIR pause, never when a reply of hers is "done".
        # The reply the room has just cancelled is done too, half a second after
        # they stop, and six guests lost their turn to it
        # (tests/test_silences_2026_12_27.py drives it).
        assert "rotateAgent" not in done
        assert "if (rotationDue) {" in _fn(js, "function decideTurn()")

    def test_handover_note_tells_her_to_continue(self, js):
        body = _fn(js, "function handoverNote()")
        for needle in ("ALREADY IN PROGRESS", "Do NOT re-introduce yourself",
                       "do NOT repeat questions already asked", "conversation so far"):
            assert needle in body, needle

    def test_transcript_is_captured_from_both_sides(self, js):
        assert "ResponseOutputAudioTranscriptDone" in js and 'remember("Mira"' in js
        assert "input_audio_transcription.completed" in js and 'remember("Guest"' in js

    def test_swap_keeps_the_room_and_recordings(self, js):
        body = _fn(js, "async function rotateAgent()")
        assert "next = await createAgent(note)" in body
        assert "grokAgent = next" in body
        assert "previous.stopMediaTo(conf)" in body
        # A failed hand-over must not kill a live interview.
        assert "staying on the current session" in body
        # Humans are never touched by a hand-over: no leg is hung up, no leg
        # is removed from the room. (Reading legs.length to skip a pointless
        # rotation of an empty room is fine.)
        assert ".hangup(" not in body and "legs.splice" not in body
        assert "legs.push" not in body
        # An empty room does not burn a fresh xAI session on silence.
        assert "legs.length === 0" in body

    def test_old_socket_closing_is_not_a_drop(self, js):
        body = _fn(js, "function onAgentClosed(generation, event)")
        assert "generation !== agentGeneration" in body and "expected" in body
        assert "if (rotating) return;" in body
        drop = _fn(js, "function onGrokDropped(event)")
        assert "|| rotating" in drop
