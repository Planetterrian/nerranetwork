"""Dec 8 2026 fact-check: the Sunday week-in-review segment is built from
dated, per-story material, not bare hooks.

The Dec 6 Sunday slate's week-in-review segments carried errors on many
shows, all from two causes in ``engine.weekly_recap``:

* the model saw only ``(YYYY-MM-DD)`` per episode, so a day word was
  computed from the episode date (Vancouver Ep075 said "yesterday" for a
  Friday announcement that led Saturday's episode);
* it saw only each episode's one-line hook, so it fused two separate CFTC
  rulemakings into one (Prediction Markets Ep075), re-aired hook upgrades
  later days had overturned (Tesla Ep687), put a mid-November milestone in
  "the past seven days" (Fascinating Frontiers Ep275) and grouped
  unrelated hooks under "threads that kept returning" on a shared NAME.

These guards pin the fix: every day is labelled with weekday, date and its
distance from the Sunday; each day carries its own story headlines and
first sentences; a story the show told before the window is marked; the
recurring-threads line names STORIES told on two or more days; and the
instruction states the reading rules by shape, with no example sentence.
"""

from __future__ import annotations

import re
from datetime import date
from unittest.mock import patch

from engine import weekly_recap

SUNDAY = date(2026, 12, 6)


def _digest(*items: tuple[str, str]) -> str:
    out = ["# Some Show", "", "## Top Stories", ""]
    for n, (title, sentence) in enumerate(items, 1):
        out += [
            f"{n}. **{title}** — Outlet",
            f"   {sentence} A second sentence follows here. "
            f"Source: [example.com](https://example.com/{n})",
            "",
        ]
    return "\n".join(out)


def _ep(num, iso, hook, *items, entities=None):
    return {"episode_num": num, "date": iso, "hook": hook,
            "digest_md": _digest(*items), "entities": entities or []}


PROPOSAL = ("CFTC proposes retail marketing and incentive standards",
            "The Commodity Futures Trading Commission on Thursday, December 3, "
            "published a proposed rule on marketing and incentive programs, "
            "open for sixty days of public comment.")
FINAL = ("CFTC approves final public interest rule for event contracts",
         "On Friday, December 4, the Commodity Futures Trading Commission "
         "approved a final rule amending Regulation 40.11, effective sixty "
         "days after publication.")
VOYAGER = ("Voyager spacecraft reaches one light-day distance from Earth",
           "The Voyager spacecraft has travelled far enough that its signal "
           "takes a full day to arrive at the ground stations.")
INSURANCE = ("Province freezes basic car insurance premiums until March",
             "The province announced on Friday that basic insurance premiums "
             "stay frozen until March 2028 for every driver.")


def _week():
    return [
        _ep(69, "2026-11-30", "Voyager hits a light-day", VOYAGER),
        _ep(73, "2026-12-04", "CFTC sixty-day proposal", PROPOSAL),
        _ep(74, "2026-12-05", "CFTC final rule in sixty days", FINAL, INSURANCE),
    ]


def _prior():
    return [_ep(58, "2026-11-17", "Voyager milestone", VOYAGER)]


def _build(window, prior=()):
    def query(slug, lo, hi):
        return [e for e in list(window) + list(prior) if lo <= e["date"] <= hi]
    with patch("engine.content_lake.query_show_range", query):
        return weekly_recap.build_weekly_summary_segment("pm", "PM", SUNDAY)


class TestDayLabels:
    def test_each_day_carries_weekday_date_and_distance(self):
        out = _build(_week())
        assert "Monday 2026-11-30, 6 days before today (Ep 69)" in out
        assert "Friday 2026-12-04, 2 days before today (Ep 73)" in out
        assert "Saturday 2026-12-05, 1 day before today (Ep 74)" in out

    def test_bare_episode_date_line_is_gone(self):
        out = _build(_week())
        assert not re.search(r"- Ep \d+ \(\d{4}-\d{2}-\d{2}\):", out)

    def test_label_helper(self):
        assert weekly_recap._day_label("2026-12-06", SUNDAY).endswith(", today")
        assert weekly_recap._day_label("2026-12-04", SUNDAY) == \
            "Friday 2026-12-04, 2 days before today"


class TestStoryLines:
    def test_two_rulemakings_stay_two_stories_with_their_own_sentences(self):
        out = _build(_week())
        assert "Story: CFTC proposes retail marketing and incentive standards:" in out
        assert "Story: CFTC approves final public interest rule for event contracts:" in out
        assert "open for sixty days of public comment" in out
        assert "approved a final rule amending Regulation 40.11" in out

    def test_first_sentence_drops_outlet_links_and_source_tail(self):
        out = _build(_week())
        assert "https://" not in out
        assert "Source:" not in out
        assert "— Outlet" not in out
        assert "A second sentence follows here" not in out

    def test_hook_is_labelled_as_a_compression(self):
        out = _build(_week())
        assert "hook (a compression of its lead): CFTC sixty-day proposal" in out

    def test_abbreviation_is_not_a_sentence_end(self):
        item = type("I", (), {"title": "T", "body":
            "**T** — X\n   A petition followed an April 6 decision of the U.S. "
            "Supreme Court in the New Jersey case. Next."})()
        assert weekly_recap._first_sentence(item).endswith("New Jersey case.")


class TestEarlierCoverage:
    def test_story_told_before_the_window_is_marked(self):
        out = _build(_week(), _prior())
        line = next(ln for ln in out.splitlines() if "Story: Voyager" in ln)
        assert "already told by this show on Tuesday 2026-11-17" in line
        assert "before this week" in line

    def test_a_new_story_is_not_marked(self):
        out = _build(_week(), _prior())
        line = next(ln for ln in out.splitlines() if "Story: CFTC proposes" in ln)
        assert "already told" not in line

    def test_prior_query_ignores_rows_inside_the_window(self):
        # A lake stub that answers every range with the same rows must not
        # mark this week's own stories as earlier coverage.
        rows = _week()
        with patch("engine.content_lake.query_show_range", lambda *a, **k: rows):
            out = weekly_recap.build_weekly_summary_segment("pm", "PM", SUNDAY)
        assert "[already told" not in out


class TestReturningThreads:
    def test_a_story_told_on_two_days_is_listed(self):
        week = _week() + [_ep(75, "2026-12-03", "Again", PROPOSAL)]
        out = _build(week)
        line = next(ln for ln in out.splitlines() if "recurring threads" in ln.lower())
        assert "CFTC proposes retail marketing and incentive standards" in line
        assert "Thursday 2026-12-03" in line and "Friday 2026-12-04" in line

    def test_stories_told_once_are_not_threads_even_sharing_a_name(self):
        week = [dict(e, entities=["CFTC"]) for e in _week()]
        out = _build(week)
        # The proposal and the final rule share the agency, never a thread.
        assert not any("recurring threads" in ln.lower() for ln in out.splitlines())
        assert "Names that appeared" not in out


class TestShapeRules:
    def _rules(self, out):
        return next(p for p in out.split("\n\n") if p.startswith("How to read"))

    def test_rules_are_present(self):
        rules = self._rules(_build(_week()))
        assert "the day the show REPORTED the story" in rules
        assert "computed from those labels" in rules
        assert "told on two or more days" in rules
        assert "a story told once" in rules
        assert "Nothing is stated more firmly than the day's text stated it" in rules
        assert "never joined into one sentence" in rules
        assert "never placed inside the past seven days" in rules

    def test_rules_carry_no_quotable_example(self):
        rules = self._rules(_build(_week()))
        for q in ('"', "“", "”", "‘"):
            assert q not in rules
        assert "for example" not in rules.lower()
        assert "e.g." not in rules.lower()

    def test_stands_now_reads_from_the_latest_day(self):
        out = _build(_week())
        assert "where each stands as of the latest day" in out


class TestPromptSize:
    def test_a_heavy_week_stays_bounded(self):
        long_items = [(f"Story number {k} about topic {k} with words",
                       "Word " * 120 + "end.") for k in range(15)]
        week = [_ep(100 + i, f"2026-12-0{i}", "h " * 50, *long_items)
                for i in range(1, 7)] + [_ep(99, "2026-11-30", "h", *long_items)]
        out = _build(week)
        assert out.count("Story: ") <= 7 * weekly_recap.RECAP_ITEMS_PER_DAY
        assert len(out) < 20000
