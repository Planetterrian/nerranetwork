"""Readout fixes, letter b (Dec 8 2026).

spacex-story-chapters-and-grok-leads-2026-10-12 read MISS on Tesla: the @grok
lead request came back NO_LEADS on 11 of 14 Tesla runs Oct 13-26 and on
about half since, while SpaceX, M&A and AI Chips found leads on 12-13 of 14.
The run logs showed every NO_LEADS answer returning in 11-19 s against
24-54 s for a request that searched subject by subject. A request with no
lead is now retried ONCE with the subject list rotated, and the run records
how many requests it made (``grok_leads_requests``).
"""

from __future__ import annotations

from pathlib import Path

import yaml

from engine.grok_leads import build_lead_prompt, fetch_grok_leads, lead_subjects

ROOT = Path(__file__).resolve().parents[1]

REPLY = (
    "LEAD_QUESTION: How does a dry-electrode battery cell differ from a wet one?\n"
    "LEAD_ANSWER: A dry process presses the electrode powder straight onto the "
    "foil without a solvent, so the line skips the long drying ovens and the "
    "solvent recovery plant that a wet coating line needs.\n"
    "LEAD_URL: https://x.com/grok/status/1\n"
    "LEAD_DATE: 2026-12-07\n"
)

TESLA_TOPICS = yaml.safe_load(
    (ROOT / "shows" / "tesla.yaml").read_text(encoding="utf-8"))["grok_leads"]["topics"]


def _subject_order(prompt: str):
    return [ln[2:] for ln in prompt.splitlines() if ln.startswith("- ")]


class TestGrokLeadsRetryOnEmpty:
    def test_no_lead_retries_once_with_the_subjects_rotated(self):
        prompts = []

        def fake(**kw):
            prompts.append(kw["prompt"])
            return ("NO_LEADS" if len(prompts) == 1 else REPLY), {}

        stats: dict = {}
        leads = fetch_grok_leads(TESLA_TOPICS, generate=fake, stats=stats)
        assert len(leads) == 1 and stats["requests"] == 2
        subjects = lead_subjects(TESLA_TOPICS)
        first, second = _subject_order(prompts[0]), _subject_order(prompts[1])
        assert first == subjects
        # Same subjects, every one still asked for, but the half the first
        # request listed last now comes first.
        assert sorted(second) == sorted(subjects) and second != first
        assert second[0] == subjects[len(subjects) // 2]

    def test_a_request_that_finds_leads_is_never_repeated(self):
        calls = []

        def fake(**kw):
            calls.append(kw)
            return REPLY, {}

        stats: dict = {}
        assert len(fetch_grok_leads(TESLA_TOPICS, generate=fake, stats=stats)) == 1
        assert len(calls) == 1 and stats["requests"] == 1

    def test_two_empty_answers_cost_two_requests_and_return_nothing(self):
        calls = []

        def fake(**kw):
            calls.append(kw)
            return "NO_LEADS", {}

        assert fetch_grok_leads(TESLA_TOPICS, generate=fake) == []
        assert len(calls) == 2
        assert all(c["x_handles"] == ["grok"] for c in calls)

    def test_a_failed_search_is_not_retried(self):
        calls = []

        def boom(**kw):
            calls.append(kw)
            raise RuntimeError("search down")

        stats: dict = {}
        assert fetch_grok_leads(TESLA_TOPICS, generate=boom, stats=stats) == []
        assert len(calls) == 1 and stats["requests"] == 1

    def test_a_single_subject_beat_has_nothing_to_reorder(self):
        calls = []

        def fake(**kw):
            calls.append(kw)
            return "NO_LEADS", {}

        assert fetch_grok_leads("one subject only", generate=fake) == []
        assert len(calls) == 1

    def test_rotation_keeps_the_default_prompt_byte_identical(self):
        assert build_lead_prompt(TESLA_TOPICS, 4, 48) == build_lead_prompt(
            TESLA_TOPICS, 4, 48, start=0)

    def test_the_run_records_the_request_count(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert 'metrics.record("grok_leads_requests"' in src
        assert "stats=_gl_stats" in src
