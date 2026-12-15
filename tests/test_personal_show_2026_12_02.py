"""Guards for Nerra Personal's show format (Dec 2 2026, engine.personal_show).

The format is OFF unless asked for: the classic edition and its prompt stay
byte-identical. When on, every piece it adds is planned deterministically
from material the builder holds, sits only where the edge rules allow, and
is dropped (never filled) when the model's reply for it is unusable.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from engine import personal_show as sh
from engine import personal_stories as ps
from engine.personal_edition import (
    EditionContext,
    personal_chapter_pieces,
    personal_context_blocks,
    transcript_entries,
    validate_spec,
)

ROOT = Path(__file__).resolve().parent.parent


def _spec(**kw):
    raw = {"token": "ab" * 16, "shows": ["mag7", "tesla", "models_agents"],
           "tier": "personal_local", "first_name": "Sam"}
    raw.update(kw)
    return validate_spec(raw)


def _words(t0, sentences):
    """A Whisper-shaped transcript: each (start, text) sentence, words
    0.3 s apart."""
    segs = []
    for start, text in sentences:
        words, t = [], start
        for w in text.split():
            words.append({"start": t, "end": t + 0.25, "word": w})
            t += 0.3
        segs.append({"start": start, "end": t, "text": text, "words": words})
    return {"segments": segs}


def _stories(slug="mag7", show="MAG 7 Daily", chapters=None, transcript=None,
             duration=400.0, headlines=None):
    chapters = chapters or [
        ps.ShowChapter("Top Story", 0.0, 100.0, "section", lead=True),
        ps.ShowChapter("Nvidia unveils open-weight Nemotron 4 for coding", 100.0, 200.0,
                       "headline"),
        ps.ShowChapter("Apple releases a five-product red collection", 200.0, 300.0,
                       "headline"),
        ps.ShowChapter("On the Calendar", 300.0, 400.0, "section"),
    ]
    return ps.SegmentStories(
        slug=slug, show_name=show, episode_num=1, hook="Google rewrites terms after backlash",
        headlines=headlines or [c.title for c in chapters if c.kind == "headline"],
        chapters=chapters, transcript=transcript, duration=duration)


class TestTheSwitch:
    def test_on_unless_classic_is_asked(self, monkeypatch):
        # Dec 15 2026: the show format is the default; classic is the opt-out.
        monkeypatch.delenv(sh.FORMAT_ENV, raising=False)
        assert sh.edition_format() == sh.SHOW
        assert sh.edition_format("") == sh.SHOW
        assert sh.edition_format("CLASSIC") == sh.CLASSIC
        monkeypatch.setenv(sh.FORMAT_ENV, "classic")
        assert sh.edition_format() == sh.CLASSIC
        assert sh.edition_format("show") == sh.SHOW

    def test_classic_prompt_has_no_show_block(self):
        blocks = personal_context_blocks(_spec(), EditionContext())
        assert blocks["show_block"] == ""
        tpl = (ROOT / "shows/prompts/nerra_personal_links.txt").read_text()
        # The placeholder sits on the edition block's own line, so an empty
        # block adds not even a newline to the classic prompt.
        assert "{edition_block}{show_block}\n" in tpl

    def test_classic_chapters_unchanged_without_show_pieces(self):
        spec = _spec()

        class Seg:
            def __init__(self, slug, name):
                self.slug, self.show_name, self.hook = slug, name, "A hook"
                self.episode_title = "t"

        segs = [Seg("mag7", "MAG 7 Daily"), Seg("tesla", "Tesla Shorts Time")]
        durs = {"intro": 30.0, "seg_mag7": 100.0, "handoff_1": 10.0,
                "seg_tesla": 200.0, "signoff": 20.0}
        rows = personal_chapter_pieces(spec, segs, durs)
        assert [r[0] for r in rows][0] == "Good morning from Mira"
        assert "Your rundown" not in [r[0] for r in rows]
        durs.update({"rundown": 40.0, "elsewhere": 90.0})
        rows = personal_chapter_pieces(spec, segs, durs, elsewhere_title="Elsewhere on Nerra: X")
        titles = [r[0] for r in rows]
        assert titles[1] == "Your rundown"
        assert titles[-2] == "Elsewhere on Nerra: X" and titles[-1] == "Sign-off"


class TestWhatIsTheirs:
    def test_topic_and_stock_reasons(self):
        spec = _spec(topics=["Nvidia"], tickers=["NVDA"])
        st = _stories()
        quotes = {"NVDA": {"name": "NVIDIA Corporation"}}
        hits = sh.listener_hits([st], spec, quotes=quotes)
        top = max(hits, key=lambda h: h.weight)
        assert "Nemotron" in top.title
        assert any("topic" in r for r in top.reasons)
        assert any("stock" in r for r in top.reasons)

    def test_a_show_about_the_stock_is_not_a_reason(self):
        """Every Tesla Shorts Time story names Tesla: following TSLA is why
        they carry the show, not why one story is theirs."""
        chapters = [ps.ShowChapter("Top Story", 0, 50, "section", lead=True)] + [
            ps.ShowChapter(f"Tesla story number {i} about chargers", 50 + 50 * i,
                           100 + 50 * i, "headline") for i in range(4)]
        st = _stories("tesla", "Tesla Shorts Time", chapters=chapters)
        spec = _spec(tickers=["TSLA"])
        hits = sh.listener_hits([st], spec, quotes={"TSLA": {"name": "Tesla, Inc."}})
        assert all(h.weight <= sh.W_LEAD for h in hits)

    def test_lead_story_is_the_floor(self):
        hits = sh.listener_hits([_stories()], _spec())
        assert len(hits) == 1 and hits[0].lead and hits[0].weight == sh.W_LEAD
        # A section-label lead is named by the episode's hook.
        assert hits[0].title.startswith("Google rewrites")

    def test_rundown_prefers_variety(self):
        a = sh.StoryHit("mag7", "MAG 7", "Nvidia one", None, ['their topic "Nvidia"'], 5)
        b = sh.StoryHit("mag7", "MAG 7", "Nvidia two", None, ['their topic "Nvidia"'], 5)
        c = sh.StoryHit("tesla", "TST", "Ebola", None, ['their topic "Ebola"'], 5)
        lead = sh.StoryHit("tesla", "TST", "Lead", None, ["it leads TST today"], 1, lead=True)
        items = sh.plan_rundown([a, b, c, lead], ["mag7", "tesla"], limit=2)
        assert [i.hit.title for i in items] == ["Nvidia one", "Ebola"]


class TestAsidePlacement:
    def _transcript(self):
        # Sentences, with a 1.2 s story pause before the Nemotron chapter at 100 s.
        return _words(0, [(10.0, "Opening line here."), (98.0, "End of the lead story."),
                          (100.4, "Nvidia unveiled Nemotron four today."),
                          (200.0, "Apple released a red collection."),
                          (300.0, "On the calendar this week.")])

    def test_aside_lands_in_the_pause_before_its_story(self):
        st = _stories(transcript=self._transcript())
        spec = _spec(topics=["Nvidia"])
        hits = sh.listener_hits([st], spec)
        slots = sh.plan_asides(hits, [st])
        assert len(slots) == 1
        assert 99.0 < slots[0].at < 100.5     # inside the pause, not a word

    def test_no_aside_without_a_pause(self):
        tr = _words(0, [(10.0, "Opening line here."),
                        (95.0, "This sentence runs straight across the chapter edge and on")])
        st = _stories(transcript=tr)
        hits = sh.listener_hits([st], _spec(topics=["Nvidia"]))
        assert sh.plan_asides(hits, [st]) == []

    def test_never_before_the_lead_and_one_per_show(self):
        st = _stories(transcript=self._transcript())
        spec = _spec(topics=["Nvidia", "Apple"])
        hits = sh.listener_hits([st], spec)
        slots = sh.plan_asides(hits, [st])
        assert len(slots) == 1 and not slots[0].hit.lead

    def test_shift_time_and_transcript(self):
        inserts = [(100.0, 6.0)]
        assert sh.shift_time(50.0, inserts) == 50.0
        assert sh.shift_time(100.5, inserts) == 100.0   # its own aside: starts there
        assert sh.shift_time(200.0, inserts) == 206.0
        tr = sh.shift_transcript({"segments": [{"start": 90.0, "end": 95.0, "text": "a"},
                                               {"start": 101.0, "end": 104.0, "text": "b"}]},
                                 [(100.0, 6.0, "Mira cuts in.")])
        rows = tr["segments"]
        assert [r["start"] for r in rows] == [90.0, 100.0, 107.0]
        assert rows[1]["_speaker"] == "Mira"
        cues = transcript_entries([("MAG 7 Daily", 400.0, None, tr, None)])
        assert [c["speaker"] for c in cues] == ["MAG 7 Daily", "Mira", "MAG 7 Daily"]

    def test_split_commands_cover_the_file(self, tmp_path):
        cmds = sh.split_points_cmds(tmp_path / "in.flac", tmp_path, [100.0], 400.0, "x")
        assert len(cmds) == 2
        assert "atrim=start=0.000:end=100.000" in cmds[0][0][5]
        assert "atrim=start=100.000:end=400.000" in cmds[1][0][5]
        assert "afade=t=out" in cmds[0][0][5] and "afade=t=in" in cmds[1][0][5]


class TestElsewhere:
    def _other(self):
        tr = _words(0, [(10.0, "Cold open line."), (58.0, "End of the lead."),
                        (60.4, "Doctors tracked Ebola cases in Congo hospitals."),
                        (100.0, "Ebola deaths in Congo passed six thousand."),
                        (150.0, "Next a story about rockets.")])
        chapters = [ps.ShowChapter("Top Story", 0.0, 60.0, "section", lead=True),
                    ps.ShowChapter("Ebola deaths in Congo top six thousand", 60.0, 150.0,
                                   "headline"),
                    ps.ShowChapter("Rockets", 150.0, 200.0, "section")]
        st = _stories("omni_view_world", "Omni View Top World News", chapters=chapters,
                      transcript=tr)
        st.units = [type("U", (), {"tokens": frozenset(
            {"ebola", "deaths", "congo", "doctors", "tracked", "cases", "hospitals",
             "passed", "thousand", "six"})})()]
        return st

    def test_extract_needs_clean_edges_and_one_story(self):
        st = self._other()
        span = sh.extract_span(st, st.chapters[1])
        assert span is not None and 59 < span[0] < 60.5 and 100 < span[1] <= 150.5
        # Never the last chapter (it carries the sign-off).
        assert sh.extract_span(st, st.chapters[-1]) is None

    def test_match_wins_and_lineup_stories_are_skipped(self):
        st = self._other()
        pick = sh.pick_elsewhere([st], [], _spec(topics=["Ebola"]))
        assert pick is not None and pick.matched
        told = _stories("x", "X", chapters=[ps.ShowChapter(
            "Ebola deaths in Congo top six thousand", 0, 50, "headline", lead=True)])
        assert sh.pick_elsewhere([st], [told], _spec(topics=["Ebola"])) is None

    def test_rotation_when_nothing_matches(self):
        pick = sh.pick_elsewhere([self._other()], [], _spec())
        assert pick is not None and not pick.matched

    def test_members_only_never_extracted(self):
        st = self._other()
        st.private = True
        assert sh.extract_span(st, st.chapters[1]) is None


class TestReply:
    class Seg:
        def __init__(self, slug, content):
            self.slug, self.show_name, self.content = slug, slug.upper(), content

    def _plan(self):
        h = sh.StoryHit("mag7", "MAG 7", "Nvidia one", None, ["x"], 5)
        return [sh.RundownItem("R1", h)], [sh.AsideSlot("A1", h, 100.0)]

    def test_each_piece_validated_on_its_own(self):
        rundown, asides = self._plan()
        segs = [self.Seg("a", "nothing"), self.Seg("b", "SpaceX codesigned the Kyber Galaxy rack")]
        reply = json.dumps({
            "intro": "x", "handoffs": ["y"], "signoff": "z",
            "rundown": {"R1": "Nvidia's new open model is the one your topic list asked for today."},
            "asides": {"A1": "Too short"},
            "question": {"ask": "Which company codesigned the Kyber Galaxy rack with Nvidia?",
                         "answer": "SpaceX codesigned the Kyber Galaxy rack.", "show": 2}})
        out = sh.parse_show_reply(reply, rundown, asides, None, segs)
        assert out["rundown"] == {"R1": "Nvidia's new open model is the one your topic list asked for today."}
        assert out["asides"] == {}
        assert out["question"]["show"] == 2

    def test_question_answer_must_be_in_its_show(self):
        rundown, asides = self._plan()
        segs = [self.Seg("a", "x"), self.Seg("b", "Nothing about racks here at all")]
        reply = json.dumps({"question": {
            "ask": "Which company codesigned the Kyber Galaxy rack with Nvidia?",
            "answer": "SpaceX codesigned the Kyber Galaxy rack.", "show": 2}})
        assert sh.parse_show_reply(reply, rundown, asides, None, segs)["question"] is None

    def test_question_never_on_the_first_show(self):
        segs = [self.Seg("a", "SpaceX codesigned the Kyber Galaxy rack"), self.Seg("b", "x")]
        reply = json.dumps({"question": {
            "ask": "Which company codesigned the Kyber Galaxy rack with Nvidia?",
            "answer": "SpaceX codesigned the Kyber Galaxy rack.", "show": 1}})
        assert sh.parse_show_reply(reply, [], [], None, segs)["question"] is None

    def test_garbage_reply_drops_everything(self):
        out = sh.parse_show_reply("not json", [], [], None, [])
        assert out == {"rundown": {}, "asides": {}, "elsewhere": "", "question": None}

    def test_rundown_times_are_code_not_model(self):
        h1 = sh.StoryHit("a", "Show A", "t", None, ["x"], 5, lead=True)
        h2 = sh.StoryHit("b", "Show B", "t", None, ["x"], 5)
        items = [sh.RundownItem("R1", h1), sh.RundownItem("R2", h2)]
        text = sh.rundown_text(items, {"R1": "One.", "R2": "Two."},
                               {"R1": 60.0, "R2": 14 * 60 + 10}, "a",
                               {"ask": "Why?", "answer": "Because."})
        assert "That's Show A, first up." in text
        assert "14" in text and "Show B" in text
        assert text.endswith("And today's question: Why? Listen for it.")

    def test_prompt_block_has_no_example_sentence(self):
        """De-seed by shape: the block describes each piece, never quotes one."""
        rundown, asides = self._plan()
        block = sh.show_prompt_block(rundown, asides, None, 3)
        assert "FULL PERSONAL SHOW" in block
        assert "R1." in block and "A1." in block
        assert '"rundown": {"R1": "' not in block


class TestRealDay:
    """Planning runs on a real committed day without a model or audio."""

    def test_dec_1_plans(self):
        from engine.daily_edition import discover_segments, find_promo_cut, load_transcript
        from engine.personal_edition import personal_edition_spec

        day = dt.date(2026, 12, 1)
        segs, _ = discover_segments(personal_edition_spec(), ROOT, day, include_members=True)
        by = {s.slug: s for s in segs}
        spec = _spec(shows=["spacex", "mag7", "models_agents"], topics=["Nvidia"])
        if not all(s in by for s in spec.shows):
            pytest.skip("the Dec 1 episodes have rolled off")

        def stories(seg):
            tr = load_transcript(seg.transcript_path) if seg.transcript_path else None
            hit = find_promo_cut(tr) if tr else None
            return ps.segment_stories(seg, ROOT, cut_seconds=hit["raw_seconds"] if hit else None,
                                      transcript=tr)

        today = [stories(by[s]) for s in spec.shows]
        hits = sh.listener_hits(today, spec)
        assert sh.plan_rundown(hits, spec.shows)
        assert sh.plan_asides(hits, today)
