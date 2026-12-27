"""Dec 27 2026: the episode a guest approves is the episode.

``assemble_edit`` builds it before anybody reviews it and ``publish_episode``
ships that file, but every approval from September on still set off the July
production job: half an hour of new narration and automatic cuts from the
whole talk, for a second episode nobody published, written over the run's
mixed recording. Its "ready for your final listen" mail linked that other file
and had no key to be sent with. An interview with an assembled edit now has
its rows marked and its callouts queued, and nothing is built.

What Patrick is told, and when, is the Worker's
(workers/voices/test/ready_to_publish_2026_12_27.test.ts).
"""

from __future__ import annotations

import importlib
import logging
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
VOICES = ROOT / "pipelines" / "voices"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(VOICES))

EDIT = "https://audio.example/voices/ada_edit.mp3"
RAW = "https://audio.example/voices/ada_mixed.wav"
INTERVIEW = {"id": "i-1", "application_id": "a-1", "show": "nerra_voices",
             "status": "approved"}
APP = {"id": "a-1", "name": "Ada Example", "title": "", "organization": ""}
PKG = {"id": "p-1", "interview_id": "i-1", "interview_run_id": "r-1",
       "status": "approved_by_guest", "transcript_cleaned": "[00:01] Mira: Hello.",
       "cross_show_callouts": {"omni_view": "Mira met Ada Example this week."}}


def _run(edit: str | None) -> dict:
    return {"id": "r-1", "recording_mixed_url": RAW,
            "grok_session_log": {"tracks": {"edit": {"url": edit}} if edit else {}}}


@pytest.fixture
def job(monkeypatch):
    """produce_episode with its database, its mail and its model in memory."""
    module = importlib.import_module("produce_episode")
    seen = {"updates": [], "inserts": [], "slack": [], "work": [], "mail": []}

    def refuse(name):
        def _f(*_a, **_k):
            seen["work"].append(name)
            raise AssertionError(f"{name} ran for an episode that is already built")
        return _f

    monkeypatch.setattr(module, "sb_update",
                        lambda table, where, patch: seen["updates"].append((table, where, patch)))
    monkeypatch.setattr(module, "sb_insert",
                        lambda table, row: seen["inserts"].append((table, row)))
    monkeypatch.setattr(module, "notify_operator", lambda text, **_k: seen["slack"].append(text))
    for name in ("llm", "r2_upload", "assemble", "synthesize_segments",
                 "render_waveform", "polish_audio", "build_word_cuts"):
        monkeypatch.setattr(module, name, refuse(name))
    monkeypatch.setattr(module.requests, "get", refuse("requests.get"))

    def use(run):
        monkeypatch.setattr(module, "_load_context",
                            lambda: (dict(INTERVIEW), dict(APP), dict(PKG), run))
    seen["module"], seen["use"] = module, use
    return seen


class TestAnApprovedEdit:
    def test_nothing_is_built_a_second_time(self, job):
        job["use"](_run(EDIT))
        assert job["module"].main() == 0
        assert job["work"] == []

    def test_the_rows_are_marked_and_never_moved_backwards(self, job):
        job["use"](_run(EDIT))
        job["module"].main()
        assert [(t, p) for t, _, p in job["updates"]] == [
            ("interviews", {"status": "approved"}),
            ("editorial_packages", {"status": "approved_by_guest"})]
        assert all("status=neq.published" in where for _, where, _ in job["updates"])

    def test_the_mixed_recording_is_left_alone(self, job):
        job["use"](_run(EDIT))
        job["module"].main()
        assert not [u for u in job["updates"] if u[0] == "interview_runs"]

    def test_the_callouts_are_still_queued(self, job):
        job["use"](_run(EDIT))
        job["module"].main()
        (table, row), = job["inserts"]
        assert table == "cross_show_callouts"
        assert row["target_show"] == "omni_view" and row["source_show"] == "nerra_voices"

    def test_it_is_the_file_that_gets_published(self, job):
        """One reading of the run on both sides: whatever this job leaves
        alone, the publisher ships."""
        from publish_episode import episode_audio
        run = _run(EDIT)
        assert job["module"].has_episode(run)
        assert episode_audio(run) == EDIT
        for empty in (_run(None), {}, {"grok_session_log": None},
                      {"grok_session_log": {"tracks": {"edit": None}}},
                      {"grok_session_log": {"tracks": {"edit": {"url": " "}}}}):
            assert not job["module"].has_episode(empty)
            with pytest.raises(RuntimeError):
                episode_audio(empty)

    def test_the_public_log_carries_no_address(self, job, caplog):
        """With no Slack webhook set, notify_operator prints its line."""
        job["use"](_run(EDIT))
        with caplog.at_level(logging.INFO):
            job["module"].main()
        said = " ".join(job["slack"]) + caplog.text
        assert "https://audio" not in said


class TestAnInterviewWithNoEdit:
    """The July path is kept for it, and its mail can be sent."""

    def _produce(self, job, monkeypatch, tmp_path):
        module = job["module"]
        job["use"](_run(None))

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def raise_for_status(self):
                return None

            def iter_content(self, _n):
                return [b"wav"]

        def assembled(_narration, _polished, out, **_k):
            out.write_bytes(b"mp3")
            return out

        monkeypatch.setattr(module.requests, "get", lambda *_a, **_k: Resp())
        monkeypatch.setattr(module, "write_narration", lambda *_a: [{"id": "cold_open"}])
        monkeypatch.setattr(module, "synthesize_segments", lambda *_a: {})
        monkeypatch.setattr(module, "polish_audio", lambda src, _out: src)
        monkeypatch.setattr(module, "build_word_cuts", lambda *_a: [])
        monkeypatch.setattr(module, "assemble", assembled)
        monkeypatch.setattr(module, "render_waveform", lambda *_a, **_k: None)
        monkeypatch.setattr(module, "r2_upload", lambda path, _key: f"https://audio.example/{path.name}")
        import common
        monkeypatch.setattr(common, "send_email", lambda *a, **k: job["mail"].append(a))
        assert module.main() == 0

    def test_it_is_built_and_patrick_gets_the_link(self, job, monkeypatch, tmp_path):
        self._produce(job, monkeypatch, tmp_path)
        (_to, subject, body), = job["mail"]
        assert "ready for your final listen" in subject
        assert 'href="https://audio.example/' in body
        assert [u for u in job["updates"] if u[0] == "interview_runs"]

    def test_and_the_address_is_in_the_mail_only(self, job, monkeypatch, tmp_path):
        self._produce(job, monkeypatch, tmp_path)
        assert job["slack"] and all("https://" not in line for line in job["slack"])

    def test_the_job_has_a_key_to_send_mail_with(self):
        wf = yaml.safe_load((ROOT / ".github/workflows/nerra_voices_produce_episode.yml")
                            .read_text(encoding="utf-8"))
        env = next(s["env"] for s in wf["jobs"]["produce"]["steps"]
                   if "produce_episode.py" in str(s.get("run")))
        assert {"RESEND_API_KEY", "POSTMARK_TOKEN", "OPERATOR_EMAIL"} <= set(env)


def test_nothing_publishes_on_its_own():
    """Operator rule, Aug 10 2026: a person publishes. The approval event
    starts this job, and neither it nor the Worker sends the publisher's."""
    worker = (ROOT / "workers/voices/src/index.ts").read_text(encoding="utf-8")
    job = (VOICES / "produce_episode.py").read_text(encoding="utf-8")
    assert "interview-publish" not in worker
    assert "interview-publish" not in job and "publish_one" not in job
