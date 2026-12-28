"""The chapter list in the podcast notes meets Spotify's rule (Dec 28 2026).

Spotify builds an episode's chapters from the ``0:00 Title`` lines in its
notes, and asks for at least three, the first at 0:00, with at least 30
seconds between one start and the next ("Episode chapters",
support.spotify.com). The notes followed YouTube's 10 s, so 338 of 391
episodes (the last 14 of every show) broke Spotify's rule, and a chapter for
nearly every story, merged the same day, made short chapters more common.

YouTube's own list keeps its 10 s, and the MP3 and the chapters file keep
every chapter: only the notes are thinned.
"""

from __future__ import annotations

import itertools
import random

import pytest

from engine.audio_chapters import (
    SPOTIFY_MIN_CHAPTERS,
    SPOTIFY_MIN_GAP_S,
    chapter_timestamp_block,
    space_out,
)
from engine.video_metadata import _chapter_lines, _format_chapter_block


def _chapters(*pairs):
    return [{"startTime": s, "title": t} for s, t in pairs]


def _seconds(stamp: str) -> int:
    total = 0
    for part in stamp.split(":"):
        total = total * 60 + int(part)
    return total


def _lines(block: str):
    return [(_seconds(line.split(" ", 1)[0]), line.split(" ", 1)[1])
            for line in block.splitlines()[1:]]


def _random_list(rng: random.Random, size: int):
    at, marks = 0.0, []
    for i in range(size):
        marks.append((at, f"Story {i}"))
        at += rng.choice([rng.uniform(10, 29), rng.uniform(30, 40), rng.uniform(40, 200)])
    return marks


def _named_rightly(marks, kept):
    """Seconds of *marks* that play under their own title in *kept* (the last
    chapter counts as one gap, as in ``space_out``)."""
    starts = [s for s, _t in marks]
    length = dict(zip((t for _s, t in marks),
                      [b - a for a, b in zip(starts, starts[1:])] + [SPOTIFY_MIN_GAP_S]))
    return sum(length[t] for _s, t in kept)


class TestSpaceOut:
    @pytest.mark.parametrize("seed", range(40))
    def test_every_start_is_a_gap_after_the_last_and_titles_are_untouched(self, seed):
        rng = random.Random(seed)
        marks = _random_list(rng, rng.randint(2, 30))
        kept = space_out(marks)
        assert kept[0][0] == 0.0
        assert all(b[0] - a[0] >= SPOTIFY_MIN_GAP_S for a, b in zip(kept, kept[1:]))
        titles = [t for _s, t in marks]
        assert [t for _s, t in kept] == [t for t in titles if t in {k for _s, k in kept}]
        # Only the line that opens the list may move, and only to 0:00.
        assert set(kept[1:]) <= set(marks)

    @pytest.mark.parametrize("seed", range(25))
    def test_no_other_list_names_more_of_the_episode_rightly(self, seed):
        rng = random.Random(1000 + seed)
        marks = _random_list(rng, rng.randint(2, 9))
        opens = [(0.0 if s < SPOTIFY_MIN_GAP_S else s, t) for s, t in marks]
        best = max(
            _named_rightly(marks, chosen)
            for size in range(1, len(marks) + 1)
            for chosen in itertools.combinations(opens, size)
            if chosen[0][0] == 0.0
            and all(b[0] - a[0] >= SPOTIFY_MIN_GAP_S for a, b in zip(chosen, chosen[1:])))
        assert _named_rightly(marks, space_out(marks)) == pytest.approx(best)

    def test_a_list_that_is_already_spaced_is_left_alone(self):
        marks = [(0.0, "Introduction"), (31.0, "The lead"), (200.0, "The second story"),
                 (400.0, "Closing")]
        assert space_out(marks) == marks

    def test_one_line_or_none(self):
        assert space_out([]) == []
        assert space_out([(0.0, "Only")]) == [(0.0, "Only")]


class TestNotes:
    def test_the_lead_opens_the_list_when_it_starts_inside_the_first_half_minute(self):
        """An opening of a few seconds never gives its name to the lead."""
        block = chapter_timestamp_block(_chapters(
            (12, "Introduction"), (24, "The lead story"), (190, "The second story"),
            (300, "Closing")))
        assert _lines(block) == [
            (0, "The lead story"), (190, "The second story"), (300, "Closing")]

    def test_a_run_of_one_sentence_stories_keeps_what_fits(self):
        chapters = _chapters(
            (0, "Introduction"), (60, "The lead story"), (240, "A short one"),
            (255, "A longer one"), (281, "Another short one"), (300, "The deep dive"),
            (500, "Closing"))
        lines = _lines(chapter_timestamp_block(chapters))
        assert all(b[0] - a[0] >= 30 for a, b in zip(lines, lines[1:]))
        assert [t for _s, t in lines] == [
            "Introduction", "The lead story", "A longer one", "The deep dive", "Closing"]

    def test_the_rendered_times_keep_the_gap(self):
        """Times are cut to whole seconds, after the spacing."""
        lines = _lines(chapter_timestamp_block(_chapters(
            (0, "Introduction"), (40.9, "One"), (70.95, "Two"), (101.0, "Three"))))
        assert [s for s, _t in lines] == [0, 40, 70, 101]

    def test_too_short_for_three_keeps_the_list_other_apps_can_link(self):
        chapters = _chapters((0, "Introduction"), (20, "The story"), (100, "Closing"))
        assert len(space_out(_chapter_lines(chapters))) < SPOTIFY_MIN_CHAPTERS
        assert [t for _s, t in _lines(chapter_timestamp_block(chapters))] == [
            "Introduction", "The story", "Closing"]

    def test_youtube_keeps_its_own_spacing(self):
        chapters = _chapters((0, "Introduction"), (12, "The lead story"), (190, "A short one"),
                             (205, "The second story"), (300, "Closing"))
        assert _format_chapter_block(chapters).splitlines() == [
            "0:00 Introduction", "0:12 The lead story", "3:10 A short one",
            "3:25 The second story", "5:00 Closing"]


class TestNerraDaily:
    """The edition writes its own list, and 23 of its last 40 broke the rule:
    Mira's field note ran under half a minute on those days."""

    @staticmethod
    def _notes(field_note_s: float) -> str:
        import datetime as dt

        from engine.daily_edition import build_chapters, edition, feed_description

        chapters = build_chapters(
            [("Welcome from Mira", 48.0), ("SpaceX Daily: the lead", 404.0),
             ("Mira's field note", field_note_s), ("The DP Pod: the second", 250.0),
             ("Sign-off", 30.0)], "Nerra Daily")
        return feed_description(edition("en"), [], dt.date(2026, 12, 28),
                                chapters, "Bats carry two sets of antibody genes.")

    def test_a_short_field_note_has_no_line_and_keeps_its_text(self):
        notes = self._notes(24.0)
        assert "7:32 Mira's field note" not in notes
        assert "0:00 Welcome from Mira\n0:48 SpaceX Daily: the lead\n7:56 The DP Pod" in notes
        assert "Mira's field note: Bats carry two sets of antibody genes." in notes

    def test_a_longer_one_keeps_its_line(self):
        assert "7:32 Mira's field note\n8:07 The DP Pod" in self._notes(35.0)
