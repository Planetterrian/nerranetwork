"""Lost episodes, Nov 8 - Dec 7 2026 (review: docs/reviews/lost_episodes_2026_12_08.md).

Three guards:

* the spoken-text gate no longer blocks a correct read of a script that
  tells one passage twice (Omni View North America Ep068, Dec 5: the
  in-order alignment paired the transcript's first telling with the
  script's second and measured 230-323 "foreign" words on both attempts),
  while a leak, a re-read and a truncation still fail;
* a run that skips for a chance reason dispatches ONE more run at once
  (engine/skip_retry.py) instead of waiting for GitHub's hours-late cron;
* every time the scheduler Worker acts on sits on its */5 tick (the Dec 7
  story-catalog 00:23 and restock 08:37 rows could never fire).
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pytest
import yaml

from engine import skip_retry
from engine.spoken_text_gate import (
    DEFAULT_MAX_UNMATCHED_RUN,
    DEFAULT_MIN_SCRIPT_COVERAGE,
    check_spoken_text,
    check_transcript_files,
    ngram_cover,
)

ROOT = Path(__file__).resolve().parent.parent
WORKER = (ROOT / "workers" / "scheduler" / "src" / "index.ts").read_text(encoding="utf-8")
RUN_SHOW_YML = ROOT / ".github" / "workflows" / "run-show.yml"

_VOCAB = (
    "army court senate border trade minister province council election budget "
    "pipeline tariff hospital wildfire police mayor union strike housing rate "
    "inflation export harbour railway airport treaty ballot ruling appeal judge "
    "jury verdict sentence pardon governor premier caucus motion bill vote"
).split()


def _prose(n: int, seed: int) -> list:
    rnd = random.Random(seed)
    return [rnd.choice(_VOCAB) + str(rnd.randint(0, 9)) for _ in range(n)]


def _garble(words: list, every: int = 9) -> list:
    """Whisper-like: a wrong word every ``every`` words."""
    return [("whisperslip" if i % every == 4 else w) for i, w in enumerate(words)]


def _gate(script_words, spoken_words):
    return check_spoken_text(
        " ".join(script_words),
        segments=[{"text": " ".join(spoken_words), "start": 0.0,
                   "end": len(spoken_words) / 2.5}],
        min_script_coverage=DEFAULT_MIN_SCRIPT_COVERAGE,
    )


class TestScriptThatRepeatsItself:
    """The Dec 5 shape: a correct read of a script that retells a passage."""

    def _episode(self):
        head, passage, middle, tail = (_prose(200, 1), _prose(90, 2),
                                       _prose(500, 3), _prose(400, 4))
        script = head + passage + middle + passage + tail
        spoken = head + _garble(passage) + middle + passage + tail
        return script, spoken

    def test_a_correct_read_passes(self):
        script, spoken = self._episode()
        report = _gate(script, spoken)
        assert report.passed, report.summary()
        assert report.longest_unmatched_run < 15
        assert report.script_coverage > 0.9

    def test_the_committed_episodes_of_this_shape_pass(self):
        # Both scripts carried their closing twice and the audio spoke both:
        # the old alignment read 79 and 112 "foreign" words.
        for rel in ("models_agents_beginners/MAB_Ep075_20260618",
                    "fascinating_frontiers/Fascinating_Frontiers_Ep112_20260625"):
            base = ROOT / "digests" / rel
            tts = base.with_name(base.name + "_tts.txt")
            if not tts.exists():
                pytest.skip(f"{rel} not in this checkout")
            report = check_transcript_files(
                tts.read_text(encoding="utf-8"),
                base.with_name(base.name + "_transcript.json"),
                base.with_name(base.name + "_transcript.txt"),
            )
            assert report.passed, (rel, report.summary())


class TestDefectsStillFail:
    def test_audio_that_rereads_a_passage_the_script_tells_once(self):
        head, passage, tail = _prose(300, 5), _prose(60, 6), _prose(600, 7)
        script = head + passage + tail
        spoken = head + passage + passage + tail
        report = _gate(script, spoken)
        assert "foreign_passage" in report.reasons, report.summary()

    def test_a_leak_mid_episode(self):
        script = _prose(1200, 8)
        leak = ("one thing the input has line breaks preserve them rules do not "
                "convert at sign in code so the output should be the entire text "
                "unchanged the user wants normalization only keep every word and "
                "never add commentary of any kind to the text you return").split()
        spoken = script[:500] + leak + script[500:]
        report = _gate(script, spoken)
        assert report.longest_unmatched_run >= DEFAULT_MAX_UNMATCHED_RUN
        assert "foreign_passage" in report.reasons

    def test_audio_that_stops_early(self):
        script = _prose(1200, 9)
        report = _gate(script, script[:600])
        assert "script_not_spoken" in report.reasons

    def test_ep605_still_fails(self):
        base = ROOT / "digests" / "tesla_shorts_time" / "Tesla_Shorts_Time_Pod_Ep605_20260914"
        tts = base.with_name(base.name + "_tts.txt")
        if not tts.exists():
            pytest.skip("Ep605 not in this checkout")
        report = check_transcript_files(
            tts.read_text(encoding="utf-8"),
            base.with_name(base.name + "_transcript.json"),
            base.with_name(base.name + "_transcript.txt"),
        )
        assert not report.passed
        assert report.longest_unmatched_run == 61


class TestNgramCover:
    def test_counted_one_reading_per_telling(self):
        ref = "a b c d e f".split()
        words = "a b c d x a b c d".split()
        assert ngram_cover(words, ref) == [True] * 4 + [False] * 5

    def test_words_the_alignment_used_are_not_offered_twice(self):
        ref = "a b c d".split()
        words = "a b c d a b c d".split()
        cover = ngram_cover(words, ref, words_used=[False] * 4 + [True] * 4,
                            reference_used=[True] * 4)
        assert cover == [False] * 8


class TestSkipRetry:
    def _marker(self, reason="spoken_text_gate", date="2026-12-05", skips=1):
        return {"date": date, "reason": reason, "skips_today": skips}

    def test_a_chance_skip_retries_once(self):
        go, _ = skip_retry.retry_decision(
            self._marker(), today_iso="2026-12-05", published_today=False)
        assert go

    @pytest.mark.parametrize("kwargs", [
        {"is_retry": True}, {"deep_dive": True}, {"rehearsal": True},
        {"published_today": True},
    ])
    def test_never_from_a_retry_a_special_or_a_published_day(self, kwargs):
        args = {"today_iso": "2026-12-05", "published_today": False, **kwargs}
        go, _ = skip_retry.retry_decision(self._marker(), **args)
        assert not go

    @pytest.mark.parametrize("reason", [
        "no_member_demand", "member_demand_unknown", "insufficient_articles",
        "cross_episode_repeats", "source_integrity_failed", "narrative_queue_empty",
        "deep_dive_not_found",
    ])
    def test_content_decisions_never_retry(self, reason):
        go, _ = skip_retry.retry_decision(
            self._marker(reason), today_iso="2026-12-05", published_today=False)
        assert not go

    def test_a_second_skip_that_day_never_retries(self):
        go, why = skip_retry.retry_decision(
            self._marker(skips=2), today_iso="2026-12-05", published_today=False)
        assert not go and "2 times" in why

    def test_an_old_marker_never_retries(self):
        go, _ = skip_retry.retry_decision(
            self._marker(date="2026-12-04"), today_iso="2026-12-05", published_today=False)
        assert not go

    def test_the_marker_counts_the_days_chance_skips(self, tmp_path):
        path = tmp_path / ".skip_20261205.json"
        first = skip_retry.write_skip_marker(
            path, {"date": "2026-12-05", "reason": "spoken_text_gate"})
        assert first["skips_today"] == 1
        second = skip_retry.write_skip_marker(
            path, {"date": "2026-12-05", "reason": "podcast_script_too_thin"})
        assert second["skips_today"] == 2
        assert json.loads(path.read_text())["skips_today"] == 2
        # A new date starts again; a content skip never counts.
        assert skip_retry.write_skip_marker(
            path, {"date": "2026-12-06", "reason": "spoken_text_gate"})["skips_today"] == 1
        assert skip_retry.write_skip_marker(
            path, {"date": "2026-12-07", "reason": "no_member_demand"})["skips_today"] == 0

    def test_every_marker_writer_in_run_show_counts(self):
        text = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "marker_path.write_text(" not in text
        assert text.count("write_skip_marker(marker_path, marker_data)") == 3

    def test_the_retryable_reasons_are_reasons_run_show_writes(self):
        text = (ROOT / "run_show.py").read_text(encoding="utf-8")
        for reason in skip_retry.RETRYABLE_SKIP_REASONS:
            assert f'"{reason}"' in text, reason


class TestRetryWiring:
    def _steps(self):
        data = yaml.safe_load(RUN_SHOW_YML.read_text(encoding="utf-8"))
        return data, [s.get("name", "") for s in data["jobs"]["run"]["steps"]], data["jobs"]["run"]["steps"]

    def test_the_input_exists(self):
        data, _, _ = self._steps()
        assert "retry_of" in data[True]["workflow_dispatch"]["inputs"]

    def test_the_retry_runs_after_the_marker_is_committed(self):
        _, names, steps = self._steps()
        commit = names.index("Commit skip state (queue cooldown + skip marker)")
        retry = names.index("Retry a chance skip once")
        assert retry > commit
        step = steps[retry]
        assert "steps.pipeline.outputs.skipped == 'true'" in step["if"]
        assert "rehearse != 'true'" in step["if"] and "test_mode != 'true'" in step["if"]
        assert "followup_dispatch.py retry" in step["run"]
        assert "--retry-of" in step["run"] and "--deep-dive" in step["run"]

    def test_a_gate_block_keeps_its_evidence(self):
        _, names, steps = self._steps()
        keep = steps[names.index("Keep the evidence of a spoken-text gate block")]
        assert "spoken_text_gate" in keep["run"] and "_tts.txt" in keep["run"]
        upload = steps[names.index("Upload the gate-block evidence")]
        assert upload["uses"].startswith("actions/upload-artifact@")

    def test_the_dispatch_names_the_run_it_retries(self, monkeypatch):
        from scripts import followup_dispatch as fd

        sent = []
        monkeypatch.setattr(fd, "dispatch_workflow",
                            lambda wf, inputs, **_: sent.append((wf, inputs)) or True)
        monkeypatch.setattr(fd, "read_skip_marker", lambda *_: {
            "date": fd.dt.datetime.now(fd.dt.timezone.utc).date().isoformat(),
            "reason": "spoken_text_gate", "skips_today": 1})
        monkeypatch.setattr(fd, "published_on", lambda *_, **__: False)
        assert fd.main(["retry", "--show", "omni_view_north_america", "--run-id", "42"]) == 0
        assert sent == [("run-show.yml", {"show": "omni_view_north_america", "retry_of": "42"})]
        sent.clear()
        fd.main(["retry", "--show", "omni_view_north_america", "--run-id", "43",
                 "--retry-of", "42"])
        assert sent == []


class TestWorkerTimesSitOnItsTick:
    """A time the */5 tick never reaches never fires (Dec 7: two rows)."""

    def _step(self) -> int:
        toml = (ROOT / "workers" / "scheduler" / "wrangler.toml").read_text(encoding="utf-8")
        crons = re.findall(r'crons\s*=\s*\[\s*"([^"]+)"', toml)
        assert crons == ["*/5 * * * *"], crons
        return 5

    def test_every_worker_time_is_on_a_tick(self):
        step = self._step()
        minutes = []
        for block_name in ("const SLOTS", "const TIMED_DISPATCHES",
                           "const EDITION_DISPATCH", "const AUDIT_DISPATCH",
                           "const X_QUEUE_DISPATCH"):
            block = WORKER.split(block_name, 1)[1].split("};", 1)[0].split("];\n", 1)[0]
            found = [int(m) for m in re.findall(r"\[\s*\d+\s*,\s*(\d+)\s*[\],]", block)]
            assert found, block_name
            minutes += [(block_name, m) for m in found]
        xq = WORKER.split("const X_QUEUE_DISPATCH", 1)[1].split("};", 1)[0]
        xq_minutes = re.search(r"minutes:\s*\[([^\]]+)\]", xq).group(1)
        minutes += [("X_QUEUE minutes", int(m)) for m in xq_minutes.split(",")]
        off = [(name, m) for name, m in minutes if m % step]
        assert not off, f"never reached by the */{step} tick: {off}"
