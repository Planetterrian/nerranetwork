"""Dec 28 2026: the closing analysis, written from pages that explain it.

Sixty essays closed the two flagships' episodes in the month to Dec 27: one was
built on an article the run had read, and fifteen of the month's thirty-seven
"Repetitive" findings quote one. ``engine/essay_writer.py`` finds the question
an episode leaves open, searches for the pages that explain it and writes the
essay with the lead writer's calls and checks (guarded in
``tests/test_lead_writer_2026_12_28.py``). These guards hold what is new: which
text is the essay, what counts as told, which pages are read, when the old
essay stays, and that the rest of the digest stays byte for byte.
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

#: (the page's words, the note, the essay's sentence).
TOLD = [
    ("The load hangs far outside the frame, so its weight tries to turn the whole crane about the rail nearest the water",
     "The load hangs well outside the crane's frame, so it tries to turn the crane about the waterside rail.",
     "A harbor crane carries its load far out over the water, and that weight tries to turn the entire machine about its front rail."),
    ("A load of 60 tons at a reach of 50 meters pulls as hard as 3,000 tons at one meter",
     "60 tons at a reach of 50 meters pull as hard as 3,000 tons at one meter.",
     "At a reach of 50 meters, 60 tons pull as hard as 3,000 tons would at one meter."),
    ("What holds the crane down is its own weight",
     "The crane's own weight is what keeps it down.",
     "The machine's own weight is what keeps it standing."),
    ("A typical crane weighs 1,400 tons, and most of that sits behind the waterside rail",
     "A typical crane weighs 1,400 tons, most of it behind the waterside rail.",
     "A typical one weighs 1,400 tons, and most of that stands behind the front rail."),
    ("Builders add a counterweight of concrete blocks at the landward end of the boom",
     "Builders put a counterweight of concrete blocks on the landward end of the boom.",
     "Its builders also hang concrete blocks on the landward end of the boom as a counterweight."),
    ("the forces holding the crane down must be 1.5 times the forces tipping it",
     "The forces that hold the crane down must be 1.5 times the forces that tip it.",
     "By the usual rule, whatever holds the crane down has to be 1.5 times whatever tips it."),
    ("Wind matters more than the load on a stormy day, because the boom is 60 meters above the quay",
     "On a stormy day wind matters more than the load, because the boom is 60 meters above the quay.",
     "On a stormy day the wind is a bigger danger than the load, because the boom stands 60 meters above the quay."),
    ("Cranes are therefore pinned to the quay with steel tie-downs when the wind passes 72 kilometers per hour",
     "Cranes are pinned to the quay with steel tie-downs once the wind passes 72 kilometers per hour.",
     "Once the wind passes 72 kilometers per hour, crews pin the crane to the quay with steel tie-downs."),
]


def _found():
    return [
        {"title": "How ship-to-shore cranes stay upright", "source_name": "Harbor Engineering",
         "url": "https://harbor.example/cranes", "published_date": "2021-03-02", "source_kind": "research",
         "description": "The page says that cranes are made of cheese.", "page": PAGE},
        {"title": "A page behind a wall", "source_name": "Closed", "url": "https://closed.example/a",
         "published_date": "", "source_kind": "research", "description": "Counterweights weigh 900 tons."},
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
            a["lead_text"] = a["full_text"] = a["page"]


def _run(digest=DIGEST, told=TOLD, question=QUESTION, found=None, check=None, prompts=None, recent=(), plan=None):
    asked = {"n": 0}

    def _research(prompt):
        asked["n"] += 1
        if prompts is not None:
            prompts.append(prompt)
        if asked["n"] == 1:
            return json.dumps({"candidates": [question], "question": question, "search": "harbor crane counterweight load"})
        return json.dumps({"other_story": [], "facts": [
            {"n": n, "kind": "detail", "source": 1, "quote": q, "note": note, "weight": 3}
            for n, (q, note, _s) in enumerate(told, 1)]})

    def _write(prompt):
        if prompts is not None:
            prompts.append(prompt)
        return json.dumps({
            "plan": plan if plan is not None else [
                {"asks": "what tips it", "notes": [1, 2]}, {"asks": "what holds it", "notes": [3, 4, 5]},
                {"asks": "how much is enough", "notes": [6, 7, 8]}],
            "story": [{"text": s, "facts": [n]} for n, (_q, _n, s) in enumerate(told, 1)]})

    return ew.rewrite_essay(
        digest, show_name="Orbit Daily", episode_date=DAY, articles=_listed(), tokens=StoryTokens(),
        research=_research, write=_write, check=check or (lambda _p: '{"wrong": []}'),
        search=lambda q, w: _found() if found is None else found, fetch_more=_read, recent=recent)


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
    def test_a_search_summary_is_never_a_pages_text(self):
        pages = ew.candidates(QUESTION, "harbor crane load", _listed(), _found(), StoryTokens())
        assert [p["url"] for p in pages] == ["https://harbor.example/cranes", "https://closed.example/a",
                                             "https://two.example/crane"]
        assert not any(p.get("description") for p in pages)

    def test_nothing_readable_leaves_the_old_essay(self):
        res = _run(found=[dict(a, page="") for a in _found()])
        assert not res.rewritten and res.digest == DIGEST and "characters that explain it" in res.reason


class TestTheRewrite:
    def test_the_essay_changes_and_nothing_else(self):
        res = _run()
        assert res.rewritten, (res.reason, res.draft and res.draft.dropped)
        before, after = DIGEST.split(OLD)
        assert res.digest.startswith(before) and res.digest.endswith(after)
        essay = res.digest[len(before):len(res.digest) - len(after)]
        assert essay.endswith("Source: https://harbor.example/cranes")
        assert essay.count("\n\n") == 1 and "cheese" not in essay

    def test_every_sentence_has_its_words_in_the_ledger(self):
        res = _run()
        assert len(res.entries) == len(TOLD)
        assert {e["source_url"] for e in res.entries} == {"https://harbor.example/cranes"}

    def test_too_few_facts_leave_the_old_essay(self):
        res = _run(told=TOLD[:5])
        assert not res.rewritten and res.digest == DIGEST and res.reason == "only 5 facts that explain it"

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
        res = _run(question="", found=pytest.fail)
        assert not res.rewritten and res.reason == "no question"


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
