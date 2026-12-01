"""Dec 1 2026 — the weakest shows, fixed at the cause.

Modern Investing: the system prompt quoted a one-line "Remember:" takeaway;
the recap aired in 13 of the last 14 scripts and the daily audit scored those
recaps as repetition (Ep244, Ep245). The record fields (strategy family,
lesson tags) leaked into speech (Ep245), and an invalidation compared a
close with a volume figure (Ep244).

Offshore North: "Today marks 50 days until the start" (Ep015) was copied
from a team post dated nine days earlier; Ep014's "fifty days" was off too.
A day count outside The Countdown is now a lint that spends the one-shot
structural regeneration.
"""
from pathlib import Path

from engine.digest_lint import LINTS, day_counts_outside_countdown, run_digest_lints

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "shows" / "prompts"


class TestMitRecapIsNotSeeded:
    def test_no_prompt_quotes_a_remember_recap(self):
        for p in PROMPTS.glob("modern_investing_*.txt"):
            assert '"Remember:' not in p.read_text(), p.name

    def test_the_shape_rule_is_there(self):
        t = (PROMPTS / "modern_investing_system.txt").read_text()
        assert "never followed by a one-line recap" in t

    def test_record_fields_are_not_spoken(self):
        t = (PROMPTS / "modern_investing_podcast.txt").read_text()
        assert "never words for the ear" in t
        assert "The invalidation is spoken in ONE unit" in t


class TestDayCountOutsideCountdown:
    DIGEST = (
        "**HOOK:** Something happened.\n\n"
        "## The Canadian Boat\n"
        "The team posted on 21 November. Today marks 50 days until the start.\n"
        "With fifty days until the start, the team is preparing.\n\n"
        "## The Countdown\n"
        "Seven hundred days until the Vendée Globe start.\n"
    )

    def test_it_is_registered(self):
        assert "day_count_outside_countdown" in LINTS

    def test_counts_outside_the_countdown_fire(self):
        assert day_counts_outside_countdown(self.DIGEST) == [
            "50 days until", "fifty days until"]

    def test_the_countdown_itself_is_exempt(self):
        only = "## The Countdown\nSeven hundred days until the start.\n"
        fired, metrics = run_digest_lints(only, ["day_count_outside_countdown"])
        assert fired == []
        assert metrics == {"day_counts_outside_countdown": 0}

    def test_a_date_is_fine(self):
        d = "## The Fleet\nThe race starts on 10 January 2027, a week after the boat ships.\n"
        assert day_counts_outside_countdown(d) == []

    def test_offshore_north_runs_it(self):
        y = (ROOT / "shows" / "offshore_north.yaml").read_text()
        assert "- day_count_outside_countdown" in y
        p = (PROMPTS / "offshore_north_digest.txt").read_text()
        assert "A DAY COUNT IS THE COUNTDOWN'S ALONE" in p


class TestRehearsalPrintsItsScript:
    def test_the_step_exists(self):
        wf = (ROOT / ".github" / "workflows" / "run-show.yml").read_text()
        assert "name: Print the rehearsal script" in wf
        assert "rehearsal_*_tts.txt" in wf
