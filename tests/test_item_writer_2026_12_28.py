"""Dec 28 2026: the other stories, each told from its own article.

Half of the flagships' numbered items held under thirty words while the page
with the rest of the story stood on their Source line. ``engine/item_writer.py``
writes them again after the lead, with the lead's calls and the lead's checks
(guarded in ``tests/test_lead_writer_2026_12_28.py``). These guards hold what
is new: which items are written again, from which articles, that no fact is
told twice in one episode, and that the rest of the digest stays byte for byte.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import item_writer as iw  # noqa: E402
from engine import lead_writer as lw  # noqa: E402
from engine.lead_story import LeadStory, StoryTokens  # noqa: E402

DAY = dt.date(2026, 12, 24)

LEAD = ("Harbor confirmed on Wednesday that it caps rovers in Norland at 80 miles per hour. "
        "The letter to Senator Ana Ruiz is dated December 22.")

DIGEST = f"""# Orbit Daily

> **Harbor caps rover speeds in Norland at 80 miles per hour.**

### Top News

1. **Harbor caps rover speeds in Norland**
   {LEAD} Source: https://one.example/caps

2. **Pier 4 crane passes its load test**
   The crane at Pier 4 passed its load test. Source: https://two.example/crane

3. **Ferry line to Ostby opens with a hidden cost** — Three
   A ferry line to Ostby has opened. Source: https://three.example/ferry

### Also Today

1. **Library adds a reading room**
   The library added a reading room. Source: https://four.example/library

### Deep Dive: How a speed cap works

A rover reports its own speed to the network many times a second.
"""

CRANE = (
    "The new crane at Pier 4 in Westhaven lifted 410 tons on Tuesday and held the load for ten "
    "minutes. The port needs the crane for turbine parts that arrive in March. Its old crane was "
    "limited to 180 tons, so the parts came ashore in pieces. “We cut the unloading from nine days "
    "to two,” said Maria Lind, the port's director. The crane cost $38 million and was built in "
    "Ostby. A second test with a moving load follows on January 12. Eleven dockers are being trained "
    "to run it. The port handled 2.1 million tons of cargo last year, and half of it was timber. "
    "The crane stands 94 meters tall and can be seen from the town square on a clear day.")
FERRY = (
    "The ferry line between Westhaven and Ostby opened on Monday with four crossings a day. A ticket "
    "costs $12, and a car $45. The hidden cost is the fuel levy, which adds $9 to every car from "
    "February. The operator, Blue Strait, said the levy pays for shore power at both piers. The "
    "crossing takes 70 minutes, forty fewer than the drive around the bay. The last ferry on the "
    "route ran in 1998. Residents of Ostby had asked for it since the bridge closed in 2021. The "
    "ship, the Norna, carries 240 people and 60 cars and was bought used from a line in Eastmark. "
    "The new crane at Pier 4 lifted 410 tons on Tuesday, which the ferry's passengers could watch.")


def _articles():
    return [
        {"title": "Harbor caps rover speeds in Norland over drone use", "source_name": "One",
         "url": "https://one.example/caps", "published_date": "2026-12-24"},
        {"title": "Pier 4 crane passes load test in Westhaven", "source_name": "Two",
         "url": "https://two.example/crane", "published_date": "2026-12-23", "full_text": CRANE},
        {"title": "New ferry line links Westhaven and Ostby", "source_name": "Three",
         "url": "https://three.example/ferry", "published_date": "2026-12-23", "full_text": FERRY},
        {"title": "Library adds a reading room", "source_name": "Four",
         "url": "https://four.example/library", "published_date": "2026-12-23", "full_text": CRANE},
    ]


#: Per story: (the words of the article, the note, the sentence of the item).
CRANE_TOLD = [
    ("lifted 410 tons on Tuesday and held the load for ten minutes",
     "The new crane at Pier 4 in Westhaven lifted 410 tons on Tuesday and held it for ten minutes.",
     "Pier 4's new crane in Westhaven passed its load test on Tuesday, holding 410 tons for ten minutes."),
    ("Its old crane was limited to 180 tons, so the parts came ashore in pieces",
     "The old crane could lift only 180 tons, so turbine parts came ashore in pieces.",
     "The old crane stopped at 180 tons, so turbine parts had to come ashore in pieces."),
    ("“We cut the unloading from nine days to two,” said Maria Lind, the port's director",
     "Port director Maria Lind said: “We cut the unloading from nine days to two.”",
     "“We cut the unloading from nine days to two,” said the port's director, Maria Lind."),
    ("A second test with a moving load follows on January 12",
     "A second test, with a moving load, follows on January 12.",
     "It is tested again on January 12, this time with a load that moves."),
]
FERRY_TOLD = [
    ("The ferry line between Westhaven and Ostby opened on Monday with four crossings a day",
     "The ferry line from Westhaven to Ostby opened on Monday, four crossings a day.",
     "A ferry has run between Westhaven and Ostby since Monday, four times a day."),
    ("The hidden cost is the fuel levy, which adds $9 to every car from February",
     "The hidden cost is a fuel levy that adds $9 per car from February.",
     "The hidden cost is a fuel levy, $9 on every car from February."),
    ("The crossing takes 70 minutes, forty fewer than the drive around the bay",
     "The crossing takes 70 minutes, forty fewer than driving around the bay.",
     "The trip takes 70 minutes, forty fewer than the road around the bay."),
]


def _answers(told):
    facts = [{"n": n, "kind": "event" if n == 1 else "detail", "source": 1, "quote": q, "note": note,
              "weight": 3 if n == 1 else 2} for n, (q, note, _s) in enumerate(told, 1)]
    story = [{"text": s, "facts": [n]} for n, (_q, _n, s) in enumerate(told, 1)]
    return (json.dumps({"other_story": [], "facts": facts}),
            json.dumps({"plan": [], "story": story}))


STORIES = {"Pier 4 crane": CRANE_TOLD, "Ferry line": FERRY_TOLD}


def _headline(prompt):
    return re.search(r"^(?:THE STORY, as|THE ITEM'S HEADLINE).*:\n(.*)$", prompt, re.M).group(1)


def _write(digest=DIGEST, arts=None, stories=None, most=8, prompts=None, **how):
    def _asker(which):
        def _call(prompt):
            if prompts is not None:
                prompts.append(prompt)
            told = next(v for k, v in {**STORIES, **(stories or {})}.items()
                        if _headline(prompt).startswith(k))
            if isinstance(told, Exception):
                raise told
            return _answers(told)[which]
        return _call

    return iw.write_items(
        digest, articles=arts if arts is not None else _articles(), tokens=StoryTokens(), most=most,
        show_name="Orbit Daily", episode_date=DAY, research=_asker(0), write=_asker(1), **how)


class TestWhichItems:
    def test_the_lead_and_the_one_line_list_stay(self):
        assert [i.headline for i in iw.short_items(DIGEST, StoryTokens())] == [
            "Pier 4 crane passes its load test", "Ferry line to Ostby opens with a hidden cost"]

    def test_an_item_the_digest_call_told_stays(self):
        whole = "The crane at Pier 4 passed its load test."
        digest = DIGEST.replace(whole, " ".join([whole] * 8))
        assert [i.headline[:5] for i in iw.short_items(digest, StoryTokens())] == ["Ferry"]

    def test_a_second_numbered_list_is_read_like_the_first(self):
        """SpaceX's AI & Compute and Community Buzz: only a numbered item under
        a section has its page read, and the paragraphs those two sections
        used to hold were never opened."""
        listed = DIGEST.replace("### Also Today", (
            "## Community Buzz\n1. **Dredger returns to the outer basin**\n"
            "   The dredger is back. Source: https://five.example/dredger\n\n"
            "### AI & Compute\n1. **Port opens a computing hall**\n"
            "   The hall opened. Source: https://six.example/hall\n\n### Also Today"))
        assert [i.headline.split()[0] for i in iw.short_items(listed, StoryTokens())] == [
            "Pier", "Ferry", "Dredger", "Port"]
        loose = listed.replace("1. **Port opens a computing hall**", "**Port opens a computing hall**")
        assert "Port" not in [
            i.headline.split()[0] for i in iw.short_items(loose, StoryTokens())]

    def test_of_two_items_on_one_story_the_first_is_told_whole(self):
        # Dec 28, Tesla's rehearsal: the UK household-power plan was two items.
        digest = DIGEST.replace(
            "### Also Today", "4. **Ostby ferry line opens to a hidden levy**\n"
            "   Blue Strait runs it. Source: https://five.example/ferry\n\n### Also Today")
        items = list(lw.numbered_items(digest))
        assert [i.headline[:5] for i in iw.short_items(digest, StoryTokens())] == ["Pier ", "Ferry"]
        # ... from the second one's article too, so the overlap pass sees one story.
        arts = [*_articles(), {"title": "Ferry to Ostby opens", "url": "https://five.example/ferry",
                               "source_name": "Five", "full_text": FERRY}]
        found = iw.item_candidates(items[2], items, arts, StoryTokens())
        assert [a["url"] for a in found] == ["https://three.example/ferry", "https://five.example/ferry"]

    def test_another_items_article_stays_with_that_item(self):
        items = list(lw.numbered_items(DIGEST))
        arts = _articles()
        arts[0]["title"] = "Pier 4 crane lifts Harbor's rovers"  # the lead's own article
        arts.append({"title": "Westhaven's Pier 4 crane to unload turbines", "source_name": "Six",
                     "url": "https://six.example/pier"})
        found = iw.item_candidates(items[1], items, arts, StoryTokens())
        assert [a["url"] for a in found] == ["https://two.example/crane", "https://six.example/pier"]

    def test_a_page_nobody_cites_tells_one_item(self):
        # Dec 27, Tesla: two posts on one feature, and one page that told both.
        digest = DIGEST.replace(
            "### Also Today", "4. **Pier 4 crane film draws a crowd**\n"
            "   Westhaven Port posted a film. Source: https://x.com/port/1\n\n"
            "5. **Pier 4 crane lifts turbine parts by voice**\n"
            "   Westhaven Port posted that it listens. Source: https://x.com/port/2\n\n### Also Today")
        items = list(lw.numbered_items(digest))
        page = {"title": "Pier 4 crane learns to lift parts by voice", "source_name": "Seven",
                "url": "https://seven.example/voice", "full_text": CRANE}
        told = {i.headline: [a["url"] for a in iw.item_candidates(i, items, [page], StoryTokens())]
                for i in items[1:]}
        assert {h for h, urls in told.items() if urls} == {"Pier 4 crane lifts turbine parts by voice"}

    def test_a_page_whose_fact_the_item_tells_is_read_with_it(self):
        # Dec 28, Tesla: "must secure regulatory approval by March 11" stood in
        # an item that credited Simply Wall St. The deadline was EVXL's, whose
        # headline shares no word with the item's; the new text lost it.
        digest = DIGEST.replace("passed its load test. Source", "passed its load test and needs "
                                "a licence by March 11. Source")
        page = {"title": "Westhaven has until March 11 for its licence", "source_name": "Nine",
                "url": "https://nine.example/licence", "full_text": CRANE}

        def _read(text, **more):
            items = list(lw.numbered_items(text))
            return [[a["url"] for a in iw.item_candidates(i, items, [*_articles(), {**page, **more}],
                                                          StoryTokens())] for i in items[1:3]]
        assert _read(digest) == [["https://two.example/crane", "https://nine.example/licence"],
                                 ["https://three.example/ferry"]]
        assert _read(DIGEST)[0] == ["https://two.example/crane"], "no fact of it stands in the item"
        # The pipeline's own copy is no reporting, and what the lead tells of is the lead's.
        assert _read(digest, recurrence_exempt=True)[0] == ["https://two.example/crane"]
        lead = digest.replace(LEAD, LEAD + " Westhaven grants its licence on March 11.")
        assert _read(lead)[0] == ["https://two.example/crane"]

    def test_the_leads_pages_stay_with_the_lead(self):
        # Dec 24, Tesla: "Two Cybercab deliveries completed on first day", a
        # post, came back as the lead's delivery told a second time.
        second = "4. **Second cap on rovers in Norland**\n   Harbor posted it. Source: https://x.com/h/2\n\n"
        digest = DIGEST.replace("### Also Today", second + "### Also Today")
        page = {"title": "Harbor and Norland argue over a cap on rovers", "source_name": "Eight",
                "url": "https://eight.example/caps", "full_text": CRANE}
        res = _write(digest, [*_articles(), page])
        assert [i.headline[:5] for i in res.items] == ["Pier ", "Ferry"]
        # A member of the lead's story whose headline shares nothing with item 1's.
        page["title"] = "Second cap: what rovers may still do in the north"
        members = LeadStory(seed=0, members=[0], outlets=4, member_articles=[page])
        assert len(_write(digest, [*_articles(), page], story=members).items) == 2

    def test_the_leads_story_once_more_from_the_leads_page_stays(self):
        # Dec 24, SpaceX: item 6 cited the lead's own article.
        again = ("4. **Harbor holds to its cap in Norland**\n   It did. Source: https://one.example/caps\n\n")
        arts = _articles()
        arts[0]["full_text"] = CRANE
        res = _write(DIGEST.replace("### Also Today", again + "### Also Today"), arts)
        assert [i.headline[:5] for i in res.items] == ["Pier ", "Ferry"]

    def test_no_more_items_than_the_show_allows_and_none_without_a_page(self):
        assert _write(most=0).digest == DIGEST
        res = _write(most=1)
        assert [i.headline[:4] for i in res.items] == ["Pier"]
        arts = _articles()
        arts[1].update(url="https://x.com/port/1", source_kind="x_post")
        res = _write(DIGEST.replace("https://two.example/crane", "https://x.com/port/1"), arts, most=1)
        assert [i.headline[:5] for i in res.items] == ["Ferry"]


class TestTheNewItems:
    def test_each_is_told_from_its_own_article_and_the_rest_is_untouched(self):
        res = _write()
        assert [r.rewritten for r in res.results] == [True, True]
        new = {i.headline: i for i in lw.numbered_items(res.digest)}
        crane = new["Pier 4 crane passes its load test"]
        ferry = new["Ferry line to Ostby opens with a hidden cost"]
        assert "holding 410 tons for ten minutes" in crane.body and "nine days to two" in crane.body
        assert "a fuel levy, $9 on every car" in ferry.body
        assert ferry.head.endswith("** — Three")
        assert crane.urls == ["https://two.example/crane"]
        old, out = DIGEST.split("\n"), res.digest.split("\n")
        for keep in (old[:9], old[old.index("### Also Today"):]):
            assert "\n".join(keep) in res.digest
        assert len(out) == len(old) + 2  # the Source lines stand on their own

    def test_the_prompt_asks_for_an_item_and_names_the_rest_of_the_episode(self):
        prompts = []
        _write(prompts=prompts)
        write = [p for p in prompts if p.startswith("You write")]
        assert all(p.startswith("You write one story of Orbit Daily") for p in write)
        crane = next(p for p in write if "THE ITEM'S HEADLINE" in p and _headline(p).startswith("Pier"))
        told = crane.split("TOLD ELSEWHERE", 1)[1]
        assert f"Harbor caps rover speeds in Norland: {LEAD}" in told and "Ferry line to Ostby" in told
        assert f"never over {iw.ITEM.max_words} words" in crane
        assert iw.ITEM.quotes in crane and iw.ITEM.room in crane

    def test_the_metrics_add_up_the_items_written_again(self):
        m = _write().metrics
        assert m["item_writer_tried"] == m["item_writer_rewritten"] == 2
        assert m["item_writer_words_after"] > 3 * m["item_writer_words_before"]
        assert m["item_writer_facts_after"] > m["item_writer_facts_before"]

    def test_every_sentence_has_its_own_ledger_entry(self):
        res = _write()
        entries = [e for r in res.rewritten for e in r.entries]
        assert len({e["id"] for e in entries}) == len(entries) == len(CRANE_TOLD) + len(FERRY_TOLD)
        assert {e["source_url"] for e in entries} == {"https://two.example/crane",
                                                      "https://three.example/ferry"}


class TestAnItemStays:
    def test_when_its_page_was_not_read(self):
        arts = _articles()
        arts[1].pop("full_text")
        res = _write(arts=arts)
        assert [r.rewritten for r in res.results] == [False, True]
        assert "characters of reporting" in res.results[0].reason
        assert "The crane at Pier 4 passed its load test. Source: https://two.example/crane" in res.digest

    def test_when_its_call_fails_and_the_others_do_not_wait_for_it(self):
        res = _write(stories={"Pier 4 crane": TimeoutError("90s")})
        assert [r.rewritten for r in res.results] == [False, True]
        assert res.results[0].reason == "error: TimeoutError: 90s"

    def test_when_the_new_one_tells_no_more(self):
        one = [CRANE_TOLD[0], ("The crane stands 94 meters tall", "The crane is 94 meters tall.",
                               "It stands 94 meters tall.")]
        told = "The crane at Pier 4 passed its load test."
        digest = DIGEST.replace(told, told + " It held 410 tons for 10 minutes on Tuesday, and it stands "
                                "94 meters tall over the port of Westhaven.")
        res = _write(digest=digest, stories={"Pier 4 crane": one})
        assert not res.results[0].rewritten
        assert res.results[0].reason == "it tells no more than the item did"


class TestOneTelling:
    def test_what_the_lead_tells_is_not_told_again(self):
        again = ("the ferry's passengers could watch",
                 "The new crane at Pier 4 lifted 410 tons on Tuesday, which the ferry's passengers could watch.",
                 "Harbor caps rovers in Norland at 80 miles per hour.")
        res = _write(stories={"Ferry line": [*FERRY_TOLD, again]})
        ferry = res.results[1]
        assert ferry.rewritten and "80 miles per hour" not in ferry.new_text

    def test_a_fact_two_items_hold_stays_with_the_first(self):
        again = ("The new crane at Pier 4 lifted 410 tons on Tuesday, which the ferry's passengers could watch",
                 "The new crane at Pier 4 lifted 410 tons on Tuesday.",
                 "The new crane at Pier 4 passed its load test on Tuesday, holding 410 tons.")
        res = _write(stories={"Ferry line": [*FERRY_TOLD, again]})
        crane, ferry = res.results
        assert "410 tons" in crane.new_text and "410 tons" not in ferry.new_text
        assert ferry.rewritten
        assert (again[2], "another item tells it") in ferry.draft.dropped
        assert res.digest.count("410 tons") == 1


class TestThePass:
    """run_show's step: the episode never depends on it."""

    class _Metrics(dict):
        def record(self, key, value):
            self[key] = value

    class _Config:
        name = "Orbit Daily"
        slug = "orbit"
        item_writer = 8
        digest_overlap_exempt_sections: list = []
        digest_overlap_claiming_sections: list = []

    @pytest.fixture
    def run(self, monkeypatch):
        import engine.generator as generator
        import run_show
        from engine import claims
        old = {"id": "old", "claim": "x", "source_url": "https://two.example/crane",
               "episode_span": "The crane at Pier 4 passed its load test."}
        lead = {"id": "lead1", "claim": "y", "source_url": "https://one.example/caps",
                "episode_span": "The letter to Senator Ana Ruiz is dated December 22."}
        stash = {"claims": [lead, old]}

        def _call(prompt, **kw):
            told = next(v for k, v in STORIES.items() if _headline(prompt).startswith(k))
            return (_answers(told)[0 if "You are the researcher" in prompt else 1],
                    {"model": kw["model"], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})

        monkeypatch.setattr(generator, "_call_grok", _call)
        monkeypatch.setattr(generator, "peek_combined_script", lambda: None)
        monkeypatch.setattr(run_show, "_pipeline_budget_remaining", lambda: 3600.0)
        monkeypatch.setattr(lw, "read_more", lambda candidates, pages: 0)
        monkeypatch.setattr(claims, "peek_stashed_claims", lambda: stash["claims"])
        monkeypatch.setattr(claims, "restore_stashed_claims", lambda c: stash.update(claims=c))

        def _run(digest=DIGEST, tokens=True, tracker=None):
            metrics = self._Metrics()
            out = run_show._write_short_items(
                digest, self._Config(), metrics, articles=_articles(), story=None,
                tokens=StoryTokens() if tokens else None, notes={0: "", 9: "gone"},
                episode_date=DAY, tracker=tracker)
            return out, metrics

        return _run, stash, monkeypatch

    def test_the_new_items_ship_with_their_ledger_and_their_readings(self, run, caplog):
        _run, stash, _mp = run
        with caplog.at_level("INFO"):
            out, metrics = _run()
        assert "nine days to two" in out and "a fuel levy" in out
        assert metrics["item_writer_rewritten"] == 2
        assert metrics["item_research_model"] == lw.RESEARCHER[0]
        ids = [c["id"] for c in stash["claims"]]
        assert ids[0] == "lead1" and "old" not in ids
        assert len(ids) == 1 + len(CRANE_TOLD) + len(FERRY_TOLD)
        assert "the item it replaced: The crane at Pier 4 passed its load test." in caplog.text

    def test_every_call_is_on_the_episodes_bill(self, run):
        from engine.tracking import create_tracker
        _run, _stash, _mp = run
        tracker = create_tracker("orbit", 1)
        _run(tracker=tracker)
        text = json.dumps(tracker, default=str)
        assert "item_research" in text and "item_writer" in text

    @pytest.mark.parametrize("fault", ["script", "time", "error"])
    def test_the_digest_ships_as_it_was(self, run, fault):
        _run, stash, mp = run
        import engine.generator as generator
        import run_show
        if fault == "script":
            mp.setattr(generator, "peek_combined_script", lambda: "a script")
        elif fault == "time":
            mp.setattr(run_show, "_pipeline_budget_remaining", lambda: 2500.0)
        else:
            mp.setattr(iw, "write_items", lambda *a, **k: 1 / 0)
        before = list(stash["claims"])
        assert _run()[0] == DIGEST and stash["claims"] == before

    def test_a_run_without_the_story_tokens_leaves_the_items(self, run):
        assert run[0](tokens=False)[0] == DIGEST

    def test_the_flagships_opt_in_and_nobody_else(self):
        from engine.config import ShowConfig, load_config
        assert ShowConfig.__dataclass_fields__["item_writer"].default == 0
        on = {p.stem for p in (ROOT / "shows").glob("*.yaml")
              if not p.name.startswith("_") and "\nitem_writer: " in p.read_text(encoding="utf-8")}
        # Jan 1 2027: the two science shows as well (non-flagship review).
        # Jan 2 2027: Models & Agents, ten because an item on a preprint's page
        # is one of them at any length (tests/test_open_items_2027_01_02.py).
        assert on == {"spacex", "tesla", "planetterrian", "fascinating_frontiers", "models_agents"}
        for slug in on:
            config = load_config(str(ROOT / "shows" / f"{slug}.yaml"))
            assert config.item_writer == {"spacex": 12, "tesla": 8, "models_agents": 10}.get(slug, 8)
            # The script is written after the digest on these shows; one that
            # came with it would tell the items this step replaces.
            assert config.llm.podcast_model and config.llm.podcast_model != config.llm.model

    def test_it_runs_once_the_lead_is_written(self):
        code = (ROOT / "run_show.py").read_text(encoding="utf-8")
        lead = code.index("x_thread = _write_lead_item(")
        items = code.index("x_thread = _write_short_items(")
        assert lead < items < code.index("# Extract the daily hook (headline) from the digest")


class TestTheBench:
    def test_every_day_has_its_digest_and_an_article_for_its_items(self):
        days = json.loads((ROOT / "tests/fixtures/item_bench_2026_12.json").read_text(encoding="utf-8"))["days"]
        assert {d["show"] for d in days} == {"spacex", "tesla"}
        for day in days:
            digest = ROOT / day["digest"]
            if not day.get("digest_text") and not digest.is_file():
                continue  # an episode's text can be corrected or withdrawn
            text = day.get("digest_text") or digest.read_text(encoding="utf-8")
            items = list(lw.numbered_items(text))
            assert any(iw.item_candidates(i, items, day["articles"], StoryTokens())
                       for i in iw.short_items(text, StoryTokens()))
