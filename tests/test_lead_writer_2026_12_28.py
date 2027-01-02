"""Dec 28 2026: the lead story, written once more from all of its articles.

The depth review gave the digest call the day's lead from four outlets, and
the rehearsals still told it from one to three, one fact twice. The step in
``engine/lead_writer.py`` writes item 1 alone: one call takes notes from its
sources, a second tells the story from the notes, a third reads the story
beside the sources. These guards hold the part that makes it safe to publish:
what replaces the item is checked against the sources word by word, and
anything short of a better item leaves the digest untouched.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import lead_writer as lw  # noqa: E402
from engine.story_recurrence import annotation_for, live_annotation_for  # noqa: E402

DAY = dt.date(2026, 12, 24)

DIGEST = """# Orbit Daily

> **Harbor caps rover speeds in Norland at 80 miles per hour, a letter to Senator Ana Ruiz says.**

### Top News

1. **Harbor caps rover speeds in Norland**
   Harbor said it limits rovers in Norland to 80 miles per hour. The letter to Senator Ana Ruiz is dated December 22. Source: https://one.example/caps

2. **Pier 4 crane passes its load test**
   The crane lifted 410 tons on Wednesday. Source: https://two.example/crane

### Deep Dive: How a speed cap works

""" + "A rover reports its own speed to the network many times a second. " * 8 + "\n"

FIRST = (
    "Harbor confirmed on Wednesday that it caps rovers in Norland at 80 miles per hour to stop "
    "them being fitted to unapproved drones. The limit applies to the Harborshield units bought "
    "under a contract with the Coast Service. The admission came in a letter to Senator Ana Ruiz "
    "dated December 22, which her office published. The cap was introduced in February after "
    "Vostrian units were found on captured drones. Harbor said a unit above the limit loses its "
    "link within four seconds. Fleet managers at 1,200 depots can ask for an exemption in writing. "
    "Drivers in the north of the country had complained since the spring that their units went dark "
    "on open roads, and a mechanics' union in Ostby collected the reports in a shared table that "
    "ran to 600 lines by the autumn.")
SECOND = (
    "OSTBY (Wire) — Harbor said its speed restrictions in Norland are tied to drone use. The Coast "
    "Service contract covers 3,486 units and is worth $23 million. “We were never told about "
    "this,” said Mikael Dahl, Norland's defense minister. Pressed by reporters, Harbor's president "
    "Joan Teller said the network “was never meant to be a weapon.” Lawmakers from both parties "
    "asked the Coast Service's inspector general for a review on Tuesday. A hearing is planned for "
    "January 14. Harbor launched its first rover link in 2019. The company employs 9,000 people. "
    "Two rival makers told the committee they set no such limit, and a third declined to answer. "
    "The Coast Service said its own engineers had tested the limit on a closed track in October and "
    "found that it worked as the company described.")


def _articles():
    return [
        {"title": "Harbor caps rover speeds in Norland over drone use", "source_name": "One",
         "url": "https://one.example/caps", "published_date": "2026-12-24",
         "full_text": FIRST, "full_text_source": "page"},
        {"title": "Harbor says Norland rover speed caps are tied to drone use", "source_name": "Two",
         "url": "https://two.example/norland", "published_date": "2026-12-23",
         "full_text": SECOND, "full_text_source": "page"},
        {"title": "Pier 4 crane passes its load test", "source_name": "Two",
         "url": "https://two.example/crane", "published_date": "2026-12-24",
         "description": "The crane lifted 410 tons."},
    ]


FACTS = [
    (1, "event", 1, "caps rovers in Norland at 80 miles per hour to stop them being fitted to unapproved drones"),
    (2, "event", 1, "in a letter to Senator Ana Ruiz dated December 22, which her office published"),
    (3, "detail", 2, "The Coast Service contract covers 3,486 units and is worth $23 million"),
    (4, "background", 1, "introduced in February after Vostrian units were found on captured drones"),
    (5, "detail", 1, "a unit above the limit loses its link within four seconds"),
    (6, "reaction", 2, "We were never told about this,” said Mikael Dahl, Norland's defense minister"),
    (7, "next", 2, "A hearing is planned for January 14"),
]
STORY = [
    ("Harbor confirmed on Wednesday that it caps its rovers in Norland at 80 miles per hour, to keep "
     "them off unapproved drones.", [1]),
    ("The admission came in a December 22 letter to Senator Ana Ruiz, which her office published.", [2]),
    ("The units were bought under a $23 million Coast Service contract that covers 3,486 of them.", [3]),
    ("The cap dates from February, after Vostrian units turned up on captured drones.", [4]),
    ("Above the limit a unit loses its link within four seconds.", [5]),
    ("“We were never told about this,” said Mikael Dahl, Norland's defense minister.", [6]),
    ("A hearing is planned for January 14.", [7]),
]


def _answer(facts=FACTS, story=STORY, wrap="```json\n%s\n```"):
    """The two answers: the researcher's and the writer's."""
    return (
        wrap % json.dumps({"facts": [
            {"n": n, "kind": k, "source": s, "quote": q} for n, k, s, q in facts]}),
        wrap % json.dumps({"story": [{"text": t, "facts": f} for t, f in story]}))


def _story(arts):
    from engine.lead_story import LeadStory
    return LeadStory(seed=0, members=[0, 1], outlets=4, member_articles=arts[:2])


def _rewrite(answer=None, digest=DIGEST, arts=None, **kw):
    arts = arts if arts is not None else _articles()
    calls = []

    def _asker(which):
        def _call(prompt):
            calls.append(prompt)
            return (answer or _answer())[which]
        return _call

    res = lw.rewrite_lead(digest, show_name="Orbit Daily", episode_date=DAY, articles=arts,
                          story=kw.pop("story", _story(arts)), research=_asker(0), write=_asker(1), **kw)
    return res, calls


def _facts(facts=FACTS, notes=None):
    raw = [{"n": n, "kind": k, "source": s, "quote": q, "note": (notes or {}).get(n, "")}
           for n, k, s, q in facts]
    return lw.check_facts(raw, _sources(), headline="Harbor caps rover speeds in Norland",
                          episode_date=DAY)[0]


def _checked(*story, headline="Harbor caps rover speeds in Norland"):
    """The draft of ``(text, fact numbers)`` sentences."""
    return lw.check_story([{"text": t, "facts": f} for t, f in story], _facts(), _sources(),
                          headline=headline, hook="", episode_date=DAY)


def _sources():
    return lw.lead_sources(_articles()[:2])


# --- the new item ------------------------------------------------------------

class TestTheRewrite:
    def test_the_item_is_replaced_and_every_other_byte_stays(self):
        res, calls = _rewrite()
        assert res.rewritten, res.reason
        assert len(calls) == 2
        old, new = DIGEST.split("\n"), res.digest.split("\n")
        at = old.index("1. **Harbor caps rover speeds in Norland**")
        assert new[:at + 1] == old[:at + 1]
        tail = old[old.index("2. **Pier 4 crane passes its load test**") - 1:]
        assert new[-len(tail):] == tail
        body = "\n".join(new[at + 1: len(new) - len(tail)])
        for text, _ in STORY:
            assert text in body
        assert body.strip().split("\n")[-1].strip() == (
            "Source: https://one.example/caps, https://two.example/norland")

    def test_the_digest_still_parses_with_one_lead_item(self):
        res, _ = _rewrite()
        item = lw.find_lead_item(res.digest)
        assert item.headline == "Harbor caps rover speeds in Norland"
        assert item.urls == ["https://one.example/caps", "https://two.example/norland"]
        assert item.body == " ".join(t for t, _ in STORY)

    def test_every_sentence_leaves_a_ledger_entry_with_its_words(self):
        res, _ = _rewrite()
        spans = {e["episode_span"] for e in res.entries}
        assert spans == {t for t, _ in STORY}
        by_span = {e["episode_span"]: e for e in res.entries}
        assert by_span[STORY[2][0]]["source_url"] == "https://two.example/norland"
        assert by_span[STORY[2][0]]["supporting_quote"] == FACTS[2][3]
        assert len({e["id"] for e in res.entries}) == len(res.entries)

    def test_the_old_items_ledger_entries_leave_with_it(self):
        old = [
            {"id": "c1", "episode_span": "The letter to Senator Ana Ruiz is dated December 22."},
            {"id": "c2", "episode_span": "The crane lifted 410 tons on Wednesday."},
        ]
        res, _ = _rewrite()
        merged = lw.merge_ledger(old, res.old_text, res.new_text, res.entries)
        assert [c["id"] for c in merged if c["id"].startswith("c")] == ["c2"]
        assert len(merged) == 1 + len(res.entries)
        assert lw.merge_ledger(None, res.old_text, res.new_text, res.entries) == res.entries

    def test_the_readings_a_register_entry_needs(self):
        m = _rewrite()[0].metrics
        assert m["lead_writer_facts_after"] > m["lead_writer_facts_before"]
        assert m["lead_writer_outlets"] == 2 and m["lead_writer_sentences"] == len(STORY)


class TestTheOldItemStays:
    def _kept(self, res, why):
        assert not res.rewritten and res.digest == DIGEST and not res.entries
        assert why in res.reason

    def test_an_answer_that_is_not_json(self):
        facts, _story_json = _answer()
        res, calls = _rewrite((facts, "I could not write the story."))
        self._kept(res, "could not be read")
        assert len(calls) == 1 + lw.MAX_DRAFTS

    def test_a_researcher_who_found_nothing_ends_it(self):
        res, calls = _rewrite(("I could not find the facts.", _answer()[1]))
        self._kept(res, "only 0 facts found")
        assert len(calls) == 1

    def test_too_few_sentences_hold_up(self):
        self._kept(_rewrite(_answer(story=STORY[:3]))[0], "only 3 sentences")

    def test_the_hooks_figure_or_name_went_missing(self):
        res, _ = _rewrite(_answer(story=[STORY[i] for i in (0, 2, 3, 4, 5, 6)]))
        self._kept(res, "Ruiz")

    def test_a_promise_none_of_its_articles_holds_keeps_the_old_sentence(self):
        # Bench 7, Dec 16: the hook's 79 percent came from a post outside the lead's articles, and no
        # draft could tell it.
        old = "Tests on 214 roads showed 79 percent fewer lost links than with last year's rovers."
        digest = DIGEST.replace("Ana Ruiz says.**", "Ana Ruiz says, with 79 percent fewer lost links.**").replace(
            "is dated December 22. Source", f"is dated December 22. {old} Source")
        res, calls = _rewrite(digest=digest)
        assert res.rewritten and len(calls) == 2, "a second draft could not tell it either"
        assert res.draft.carried == [old] and res.new_text.count(old) == 1
        assert not res.new_text.startswith(old) and STORY[0][0] in res.new_text
        assert "https://one.example/caps" in res.digest
        entry = {"id": "c1", "claim": old, "episode_span": old, "source_url": "https://post.example/1"}
        assert entry in lw.merge_ledger([entry], res.old_text, res.new_text, res.entries)
        # What the articles do hold is the writer's to tell.
        res, _ = _rewrite(_answer(story=[STORY[i] for i in (0, 2, 3, 4, 5, 6)]), digest=digest)
        assert not res.rewritten and res.reason.endswith("Ruiz went missing")

    def test_fewer_facts_than_the_item_had(self):
        plain = [("Harbor caps the speed of rovers there.", [1]),
                 ("Senator Ana Ruiz has the letter at 80 miles per hour.", [2]),
                 ("Unapproved drones were the reason for the limit.", [1]),
                 ("Captured drones carried the units.", [4])]
        rich = DIGEST.replace(
            "The letter to Senator Ana Ruiz is dated December 22.",
            "The letter to Senator Ana Ruiz is dated December 22. The contract is worth $23 million. "
            "It covers 3,486 units. A hearing is set for January 14. The cap began in February 2026.")
        res, _ = _rewrite(_answer(story=plain), digest=rich)
        assert not res.rewritten and res.digest == rich
        assert "facts against the item's" in res.reason

    def test_fewer_and_fuller_sentences_are_not_fewer_facts(self):
        # Bench 4, Dec 14: eight sentences lost to nine that told less.
        src = _sources()[0]
        old = lw.LeadItem(0, 0, "1. **H**", "Harbor caps rovers", (
            "Harbor caps rovers at 80 miles per hour. The cap began in February. It covers 3,486 units. "
            "The contract is worth $23 million. A hearing is set for January 14."))
        told = ["Harbor caps rovers in Norland at 80 miles per hour under a $23 million contract for 3,486 units.",
                "The cap began in February after Vostrian units turned up on drones.",
                "Mikael Dahl and Ana Ruiz asked for a review by the Coast Service.",
                "A hearing is set for January 14."]

        def _of(texts):
            return lw.LeadDraft(sentences=[lw.LeadSentence(t, [lw.LeadFact(1, "event", src, "q")]) for t in texts])

        assert lw._verdict(_of(told), old, "") == ""
        assert "facts against the item's 5" in lw._verdict(
            _of(["Harbor caps rovers there.", *told[1:2], "They were on drones.", told[3]]), old, "")
        # The count takes a fact told twice for two, so one fewer is no worse.
        assert lw._verdict(_of([
            "Harbor caps rovers at 80 miles per hour.", "The cap began in February.",
            "It covers 3,486 units.", "The contract is worth $23 million.",
            "The limit takes a rover off its link."]), old, "") == ""

    def test_a_story_that_left_its_headline(self):
        # Bench, Nov 30: the item was one bank's upgrade; its articles told the merger.
        digest = DIGEST.replace("1. **Harbor caps rover speeds in Norland**",
                                "1. **Brokerage upgrades Harbor shares, lifts price target on depot sales**").replace(
            "Harbor said it limits rovers in Norland to 80 miles per hour. The letter",
            "Ostby Securities raised its price target for the shares from 40 to 55 crowns. The letter")
        res, _ = _rewrite(digest=digest)
        assert not res.rewritten and res.digest == digest
        assert res.reason == "it no longer tells its headline"

    def test_a_story_that_lost_three_sentences_in_ten(self):
        # Bench 16, Nov 28: eight of eighteen went, and the rest spoke of "that crossing" and "Phase 2".
        taken = [(x, [5]) for x in (
            "Fleet managers at 1,200 depots can ask for an exemption in writing, Harbor said on Wednesday.",
            "Two rival makers told the committee they set no such limit, and a third declined to answer.",
            "The Coast Service said its own engineers had tested the limit on a closed track in October.",
            "Drivers in the north of the country had complained since the spring that their units went dark.")]
        res, calls = _rewrite(_answer(story=STORY[:3] + taken[1:3] + STORY[3:]))
        assert res.rewritten and len(calls) == 3, "two of nine is a story with two sentences missing"
        res, calls = _rewrite(_answer(story=STORY[:3] + taken[1:] + STORY[3:]))
        self._kept(res, "it came apart, 3 of its 10 sentences were refused")
        assert res.new_text and len(calls) == 1 + lw.MAX_DRAFTS
        # Bench 21, Dec 16: three of twelve gone, and the ten that stood told the story whole.
        draft, old = _checked(*STORY), lw.LeadItem(0, 0, "", "Harbor caps rover speeds in Norland", "Old.")
        lost = ["One.", "Two.", "Three."]
        draft.dropped = [(text, "copied: 12 words") for text in lost]
        draft.written = [s.text for s in draft.sentences][:7] + lost
        assert lw._verdict(draft, old, "").startswith("it came apart")
        draft.written += ["Four.", "Five."]
        assert lw._verdict(draft, old, "") == ""

    def test_thin_reporting_makes_no_call(self):
        arts = _articles()
        arts[1].pop("full_text")
        arts[0]["full_text"] = FIRST[:400]
        res, calls = _rewrite(arts=arts)
        assert not calls
        self._kept(res, "characters of reporting")

    def test_a_digest_without_a_numbered_list(self):
        res, calls = _rewrite(digest="# Show\n\n### Lead\n\nA story in prose.\n")
        assert not calls and not res.rewritten and "no numbered lead item" in res.reason


class TestWhatIsRemoved:
    @pytest.mark.parametrize("text, why", [
        ("The limit cost Norland 40 percent of its patrols.", "figure"),
        ("Regulators in Portugal have opened a case.", "name"),
        ("Teller said Harbor was “sorry for the confusion.”", "quotation"),
        ("Teller said “we were never told about this.”", "quotation"),
        ("The letter reached the committee on December 19.", "day"),
        ("Earlier coverage put the limit elsewhere.", "about the coverage"),
        ("The reports do not give the number of drones.", "about the coverage"),
        ("Harbor caps rovers in Norland at 80 miles per hour.", "said already"),
        ("Observers everywhere fear quiet consequences beyond anything imagined.", "no source"),
    ])
    def test_a_sentence_no_source_supports(self, text, why):
        # Each names a fact that checks out, so only its own words can fail it.
        facts = [] if why == "no source" else [1]
        res, _ = _rewrite(_answer(story=STORY + [(text, facts)]))
        assert res.rewritten, res.reason
        assert text not in res.digest
        assert [r for t, r in res.draft.dropped if t == text][0].startswith(why)

    def test_a_fact_whose_words_are_in_no_source_supports_nothing(self):
        facts = FACTS + [(8, "detail", 2, "the fleet will be withdrawn by the end of the month")]
        res, calls = _rewrite(_answer(facts=facts))
        assert res.draft.unfounded == ["the fleet will be withdrawn by the end of the month"]
        assert 8 not in {f.n for f in res.draft.facts}
        assert "the fleet will be withdrawn" not in calls[1]

    def test_a_fact_filed_under_the_wrong_source_is_credited_to_the_right_one(self):
        facts = [(n, k, 1, q) for n, k, _s, q in FACTS]
        res, _ = _rewrite(_answer(facts=facts))
        by_span = {e["episode_span"]: e["source_url"] for e in res.entries}
        assert by_span[STORY[6][0]] == "https://two.example/norland"

    def test_what_was_found_and_not_told_is_kept_for_the_bench(self):
        res, _ = _rewrite(_answer(story=STORY[:6]))
        assert [f.n for f in res.draft.untold] == [7]


# --- the notes ----------------------------------------------------------------

class TestTheNotes:
    def test_a_note_that_holds_is_what_the_writer_reads(self):
        note = "link drops within four seconds once a unit goes over the limit"
        assert _facts(notes={5: note})[4].note == note

    @pytest.mark.parametrize("note", [
        "link drops within 14 seconds over the limit",           # a figure no source has
        "link drops within four seconds, says Marta Quill",      # a name no source has
        "unit “goes dark at once” over the limit",               # words nobody said
        "in force since December 19",                            # a day no source names
        "",
    ])
    def test_a_note_that_does_not_gives_way_to_the_quoted_words(self, note):
        assert _facts(notes={5: note})[4].note == FACTS[4][3]

    def test_the_quoted_words_carry_a_day_that_still_means_the_same(self):
        src = [lw.LeadSource(1, "One", "Harbor leak", "https://one.example/a",
                             "Harbor said yesterday that a unit had failed on the road to Ostby.",
                             dt.date(2026, 12, 23))]
        facts, _ = lw.check_facts(
            [{"n": 1, "kind": "event", "source": 1, "quote": "Harbor said yesterday that a unit had failed"}],
            src, episode_date=DAY)
        assert facts[0].note == "Harbor said on Tuesday that a unit had failed"

    def test_words_that_say_something_else_give_way_to_the_ones_that_say_it(self):
        # Bench 8, Dec 24: the lifted limit, quoted from the sentence after it.
        raw = [{"n": 1, "kind": "event", "source": 2, "quote": "The company employs 9,000 people",
                "note": "On Tuesday lawmakers from both parties asked the inspector general for a review."}]
        facts, _ = lw.check_facts(raw, _sources(), episode_date=DAY)
        assert facts[0].quote.startswith("Lawmakers from both parties asked")
        assert facts[0].note.startswith("On Tuesday lawmakers")
        # Nothing in the sources says it better: the words stay.
        raw[0].update(quote="was never meant to be a weapon",
                      note="Joan Teller said nobody had military use in mind.")
        facts, _ = lw.check_facts(raw, _sources(), episode_date=DAY)
        assert facts[0].quote == "was never meant to be a weapon"

    def test_a_weight_out_of_range_is_brought_into_it(self):
        raw = [{"n": i, "kind": "detail", "source": 1, "quote": FACTS[4][3], "weight": w}
               for i, w in enumerate((3, 9, 0, "x", None), 1)]
        facts, _ = lw.check_facts(raw, _sources(), episode_date=DAY)
        assert [f.weight for f in facts] == [3, 3, 2, 2, 2]


# --- the checks, one at a time ------------------------------------------------

class TestAFigureInTheWrongPlace:
    """Every number was in the sources; it belonged to something else."""

    def test_a_date_its_source_gives_for_another_event_is_removed(self):
        draft = _checked(("Harbor introduced the cap on January 14, after Vostrian units turned up "
                          "on captured drones.", [4]))
        assert not draft.sentences
        assert draft.dropped[0][1] == "out of place: January 14"

    def test_a_month_its_source_gives_for_another_event_is_removed(self):
        draft = _checked(("Joan Teller said in October that the network “was never meant to be a weapon.”", [6]))
        assert draft.dropped[0][1] == "out of place: October"

    def test_a_figure_beside_the_same_thing_brings_its_words_with_it(self):
        draft = _checked(("Fleet managers at 1,200 depots can write to Harbor for an exemption.", [1]))
        assert [f.quote for f in draft.sentences[0].facts][1:] == [
            "Fleet managers at 1,200 depots can ask for an exemption in writing."]


    def test_a_figure_a_note_counts_the_same_thing_by_is_in_place(self):
        # Bench 4, Dec 16: "the 27-country bloc" was refused beside a note that says it.
        src = _sources()

        def _stray(text, *notes):
            return lw.out_of_place(text, _facts()[:1], src, given="", episode_date=DAY, notes=notes)

        bloc = "The cap reaches a 1,200-depot network."
        assert _stray(bloc) == "1,200"
        assert _stray(bloc, "A strike lasted 1,200 hours.") == "1,200"
        assert _stray(bloc, "All 1,200 depots are in it.") == ""
        assert _stray("The cap comes after 600 days.", "A strike lasted 600 days.") == "600"


class TestTwoEventsInOne:
    """Dec 27, SpaceX: the ship caught on November 14 "had deployed 26
    satellites", which another ship did on September 28."""

    def test_two_days_told_as_one_are_refused(self):
        draft = _checked(("The letter to Senator Ana Ruiz, published by her office, came before a hearing.", [2, 7]))
        assert draft.dropped[0][1] == "two events: December 22 and January 14"
        assert "December 22 and January 14 as one event" in lw.editors_note(draft, "")

    @pytest.mark.parametrize("text, facts", [
        ("The letter to Senator Ana Ruiz is dated December 22, and a hearing follows.", [2, 7]),
        ("Her office published the letter to Senator Ana Ruiz.", [2]),
        ("The Coast Service contract covers 3,486 units, and a hearing is planned.", [3, 7]),
        # Bench 21, Dec 27: the year's milestones of one rocket, told as the year's.
        ("In 2026 the letter to Senator Ana Ruiz was published, and a hearing followed.", [2, 7]),
        ("Over the past two weeks the letter to Senator Ana Ruiz came out and a hearing was set.", [2, 7]),
    ])
    def test_a_day_or_a_span_that_is_named_or_a_note_without_one_joins_nothing(self, text, facts):
        assert _checked((text, facts)).sentences


class TestUnitsFromAfar:
    """Dec 18 and 26: "undocks at 4:50 pm IST", "cut the price by Rs 9 lakh"."""

    SOURCE = [lw.LeadSource(1, "Four", "Harbor cuts its price in Sorland", "https://four.example/a",
                            "Harbor cut the price of a rover by Rs 9 lakh in May, late in FY26. The sale "
                            "opened at 4:50 pm IST on Tuesday, December 22.", DAY)]

    def _checked(self, text):
        facts = [lw.LeadFact(1, "event", self.SOURCE[0],
                             "Harbor cut the price of a rover by Rs 9 lakh in May, late in FY26"),
                 lw.LeadFact(2, "detail", self.SOURCE[0], "The sale opened at 4:50 pm IST on Tuesday")]
        return lw.check_story([{"text": text, "facts": [1, 2]}], facts, self.SOURCE,
                              headline="", hook="", episode_date=DAY)

    @pytest.mark.parametrize("text, unit", [
        ("Harbor cut the price of a rover by Rs 9 lakh in May.", "lakh"),
        ("Harbor cut the price of a rover in May, late in FY26.", "FY26"),
        ("The sale opened at 4:50 pm IST on Tuesday.", "IST"),
    ])
    def test_they_go_back_to_the_writer(self, text, unit):
        draft = self._checked(text)
        assert draft.dropped == [(text, f"far unit: {unit}")]
        assert f"does not count or tell time in {unit}" in lw.editors_note(draft, "")

    def test_said_in_full_they_stand_and_a_wrong_sum_does_not(self):
        assert self._checked("Harbor cut the price of a rover by 900,000 rupees in May.").sentences
        wrong = self._checked("Harbor cut the price of a rover by 90,000 rupees in May.")
        assert wrong.dropped[0][1] == "figure: 90,000"


class TestFigures:
    KNOWN = lw.figures(
        "SpaceX won $2.29bn in May. It launched 24 satellites after twenty-two hours; the drop was "
        "10.4%. Liftoff came at 6:18 a.m. EST. About 3,486 terminals. The sixteenth flight.")

    @pytest.mark.parametrize("sentence", [
        "The contract is worth $2.29 billion.", "It is a $2.3 billion contract.",
        "Shares fell more than 10 percent.", "It carried two dozen satellites.",
        "It launched at 6:18 a.m. Eastern.", "It covers about 3,500 terminals.",
        "It was the 16th flight.", "Three people watched.", "It took 22 hours in 2026.",
        "It happens on January 14.",
    ])
    def test_supported(self, sentence):
        assert lw.unsupported_figures(sentence, self.KNOWN, [2025, 2026, 2027]) == []

    @pytest.mark.parametrize("sentence", [
        "It launched at 7:18 a.m. Eastern.", "It covers 3,500 terminals.", "It was the 17th flight.",
        "It cost $3 billion.", "Twenty-five people watched.", "It took 22 hours in 2019.",
        "It cost $2.29 million more than 24 trillion.",
    ])
    def test_not_supported(self, sentence):
        assert lw.unsupported_figures(sentence, self.KNOWN, [2025, 2026, 2027])

    @pytest.mark.parametrize("said, value", [
        ("two point two nine billion", 2.29e9), ("twenty twenty-seven", 2027), ("nineteen ninety", 1990),
        ("twenty sixteen", 2016), ("six hundred ninety", 690), ("eight and a half", 8.5),
    ])
    def test_a_figure_in_words(self, said, value):
        # Bench 4, Dec 16: a contract written out was a figure no article gives.
        assert [f.value for f in lw.figures(f"It is {said} dollars.")] == [value]


class TestNames:
    SOURCE = (
        "British lawmakers asked the FCC for a review. Sen. Ana Ruiz said the Air Force knew. "
        "Starship flew from Cape Canaveral. Booster B1088 flew its 21st mission. The National "
        "Highway Traffic Safety Administration opened a probe. Ukrainian units were cut off.")

    @pytest.mark.parametrize("sentence", [
        "The case began in Britain.", "Senator Ana Ruiz asked first.",
        "The Federal Communications Commission has the request.", "A probe by NHTSA is open.",
        "Booster B1088 is the oldest.", "Units in Ukraine lost their link on Tuesday.",
        "The U.S. Air Force knew.", "Lawmakers asked for a review.",
        "Besides Starship nothing flew.", "Who asked first is not known.", "Beyond Britain nobody asked.",
        # Bench 9: the sentence on what a rule still has to settle, the item's
        # most interesting, was "out of place: Should".
        "Should foreign cells count, nobody knows.", "Having asked, they left.", "Rival rockets waited.",
        "Citing cost, lawmakers asked.", "Former crews flew it.",
    ])
    def test_known(self, sentence):
        assert lw.unsupported_names(sentence, self.SOURCE) == []

    def test_a_two_letter_short_form_written_out(self):
        # Bench 9, Dec 16: "European Union member states voted" was refused
        # over "Union", and the story opened on "that EU approval".
        source = "EU member states backed the system. The U.K. abstained and the UN took no view."
        for sentence in ("European Union member states backed it.", "It was backed by the European Union.",
                         "The United Kingdom abstained.", "The United Nations took no view."):
            assert lw.unsupported_names(sentence, source) == [], sentence
        assert lw.unsupported_names("The United Nations took no view.", "The panel took no view.") == ["Nations"]

    def test_a_name_with_an_ampersand(self):
        """Four good openings on the bench were refused for "PG&E"."""
        assert lw.unsupported_names("On Monday PG&E sent limits.", "PG&E sends each site its limits.") == []
        assert lw.unsupported_names("On Monday PG&E sent limits.", "A utility sent limits.") == ["PG&E"]

    def test_the_first_name_every_article_leaves_out(self):
        """A missed story was left out for "Elon": its article said "Musk"."""
        assert lw.unsupported_names("On Monday Elon Musk compared the two.", "Musk compares the two.") == []
        assert lw.unsupported_names("On Monday Elon Musk compared the two.", "A rival compares the two.")

    @pytest.mark.parametrize("sentence, name", [
        ("It flew from Starbase.", "Starbase"), ("Booster B1087 is the oldest.", "B1087"),
        ("Senator Mark Warner asked first.", "Mark"), ("The request went to the FAA.", "FAA"),
        ("In Portugal nobody knew.", "Portugal"),
    ])
    def test_unknown(self, sentence, name):
        assert name in lw.unsupported_names(sentence, self.SOURCE)


class TestQuotations:
    @pytest.mark.parametrize("sentence, verdict", [
        ("Teller said the network “was never meant to be a weapon.”", ""),
        ("Harbor's president, Joan Teller, said the network “was never meant to be a weapon.”", ""),
        ("“We were never told about this,” Dahl said.", ""),
        ("Dahl said the network “was never meant to be a weapon.”", "speaker"),
        ("Ruiz said “we were never told about this.”", "speaker"),
        ("Teller said the network “was never supposed to be a weapon.”", "misquoted"),
        ("Harbor calls the units a “weapon.”", ""),
        # Bench 5, Dec 7: what she spoke about was read as the speaker, and the story lost its news.
        ("She said Harbor is fine for depots, but the network “was never meant to be a weapon.”", ""),
        ("“Was never meant to be a weapon,” said Dahl.", "speaker"),
    ])
    def test_the_words_and_the_speaker(self, sentence, verdict):
        assert lw.bad_quotation(sentence, _sources(), "Joan Teller took questions.") == verdict


    def test_a_speaker_named_after_the_quotation_with_a_title(self):
        # Bench, Dec 8: the story's best quote was removed as misattributed.
        text = ("The talks ended on Monday. “Agreeing on a price was always going to be hard,” Ivan "
                "Feld, Tidewater Partners' chief investment officer, said. Shares fell.")
        src = [lw.LeadSource(1, "One", "Talks end", "https://one.example/a", text, DAY)]
        assert lw.bad_quotation("“Agreeing on a price was always going to be hard,” said Ivan Feld "
                                "of Tidewater Partners.", src) == ""
        assert lw.bad_quotation("“Agreeing on a price was always going to be hard,” said Joan "
                                "Teller.", src) == "speaker"


    SPACE = [lw.LeadSource(
        1, "Space", "SpaceX recovers a whole rocket", "https://space.example/a",
        "Elon Musk was jubilant. “Today marks the first time in history that an orbital rocket has "
        "been recovered in its entirety!!” he wrote in a post on X. NASA Administrator Jared Isaacman "
        "hailed the catch in a post: “An extraordinary threshold crossed in space exploration.” "
        "“That team delivered unprecedented speed. We went from a request for a proposal to the first "
        "launch in six months,” said Dr. Erich Hernandez-Baquero, an assistant secretary.",
        dt.date(2026, 12, 22))]
    MUSK = "“Today marks the first time in history that an orbital rocket has been recovered,” he wrote."

    @pytest.mark.parametrize("sentence, before, verdict", [
        # Bench, Dec 23: "he" was the woman quoted a sentence earlier.
        (MUSK, "Kate Tice called the catch perfect.", "no speaker"),
        (MUSK, "Elon Musk watched from the control room.", ""),
        ("“An extraordinary threshold crossed in space exploration,” wrote Elon Musk.", "", "speaker"),
        ("“An extraordinary threshold crossed in space exploration,” wrote Administrator Jared Isaacman.", "", ""),
        # The attribution follows the second sentence of what was said, after a "Dr."
        ("“That team delivered unprecedented speed,” said Erich Hernandez-Baquero.", "", ""),
        ("“That team delivered unprecedented speed,” said Jared Isaacman.", "", "speaker"),
    ])
    def test_who_said_it_is_read_from_both_sides_of_the_marks(self, sentence, before, verdict):
        assert lw.bad_quotation(sentence, self.SPACE, before) == verdict

    def test_speech_that_lost_its_marks_gets_them_back(self):
        # Bench, Dec 14 and Dec 24: a senator's sentence ran on as our own.
        bare = ("We went from a request for a proposal to the first launch in six months, said Erich "
                "Hernandez-Baquero.")
        assert lw.mark_quotations(bare, self.SPACE) == (
            "“We went from a request for a proposal to the first launch in six months,” said Erich "
            "Hernandez-Baquero.")
        for ours in ("The rocket was recovered in its entirety for the first time.",
                     # Bench 3, Dec 7: reported speech got marks round half a clause.
                     "Musk said Tuesday marks the first time in history that an orbital rocket has been recovered.",
                     "Isaacman called it “an extraordinary threshold crossed in space exploration.”"):
            assert lw.mark_quotations(ours, self.SPACE) == ours

    def test_marks_round_words_no_one_said_come_off(self):
        # Bench 3, Dec 21: the paper's own summary became a quotation of Musk's.
        assert lw.unmark("Elon Musk was “jubilant” and Isaacman saw “an extraordinary threshold crossed.”",
                         self.SPACE) == (
            "Elon Musk was jubilant and Isaacman saw “an extraordinary threshold crossed.”")
        single = [lw.LeadSource(1, "Paper", "Delay", "https://p.example/a",
                                "Musk said it was 'prudent to push the date,' and SpaceX's crew agreed.")]
        for text in ("Musk said it was “prudent to push the date.”", "Teller said “we never saw it.”"):
            assert lw.unmark(text, single) == text

    def test_a_comma_the_writer_left_out_is_no_misquotation(self):
        said = [lw.LeadSource(1, "Wire", "Vote", "https://w.example/a",
                              "“In the end, support from shareholders is needed,” Musk said.")]
        assert lw.bad_quotation("Musk said “in the end support from shareholders is needed.”", said) == ""
        assert lw.bad_quotation("Musk said “in the end support from regulators is needed.”", said) == "misquoted"

    def test_a_he_said_in_the_source_names_no_one(self):
        # Bench 4, Nov 30: Musk's own words were refused because "He said" introduced them.
        said = [lw.LeadSource(1, "Wire", "Vote", "https://w.example/a",
                              "Joan Teller took questions in October. He said, “In the end, support from "
                              "shareholders is needed.”")]
        assert lw.bad_quotation("Teller said “in the end, support from shareholders is needed.”", said) == ""

    def test_marks_round_a_notes_own_words_come_off_and_an_introduced_quotation_keeps_them(self):
        src = [lw.LeadSource(1, "Paper", "Recovery", "https://p.example/a",
                             "Full recovery of the rocket came on Tuesday.")]
        note = ["The catch was a hard thing to repeat."]
        assert lw.unmark("Teller praised “Full recovery of the rocket” and “a hard thing to repeat.”", src, note) == (
            "Teller praised full recovery of the rocket and a hard thing to repeat.")
        said = "Harbor confirmed, “Full recovery of the rocket,” at noon."
        assert lw.unmark(said, src) == said

    def test_a_post_is_its_authors_words(self):
        post = [lw.LeadSource(1, "SpaceX (X)", "SpaceX on X", "https://x.com/spacex/status/1",
                              "This evening we had a small fire at the test site that was unrelated to the vehicle.",
                              post=True)]
        assert lw.bad_quotation("SpaceX said “we had a small fire at the test site.”", post) == ""
        assert lw.bad_quotation("Elon Musk said “we had a small fire at the test site.”", post) == "speaker"

    def test_someones_words_told_as_ours_are_refused(self):
        draft = _checked(("We went to the committee because the units had failed.", [6]))
        assert draft.dropped[0][1] == "someone else's words"


class TestTheYear:
    @pytest.mark.parametrize("text, out", [
        ("Harbor confirmed it on Tuesday, December 22, 2026.", "Harbor confirmed it on Tuesday, December 22."),
        ("On December 5, 2026, Harbor won it.", "On December 5, Harbor won it."),
        ("The vote on 15 December 2026 passed.", "The vote on 15 December passed."),
        ("Harbor won the contract in May 2026.", "Harbor won the contract in May."),
        ("The hearing is due in January 2027.", "The hearing is due in January."),
        # Its comma goes with it (Dec 22: "is targeting January 19, for Starliner-1").
        ("Harbor aims at January 19, 2027, for the hearing.", "Harbor aims at January 19 for the hearing."),
        ("It left on Friday, December 25, 2026, from Westhaven.", "It left on Friday, December 25, from Westhaven."),
        ("It sold in May 2026, but not since.", "It sold in May, but not since."),
        # Dec 26: heard as January 2028.
        ("It holds from January 30, 2027 for new cars and September 1, 2028 for old ones.",
         "It holds from January 30, 2027 for new cars and September 1, 2028 for old ones."),
        ("Signed on December 5, 2026, it runs to May 2029.", "Signed on December 5, it runs to May 2029."),
        # A year a listener would need.
        ("The network began in May 2024.", "The network began in May 2024."),
        ("It was denied in January 2026.", "It was denied in January 2026."),
        ("Delivery is due in September 2027.", "Delivery is due in September 2027."),
        ("Teller said “we knew in May 2026.”", "Teller said “we knew in May 2026.”"),
    ])
    def test_it_is_said_only_where_it_is_news(self, text, out):
        assert lw.drop_year(text, DAY) == out


class TestHouseCapitals:
    def test_a_spoken_abbreviation_is_not_a_name(self):
        # Item bench 5, Dec 21: a British outlet's "Nasa" went on through the notes.
        assert lw.house_capitals("Nasa and Esa told Nato that Nasa’s crew, Nasal spray aside, is well.") == (
            "NASA and ESA told NATO that NASA’s crew, Nasal spray aside, is well.")


class TestMonthFirst:
    """Item bench 9: three items took a British outlet's "On 14 November" over."""

    @pytest.mark.parametrize("text, out", [
        ("On 14 November the ship came back.", "On November 14 the ship came back."),
        ("Teller said Thursday, 24 December, that it might.", "Teller said Thursday, December 24, that it might."),
        ("It ran until the 5th of May 2025.", "It ran until May 5, 2025."),
        # A count, a range and a quotation are no such date.
        ("Harbor flew 14 November missions.", "Harbor flew 14 November missions."),
        ("It is open from 3 to 14 November.", "It is open from 3 to 14 November."),
        ("Teller wrote “I saw it on 15 November.”", "Teller wrote “I saw it on 15 November.”"),
    ])
    def test_a_date_is_said_month_first(self, text, out):
        assert lw.month_first(text) == out


class TestANameInTheWrongPlace:
    """Bench 3, Dec 21: a launch abandoned in Texas was told at Florida's Pad 39A,
    which the articles name for something else."""

    SPACE = [lw.LeadSource(
        1, "Space", "SpaceX calls off Starship launch", "https://space.example/a",
        "SpaceX called off the launch of Starship on Sunday because of a propellant leak at the pad. "
        "Crews at Starbase drained the rocket. The company has also begun tests at Pad 39A in Florida. "
        "A second attempt at Starbase, on the coast of Texas, is planned for Monday.",
        dt.date(2026, 12, 20))]
    FACTS = [lw.LeadFact(1, "event", SPACE[0], "SpaceX called off the launch of Starship on Sunday "
                         "because of a propellant leak at the pad", "SpaceX called off the launch on Sunday")]

    def test_a_place_from_another_sentence_is_out_of_place(self):
        assert lw.stray_names("SpaceX called off its Starship launch at Florida's Pad 39A after a propellant leak.",
                              self.FACTS, list(self.FACTS), self.SPACE, given="") == ["Florida"]

    def test_a_place_beside_the_fact_is_fine(self):
        support = list(self.FACTS)
        assert lw.stray_names("SpaceX called off its Starship launch at Starbase after a leak.",
                              self.FACTS, support, self.SPACE, given="") == []
        assert len(support) == 1

    def test_a_sentence_about_the_same_event_vouches_and_joins_the_support(self):
        support = list(self.FACTS)
        assert lw.stray_names("A second attempt is planned for Monday on the coast of Texas.",
                              self.FACTS, support, self.SPACE, given="") == []
        assert support[-1].quote.startswith("A second attempt at Starbase")


class TestALengthOfTime:
    """It belongs to the event its source counts it from."""

    SPACE = [lw.LeadSource(
        1, "Space", "SpaceX launches", "https://space.example/a",
        "Approximately 2.5 minutes after liftoff, the first stage separated from the upper stage. The "
        "booster landed on the droneship in the Pacific Ocean about six minutes later. The ship was "
        "caught 22½ hours after it lifted off.", dt.date(2026, 12, 5))]

    @pytest.mark.parametrize("sentence", [
        "The first stage separated 2.5 minutes after liftoff.",
        "The booster landed about six minutes after separation.",
        "The ship was caught 22 hours after launch.",
        "The booster landed on the droneship in the Pacific Ocean.",
        "The first stage separated about 2.5 minutes after leaving the pad.",
        "The ship was caught 22 hours after it left the pad and will fly again.",
    ])
    def test_counted_as_the_source_counts_it(self, sentence):
        assert lw.uncount(sentence, self.SPACE) == (sentence, "")

    def test_counted_from_something_else_it_goes(self):
        # Two benches, Dec 6: the landing came eight and a half minutes after liftoff.
        assert lw.uncount("The booster landed on the droneship in the Pacific Ocean six minutes after liftoff.",
                          self.SPACE) == (
            "The booster landed on the droneship in the Pacific Ocean.", "six minutes after liftoff")
        assert lw.uncount("About six minutes after liftoff, the booster landed on the droneship.",
                          self.SPACE)[0] == "The booster landed on the droneship."
        # Bench 6: the words after it were read as part of the event.
        assert lw.uncount("Roughly six minutes after liftoff the booster touched down in the Pacific Ocean.",
                          self.SPACE)[0] == "The booster touched down in the Pacific Ocean."
        assert lw.uncount("The booster came down six minutes after liftoff on the droneship.",
                          self.SPACE)[0] == "", "a sentence cut in the middle is not one"
        assert lw.uncount("The booster can come down as early as six minutes after liftoff, and stays there.",
                          self.SPACE)[0] == ""
        assert lw.uncount("The booster can come down on the droneship as early as six minutes after liftoff.",
                          self.SPACE)[0] == "The booster can come down on the droneship."

    def test_a_range_goes_whole_and_takes_its_preposition_along(self):
        # Essay bench 4, Dec 20: "glows for 5 to 12 minutes before it fades" came back as "for 5 to."
        sky = [lw.LeadSource(1, "Sky", "A spiral", "https://sky.example/a",
                             "The cloud can hang there from 5 to 12 minutes after the burn ends.", DAY)]
        assert lw.uncount("The bright spiral hangs in the evening sky for 5 to 12 minutes before it fades.", sky) == (
            "The bright spiral hangs in the evening sky.", "5 to 12 minutes before it fades")
        assert lw.uncount("The bright spiral hangs in the evening sky for about 5-12 minutes before sunrise.", sky)[
            0] == "The bright spiral hangs in the evening sky."
        assert lw.uncount("The booster landed on the droneship in the Pacific Ocean within six minutes after liftoff.",
                          self.SPACE)[0] == "The booster landed on the droneship in the Pacific Ocean."

    def test_ahead_is_before_what_the_sentence_is_about(self):
        # Bench, Dec 26: "Warmup can start as far as, stays on 20 minutes past that time".
        semi = [lw.LeadSource(1, "Five", "An update for the truck", "https://five.example/a",
                              "Schedules can be set up to 36 hours ahead.", DAY)]
        said = "Warmup can start as far as 36 hours before departure, and stays on for a while."
        assert lw.uncount(said, semi) == (said, "")


class TestAnotherOutletsWords:
    def test_its_phrasing_counts_and_names_and_figures_do_not(self):
        s = _sources()
        assert lw.copied_run("Fleet managers at 1,200 depots can ask for an exemption in writing.", s) == 10
        assert lw.copied_run("The letter to Senator Ana Ruiz is dated December 22.", s) <= 3
        assert lw.copied_run("Dahl said “we were never told about this” and left.", s) <= 2

    def test_a_sentence_that_takes_it_over_is_removed(self):
        lifted = ("Drivers in the north of the country had complained since the spring that their units "
                  "went dark on open roads.")
        draft = _checked((lifted, [5]))
        assert draft.dropped[0][1].startswith("copied: ")


    def test_a_fact_in_the_writers_own_words_is_not_refused_for_them(self):
        # Bench 4: three plain retellings went as wording no source uses.
        told = "Harbor slowed its Norland rovers so that nobody could bolt them onto flying bombs."
        assert _checked((told, [1])).sentences
        assert _checked((told, [7])).dropped[0][1] == "wording no source uses"
        assert _checked(("Norland machines travel no quicker than 80.", [1])).sentences


class TestOneSentenceEach:
    def test_two_that_a_semicolon_joins_are_two(self):
        # Bench 9, Dec 23: 37 words in one breath.
        draft = _checked(
            ("The Coast Service contract covers 3,486 units; the cap dates from February, after Vostrian "
             "units turned up on captured drones.", [3, 4]))
        assert [s.text for s in draft.sentences] == [
            "The Coast Service contract covers 3,486 units.",
            "The cap dates from February, after Vostrian units turned up on captured drones."]
        assert all([f.n for f in s.facts] == [3, 4] for s in draft.sentences)

    @pytest.mark.parametrize("text", [
        "Harbor makes three things: rovers for the coast; links; and a table of faults.",
        "“We were never told about this; nobody was asked,” said Mikael Dahl.",
        "The cap dates from February.",
    ])
    def test_a_list_and_a_quotation_stay_whole(self, text):
        assert [e["text"] for e in lw._one_each([{"text": text, "facts": [1]}])] == [text]

    @pytest.mark.parametrize("printed, said", [
        ("A $40 million US grant for an $8 billion US lab.", "A $40 million grant for an $8 billion lab."),
        ("It started at $84,990 USD, or US$ 80,000.", "It started at $84,990, or $80,000."),
        ("A $2 billion US Air Force contract.", "A $2 billion US Air Force contract."),
        ("“It cost $40 million US,” said Dahl.", "“It cost $40 million US,” said Dahl."),
        ("It has a ~130-mile range and cost ~$5,000.", "It has a roughly 130-mile range and cost about $5,000."),
        ("An ~80-mile trip.", "A roughly 80-mile trip."),
        # Dec 18 and 19: the shape such a measure has before a noun, and no noun.
        ("The programme is costed at 15.6-billion-euro and grows.", "The programme is costed at 15.6 billion euros and grows."),
        ("It is roughly 2-million-square-foot.", "It is roughly 2 million square feet."),
        ("A 2-million-square-foot plant on a 40-acre site.", "A 2-million-square-foot plant on a 40-acre site."),
    ])
    def test_a_sum_is_in_dollars_once(self, printed, said):
        # Dec 19: "a $40 million US grant", from a Canadian outlet.
        assert [e["text"] for e in lw._one_each([{"text": printed, "facts": [1]}])] == [said]


class TestSaidAlready:
    KEPT = ["Before it can test without a safety driver, a company must drive 50,000 miles with one on board.",
            "Ship 45 reached the stand on December 13 and began its tank tests a day later."]

    def test_the_same_amount_in_other_words(self):
        assert lw.restates("A company needs a minimum of 50,000 miles of testing with a driver before "
                           "it applies for the permit.", self.KEPT)

    @pytest.mark.parametrize("sentence", [
        # The number of a ship is its name.
        "Ship 45 would then fly the rocket's next mission from the stand to orbit, if the tank holds.",
        # The same amount, and something new about it.
        "Only Nuro and Zoox have driven the 50,000 miles with a safety driver on board.",
    ])
    def test_a_name_with_a_number_and_a_new_name_are_not_repeats(self, sentence):
        assert not lw.restates(sentence, self.KEPT)

    def test_one_moment_on_two_clocks_is_one_fact(self):
        first = "The rocket launched from Vandenberg on Saturday at 1:00 p.m. with the office's satellites."
        assert lw.restates("The rocket launched with the office's satellites at 4 p.m. Eastern.", [first])
        assert not lw.restates("The rocket launched with the office's satellites at 4:20 p.m.", [first])

    @pytest.mark.parametrize("printed", ["6:20 a.m.", "6.20 a.m.", "6.20 in the morning", "6:20"])
    def test_a_clock_time_is_one_time_however_it_is_printed(self, printed):
        known = lw.known_figures(f"The rocket lifted off at {printed} from the coast.")
        assert not lw.unsupported_figures("The rocket lifted off at 6:20 a.m. from the coast.", known)
        assert lw.unsupported_figures("The rocket lifted off at 6:25 a.m. from the coast.", known)

    def test_a_fact_of_its_own_is_held_only_against_what_it_repeats(self):
        # Bench 3, Dec 24: that the limit was lifted went as said already.
        kept = ["SpaceX set a default 80 mph speed limit on all Starlink lines in Ukraine.",
                "The limit stayed on in the Russian-controlled territory."]
        lifted = "SpaceX lifted the 80 mph limit on lines in Ukrainian territory."
        assert lw.restates(lifted, kept)
        assert not lw.restates(lifted, kept, own_fact=True)
        assert lw.restates("SpaceX set the default speed limit of 80 mph on Starlink lines.", kept, own_fact=True)

    def test_one_contract_under_two_dates_is_one_contract(self):
        # Bench 3, Dec 14: two outlets dated it May and June, and it was told twice.
        kept = ["In May SpaceX was awarded a $4.16 billion contract to build the tracking satellites."]
        assert lw.restates("Orbit News said that in June SpaceX received a $4.16 billion contract to deploy "
                           "the tracking network by 2028.", kept, own_fact=True)
        assert not lw.restates("A $1.6 billion order in July covers 18 launches.", kept)

    def test_a_first_is_a_fact(self):
        # Bench, Dec 23: "the first time both were caught" went as a repeat.
        told = "SpaceX recovered both stages of its Starship rocket on Tuesday."
        assert not lw.restates("SpaceX recovered both stages of its Starship rocket for the first time.", [told])
        assert lw.restates("SpaceX recovered both stages of the rocket with its first stage.", [told])

    def test_a_sentence_that_leans_on_one_that_is_not_there(self):
        draft = _checked(("This complicated the talks between Harbor and the Coast Service.", [1]))
        assert draft.dropped[0][1] == "points back"
        # Bench 7, Dec 7: "those terms" stayed when the sentence with the terms went.
        gone = ("The limit cost Norland 40 percent of its patrols, said Joan Teller.", [5])
        draft = _checked(gone, ("She spoke in Norland after lawmakers asked for a review.", [6]),
                         ("She also named a hearing planned for January 14.", [7]), STORY[0])
        assert [why for _, why in draft.dropped[1:]] == ["leans on what went"] * 2
        assert draft.text == STORY[0][0]
        assert lw.leans_on("Ukraine violated those terms in October.",
                           "Starlink's commercial terms rule out weapons.", ["Starlink is a network."])
        assert not lw.leans_on("Ukraine violated those terms in October.",
                               "The commercial terms rule out weapons.", ["Its terms rule out weapons."])
        assert not lw.leans_on("He also asked for a review.", "He said the network was safe.")
        assert not lw.leans_on("Harbor said that units go dark.", "Drivers complained in the spring.")
        # Bench 9, Dec 16: the first sentence left standing.
        # Dec 18: the ceiling took the sentence with the drawings out.
        assert lw.leans_on("Those drawings also show a test stand.",
                           "New site drawings call the first pad 16A.", ["Harbor set a launch mount."])
        assert lw.leans_on("Harbor is the first maker to win that EU approval.",
                           "The EU gave its approval to hands-free driving on any road.")


class TestTheCeiling:
    def test_what_the_researcher_weighed_least_goes_first(self):
        src = _sources()[0]
        filler = " ".join(["word"] * 60)
        weights = [3, 2, 1, 3, 2]
        draft = lw.LeadDraft(sentences=[
            lw.LeadSentence(f"Sentence {i} {filler}.", [lw.LeadFact(i, "detail", src, "q", weight=w)])
            for i, w in enumerate(weights, 1)])
        lw.trim(draft)
        assert [s.facts[0].weight for s in draft.sentences] == [3, 2, 3, 2]

    def test_a_few_words_over_cost_no_fact(self):
        # Bench 8: eighteen words over took the $4.16 billion contract out.
        src = _sources()[0]
        filler = " ".join(["word"] * 53)
        draft = lw.LeadDraft(sentences=[
            lw.LeadSentence(f"Sentence {i} {filler}.", [lw.LeadFact(i, "detail", src, "q")])
            for i in range(1, 6)])
        assert lw.MAX_WORDS < len(draft.text.split()) < lw.WORDS_SLACK * lw.MAX_WORDS
        lw.trim(draft)
        assert len(draft.sentences) == 5 and not draft.dropped

    @staticmethod
    def _told(words, *sentences):
        src = _sources()[0]
        return lw.LeadDraft(sentences=[
            lw.LeadSentence(f"{name} {' '.join(['word'] * words)}.", [
                lw.LeadFact(n, "detail", src, f"q{n}", weight=w) for n, w in told])
            for name, *told in sentences])

    def test_two_facts_weigh_more_than_one(self):
        rest = [(f"Heart{n}", (n, 3)) for n in range(10, 16)]
        draft = self._told(30, ("Opening", (1, 3)), ("Contract", (2, 2), (3, 2)), ("Speech", (4, 2)),
                           *rest, ("Next", (6, 2), (7, 1)))
        lw.trim(draft)
        assert [why for _t, why in draft.dropped] == ["over the ceiling"]
        assert draft.dropped[0][0].startswith("Speech")

    def test_three_facts_in_fifty_words_are_heard_as_one(self):
        # Bench 9: a sentence of fifty words with three minor facts stayed,
        # and three that told one good fact each went.
        packed = self._told(lw.LONG_SENTENCE + 10, ("Packed", (1, 2), (2, 2), (3, 1)))
        plain = self._told(20, ("One", (1, 2)), ("Two", (2, 2)))
        assert lw._told_weight(packed) == 2 < lw._told_weight(plain) == 4
        assert lw._weight(packed.sentences[0])[:2] == (False, 2)

    def test_a_sentence_the_next_one_leans_on_stays(self):
        src = _sources()[0]
        filler = " ".join(["word"] * 60)
        told = [("Harbor caps rovers.", 3), ("Teller runs Harbor.", 1), ("She called it safe.", 3),
                ("Dahl asked for a review.", 2), ("A hearing is planned.", 3)]
        draft = lw.LeadDraft(sentences=[
            lw.LeadSentence(f"{t} {filler}.", [lw.LeadFact(i, "detail", src, "q", weight=w)])
            for i, (t, w) in enumerate(told)])
        lw.trim(draft)
        assert [s.text.split(" word")[0] for s in draft.sentences] == [t for t, _ in told if "Dahl" not in t]

    def test_the_least_specific_detail_goes_and_the_ending_stays(self):
        src = _sources()[0]

        def _s(text, kind):
            return lw.LeadSentence(text, [lw.LeadFact(1, kind, src, "q")])

        plain = "The company has long said that it wants people to be able to use the thing it makes in many places"
        draft = lw.LeadDraft(sentences=[
            _s("Harbor capped its rovers on Wednesday.", "event"),
            *[_s(f"{plain}, as {w} said.", "background") for w in "abcdefghijkl"],
            _s("The cap is 80 miles per hour across Norland and Ostby.", "detail"),
            _s("A hearing follows on January 14.", "next")])
        lw.trim(draft)
        kept = [s.text for s in draft.sentences]
        assert sum(len(t.split()) for t in kept) <= lw.WORDS_SLACK * lw.MAX_WORDS
        assert len(kept) <= lw.MAX_SENTENCES
        assert kept[0].startswith("Harbor capped") and kept[-1].startswith("A hearing follows")
        assert "The cap is 80 miles per hour across Norland and Ostby." in kept
        assert {why for _t, why in draft.dropped} == {"over the ceiling"}


class TestDays:
    def test_a_day_no_source_names_is_a_wrong_day(self):
        s = _sources()
        for ok in ("It came on Wednesday.", "The letter is dated December 22.",
                   "Lawmakers asked on Tuesday.", "The hearing is on January 14."):
            assert not lw.bad_day(ok, s, DAY), ok
        for bad in ("It came on Saturday.", "The hearing is on January 15."):
            assert lw.bad_day(bad, s, DAY), bad

    @pytest.mark.parametrize("said, told", [
        ("On Thursday Harbor shut the depot.", "Harbor shut the depot."),
        ("On Thursday, December 24, Harbor shut the depot.", "Harbor shut the depot."),
        ("Harbor shut the depot on Thursday morning, and nobody was hurt.",
         "Harbor shut the depot, and nobody was hurt."),
        ("Harbor said Thursday it had shut the depot.", "Harbor said it had shut the depot."),
        ("In Ostby, on December 24, Harbor shut the depot.", "In Ostby, Harbor shut the depot."),
        # The article does say when, and a day that stands nowhere is refused whole.
        ("The gate jammed on Tuesday.", "The gate jammed on Tuesday."),
        ("Harbor shut the depot on Saturday.", "Harbor shut the depot on Saturday."),
    ])
    def test_the_day_above_an_article_is_not_the_day_of_the_event(self, said, told):
        # Dec 26, Tesla: an update that was found on Wednesday was issued "on
        # Friday", the day the article about it was published.
        src = [lw.LeadSource(1, "One", "Harbor shuts its Ostby depot", "https://one.example/a",
                             "Harbor has shut its depot in Ostby. The gate had jammed on Tuesday.", DAY)]
        assert lw.undated(said, src, DAY) == told
        assert lw.bad_day(told, src, DAY) == ("Saturday" in told)
        facts, _ = lw.check_facts(
            [{"n": 1, "kind": "event", "source": 1, "quote": "Harbor has shut its depot in Ostby", "note": said}],
            src, episode_date=DAY)
        if "Saturday" not in said:
            assert facts[0].note == told
        # A post is written on the day it tells of.
        post = [dataclasses.replace(src[0], post=True)]
        assert lw.undated(said, post, DAY) == said

    def test_a_day_that_cannot_be_left_out_goes_back(self):
        src = [lw.LeadSource(1, "One", "Harbor shuts its Ostby depot", "https://one.example/a",
                             "Harbor has shut its depot in Ostby.", DAY)]
        assert lw.bad_day(lw.undated("Thursday's order shut the depot.", src, DAY), src, DAY)
        for name in ("lead_research", "lead_writer"):
            prompt = (ROOT / f"shows/prompts/_shared/{name}.txt").read_text(encoding="utf-8")
            assert "published" in prompt.split("on which day it happened" if name == "lead_research"
                                               else "puts on a day")[1][:160]

    def test_yesterday_is_the_day_its_source_meant(self):
        assert lw.pin_day_words("The leak came yesterday.", dt.date(2026, 12, 23), DAY) == (
            "The leak came on Tuesday.")
        assert lw.pin_day_words("Yesterday it leaked.", dt.date(2026, 12, 23), DAY) == (
            "On Tuesday it leaked.")
        assert lw.pin_day_words("Today marks a first for the network.", dt.date(2026, 12, 22), DAY) == (
            "Tuesday marks a first for the network.")
        # How things are, not when something happened.
        assert lw.pin_day_words("Today, Harbor holds a permit in Norland.", dt.date(2026, 12, 22), DAY) == (
            "Harbor holds a permit in Norland.")
        # A weekday more than six days back would be read as the last one.
        assert lw.pin_day_words("It leaked yesterday.", dt.date(2026, 12, 10), DAY) == "It leaked on December 9."
        # The speaker's own word.
        assert lw.pin_day_words("“Today marks a first,” Teller wrote yesterday.", dt.date(2026, 12, 22), DAY) == (
            "“Today marks a first,” Teller wrote on Monday.")
        assert lw.pin_day_words("The cause of today's fault is open.", dt.date(2026, 12, 23), DAY) == (
            "The cause of Wednesday's fault is open.")
        assert lw.pin_day_words("As of today, no one was hurt.", dt.date(2026, 12, 23), DAY) == (
            "As of Wednesday, no one was hurt.")
        # Still true on the episode's own date.
        assert lw.pin_day_words("It leaked today.", DAY, DAY) == "It leaked today."
        assert lw.pin_day_words("It leaked today.", None, DAY) == "It leaked today."


    @pytest.mark.parametrize("said, right", [
        ("On Thursday, December 4, the case was closed.", "On Friday, December 4, the case was closed."),
        ("On Thursday, 4 December 2026, it closed.", "On Friday, 4 December 2026, it closed."),
        ("It closed on Thursday December 4th.", "It closed on Friday December 4th."),
        # The year it prints, and the nearest one when it prints none.
        ("It opened on Friday, May 12, 2023.", "It opened on Friday, May 12, 2023."),
        ("It flies on Monday, January 5.", "It flies on Tuesday, January 5."),
        # A range's date is its first day's, and a date a year away is left alone.
        ("Lanes close Tuesday through Friday, December 8 to 12.",
         "Lanes close Tuesday through Friday, December 8 to 12."),
        ("It opens on Friday, March 9.", "It opens on Monday, March 9."),
        ("“We close on Thursday, December 4,” Teller said.", "“We close on Thursday, December 4,” Teller said."),
        ("It closed on Thursday.", "It closed on Thursday."),
    ])
    def test_the_weekday_beside_a_date_is_the_calendars(self, said, right):
        # Bench 9, Dec 6: the researcher made Friday, December 4 a Thursday,
        # as in four tests before it, and the story opened on "On Thursday".
        assert lw.right_weekday(said, DAY) == right

    def test_the_writer_never_sees_the_wrong_weekday(self):
        src = [lw.LeadSource(1, "One", "Harbor case closed", "https://one.example/a",
                             "The office denied and closed the case on December 4, 2026. Drivers had asked for a "
                             "recall of Harbor rovers in May.", dt.date(2026, 12, 5))]
        raw = [{"n": 1, "kind": "event", "source": 1, "quote": "denied and closed the case on December 4, 2026",
                "note": "On Thursday, December 4, 2026, the office denied and closed the case."}]
        facts, _ = lw.check_facts(raw, src, episode_date=dt.date(2026, 12, 6))
        assert facts[0].note == "On Friday, December 4, the office denied and closed the case."


# --- what the call reads ------------------------------------------------------

class TestTheSources:
    def test_a_syndicated_copy_is_one_source_and_a_bare_teaser_none(self):
        arts = _articles()[:2]
        arts.append(dict(arts[0], url="https://three.example/copy", source_name="Three"))
        arts.append({"title": "Harbor caps rover speeds in Norland", "source_name": "Four",
                     "url": "https://four.example/x",
                     "description": "Harbor caps rover speeds in Norland - Four"})
        assert [s.outlet for s in lw.lead_sources(arts)] == ["One", "Two"]

    def test_an_outlet_that_names_itself_by_its_address(self):
        arts = _articles()[:2]
        arts[0]["source_name"], arts[0]["url"] = "https://www.harbornews.example/", "https://www.harbornews.com/a"
        arts[1]["source_name"] = "Ostby.com"
        assert [s.outlet for s in lw.lead_sources(arts)] == ["Harbornews", "Ostby.com"]

    def test_a_day_without_a_most_carried_story_finds_the_items_articles(self):
        from engine.lead_story import StoryTokens
        arts = _articles()
        found = lw.lead_candidates(lw.find_lead_item(DIGEST), arts, None, StoryTokens())
        assert [a["url"] for a in found] == ["https://one.example/caps", "https://two.example/norland"]

    def test_an_article_the_most_carried_story_left_out_joins_it_by_its_headline(self):
        # Dec 24: Breaking Defense told the lead's story and was no member of it.
        from engine.lead_story import StoryTokens
        arts = _articles()
        arts += [{"title": title, "source_name": "Three", "url": f"https://three.example/{n}", **more}
                 for n, (title, more) in enumerate([
                     ("Harbor slows Norland rovers and cites its contract", {}),
                     ("Harbor opens a rover plant in Eastmark", {}),
                     # The pipeline's own market line is never a source of the story.
                     ("Harbor rovers and the Norland speed caps", {"recurrence_exempt": True}),
                     ("Harbor names a chief of staff", {})])]
        story = _story(arts[:2])
        found = lw.lead_candidates(lw.find_lead_item(DIGEST), arts, story, StoryTokens())
        assert [a["url"] for a in found] == [
            "https://one.example/caps", "https://two.example/norland",
            "https://three.example/0", "https://three.example/1"]

    def test_what_the_show_said_before_is_read_from_the_running_story_notes(self):
        match = {"date": "2026-12-22", "headline": "Harbor denies a cap", "times": 1}
        said = "Harbor denied on Monday that any cap exists in Norland."
        notes = [live_annotation_for(match, 6, said), annotation_for(match, said),
                 annotation_for(match), ""]
        assert lw.told_before(notes) == [f"Tuesday, December 22: {said}"]

    def test_the_prompt_names_what_the_rest_of_the_episode_tells(self):
        _res, calls = _rewrite(notes={})
        research, write = calls
        assert "(published by Two, Wednesday, December 23, 2026)" in research
        assert "Pier 4" not in research
        assert "- Pier 4 crane passes its load test" in write
        assert "How a speed cap works: A rover reports its own speed" in write
        assert "WHAT THIS SHOW ALREADY TOLD" not in write

    def test_the_writer_reads_the_notes_and_understands_them_by_the_articles(self):
        _res, calls = _rewrite(reads_articles=True)
        assert FIRST[:80] in calls[0] and SECOND[:80] in calls[0]
        assert "[3] detail; 2; Two: The Coast Service contract covers 3,486 units" in calls[1]
        assert FIRST[:80] in calls[1] and "in the notes or the articles is not written" in calls[1]

    def test_a_writer_of_the_notes_alone_sees_no_article(self):
        _res, calls = _rewrite(reads_articles=False)
        assert "Drivers in the north of the country" not in calls[1]
        assert "that is not in the notes is not written" in calls[1]
        assert "THE ARTICLES" not in calls[1] and '"quote"' not in calls[1]

    def test_more_pages_are_read_before_the_call(self):
        arts = _articles()
        text = arts[1].pop("full_text")

        def _read(candidates):
            for a in candidates:
                a.setdefault("full_text", text)

        res, calls = _rewrite(arts=arts, fetch_more=_read)
        assert res.rewritten and "Mikael Dahl" in calls[0]

    def test_a_page_read_in_part_is_read_again_to_its_end(self, monkeypatch):
        import engine.article_text as at
        asked = []
        monkeypatch.setattr(at, "enrich_lead_story",
                            lambda rest, *, outlets, fetch=None: asked.append(
                                ([a["source_name"] for a in rest], outlets)) or len(rest))
        arts = [dict(source_name="Whole", url="https://a.example/1", full_text="Every word of it."),
                dict(source_name="Kept", url="https://b.example/1", full_text="Part […]", lead_text="All of it"),
                dict(source_name="Cut", url="https://c.example/1", full_text="The first part […]"),
                dict(source_name="Unread", url="https://d.example/1")]
        assert lw.read_more(arts) == 2
        assert asked == [(["Cut", "Unread"], lw.LEAD_PAGES - 2)]

    def test_the_researcher_reads_further_than_the_digest_does(self):
        from engine.article_text import LEAD_KEEP_CHARS, enrich_lead_story
        from engine.claims import build_local_texts
        body = "".join(f"<p>Paragraph {i} tells what happened at the depot that day in some detail.</p>"
                       for i in range(120))
        art = {"title": "Depot", "url": "https://a.example/1", "source_name": "A"}
        assert enrich_lead_story([art], outlets=1, max_chars=2000,
                                 fetch=lambda url: (200, f"<article>{body}</article>")) == 1
        assert len(art["full_text"]) <= 2010 < lw.SOURCE_CHARS < len(art["lead_text"]) <= LEAD_KEEP_CHARS + 10
        assert "Paragraph 100 " in lw._article_text(art)
        # The provenance gate knows the longer copy too.
        assert "Paragraph 100 " in next(iter(build_local_texts([art]).values()))


class TestAnotherStory:
    """The articles are gathered by the words of their titles. On Dec 28 a
    lead on 200 parked Cybercabs brought the page on the first private
    delivery with it, and the item told the two as one."""

    CRANE = ("A 410-ton crane at Pier 4 in Norland passed its load test on Monday, the port said. "
             "Rover crews had waited since the spring for it, and Harbor paid $6 million of its cost. "
             "The port expects the first ship to be unloaded with it in March. ") * 3

    def _with_the_crane(self):
        arts = _articles()
        arts[2].update(title="Norland rover crane passes its load test", full_text=self.CRANE,
                       full_text_source="page")
        return arts

    def _answers(self, aside):
        research, story = _answer(wrap="%s")
        found = json.loads(research)
        found["facts"].append({"n": 8, "kind": "detail", "source": 3, "weight": 3,
                               "quote": "Harbor paid $6 million of its cost"})
        told = json.loads(story)
        told["story"].insert(3, {"text": "Harbor paid $6 million of the crane's cost.", "facts": [8]})
        return json.dumps({"other_story": aside, **found}), json.dumps(told)

    def _run(self, aside, arts=None, **kw):
        from engine.lead_story import LeadStory
        arts = arts or self._with_the_crane()
        return _rewrite(self._answers(aside), arts=arts, story=LeadStory(
            seed=0, members=[0, 1, 2], outlets=4, member_articles=arts), **kw)

    @pytest.mark.parametrize("aside", [[3], ["3"]])
    def test_its_piece_leaves_the_notes_the_articles_and_the_story(self, aside):
        match = {"date": "2026-12-22", "headline": "Crane test nears", "times": 1}
        arts = self._with_the_crane()
        note = live_annotation_for(match, 6, "The Pier 4 crane was to be tested on Monday.")
        res, calls = self._run(aside, arts, notes={id(arts[2]): note}, reads_articles=True)
        assert "[3] Norland rover crane passes its load test" in calls[0]
        assert res.rewritten and [s.number for s in res.aside] == [3]
        assert "$6 million" not in calls[1] and "The Pier 4 crane was to be tested" not in calls[1]
        assert "$6 million" not in res.new_text and "two.example/crane" not in res.digest.split("\n2. ")[0]
        assert res.metrics["lead_writer_other_story"] == 1 and res.metrics["lead_writer_sources"] == 2

    def test_a_piece_that_belongs_stays(self):
        res, calls = self._run([])
        assert "$6 million" in calls[1] and "$6 million" in res.new_text
        assert res.aside == [] and res.metrics["lead_writer_other_story"] == 0

    def test_an_item_left_with_one_short_post_stays(self):
        arts = self._with_the_crane()
        post = dict(arts[0], source_kind="x_post", full_text=FIRST[:600])
        res, calls = self._run([2, 3], [post, *arts[1:]])
        assert len(calls) == 1 and not res.rewritten
        assert res.reason == "only 600 characters of reporting on the story"
        assert res.digest == DIGEST

    @pytest.mark.parametrize("found", ["", "[1]", '{"other_story": 2}', '{"other_story": [{"n": 1}, null]}'])
    def test_an_answer_of_another_shape_sets_nothing_aside(self, found):
        assert lw.set_aside(found, _sources()) == []


class TestASecondDraft:
    """The writer hears once what was wrong; the better draft is used."""

    LOST = [("We were never told that Harbor caps its rovers at 80 miles per hour.", [1])] + STORY[1:]

    def _drafts(self, *stories, weight=3):
        arts = _articles()
        facts = json.dumps({"facts": [
            {"n": n, "kind": k, "source": s, "quote": q, "weight": weight} for n, k, s, q in FACTS]})
        prompts = []

        def _write(prompt):
            prompts.append(prompt)
            answer = stories[len(prompts) - 1]
            if isinstance(answer, Exception):
                raise answer
            return json.dumps({"story": [{"text": t, "facts": f} for t, f in answer]})

        res = lw.rewrite_lead(DIGEST, show_name="Orbit Daily", episode_date=DAY, articles=arts,
                              story=_story(arts), research=lambda p: facts, write=_write)
        return res, prompts

    def test_an_opening_that_was_refused_is_written_again(self):
        res, prompts = self._drafts(self.LOST, STORY)
        assert res.rewritten and res.new_text.startswith(STORY[0][0])
        assert len(prompts) == 2 and res.metrics["lead_writer_drafts"] == 2
        assert "editor" not in prompts[0]
        assert f"1. {self.LOST[0][0]} [REFUSED: these are a person's spoken words" in prompts[1]
        assert f"2. {STORY[1][0]} [stands]" in prompts[1]

    def test_a_story_that_stands_is_not_asked_for_twice(self):
        res, prompts = self._drafts(STORY)
        assert res.rewritten and len(prompts) == 1

    def test_the_editor_marks_every_sentence_in_its_place(self):
        # Bench 5: 22 sentences in sixteen days were cut for room without a word to the writer,
        # Musk's own words on the catch among them.
        long = ("Harbor confirmed on Wednesday that it caps its rovers in Norland at 80 miles per hour, to keep "
                "them off unapproved drones, and that above the limit a unit's link is gone within four seconds, "
                "and it wrote so in a letter to Senator Ana Ruiz.")
        assert len(long.split()) > lw.LONG_SENTENCE
        draft = _checked((long, [1, 5]), STORY[3], ("The limit cost Norland 40 percent of its patrols.", [5]),
                         ("The cap dates from February.", [4]), STORY[6])
        draft.sentences.pop()
        draft.dropped.append((STORY[6][0], "over the ceiling"))
        note = lw.editors_note(draft, "the hook's Ruiz went missing").splitlines()
        assert note[1].startswith(f"1. {long} [TOO LONG to follow by ear, ")
        assert note[2:7] == [
            f"2. {STORY[3][0]} [stands]",
            "3. The limit cost Norland 40 percent of its patrols. [REFUSED: no article gives the figure 40]",
            "4. The cap dates from February. [OUT: said already]",
            f"5. {STORY[6][0]} [NO ROOM]",
            "Missing: the hook's Ruiz went missing, and the opening line promises it"]
        assert lw.editors_note(_checked(*STORY, ("The cap dates from February.", [4])), "") == ""

    def test_a_short_story_hears_which_notes_it_left_out(self):
        # Bench 6, Dec 17: eight sentences and 125 words from 22 notes, and nothing said so.
        draft = _checked(*STORY[:4])
        untold = [f.n for f in draft.untold]
        assert len(untold) >= 3
        note = lw.editors_note(draft, "")
        assert f"the notes {', '.join(str(n) for n in untold)} are not told" in note
        assert f"room for {lw.MAX_WORDS - len(draft.text.split())} more words" in note
        for f in draft.facts:
            f.weight = 1 if f.n in untold else f.weight
        assert lw.editors_note(draft, "") == "", "what only completes the record is not asked for"

    def test_a_story_that_left_its_headline_is_asked_for_once_more(self):
        # Bench 12, Dec 16: eleven good sentences on Europe's vote never said "city lane changes",
        # and the old item stood without the writer hearing why.
        draft = _checked(*STORY)
        note = lw.editors_note(draft, lw.HEADLINE_LOST).splitlines()
        assert note[1] == f"1. {STORY[0][0]} [stands]"
        assert any(line.startswith("Missing: what the item's headline says happened") for line in note)
        assert lw.editors_note(draft, "") == ""

    def test_the_better_draft_is_used(self):
        half = STORY[:2] + [("The limit cost Norland 40 percent of its patrols.", [3])] + STORY[3:]
        res, prompts = self._drafts(half, STORY[:3])
        assert len(prompts) == 2 and res.rewritten
        assert len(res.draft.sentences) == len(half) - 1

    def test_a_second_call_that_fails_leaves_the_first_draft(self):
        half = STORY[:2] + [("The limit cost Norland 40 percent of its patrols.", [3])] + STORY[3:]
        res, prompts = self._drafts(half, TimeoutError("no time left"))
        assert len(prompts) == 2 and res.rewritten

    def test_the_hook_line_is_told_only_when_it_opens_on_this_story(self):
        from engine.lead_story import StoryTokens
        tokens = StoryTokens([])
        _res, calls = _rewrite(tokens=tokens)
        assert "THE EPISODE'S OPENING LINE" in calls[1]
        other = DIGEST.replace("> **Harbor caps rover speeds in Norland at 80 miles per hour, a letter to "
                               "Senator Ana Ruiz says.**", "> **The Pier 4 crane passes its load test.**")
        _res, calls = _rewrite(tokens=tokens, digest=other)
        assert "THE EPISODE'S OPENING LINE" not in calls[1] and "Pier 4 crane passes its load test.**" not in calls[1]

    def test_what_the_headline_says_is_told(self):
        # Bench 3, Dec 12 and 14: the headline named the mission, the text did not.
        assert lw._verdict(_checked(*STORY[:5]), lw.LeadItem(0, 0, "", "Harbor caps rover speeds for Ruiz",
                                                             "Harbor told Senator Ana Ruiz."),
                           "Harbor caps rover speeds, a letter to Ana Ruiz says.") == ""

    def test_a_hyphened_headline_is_told_by_its_words(self):
        # Dec 24: a "tap-to-drive" feature, told as "tap the screen so the car drives".
        told = "A Cybercab update will let owners tap the screen so the car drives or parks there."
        assert lw.headline_told("Cybercab will gain tap-to-drive and park feature", told) >= lw.MIN_HEADLINE_TOLD
        # Dec 19: what the headline counts is part of its news, the year is not.
        told = "On Monday five men opened fire on the car. It took 13 shots, and the daughter was unhurt."
        assert lw.headline_told("Car stops 13 bullets in 2026, daughter unhurt", told) == 4 / 6

    def test_a_headline_in_other_words_than_its_own_item(self):
        # Rehearsal, Dec 28: "FSD Railroad Crossing Behavior to Improve" over an item on railway
        # crossings; benches 16 to 20: "10,000 annual launches", told as launches per year.
        headline = "Harbor units' annual outage behavior to improve"
        old = "Harbor said the units go dark too readily at tunnels and that a repair is on its way. It gave no date."
        draft = lw.LeadDraft(sentences=[lw.LeadSentence(
            "On Sunday a Harbor engineer wrote that its rovers go dark far too readily near tunnels, and that a "
            "repair is under test.", [])])
        assert lw.headline_told(headline, draft.text) < lw.MIN_HEADLINE_TOLD
        assert not lw.tells_headline(draft, headline)
        assert lw.tells_headline(draft, headline, old)
        other = "Ostby Securities raised its price target for Harbor from 40 to 55 crowns."
        assert not lw.tells_headline(draft, headline, other)

    @pytest.mark.parametrize("headline, title, kind, told", [
        ("Rover back on top in race to be the coast's best-seller", None, "event", True),
        # Bench, Nov 30: the item was one bank's upgrade, the article another story.
        ("Rover back on top in race to be the coast's best-seller", "Harbor and its rival in talks", "event", False),
        ("Rover back on top in race to be the coast's best-seller", None, "background", False),
        ("Rover back on top with 13 records in race for the coast", None, "event", False),
    ])
    def test_a_headline_told_in_other_words(self, headline, title, kind, told):
        # Bench, Dec 27: thrown away, its opening said "moved ahead of the Sandero for 2026 so far".
        source = lw.LeadSource(1, "Six", title or headline, "https://six.example/a", "", DAY)
        draft = lw.LeadDraft(sentences=[lw.LeadSentence(
            "In November Harbor sold more machines there than any rival.",
            [lw.LeadFact(1, kind, source, "", weight=3)])])
        assert lw.headline_told(headline, draft.text) < lw.MIN_HEADLINE_TOLD
        assert lw.tells_headline(draft, headline) is told

    def test_a_fact_only_an_article_holds_brings_its_own_words(self):
        own = {"text": "Drivers in the north had filled a shared table of 600 lines by the autumn.",
               "facts": [], "source": 1,
               "quote": "collected the reports in a shared table that ran to 600 lines by the autumn"}
        draft = lw.check_story([own], _facts(), _sources(), headline="Harbor caps rover speeds in Norland",
                               hook="", episode_date=DAY)
        assert draft.sentences[0].facts[0].quote == own["quote"], draft.dropped


class TestTheItem:
    def test_the_outlet_on_the_headline_line_stays(self):
        digest = ("### Top 12 News Items\n\n1. **Cybercab reaches its first owner** — Tesla North\n"
                  "   The car drove itself home. Source: https://a.example/x\n\n2. **Next**\n   Body.\n")
        item = lw.find_lead_item(digest)
        assert item.head == "1. **Cybercab reaches its first owner** — Tesla North"
        assert item.body == "The car drove itself home."

    def test_a_body_that_starts_on_the_headline_line_is_the_body(self):
        digest = ("### Top News\n1. **Cybercab reaches its first owner** The car drove itself home "
                  "in Austin. It took an hour. Source: https://a.example/x\n2. **Next** Body.\n")
        item = lw.find_lead_item(digest)
        assert item.head == "1. **Cybercab reaches its first owner**"
        assert item.body.startswith("The car drove itself home in Austin.")


class TestThePrompts:
    def test_they_format_and_show_no_sentence_to_copy(self):
        research = lw.research_prompt(show_name="Orbit Daily", episode_date=DAY, headline="H",
                                      sources=_sources())
        write = lw.writer_prompt(show_name="Orbit Daily", episode_date=DAY, headline="H", hook="",
                                 facts=_facts())
        shapes = ('{"other_story": [], "facts": [{"n": 1, "kind": "", "source": 1, "quote": "", '
                  '"note": "", "weight": 3}]}',
                  '{"plan": [{"asks": "", "notes": [1]}], "story": [{"text": "", "facts": [1]}]}')
        for prompt, shape in zip((research, write), shapes):
            assert shape in prompt and "{" not in prompt.replace(shape, "")
            assert "Thursday, December 24, 2026" in prompt
        for path in (lw.RESEARCH_PROMPT_PATH, lw.PROMPT_PATH):
            text = path.read_text(encoding="utf-8").replace("“ and ”", "")
            assert "“" not in text and "”" not in text, "a quoted specimen becomes a line it repeats"


class TestTheCall:
    def test_a_dropped_connection_is_asked_again(self, monkeypatch):
        # Three of the first sixteen bench calls died on one.
        import tenacity
        from openai import APIConnectionError

        import engine.generator as generator
        httpx = generator.sdk_httpx()
        tries = []

        def _call(prompt, **kw):
            tries.append(kw["model"])
            if len(tries) < lw.LEAD_ATTEMPTS:
                raise APIConnectionError(message="gone", request=httpx.Request("POST", "https://api.example"))
            return "{}", {"model": kw["model"]}

        monkeypatch.setattr(generator, "_call_grok", _call)
        monkeypatch.setattr(tenacity.nap.time, "sleep", lambda s: None)
        assert lw.ask_researcher("prompt") == ("{}", {"model": lw.RESEARCHER[0]})
        assert len(tries) == lw.LEAD_ATTEMPTS

    def test_a_writer_that_runs_out_of_time_hands_over(self, monkeypatch):
        # Bench 4: one setting ran out of time on all sixteen days; asking it again costs another 90 s.
        from openai import APITimeoutError

        import engine.generator as generator
        httpx = generator.sdk_httpx()
        tries = []

        def _call(prompt, **kw):
            tries.append((kw["model"], kw["reasoning_effort"]))
            if tries[-1] == slow:
                raise APITimeoutError(request=httpx.Request("POST", "https://api.example"))
            return "{}", {"model": kw["model"]}

        monkeypatch.setattr(generator, "_call_grok", _call)
        slow = ("grok-slow", "low")
        monkeypatch.setattr(lw, "WRITER", slow)
        assert lw.ask_writer("prompt")[1] == {"model": lw.STAND_IN[0]}
        assert tries == [slow, lw.STAND_IN]
        with pytest.raises(APITimeoutError):  # the bench hears from the one it named
            lw.ask_writer("prompt", slow)
        assert tries[2:] == [slow]

    def test_the_attempts_fit_in_the_deadline(self):
        assert lw.LEAD_DEADLINE_S >= 2 * lw.LEAD_TIMEOUT_S

    def test_the_bench_names_the_two_who_write(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import lead_bench
        assert lead_bench.pair_of("grok-4.6:low") == (lw.RESEARCHER, ("grok-4.6", "low"), True)
        assert lead_bench.pair_of("grok-4.6:low/grok-4.3+notes") == (("grok-4.6", "low"), ("grok-4.3", None), False)


class TestTheChecker:
    """Dec 27, SpaceX: a speed cap set in October and admitted in December
    aired on the bench as one "first publicly admitted in October". Every
    name, figure and date of it was in the article."""

    BENT = ("Harbor introduced the cap in the February letter, after Vostrian units turned up on captured drones.", [4])

    PROOF = "The cap was introduced in February after Vostrian units were found on captured drones"

    def _run(self, *stories, wrong=(), quote=PROOF, **kw):
        """*wrong*: per draft, the sentences the checker refuses, each on *quote*."""
        prompts, arts = {"write": [], "check": []}, _articles()

        def _write(prompt):
            prompts["write"].append(prompt)
            return _answer(story=stories[len(prompts["write"]) - 1])[1]

        def _check(prompt):
            prompts["check"].append(prompt)
            found = wrong[len(prompts["check"]) - 1] if len(prompts["check"]) <= len(wrong) else {}
            if isinstance(found, Exception):
                raise found
            numbers = {t: n for n, t in re.findall(r"^(\d+)\. (.+)$", prompt, re.M)}
            return json.dumps({"wrong": [
                {"n": int(numbers[t]), "quote": quote, "why": why} for t, why in found.items()]})

        res = lw.rewrite_lead(DIGEST, show_name="Orbit Daily", episode_date=DAY, articles=arts, story=_story(arts),
                              research=lambda p: _answer()[0], write=_write, check=_check, **kw)
        return res, prompts

    def test_it_reads_the_story_beside_the_whole_articles(self):
        _res, prompts = self._run(STORY)
        (prompt,) = prompts["check"]
        assert "EPISODE DATE: Thursday, December 24, 2026" in prompt
        assert "\n".join(f"{i}. {t}" for i, (t, _f) in enumerate(STORY, 1)) in prompt
        # What it cannot see it refused: three refusals of four, Dec 28.
        assert FIRST in prompt and SECOND in prompt
        assert "[4]" not in prompt and "background" not in prompt  # the notes can be what is wrong
        # An article no sentence rests on is left out.
        _res, prompts = self._run([STORY[0], STORY[1], STORY[3], STORY[4]])
        assert FIRST in prompts["check"][0] and SECOND not in prompts["check"][0]

    @pytest.mark.parametrize("quote", ["", "in February", "Harbor introduced the cap in the spring of 2024"])
    def test_a_refusal_must_point_to_words_that_are_there(self, quote):
        story = STORY[:3] + [self.BENT] + STORY[4:]
        res, _prompts = self._run(story, STORY, wrong=[{self.BENT[0]: "no"}], quote=quote)
        assert not res.misread and self.BENT[0] in res.new_text

    def test_a_sentence_it_let_stand_is_not_refused_later(self):
        # Dec 22: one sentence was refused in the first draft and not in the second.
        story = STORY[:3] + [self.BENT] + STORY[4:]
        res, prompts = self._run(story, STORY, wrong=[{self.BENT[0]: "no"}, {STORY[4][0]: "no"}])
        assert len(prompts["check"]) == 2 and [text for text, _why in res.misread] == [self.BENT[0]]
        assert STORY[4][0] in res.new_text

    def test_what_it_refuses_goes_back_with_what_the_articles_say(self):
        story = STORY[:3] + [self.BENT] + STORY[4:]
        why = "the cap dates from February, the letter from December 22"
        res, prompts = self._run(story, STORY, wrong=[{self.BENT[0]: why}])
        why += f" (“{self.PROOF}”)"
        assert f"4. {self.BENT[0]} [REFUSED: the articles say something else: {why}]" in prompts["write"][1]
        assert res.rewritten and STORY[3][0] in res.new_text and self.BENT[0] not in res.new_text
        assert res.misread == [(self.BENT[0], why)] and res.metrics["lead_writer_misread"] == 1

    def test_what_it_refuses_in_the_last_draft_is_not_told(self):
        story = STORY[:3] + [self.BENT] + STORY[4:]
        res, prompts = self._run(story, story, wrong=[{self.BENT[0]: "no"}] * 2)
        assert len(prompts["write"]) == lw.MAX_DRAFTS == len(prompts["check"])
        assert res.rewritten and self.BENT[0] not in res.new_text and STORY[6][0] in res.new_text

    def test_it_reads_what_the_ceiling_would_take_out(self, monkeypatch):
        # What it refuses leaves room for a sentence that nobody had read.
        monkeypatch.setattr(lw, "LEAD", dataclasses.replace(lw.LEAD, max_words=60))
        res, prompts = self._run(STORY, STORY, depth=lw.LEAD)
        assert len(res.draft.sentences) < len(STORY)
        assert all(text in prompts["check"][0] for text, _facts in STORY)

    def test_a_checker_that_does_not_answer_holds_nothing_up(self):
        res, _prompts = self._run(STORY, wrong=[RuntimeError("Service temporarily unavailable")])
        assert res.rewritten and not res.misread

    def test_a_number_that_is_no_sentence_refuses_nothing(self):
        draft = lw.LeadDraft(sentences=[lw.LeadSentence(
            "The cap dates from February.", [lw.LeadFact(1, "detail", _sources()[0], self.PROOF)])])

        def _answered(*numbers):
            return json.dumps({"wrong": [{"n": n, "quote": self.PROOF, "why": "x"} for n in numbers] + ["1"]})
        assert lw.misread(_answered(0, 2, "one"), draft) == {} == lw.misread("nothing wrong", draft)
        assert list(lw.misread(_answered(1), draft)) == ["The cap dates from February."]

    def test_its_exam_holds_more_right_sentences_than_wrong_ones(self):
        # A checker that refuses good sentences does more harm than the faults.
        sys.path.insert(0, str(ROOT / "scripts"))
        import lead_bench
        exam = lead_bench.exam_drafts()
        faults = [bool(fault) for _draft, found in exam for fault in found]
        assert 15 <= faults.count(True) < faults.count(False)
        assert any(not any(found) for _draft, found in exam)
        for draft, _found in exam:
            prompt = lw.check_prompt(draft, show_name="Orbit Daily", episode_date=DAY)
            assert all(s.text in prompt and s.facts for s in draft.sentences)
            assert all(f.source.text in prompt for s in draft.sentences for f in s.facts)

    def test_the_researcher_reads_the_first_version(self):
        # Dec 18: the mated booster and the 2027 debut went with the old item.
        prompt = lw.research_prompt(show_name="Orbit Daily", episode_date=DAY, headline="x", sources=_sources(),
                                    told="Harbor said it limits rovers.")
        assert "not a source" in prompt and "\nHarbor said it limits rovers.\n" in prompt
        assert "FIRST VERSION" not in lw.research_prompt(
            show_name="Orbit Daily", episode_date=DAY, headline="x", sources=_sources())


class TestTheRun:
    """``run_show._write_lead_item``: the step inside a show run."""

    class _Metrics(dict):
        def record(self, key, value):
            self[key] = value

    class _Config:
        name = "Orbit Daily"
        slug = "orbit"
        digest_overlap_exempt_sections: list = []
        digest_overlap_claiming_sections: list = []

    @pytest.fixture
    def run(self, monkeypatch):
        import engine.generator as generator
        import run_show
        from engine import claims
        from engine.lead_story import StoryTokens
        old = {"id": "old", "claim": "x", "source_url": "https://one.example/caps",
               "episode_span": "The letter to Senator Ana Ruiz is dated December 22."}
        calls, stash = [], {"claims": [old]}

        def _call(prompt, **kw):
            calls.append(kw)
            facts, story = _answer()
            return (facts if "You are the researcher" in prompt else story,
                    {"model": kw["model"], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})

        monkeypatch.setattr(generator, "_call_grok", _call)
        monkeypatch.setattr(generator, "peek_combined_script", lambda: None)
        monkeypatch.setattr(run_show, "_pipeline_budget_remaining", lambda: 3600.0)
        monkeypatch.setattr(lw, "read_more", lambda candidates: 0)
        monkeypatch.setattr(claims, "peek_stashed_claims", lambda: stash["claims"])
        monkeypatch.setattr(claims, "restore_stashed_claims", lambda c: stash.update(claims=c))

        def _run(digest=DIGEST, arts=None, story=True):
            arts = arts if arts is not None else _articles()
            metrics = self._Metrics()
            out = run_show._write_lead_item(
                digest, self._Config(), metrics, articles=arts,
                story=_story(arts) if story else None, tokens=StoryTokens(), notes={0: "", 9: "gone"},
                episode_date=DAY, tracker=None)
            return out, metrics

        return _run, calls, stash, monkeypatch

    def test_the_new_item_ships_with_its_ledger_and_its_readings(self, run):
        _run, calls, stash, _mp = run
        out, metrics = _run()
        assert STORY[5][0] in out and "A hearing is planned for January 14." in out
        assert metrics["lead_writer_rewritten"] == 1
        assert metrics["lead_writer_reason"] == "rewritten"
        assert metrics["lead_writer_facts_after"] > metrics["lead_writer_facts_before"]
        assert "old" not in {c.get("id") for c in stash["claims"]}
        assert len(stash["claims"]) == len(STORY)
        assert metrics["lead_research_model"] == lw.RESEARCHER[0]
        assert metrics["lead_writer_model"] == lw.WRITER[0]
        same = dict(stream=True, max_tokens=lw.LEAD_MAX_TOKENS, timeout=lw.LEAD_TIMEOUT_S)
        assert calls == [
            dict(model=who[0], reasoning_effort=who[1], temperature=t, **same)
            for who, t in ((lw.RESEARCHER, lw.RESEARCH_TEMPERATURE), (lw.WRITER, lw.WRITER_TEMPERATURE),
                           (lw.CHECKER, lw.CHECK_TEMPERATURE))]
        assert metrics["lead_check_model"] == lw.CHECKER[0] and metrics["lead_writer_misread"] == 0

    def test_the_run_log_holds_the_text_that_was_not_used(self, run, caplog):
        # Read against each other: the first rehearsal kept the old item and
        # nothing said what it had been weighed against.
        _run, _calls, _stash, mp = run
        with caplog.at_level("INFO"):
            _run()
            assert "the item it replaced: Harbor said it limits rovers in Norland" in caplog.text
            mp.setattr(lw, "_verdict", lambda *a: "7 facts against the item's 8")
            out, _metrics = _run()
        assert out == DIGEST
        assert "the item it wrote: Harbor confirmed on Wednesday" in caplog.text

    def test_a_script_that_came_with_the_digest_keeps_its_lead(self, run):
        _run, calls, _stash, mp = run
        import engine.generator as generator
        mp.setattr(generator, "peek_combined_script", lambda: "a script")
        assert _run()[0] == DIGEST and not calls

    def test_the_rest_of_the_episode_comes_first(self, run):
        _run, calls, _stash, mp = run
        import run_show
        mp.setattr(run_show, "_pipeline_budget_remaining", lambda: 2500.0)
        out, metrics = _run()
        assert out == DIGEST and not calls and metrics["lead_writer_reason"] == "no time left"

    def test_a_failed_call_ships_the_item_the_digest_wrote(self, run):
        _run, _calls, stash, mp = run
        import engine.generator as generator

        def _down(prompt, **kw):
            raise RuntimeError("Service temporarily unavailable")

        mp.setattr(generator, "_call_grok", _down)
        before = list(stash["claims"])
        out, metrics = _run()
        assert out == DIGEST and metrics["lead_writer_reason"] == "error: RuntimeError"
        assert stash["claims"] == before

    def test_an_item_the_new_lead_now_tells_goes_and_a_feature_stays(self, run):
        _run, _calls, _stash, _mp = run
        second = ("2. **Coast Service contract for Harbor rovers is worth $23 million**\n"
                  "   The Coast Service contract covers 3,486 units in Norland and is worth $23 million. "
                  "Source: https://two.example/norland\n\n")
        feature = ("### Short Spot\n\n**Norland's minister was never told about the rover cap**\n"
                   "Mikael Dahl said Norland was never told that Harbor caps rovers. "
                   "Source: https://two.example/norland\n\n### Deep Dive")
        digest = DIGEST.replace("2. **Pier 4", second + "3. **Pier 4").replace("### Deep Dive", feature)
        out, metrics = _run(digest=digest)
        assert metrics["lead_writer_rewritten"] == 1
        assert "is worth $23 million**" not in out
        assert "2. **Pier 4 crane passes its load test**" in out
        assert "Mikael Dahl said Norland was never told" in out

    def test_the_flagships_opt_in_and_nobody_else(self):
        from engine.config import ShowConfig, load_config
        assert ShowConfig.__dataclass_fields__["lead_writer"].default is False
        on = {p.stem for p in (ROOT / "shows").glob("*.yaml")
              if not p.name.startswith("_") and "\nlead_writer: true" in p.read_text(encoding="utf-8")}
        # Jan 1 2027: the two science shows as well (non-flagship review).
        # Jan 2 2027: Models & Agents (tests/test_open_items_2027_01_02.py).
        assert on == {"spacex", "tesla", "planetterrian", "fascinating_frontiers", "models_agents"}
        for slug in on:
            config = load_config(str(ROOT / "shows" / f"{slug}.yaml"))
            assert config.lead_writer is True
            # The script is written after the digest on these shows; one that
            # comes with the digest would tell the item this step replaces.
            assert config.llm.podcast_model and config.llm.podcast_model != config.llm.model

    def test_it_runs_on_the_final_digest_before_the_hook_is_read(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        at = src.index("x_thread = _write_lead_item(")
        assert src.index("x_thread = _claim_deep_dive_item(x_thread, config, metrics)") < at
        assert at < src.index("hook = _extract_hook(x_thread)\n        if hook:")
        assert at < src.index("claims_mod.drain_stashed_claims()") if "claims_mod.drain_stashed_claims()" in src \
            else at < src.index("drain_stashed_claims()")
        gate = src.rfind("\n        if ", 0, at)
        assert 'getattr(config, "lead_writer", False) and not is_deep_dive' in src[gate:at]


class TestTheBenches:
    @pytest.mark.parametrize("name", ["lead", "item", "essay", "missed-stories"])
    def test_one_runs_only_when_asked(self, name):
        """Each spends xAI credit the day's shows need. Started by a push, they
        ran 52 times on Dec 28, and would have on any branch that merged main in."""
        import yaml
        text = (ROOT / ".github" / "workflows" / f"{name}-bench.yml").read_text(encoding="utf-8")
        assert list(yaml.safe_load(text)[True]) == ["workflow_dispatch"]
