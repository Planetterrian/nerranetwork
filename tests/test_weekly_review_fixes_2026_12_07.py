"""Dec 7 2026: the listener-facing fixes from the Dec 6 weekly review.

Review: docs/reviews/weekly_review_2026_12_06.md. Register
``weekly-review-fixes-2026-12-07``.

* Planetterrian's fact floor (18) and Beginners' word floor (1,000) fired
  the digest expansion retry on every episode of the week; each floor now
  sits where it fires on thin days only.
* First Principles redid its ratio arithmetic aloud in long hand while the
  brief had it right; the script now says the brief's totals and ratio.
* Nightly Maintenance, the topic-queue restock and the story catalog move to
  the scheduler Worker's exact clock; the nightly's late cron skips itself.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _prompt(name: str) -> str:
    return (ROOT / "shows" / "prompts" / name).read_text(encoding="utf-8")


class TestFloorsFireOnThinDaysOnly:
    def test_planetterrian_fact_floor(self):
        from engine.config import load_config
        cfg = load_config(ROOT / "shows" / "planetterrian.yaml")
        assert cfg.llm.min_digest_facts == 11
        # The skip floor never moves with the expansion floor.
        assert cfg.llm.min_podcast_publish_words == 850

    def test_beginners_word_floor(self):
        from engine.config import load_config
        cfg = load_config(ROOT / "shows" / "models_agents_beginners.yaml")
        assert cfg.llm.digest_expand_below_target is True
        assert cfg.llm.min_digest_words == 750
        assert cfg.llm.min_podcast_publish_words == 720
        # The podcast-side retry stays off (landmine: length levers are
        # digest-side only).
        assert cfg.llm.podcast_expand_below_target is False

    def test_beginners_script_allows_a_thin_day(self):
        text = _prompt("mab_podcast.txt")
        assert "a thinner briefing makes a shorter episode" in text
        assert "You have 8-10 minutes" not in text


class TestFirstPrinciplesSaysTheBriefsArithmetic:
    def test_no_long_hand_instruction(self):
        text = _prompt("first_principles_podcast.txt")
        assert "add them up in words, then divide" not in text
        assert "walk the brief's arithmetic out loud" not in text
        assert "never redo a sum or a division aloud" in text
        assert "the ratio the brief states" in text

    def test_the_brief_still_builds_the_number(self):
        # The arithmetic moved to ONE place, the brief; it was not dropped.
        text = _prompt("first_principles_episode.txt")
        assert "add them up in the prose" in text
        assert "Then divide, once" in text


class TestNightlyJobsOnTheWorkerClock:
    WORKER = (ROOT / "workers" / "scheduler" / "src" / "index.ts").read_text(encoding="utf-8")

    def _entries(self):
        block = self.WORKER.split("const TIMED_DISPATCHES", 1)[1].split("];", 1)[0]
        return {m[0]: (m[1], (int(m[2]), int(m[3])), m[4]) for m in re.findall(
            r'label: "([^"]+)", tz: "([^"]+)", time: \[(\d+), (\d+)\],\s*'
            r'workflow: "([^"]+)"', block)}

    def test_three_jobs_dispatched(self):
        e = self._entries()
        assert e["nightly-maintenance"] == ("America/New_York", (11, 45), "nightly-maintenance.yml")
        assert e["restock-topic-queues"] == ("America/New_York", (8, 35), "restock-topic-queues.yml")
        assert e["story-catalog"] == ("America/New_York", (0, 25), "story-catalog.yml")

    def test_every_timed_minute_is_on_the_five_minute_cron(self):
        # Dec 8 2026: the Worker's one cron is */5; :23 and :37 never matched.
        for label, (_tz, (_h, m), _wf) in self._entries().items():
            assert m % 5 == 0, label

    def test_the_late_nightly_cron_skips_itself(self):
        data = yaml.safe_load((ROOT / ".github/workflows/nightly-maintenance.yml").read_text())
        once = data["jobs"]["once"]
        assert once["if"] == "github.event_name == 'schedule'"
        run = once["steps"][0]["run"]
        assert "status=success" in run and "20 hours ago" in run
        assert once["permissions"]["actions"] == "read"
        main = data["jobs"]["generate-artifacts"]
        assert main["needs"] == "once"
        # A dispatch skips `once`; always() keeps the real job running then.
        assert "always()" in main["if"] and "needs.once.outputs.skip != 'true'" in main["if"]
