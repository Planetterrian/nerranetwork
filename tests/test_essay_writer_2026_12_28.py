"""Dec 28 2026: the closing analysis, written from pages that explain it.

Sixty essays closed the two flagships' episodes in the month to Dec 27: one was
built on an article the run had read, and fifteen of the month's thirty-seven
"Repetitive" findings quote one. ``engine/essay_writer.py`` finds the question
an episode leaves open, searches for the pages that explain it and has one
writer read and explain them, under the lead writer's checks (guarded in
``tests/test_lead_writer_2026_12_28.py``). These guards hold what is new: which
text is the essay, what counts as told, which pages are read, what a sentence
stands on, when the old essay stays, and that the rest of the digest stays byte
for byte.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import essay_writer as ew  # noqa: E402
from engine import lead_writer as lw  # noqa: E402
from engine.content_tracker import SHOW_SECTION_PATTERNS, ContentTracker  # noqa: E402
from engine.lead_story import StoryTokens  # noqa: E402

DAY = dt.date(2026, 12, 24)

OLD = ("Cranes convert electrical energy into lifting work. The Pier 4 crane shows how a port can handle "
       "heavier loads.\n\nThis approach changes the economics of unloading.")

DIGEST = f"""# Orbit Daily

> **The Pier 4 crane in Westhaven lifted 410 tons on Tuesday.**

### Top News

1. **Pier 4 crane passes its load test**
   The new crane lifted 410 tons on Tuesday and held the load for ten minutes. Source: https://two.example/crane

### Short Spot

**The ferry's fuel levy:** Three
A ferry has run between Westhaven and Ostby since Monday, four times a day, and its hidden cost is a fuel levy that adds nine dollars to the price of every car from February, which pays for shore power at both of the piers the ship calls at. Source: https://three.example/ferry

### Engineering Deep Dive

{OLD}

---
Sign-off: Until tomorrow.
"""

QUESTION = "Why does a harbor crane not tip over when it lifts a heavy load?"

PAGE = (
    "A ship-to-shore crane is a steel frame on rails with a boom that reaches out over the water. The "
    "load hangs far outside the frame, so its weight tries to turn the whole crane about the rail nearest "
    "the water. Engineers call that turning force the overturning moment. A load of 60 tons at a reach of "
    "50 meters pulls as hard as 3,000 tons at one meter. What holds the crane down is its own weight. A "
    "typical crane weighs 1,400 tons, and most of that sits behind the waterside rail. Builders add a "
    "counterweight of concrete blocks at the landward end of the boom. The counterweight on the largest "
    "cranes weighs 300 tons. The rule of thumb is that the forces holding the crane down must be 1.5 times "
    "the forces tipping it. Wind matters more than the load on a stormy day, because the boom is 60 meters "
    "above the quay. Cranes are therefore pinned to the quay with steel tie-downs when the wind passes 72 "
    "kilometers per hour. A gust pushed an unpinned crane 100 meters along its rails in Eastmark in 2019. "
    "Mobile cranes do it differently and spread their feet on outriggers. A sensor on the boom measures the "
    "load and stops the hoist before the limit is reached. The first cranes of this kind were built in the "
    "1950s, when goods began to travel in steel boxes instead of sacks and barrels. Until then a gang of "
    "twenty dockers needed a week to empty one ship, and the ship spent more days at the quay than at sea. "
    "The first ones could reach across 13 rows of boxes. Ships grew, and the cranes had to grow with them: "
    "the newest reach across 25 rows and stand as tall as a building of 40 floors when the boom is raised. "
    "They arrive in one piece on the deck of a special ship, and it takes a full day to roll one ashore "
    "at high tide. A new one costs between $12 million and $18 million and is in use for 25 to 30 years. "
    "Many ports now steer them from an office, and one operator there looks after two or three at once. The "
    "rails lie on a beam of concrete with piles under it, since the quay itself could not carry the weight.")

#: (the page's words, the essay's sentence, the step of the explanation).
TOLD = [
    ("The load hangs far outside the frame, so its weight tries to turn the whole crane about the rail nearest the water",
     "A harbor crane carries its load far out over the water, and that weight tries to turn the entire machine about its front rail.", 1),
    ("A load of 60 tons at a reach of 50 meters pulls as hard as 3,000 tons at one meter",
     "At a reach of 50 meters, 60 tons pull as hard as 3,000 tons would at one meter.", 1),
    ("What holds the crane down is its own weight",
     "The machine's own weight is what keeps it standing.", 2),
    ("A typical crane weighs 1,400 tons, and most of that sits behind the waterside rail",
     "A typical one weighs 1,400 tons, and most of that stands behind the front rail.", 2),
    ("Builders add a counterweight of concrete blocks at the landward end of the boom",
     "Its builders also hang concrete blocks on the landward end of the boom as a counterweight.", 2),
    ("the forces holding the crane down must be 1.5 times the forces tipping it",
     "By the usual rule, whatever holds the crane down has to be 1.5 times whatever tips it.", 3),
    ("Wind matters more than the load on a stormy day, because the boom is 60 meters above the quay",
     "On a stormy day the wind is a bigger danger than the load, because the boom stands 60 meters above the quay.", 3),
    ("Cranes are therefore pinned to the quay with steel tie-downs when the wind passes 72 kilometers per hour",
     "Once the wind passes 72 kilometers per hour, crews pin the crane to the quay with steel tie-downs.", 3),
]


#: The question answered in a line, which the writer gives before it explains.
ANSWER = "The crane outweighs what tips it, and its weight sits on the landward side."


def _found():
    return [
        {"title": "How ship-to-shore cranes stay upright", "source_name": "Harbor Engineering",
         "url": "https://harbor.example/cranes", "page": PAGE},
        {"title": "A page behind a wall", "source_name": "Closed", "url": "https://closed.example/a"},
    ]


def _listed():
    return [
        {"title": "Heavy harbor crane lifts its first load in Westhaven", "source_name": "Two",
         "url": "https://two.example/crane", "published_date": "2026-12-23"},
        {"title": "Library adds a reading room", "source_name": "Four", "url": "https://four.example/library"},
        {"title": "Harbor crane load on X", "source_name": "@x", "url": "https://x.com/a/status/1"},
    ]


def _read(pages):
    for a in pages:
        if a.get("page"):
            a.update(lead_text=a["page"], full_text=a["page"], full_text_source="page")


def _explains(told=TOLD, answer=ANSWER):
    """The writer's answer, a sentence for each of *told*."""
    return json.dumps({"answer": answer, "steps": ["what tips it", "what holds it", "how much is enough"],
                       "story": [{"step": step, "text": text, "source": 1, "quote": quote}
                                 for quote, text, step in told] if answer else []})


def _run(digest=DIGEST, told=TOLD, questions=(QUESTION,), found=None, written=None, check=None,
         prompts=None, recent=()):
    written = iter(written or [])

    def _research(prompt):
        if prompts is not None:
            prompts.append(prompt)
        assert prompt.startswith("You plan the closing analysis"), "nobody takes notes"
        return json.dumps({"questions": [{"question": q, "search": "harbor crane counterweight load"}
                                         for q in questions]})

    def _write(prompt):
        if prompts is not None:
            prompts.append(prompt)
        return next(written, _explains(told))

    return ew.rewrite_essay(
        digest, show_name="Orbit Daily", episode_date=DAY, articles=_listed(), tokens=StoryTokens(),
        research=_research, write=_write, check=check or (lambda _p: '{"wrong": []}'),
        search=found or (lambda _q, _w: _found()), read=lambda pages, _q, _w: _read(pages), recent=recent)


class TestTheEssay:
    def test_it_runs_from_its_heading_to_the_rule(self):
        essay = ew.find_essay(DIGEST)
        assert essay.section == "Engineering Deep Dive"
        assert "\n".join(DIGEST.split("\n")[essay.start:essay.end]) == OLD

    def test_a_sign_off_is_not_part_of_it(self):
        essay = ew.find_essay(DIGEST.replace("---\nSign-off", "Sign-off"))
        assert "Until tomorrow" not in essay.body

    def test_a_digest_without_one_is_left_alone(self):
        digest = DIGEST.split("### Engineering")[0]
        res = _run(digest)
        assert ew.find_essay(digest) is None and res.digest == digest and res.reason == "no closing analysis"

    def test_items_and_told_sections_are_what_the_listener_knows(self):
        told = ew.told_stories(DIGEST, ew.find_essay(DIGEST))
        assert [t.split(":")[0] for t in told] == ["Pier 4 crane passes its load test", "Short Spot"]
        assert "Cranes convert" not in " ".join(told) and "https" not in " ".join(told)


class TestThePages:
    @staticmethod
    def _searched(monkeypatch, text):
        import digests.xai_grok as grok
        asked = []
        monkeypatch.setattr(grok, "grok_generate_text", lambda **kw: (asked.append(kw), (text, {}))[1])
        return ew.search_pages(QUESTION, "harbor crane load"), asked[0]

    def test_a_page_brings_its_address_and_nothing_the_search_says_of_it(self, monkeypatch):
        pages, asked = self._searched(monkeypatch, "Here they are:\n" + json.dumps({"pages": [
            {"title": "How cranes stay upright", "url": "https://harbor.example/cranes", "publisher": "Harbor",
             "published": "2026-12-24", "summary": "Cranes are made of cheese."},
            {"title": "A paper", "url": "https://harbor.example/paper.PDF", "publisher": "Harbor"},
            {"title": "Somewhere", "url": "not found", "publisher": ""}]}))
        assert pages == [{"title": "How cranes stay upright", "url": "https://harbor.example/cranes",
                          "source_name": "Harbor"}]
        assert asked["enable_web_search"] and QUESTION in asked["prompt"] and "harbor crane load" in asked["prompt"]

    def test_an_answer_in_words_is_no_page(self, monkeypatch):
        assert self._searched(monkeypatch, "I could not find any page about this.")[0] == []

    def test_the_listed_articles_on_the_subject_join_them(self):
        pages = ew.candidates(QUESTION, "harbor crane load", _listed(), _found(), StoryTokens())
        assert [p["url"] for p in pages] == ["https://harbor.example/cranes", "https://closed.example/a",
                                             "https://two.example/crane"]

    def test_nothing_readable_leaves_the_old_essay(self):
        res = _run(found=lambda _q, _w: [dict(a, page="") for a in _found()])
        assert not res.rewritten and res.digest == DIGEST and "characters that explain it" in res.reason


class TestALongPage:
    """A page that explains things holds its answer far below its first lines."""

    FILLER = "\n".join(f"Paragraph {n} is about tides, boats and the weather over the bay. " * 6 for n in range(40))
    LONG = f"{PAGE[:300]}\n{FILLER}\n{PAGE[300:]}\n{FILLER}"

    def test_the_part_about_the_question_is_what_the_writer_reads(self):
        kept = ew.passage(self.LONG, QUESTION)
        assert len(self.LONG) > 25_000 and len(kept) <= lw.SOURCE_CHARS
        assert kept.startswith("A ship-to-shore crane is a steel frame on rails")
        assert "The counterweight on the largest cranes weighs 300 tons" in kept
        assert "1.5 times the forces tipping it" in kept

    def test_a_short_page_and_one_on_something_else_are_read_from_the_top(self):
        assert ew.passage(PAGE, QUESTION) == PAGE
        other = "\n".join(f"Line {n} says nothing on the matter at all." for n in range(400))
        assert ew.passage(other, QUESTION).startswith("Line 0 says") and len(ew.passage(other, QUESTION)) <= lw.SOURCE_CHARS

    def test_the_pages_are_opened_to_their_end(self):
        html = "<html><body><article>" + "".join(
            f"<p>{line}</p>" for line in self.LONG.split("\n")) + "</article></body></html>"
        pages = [{"title": "How cranes stand", "source_name": "Harbor Engineering", "url": "https://harbor.example/c"},
                 {"title": "A wall", "source_name": "Closed", "url": "https://closed.example/a"}]
        ew.read_pages(pages, QUESTION, "harbor crane counterweight",
                      fetch=lambda url: (200, html) if "harbor" in url else (403, ""))
        assert "The counterweight on the largest cranes weighs 300 tons" in pages[0]["lead_text"]
        assert "lead_text" not in pages[1]
        assert lw.lead_sources(pages)[0].text == pages[0]["lead_text"], "the claims gate has the same copy"


class TestTheQuestions:
    OTHER = "Why do ports paint their cranes in such bright colors?"

    def test_the_next_one_is_looked_up_when_no_page_answers_the_first(self):
        asked = []

        def _search(question, _words):
            asked.append(question)
            return _found() if question == QUESTION else []

        res = _run(questions=(self.OTHER, QUESTION), found=_search)
        assert res.rewritten and res.question == QUESTION and asked == [self.OTHER, QUESTION]
        assert res.tried == [(self.OTHER, "only 0 characters that explain it")]
        assert res.metrics["essay_writer_questions"] == 2

    def test_pages_that_explain_something_near_it_do_not_answer_it(self):
        prompts = []
        res = _run(questions=(self.OTHER, QUESTION), written=[_explains(answer="")], prompts=prompts)
        assert res.rewritten and res.tried == [(self.OTHER, "the pages explain something near it")]
        assert res.answer == ANSWER and self.OTHER in prompts[1] and self.OTHER not in prompts[2]

    def test_a_search_that_fails_is_a_question_unanswered(self):
        def _search(question, _words):
            if question == self.OTHER:
                raise TimeoutError("75s")
            return _found()

        assert _run(questions=(self.OTHER, QUESTION), found=_search).question == QUESTION

    def test_three_at_most_and_the_old_essay_after_them(self):
        res = _run(questions=(self.OTHER,) * 5, found=lambda _q, _w: [])
        assert not res.rewritten and res.digest == DIGEST and len(res.tried) == ew.MAX_QUESTIONS == 3


class TestTheRewrite:
    def test_the_essay_changes_and_nothing_else(self):
        res = _run()
        assert res.rewritten, (res.reason, res.draft and res.draft.dropped)
        before, after = DIGEST.split(OLD)
        assert res.digest.startswith(before) and res.digest.endswith(after)
        essay = res.digest[len(before):len(res.digest) - len(after)]
        assert essay.endswith("Source: https://harbor.example/cranes") and essay.count("\n\n") == 1

    def test_the_old_essays_page_is_not_a_source_of_the_new_one(self):
        res = _run(DIGEST.replace("economics of unloading.", "economics of unloading. Source: https://old.example/a"))
        assert res.rewritten and "https://old.example/a" not in res.digest

    def test_every_sentence_has_its_words_in_the_ledger(self):
        res = _run()
        assert len(res.entries) == len(TOLD)
        assert {e["source_url"] for e in res.entries} == {"https://harbor.example/cranes"}

    def test_the_second_sentence_on_the_same_words_has_to_say_something_new(self):
        quote = TOLD[5][0]
        res = _run(told=[*TOLD, (quote, "Whatever holds the crane down is 1.5 times whatever tips it.", 3)])
        assert res.rewritten and len(res.draft.sentences) == len(TOLD)
        assert res.draft.dropped[-1][1] == "said already"

    def test_a_sentence_no_page_bears_out_goes(self):
        res = _run(told=[*TOLD, ("Cranes are made of recycled ships", "Every harbor crane is built from recycled ships.", 3)])
        assert res.rewritten and "recycled" not in res.digest

    def test_too_short_an_explanation_leaves_the_old_essay(self):
        res = _run(told=TOLD[:5])
        assert not res.rewritten and res.digest == DIGEST and res.reason == "only 5 sentences held up"

    def test_the_writer_sees_what_was_refused_once(self):
        prompts: list = []
        wrong = ("What holds the crane down is its own weight", "The crane weighs 9,000 tons.", 2)
        res = _run(written=[_explains([*TOLD, wrong])], prompts=prompts)
        assert res.rewritten and len(prompts) == 3
        assert "REFUSED: no article gives the figure 9,000" in prompts[2] and "9,000" not in res.digest

    def test_an_answer_that_cannot_be_read_is_no_answer(self):
        res = _run(written=["I would rather not."])
        assert not res.rewritten and res.digest == DIGEST

    def test_a_draft_that_comes_apart_is_not_used(self):
        res = _run(check=lambda _p: json.dumps({"wrong": [
            {"n": n, "quote": "What holds the crane down is its own weight", "why": "the page says otherwise"}
            for n in (1, 2, 3, 4, 5)]}))
        assert not res.rewritten and res.digest == DIGEST

    def test_what_the_show_explained_lately_is_handed_over(self):
        prompts = []
        _run(prompts=prompts, recent=["The tower arms close beneath two hardpoints."])
        assert "- The tower arms close beneath two hardpoints." in prompts[0]
        assert "Pier 4 crane passes its load test" in prompts[0] and OLD.split("\n")[0] in prompts[0]

    def test_no_question_no_search(self):
        res = _run(questions=("",), found=pytest.fail)
        assert not res.rewritten and res.reason == "no question"


class TestTheRun:
    """``run_show._write_essay``: the episode never depends on it."""

    class _Metrics(dict):
        def record(self, key, value):
            self[key] = value

    class _Config:
        name = "Orbit Daily"
        slug = "orbit"
        exclude_sources = ["farm.example"]

    @pytest.fixture
    def run(self, monkeypatch, tmp_path):
        import engine.generator as generator
        import run_show
        from engine import claims
        stash = {"claims": [
            {"id": "old", "claim": "x", "source_url": "https://one.example/a",
             "episode_span": "The Pier 4 crane shows how a port can handle heavier loads."},
            {"id": "lead", "claim": "y", "source_url": "https://two.example/crane",
             "episode_span": "The new crane lifted 410 tons on Tuesday and held the load for ten minutes."}]}
        asked: list = []

        def _call(prompt, **kw):
            asked.append((kw["reasoning_effort"], prompt))
            if prompt.startswith("You plan the closing analysis"):
                text = json.dumps({"questions": [{"question": QUESTION, "search": "harbor crane counterweight"}]})
            elif prompt.startswith("You explain ONE thing"):
                text = _explains()
            else:
                text = '{"wrong": []}'
            return text, {"model": kw["model"], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}

        monkeypatch.setattr(generator, "_call_grok", _call)
        monkeypatch.setattr(generator, "peek_combined_script", lambda: None)
        monkeypatch.setattr(run_show, "_pipeline_budget_remaining", lambda: 3600.0)
        monkeypatch.setattr(ew, "search_pages", lambda q, w: [
            {"title": "How cranes stand", "source_name": "A farm", "url": "https://www.farm.example/cranes", "page": PAGE},
            *_found()])
        monkeypatch.setattr(ew, "read_pages", lambda pages, _q, _w: _read(pages))
        monkeypatch.setattr(claims, "peek_stashed_claims", lambda: stash["claims"])
        monkeypatch.setattr(claims, "restore_stashed_claims", lambda c: stash.update(claims=c))

        remembered = ContentTracker("spacex", tmp_path)
        remembered.data["episodes"] = [
            {"date": "2026-12-23", "deep_dive_topic": "Harbor piers rest on piles that reach bedrock."},
            {"date": DAY.isoformat(), "deep_dive_topic": "Cranes convert electrical energy into lifting work."}]

        def _run():
            metrics = self._Metrics()
            digest, pages = run_show._write_essay(
                DIGEST, self._Config(), metrics, articles=_listed(), tokens=StoryTokens(),
                content_tracker=remembered, episode_date=DAY)
            return digest, pages, metrics

        return _run, asked, stash, monkeypatch

    def test_the_essay_ships_with_its_ledger_and_its_pages(self, run):
        _run_it, asked, stash, _mp = run
        digest, pages, metrics = _run_it()
        assert TOLD[0][1] in digest and "Cranes convert" not in digest
        assert metrics["essay_writer_rewritten"] == 1 and metrics["essay_writer_reason"] == "rewritten"
        assert {c["id"] for c in stash["claims"]} >= {"lead"} and "old" not in {c["id"] for c in stash["claims"]}
        assert len(stash["claims"]) == 1 + len(TOLD)
        assert len(asked) == 3 and metrics["essay_writer_model"] == lw.WRITER[0]
        assert "- Harbor piers rest" in asked[0][1], "what the show explained lately"
        assert "- Cranes convert electrical" not in asked[0][1], "today's draft is no essay of the past"
        from engine.claims import build_local_texts, normalize_source_url
        copy = build_local_texts(pages)[normalize_source_url("https://harbor.example/cranes")]
        assert TOLD[-1][0] in copy, "the claims gate reads the page the run read"
        assert "farm.example" not in digest + json.dumps(pages), "a site the show never cites"

    @pytest.mark.parametrize("failing, reason", [
        ("the search", "only 0 characters that explain it"), ("the calls", "error: RuntimeError"),
        ("the time", "no time left"), ("the script", "the script came with the digest")])
    def test_the_old_essay_ships_whatever_fails(self, run, failing, reason):
        import engine.generator as generator
        import run_show
        _run_it, asked, stash, mp = run

        def _down(*_a, **_k):
            raise RuntimeError("Service temporarily unavailable")

        before = list(stash["claims"])
        if failing == "the search":
            mp.setattr(ew, "search_pages", _down)
        elif failing == "the calls":
            mp.setattr(generator, "_call_grok", _down)
        elif failing == "the time":
            mp.setattr(run_show, "_pipeline_budget_remaining", lambda: 2500.0)
        else:
            mp.setattr(generator, "peek_combined_script", lambda: "a script")
        digest, pages, metrics = _run_it()
        assert digest == DIGEST and pages == [] and stash["claims"] == before
        assert metrics["essay_writer_reason"] == reason

    def test_the_share_on_record_is_the_new_essays(self, run):
        """How much of an item the essay tells again (``digest_lint``) was
        measured on the essay the digest wrote."""
        _digest, _pages, metrics = run[0]()
        assert metrics["deep_dive_contains_body_item"] < 0.5

    @pytest.mark.parametrize("show", ["spacex", "tesla"])
    def test_a_show_that_opts_in_sends_no_digest_back_for_its_essay(self, show):
        from engine.config import load_config
        config = load_config(ROOT / "shows" / f"{show}.yaml")
        assert config.essay_writer
        assert not config.deep_dive_claims_item, "an item goes for an essay that is written again"
        assert "deep_dive_distinct" not in config.digest_lints
        assert "deep_dive_distinct_measure" in config.digest_lints
        script = (ROOT / "shows" / "prompts" / f"{show}_podcast.txt").read_text(encoding="utf-8")
        assert "the way you would explain it to a friend who has just asked" in script
        assert "nothing is added from memory: no number, no cause" in script

    def test_it_runs_last_and_before_the_claims_gate(self):
        code = (ROOT / "run_show.py").read_text(encoding="utf-8")
        at = code.index("x_thread, _essay_pages = _write_essay(")
        assert code.index("x_thread = _write_short_items(") < at < code.index("drain_stashed_claims()")
        assert 'getattr(config, "essay_writer", False) and not is_deep_dive' in code[code.rfind("\n        if ", 0, at):at]
        assert at < code.index("_grok_lead_sources = _grok_lead_sources + _essay_pages") < code.index(
            "_si_local_texts = _si_mod.build_local_texts(")


class TestTheShowRemembersItsEssays:
    """None of the flagships' 92 tracked episodes had an essay subject on
    record, so the writer read "no previous deep dives" every day and SpaceX
    Daily explained the tower catch five times in a month."""

    @pytest.mark.parametrize("show, heading", [
        ("spacex", "### Engineering Deep Dive"), ("tesla", "### Tesla First Principles")])
    def test_an_untitled_essay_is_known_by_its_first_sentence(self, tmp_path, show, heading):
        tracker = ContentTracker(show, tmp_path)
        tracker.record_episode(f"# D\n\n{heading}\n{OLD}\n", SHOW_SECTION_PATTERNS[show], "2026-12-24")
        assert tracker.get_recent_deep_dive_topics() == ["Cranes convert electrical energy into lifting work."]
        assert "Cranes convert electrical energy" in tracker.get_summary_for_prompt()

    def test_the_episodes_on_record_count_from_the_first_day(self, tmp_path):
        tracker = ContentTracker("spacex", tmp_path)
        tracker.data["episodes"] = [
            {"date": "2026-12-22", "sections": {
                "deep_dive": "### Engineering Deep Dive\nHarbor piers rest on piles that reach bedrock. They last."}},
            {"date": "2026-12-23", "sections": {"deep_dive": f"### Engineering Deep Dive\n{OLD}"}}]
        assert tracker.get_recent_deep_dive_topics() == [
            "Cranes convert electrical energy into lifting work.", "Harbor piers rest on piles that reach bedrock."]

    def test_a_scene_set_for_the_listener_names_no_subject(self, tmp_path):
        tracker = ContentTracker("spacex", tmp_path)
        tracker.data["episodes"] = [{"date": "2026-12-23", "sections": {
            "explain_like_14": "### Explain\nImagine you and a friend are carrying a long table. You lift one end."}}]
        assert tracker.get_recent_deep_dive_topics() == []
