"""The eight open items of the Jan 1 2027 non-flagship review, built on Jan 2
(Patrick: "Do all 8 please").

Review: docs/reviews/non_flagship_review_2027_01_01.md, section 5, and
docs/reviews/open_items_2027_01_02.md for what each became.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import pytest

from engine import essay_writer as ew
from engine import reading_copy as rc
from engine.config import ShowConfig, load_config
from engine.lead_story import StoryTokens

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "shows" / "prompts"
SCIENCE = {"planetterrian": "Science Deep Dive", "fascinating_frontiers": "Cosmic Deep Dive"}


def _p(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. The essay writer, on the days the digest's essay cannot be read
# ---------------------------------------------------------------------------

LONG = ("Most people assume exercise helps the brain through blood flow alone. The study followed forty adults "
        "for twelve weeks and measured the protein in their blood before and after each session. It rose after "
        "every session and stayed raised for a day. Muscle releases vesicles that carry a protein to neurons.")
DIGEST = f"""# Science Daily

> **A vesicle carries a muscle protein to the brain.**

### Top 12 Science & Health Discoveries

1. **Exercise sends a protein to the brain — Outlet One**
   The lead is told here in a sentence of its own. Source: https://one.example/lead

2. **A leaf extract protects neurons in mice — Outlet Three**
   The extract protected neurons in forty mice over twelve weeks. Source: https://three.example/leaf

### Planetterrian Spotlight

A clinic in Oslo tested a new hearing implant on sixty adults, and fifty-one of them could follow speech in noise after a month, against nineteen before. The clinic plans a larger trial in March with three hundred people in four countries. Source: https://five.example/implant

### Science Deep Dive: How a vesicle travels

{LONG} Source: https://one.example/lead

---
"""
QUESTION = "How does a protein made in muscle get past the wall around the brain?"
PAGE = ("The wall around the brain is a layer of cells joined so tightly that most proteins in the blood cannot "
        "pass between them. A vesicle is a bubble of fat a cell pinches off, and it can carry a protein inside "
        "it. Cells of the wall take such bubbles in on the blood side and release them on the brain side, which "
        "is how some hormones cross. In a 2019 study of mice, labelled vesicles from muscle were found in brain "
        "tissue two hours after they entered the blood. The protein inside them was still whole. ") * 6
TOLD = [
    ("most proteins in the blood cannot pass between them",
     "A tight layer of cells surrounds the brain, and nearly every protein in the blood is stopped there.",
     "what stops it"),
    ("A vesicle is a bubble of fat a cell pinches off",
     "Muscle has a way round that: a cell can pinch off a small fatty bubble with the protein packed inside.",
     "what carries it"),
    ("take such bubbles in on the blood side and release them on the brain side",
     "The barrier's own cells swallow the bubble where the blood runs and let it go again toward the brain.",
     "how it crosses"),
    ("labelled vesicles from muscle were found in brain tissue two hours after",
     "Mice showed it in 2019, when tagged bubbles that began in muscle turned up in their brains within two hours.",
     "how we know"),
    ("The protein inside them was still whole",
     "The protein inside the bubbles was whole when it got there, the same study found.", "what arrives"),
    ("which is how some hormones cross",
     "Some hormones cross the wall around the brain in bubbles of this kind as well.", "what else does"),
]


def _rewrite(digest=DIGEST, section="Science Deep Dive"):
    found = [{"title": "How vesicles cross the wall around the brain", "url": "https://explain.example/vesicles",
              "source_name": "Explain", "published_date": "2026-11-02", "full_text": PAGE}]
    return ew.rewrite_essay(
        digest, show_name="Science Daily", episode_date=dt.date(2027, 1, 2), articles=[], tokens=StoryTokens(),
        research=lambda _p: json.dumps({"questions": [{"question": QUESTION, "search": "vesicle blood brain barrier"}]}),
        write=lambda _p: json.dumps({"answer": "Inside a bubble of fat the wall's own cells carry across.",
                                     "steps": ["what stops it", "what carries it", "how it crosses"],
                                     "story": [{"step": s, "text": t, "source": 1, "quote": q} for q, t, s in TOLD]}),
        check=lambda _p: '{"wrong": []}', search=lambda _q, _w: found, read=lambda _pages, _q, _w: None,
        section=section)


class TestWhichEssay:
    def test_the_first_one_as_before(self):
        assert ew.find_essay(DIGEST).section == "Planetterrian Spotlight"

    def test_the_one_the_show_names(self):
        essay = ew.find_essay(DIGEST, "Science Deep Dive")
        assert essay.section == "Science Deep Dive" and essay.body.startswith("Most people assume")
        assert ew.find_essay(DIGEST, "Cosmic Deep Dive") is None

    @pytest.mark.parametrize("slug, section", sorted(SCIENCE.items()))
    def test_the_science_shows_name_theirs(self, slug, section):
        config = load_config(ROOT / "shows" / f"{slug}.yaml")
        assert config.essay_writer is True and config.essay_writer_section == section
        assert config.essay_writer_when_retold is True
        assert config.reading_copy_essay_once is True  # what is left to the page when the writer fails

    def test_the_flagships_write_theirs_every_day(self):
        assert ShowConfig.__dataclass_fields__["essay_writer_when_retold"].default is False
        for slug in ("spacex", "tesla"):
            config = load_config(ROOT / "shows" / f"{slug}.yaml")
            assert config.essay_writer and not config.essay_writer_when_retold and config.essay_writer_section == ""


class TestAnEssayTheHostCannotRead:
    def test_one_that_tells_a_told_story(self):
        assert rc.essay_to_write(DIGEST, "Science Deep Dive") == "it tells a story the episode has told"

    def test_one_of_its_own_stands(self):
        own = DIGEST.replace(f"{LONG} Source: https://one.example/lead", f"{LONG} Source: https://nine.example/own")
        assert rc.essay_to_write(own, "Science Deep Dive") == ""
        # The Spotlight is a story of its own here, and is not the section asked about.
        assert rc.essay_to_write(DIGEST, "Planetterrian Spotlight") == ""

    def test_one_a_checker_took_most_of(self):
        thin = DIGEST.replace(f"{LONG} Source: https://one.example/lead",
                              "Muscle releases vesicles. Source: https://nine.example/own")
        assert rc.essay_to_write(thin, "Science Deep Dive") == "3 words of it are left"

    def test_a_digest_without_the_section_asks_for_nothing(self):
        assert rc.essay_to_write(DIGEST.split("### Science Deep Dive")[0], "Science Deep Dive") == ""

    def test_the_run_asks_before_it_searches(self):
        code = (ROOT / "run_show.py").read_text(encoding="utf-8")
        body = code[code.index("def _write_essay("):code.index("def _read_again(")]
        assert body.index("essay_to_write(x_thread, section)") < body.index("ew.rewrite_essay(")
        assert "the digest's essay stands" in body
        # And once more after the second reading, for an essay it took most of.
        main = code[code.index("_essay_after = bool("):code.index("# And the opening line, beside its story")]
        assert main.index("_read_again(") < main.index("if _essay_after:") < main.index("_write_essay(")


class TestTheEssayWrittenAgain:
    def test_it_takes_the_named_sections_place(self):
        res = _rewrite()
        assert res.rewritten, (res.reason, res.draft and res.draft.dropped)
        assert "A clinic in Oslo tested a new hearing implant" in res.digest  # the Spotlight is untouched
        assert "Most people assume exercise helps the brain" not in res.digest
        essay = ew.find_essay(res.digest, "Science Deep Dive")
        assert essay.body.startswith(QUESTION) and "https://explain.example/vesicles" in essay.urls

    def test_the_heading_loses_the_old_essays_topic(self):
        res = _rewrite()
        assert "### Science Deep Dive\n" in res.digest and "How a vesicle travels" not in res.digest

    def test_the_new_essay_is_one_the_host_can_read(self):
        assert rc.essay_to_write(_rewrite().digest, "Science Deep Dive") == ""
        copy = rc.build(_rewrite().digest, essay_once=True)
        assert "=== Science Deep Dive ===" in copy.text and QUESTION in copy.text

    def test_a_flagship_heading_is_left_as_it_is(self):
        # No section named: the first essay is written and its heading kept whole.
        topic = DIGEST.replace("### Planetterrian Spotlight", "### Planetterrian Spotlight: An implant")
        assert "### Planetterrian Spotlight: An implant" in _rewrite(topic, section="").digest

    @pytest.mark.parametrize("slug", sorted(SCIENCE))
    def test_the_script_asks_the_question_as_it_stands(self, slug):
        text = _p(f"{slug}_podcast.txt")
        assert "the question is asked as it stands, with nothing before it" in text


# ---------------------------------------------------------------------------
# 2. A preprint told in plain words
# ---------------------------------------------------------------------------

from engine import item_writer as iw  # noqa: E402
from engine import lead_writer as lw  # noqa: E402
from tests import test_item_writer_2026_12_28 as items  # noqa: E402

#: The crane item as a preprint would have it: long, and in its field's words.
ABSTRACT = ("In murine models carrying COL4A1/2 variants, elevated MMP2 and MMP9 activity was measured in "
            "endothelial cells, plasma and cerebrovasculature, and the gelatinase inhibitor SB-3CT normalized "
            "activity, restored tight junction integrity and reduced intracerebral haemorrhage burden. ") * 2
PREPRINT = items.DIGEST.replace(
    "The crane at Pier 4 passed its load test. Source: https://two.example/crane",
    f"{ABSTRACT}Source: https://www.biorxiv.org/content/10.1/2026.12.30.1v1")


def _preprint_articles():
    arts = items._articles()
    arts[1]["url"] = "https://www.biorxiv.org/content/10.1/2026.12.30.1v1"
    return arts


class TestAPreprintInPlainWords:
    def test_the_writer_is_told_who_listens_only_where_the_show_asks(self):
        assert iw.PLAIN not in iw.ITEM.room and iw.PLAIN_ITEM.room == iw.ITEM.room + iw.PLAIN
        assert "has no training in the field" in iw.PLAIN and "laboratory name is left out" in iw.PLAIN
        # Said by shape: the note carries no sentence a model could copy out.
        assert "“" not in iw.PLAIN and '"' not in iw.PLAIN
        assert iw.PLAIN_ITEM.max_words == iw.ITEM.max_words

        def prompt(depth):
            return lw.writer_prompt(show_name="Science Daily", episode_date=dt.date(2027, 1, 2),
                                    headline="A headline", hook="", facts=[], depth=depth)
        assert iw.PLAIN.strip() in prompt(iw.PLAIN_ITEM) and iw.PLAIN.strip() not in prompt(iw.ITEM)

    def test_an_item_from_a_preprints_page_is_written_again_at_any_length(self):
        tokens = StoryTokens()
        assert len(ABSTRACT.split()) > iw.TOLD_WORDS
        heads = lambda **kw: [i.headline for i in iw.short_items(PREPRINT, tokens, **kw)]  # noqa: E731
        assert "Pier 4 crane passes its load test" not in heads()
        assert "Pier 4 crane passes its load test" in heads(plain=True)
        # A long item from a page written for readers is left alone, plain or not.
        long_news = items.DIGEST.replace("The crane at Pier 4 passed its load test.", "A word. " * 70)
        assert "Pier 4 crane passes its load test" not in [
            i.headline for i in iw.short_items(long_news, tokens, plain=True)]

    def test_lab_names_count_where_the_show_draws_a_line(self):
        item = next(i for i in lw.numbered_items(PREPRINT) if i.headline.startswith("Pier 4"))
        news = item.__class__(**{**item.__dict__, "urls": ["https://two.example/crane"]})
        assert iw.for_the_field(item) and not iw.for_the_field(news)
        assert iw.for_the_field(news, codes_max=2)  # COL4A1/2, MMP2, MMP9, SB-3CT

    def test_the_plainer_telling_is_kept_though_it_tells_less(self):
        # The crane fixture's four sentences stand in for the plain telling: fewer words than the abstract.
        out = items._write(PREPRINT, arts=_preprint_articles(), plain=True, codes_max=2)
        crane = next(r for i, r in zip(out.items, out.results) if i.headline.startswith("Pier 4"))
        assert crane.rewritten, crane.reason
        assert len(crane.new_text.split()) < len(ABSTRACT.split())
        assert "SB-3CT" not in out.digest and "holding 410 tons for ten minutes" in out.digest
        # Without the setting the same rewrite is turned down for telling less.
        assert "Pier 4 crane passes its load test" not in [
            i.headline for i in items._write(PREPRINT, arts=_preprint_articles()).items]

    def test_a_telling_still_in_lab_names_is_not_kept(self):
        line = "MMP2, MMP9 and SB-3CT were measured in COL4A1/2 mice"
        arts = _preprint_articles()
        arts[1]["full_text"] += f" {line}."
        coded = [*items.CRANE_TOLD, (line, f"{line}.", f"{line} at the port.")]
        out = items._write(PREPRINT, arts=arts, stories={"Pier 4 crane": coded}, plain=True, codes_max=2)
        crane = next(r for i, r in zip(out.items, out.results) if i.headline.startswith("Pier 4"))
        assert not crane.rewritten and crane.reason == "it is still told in lab names", (crane.reason, crane.new_text)
        assert "SB-3CT" in out.digest  # the digest's own item stands; the reading copy decides on it

    @pytest.mark.parametrize("slug", sorted(SCIENCE))
    def test_the_science_shows_ask_for_it(self, slug):
        assert load_config(ROOT / "shows" / f"{slug}.yaml").item_writer_plain_words is True

    def test_nobody_else_does(self):
        assert ShowConfig.__dataclass_fields__["item_writer_plain_words"].default is False
        for slug in ("spacex", "tesla"):
            assert load_config(ROOT / "shows" / f"{slug}.yaml").item_writer_plain_words is False


# ---------------------------------------------------------------------------
# 8. The narrative shows: the lesson said once
# ---------------------------------------------------------------------------

from engine import narrative_meta as nm  # noqa: E402

PROMPTS = ROOT / "shows" / "prompts"
BRIEF = """### Segment 5 — The Aftermath
The ministry closed the window in September.

### Segment 6 — The Lesson
{first} Anyone setting a payment like that can check whether the rate steps down by itself. What would
you leave in place until a minister acts?

### Sources
- [example.org](https://example.org/a) — A page
"""


class TestTheLessonSaidOnce:
    @pytest.mark.parametrize("name", ["unintended_consequences_podcast.txt", "first_principles_podcast.txt"])
    def test_the_script_has_no_length_to_reach_in_the_lesson(self, name):
        pod = (PROMPTS / name).read_text()
        # The brief's lesson runs about 70 words; a 100-160 word lesson was the second telling.
        assert not re.search(r"(?:100 to 160|one hundred to one hundred sixty)", pod)
        assert "It has no length to reach, and three sentences are a whole lesson." in pod
        assert "none is a maxim" in pod

    def test_the_uc_script_invents_no_present_day_case(self):
        pod = (PROMPTS / "unintended_consequences_podcast.txt").read_text()
        assert "name a present-day situation that exhibits the same dynamic" not in pod
        assert "the script does not invent one" in pod

    def test_the_uc_brief_opens_the_lesson_on_the_check(self):
        ep = (PROMPTS / "unintended_consequences_episode.txt").read_text()
        assert "The lesson opens on the check itself." in ep
        assert "no sentence of the lesson has the case as its subject" in ep
        # The line that asked for a sentence of recap (24 of 32 December lessons opened on one).
        assert "Each principle is tied to THIS case by naming its actor" not in ep
        assert "never re-tells an event, a figure or a finding" in ep

    def test_a_lesson_that_opens_on_the_case_is_counted(self):
        recap = "When the ministry set one high tariff, builders rushed the last month."
        check = "Ask whether a payment steps down by itself before the queue forms."
        assert nm.lesson_opens_on_the_case(BRIEF.format(first=recap)) is True
        assert nm.lesson_opens_on_the_case(BRIEF.format(first=check)) is False
        assert nm.lesson_opens_on_the_case("### Segment 1 — The Cold Open\nA story.\n") is None
        assert len(nm.lesson_sentences(BRIEF.format(first=recap))) == 3  # the Sources list is not the lesson

    def test_reading_the_lesson_changes_nothing(self):
        brief = BRIEF.format(first="When the ministry set one high tariff, builders rushed.")
        assert nm.strip_source_bookkeeping(brief) == (brief, 0)


# ---------------------------------------------------------------------------
# 5. An explainer built around a story the brief already told
# ---------------------------------------------------------------------------

from engine import digest_lint as dl  # noqa: E402

FLEET = """# Offshore North
**Week ending:** December 14, 2026
> **A sailmaker dressed almost half the fleet.**

### The Fleet
Northwind Sails equipped 43 percent of the Harbour Race fleet and swept the podium in the forty-foot class. The loft recorded first, second and third there for the third edition running. Its founder, Ingrid Solberg, opened the workshop in a former cannery in Lunenburg in 1998 with two sewing machines. Eleven cutters work there now, and the laminate arrives by rail from a mill in Quebec every second Thursday. A winter order book of ninety mainsails keeps the floor busy until April, when the apprentices sit their rigging exams. Source: [example.org](https://example.org/sails)

The race committee opened entries for the spring series on December 12, and sixty boats are expected. Source: [example.org](https://example.org/entries)

## The Canadian Boat
The boat sat at her berth in Gosport on December 13 with no outings since.

## Plain Sailing
{explainer}

## The Countdown
One story to watch is the spring series entry list.
"""
CONCEPT = ("A sail is cut flat or full, and the difference is how much curve the cloth holds when the wind fills it. "
           "A full sail pulls harder in light air. A flat one spills less power when the breeze builds, which is "
           "why a crew changes the halyard tension and the sheet lead before it changes the sail. Battens hold the "
           "shape between gusts.")
AROUND_A_STORY = ("Sail design is a trade between power, weight and how long the cloth lasts. In the Harbour Race, "
                  "Northwind Sails equipped 43 percent of the fleet and swept the podium in the forty-foot class. "
                  "That share shows how one loft can shape a race. The loft recorded first, second and third in "
                  "that class for the third edition running. A solo skipper counts the hours a repair costs.")

BRIEFING = """# Environmental Intelligence

### Lead Story
Environment and Climate Change Canada fined Siltech Corporation $400,000 on December 3 for selling a substance without prior notification. Routine inspections in March 2023 identified the July 2022 sale. Source: [canada.ca](https://example.org/release)

### Regulatory & Policy Watch
1. **Ontario finalizes its pricing amendments:** Clear Blue Markets
   Ontario pinned each Emissions Unit to the federal minimum. Source: [example.org](https://example.org/ontario)

### Practitioner Deep Dive
{dive}

### Action Items
- Check notification records back to 2022.
"""
SAME_RELEASE = ("The December 3 release from Environment and Climate Change Canada fined Siltech Corporation "
                "$400,000 for selling a substance without prior notification. It states that routine inspections "
                "in March 2023 identified the July 2022 sale. A notice is required ninety days before the activity.")
ANOTHER_DOCUMENT = ("Directive 58 sets the sampling interval for a produced-water pond at one sample a quarter. The "
                    "operator files the results within thirty days of the quarter's end. A missed interval is "
                    "reported on the form the directive appends.")


class TestAnExplainerAroundAToldStory:
    def test_an_explainer_of_a_concept_passes(self):
        digest = FLEET.format(explainer=CONCEPT)
        assert dl.retold_sentences(digest, "Plain Sailing", CONCEPT) == []
        finding = dl.lint_explainer_distinct(digest, {})
        assert finding.note == "" and finding.metrics["explainer_retold_sentences"] == 0

    def test_one_built_around_a_story_is_sent_back(self):
        digest = FLEET.format(explainer=AROUND_A_STORY)
        # Most of its words are its own, so the vocabulary measure passes it.
        assert dl.explainer_retell(digest)[0] < dl.EXPLAINER_RETELL_MAX
        finding = dl.lint_explainer_distinct(digest, {})
        assert finding.metrics["explainer_retold_sentences"] >= dl.ESSAY_RETOLD_SENTENCES
        assert "built around a story this brief already told" in finding.note
        assert "none of this week's stories" in finding.note

    def test_one_sentence_is_a_bridge(self):
        one = CONCEPT + " Northwind Sails equipped 43 percent of the Harbour Race fleet this month."
        finding = dl.lint_explainer_distinct(FLEET.format(explainer=one), {})
        assert finding.metrics["explainer_retold_sentences"] == 1 and finding.note == ""

    def test_a_deep_dive_from_the_leads_own_release_is_sent_back(self):
        finding = dl.lint_deep_dive_retold(BRIEFING.format(dive=SAME_RELEASE))
        assert finding.metrics["deep_dive_retold_sentences"] >= 2
        assert "tells again what the stories above it told" in finding.note
        assert "leave the section out" in finding.note

    def test_a_deep_dive_from_another_document_passes(self):
        finding = dl.lint_deep_dive_retold(BRIEFING.format(dive=ANOTHER_DOCUMENT))
        assert finding.note == "" and finding.metrics["deep_dive_retold_sentences"] == 0
        assert dl.lint_deep_dive_retold("# A digest\n\n### Lead Story\nA story.\n") is None

    def test_the_two_weekly_shows_run_it(self):
        assert "deep_dive_retold" in dl.LINTS and "deep_dive_retold" not in dl.CONTEXT_LINTS
        assert "deep_dive_retold" in load_config(ROOT / "shows" / "env_intel.yaml").digest_lints
        assert "explainer_distinct" in load_config(ROOT / "shows" / "offshore_north.yaml").digest_lints


# ---------------------------------------------------------------------------
# 6. The one-call shows: the map is a sentence; an item has no sentence floor
# ---------------------------------------------------------------------------

from engine import intros  # noqa: E402


class TestTheMapIsASentence:
    def test_a_segment_name_that_is_not_a_noun_is_never_set_in_bare(self):
        assert "a segment name that is not a noun" in intros._NEWS_MAP
        assert "the map says what that segment holds" in intros._NEWS_MAP
        # By shape: the instruction quotes no map and no segment's name.
        for name in ("On the Horizon", "On the Calendar", "Getting Around", "horizon", "calendar"):
            assert name not in intros._NEWS_MAP
        assert "a name the listener never hears again is left out" in intros._NEWS_MAP

    def test_the_map_is_not_asked_for_a_verb(self):
        # Tried on Jan 2 after a Modern Investing map of three topics and no
        # verb. The next rehearsal (Vancouver) wrote "After that," and three
        # topics, again with no verb, and it read well aloud. A rule the
        # model does not follow and the ear does not miss is not kept.
        assert "verb of its own" not in intros._NEWS_MAP

    def test_the_flagship_and_narrative_maps_are_as_they_were(self):
        assert "not a noun" not in intros._STORIES_MAP and "not a noun" not in intros._NARRATIVE_MAP

    def test_mag7_items_have_no_two_sentence_floor(self):
        digest = (PROMPTS / "mag7_digest.txt").read_text()
        # The floor wrote a second sentence that said the first again (Dec 30, Jan 1).
        assert "at least two sentences" not in digest
        assert "a story with one fact is one sentence in the Also Today run" in digest
        assert "never a heading with nothing under it" in digest


# --- 7. Models & Agents: the writers, and a paper told for a builder ---------

MA_DIGEST = """# Models & Agents
> **A looped four-billion-parameter model matches one nine times its size.**

**What You Need to Know:** One paragraph of context.
---
### Top Story
1. **Dory2.0 loops a small model to a larger one's score: arXiv**
Dory2.0 is a four-billion-parameter model whose score rises with the number of loops. Source: [arxiv.org](https://arxiv.org/abs/2612.00001)
---
### Model Updates
1. **Structured extraction errors in knowledge graphs: arXiv NLP**
Large language models have become the prevalent tool for building knowledge graphs from scientific literature, turning unstructured text into entity-relation graphs that enhance literature-based discovery, biomedical question answering, and drug repurposing across many fields of study and practice. Through cross-corpus error analyses, counterfactual experiments, and mechanistic analyses, the work shows that extraction errors are structured and that relations between supporting entities are extracted systematically worse than those of the protagonist. Source: [arxiv.org](https://arxiv.org/abs/2612.00002)

2. **OpenAI ships a desktop feature: The Verge**
OpenAI began rolling out a desktop feature to Pro users on macOS outside three regions, with Windows planned. The company said it is working to extend access to the restricted regions. A spokesperson described the feature as fast. It follows earlier posts that teased it. The rollout covers Business Premium users everywhere and the company gave no date for Windows. Source: [theverge.com](https://www.theverge.com/2026/12/15/openai-desktop)
"""


class TestModelsAgentsReadsItsStories:
    SLUG = "models_agents"

    def _cfg(self):
        from engine.config import load_config
        return load_config(str(ROOT / "shows" / f"{self.SLUG}.yaml"))

    def test_the_show_opts_in_to_the_whole_chain(self):
        cfg = self._cfg()
        assert cfg.lead_writer and cfg.second_reading and cfg.reading_copy
        assert cfg.reading_copy_essay_once and cfg.item_writer == 10 and cfg.item_writer_papers
        # No web search on this show, and the laboratory-name line is not for
        # it: a model's name is what a builder listens for.
        assert not cfg.missed_stories and not cfg.essay_writer
        assert not cfg.item_writer_plain_words and not cfg.reading_copy_codes_max
        # The script is written after the briefing, by its own call.
        assert cfg.llm.podcast_model and cfg.llm.podcast_model != cfg.llm.model

    def test_the_briefing_numbers_its_stories(self):
        brief = (PROMPTS / "models_agents_digest.txt").read_text(encoding="utf-8")
        assert brief.count("1. **[the story's actual headline") == 4
        assert brief.count("numbered list that starts again at 1 in this section") == 3
        assert "THE HOST READS THESE STORIES ALOUD AS THEY STAND" in brief
        # Said by shape: no specimen sentence for the model to copy.
        line = brief.split("THE HOST READS THESE STORIES ALOUD AS THEY STAND", 1)[1].split("\n", 1)[0]
        assert "“" not in line and '"' not in line

    def test_the_writers_find_the_numbered_stories(self):
        found = list(lw.numbered_items(MA_DIGEST))
        assert [i.section for i in found] == ["Top Story", "Model Updates", "Model Updates"]
        assert found[0].headline.startswith("Dory2.0")

    def test_the_script_brief_reads_and_keeps_its_anchors(self):
        text = (PROMPTS / "models_agents_podcast.txt").read_text(encoding="utf-8")
        assert "<<include: _shared/finished_stories.txt>>" in text
        assert "content_discipline.txt" not in text
        assert "THE LEAD, TOLD WHOLE" in text and "Read EVERY story of the briefing" in text
        # What the chapters and the close key off stays.
        assert 'must contain the exact phrase "pop the hood"' in text
        assert "Before we go" in text and "{closing_block}" in text and "{names_to_keep_block}" in text
        # Nothing asks the script for a count of items or sentences any more.
        for gone in ("3-5 items", "at least two, at most six", "SHAPE OF IDEAL STORY COVERAGE",
                     "AVOID EDITORIAL PADDING", "1,200 to 1,400 words"):
            assert gone not in text, gone
        assert text.count("HARD CEILING: 1,800 spoken words.") == 1
        assert self._cfg().llm.max_podcast_words == 1800

    def test_the_reading_copy_holds_every_numbered_story(self):
        copy = rc.build(MA_DIGEST, ledger=[], articles=[], date=dt.date(2026, 12, 30))
        assert copy.stories == 3
        assert "What You Need to Know" not in copy.text


class TestAPaperForABuilder:
    def _items(self):
        return list(lw.numbered_items(MA_DIGEST))

    def test_a_paper_is_one_whatever_its_length(self):
        tokens = items._tokens() if hasattr(items, "_tokens") else lw.StoryTokens()
        plain = iw.short_items(MA_DIGEST, tokens)
        papers = iw.short_items(MA_DIGEST, tokens, papers=True)
        assert [i.headline[:10] for i in plain] == []
        assert [i.headline[:10] for i in papers] == ["Structured"]
        # A long item from a newsroom's page is told already.
        assert all(iw.is_paper(i) for i in papers)

    def test_the_room_is_said_by_shape(self):
        assert iw.PAPER_ITEM.room.endswith(iw.PAPER) and iw.PAPER_ITEM.max_words == iw.ITEM.max_words
        assert "“" not in iw.PAPER and '"' not in iw.PAPER
        assert "has not read the paper" in iw.PAPER

    def test_words_to_a_sentence(self):
        long = "One two three four five six seven eight nine ten eleven twelve. Thirteen fourteen."
        assert iw.ear_load(long) == 7.0
        assert iw.ear_load("") == 0.0

    def test_a_rewrite_is_kept_only_when_it_is_no_longer_to_say(self):
        paper = self._items()[1]

        class Draft:
            def __init__(self, text):
                self.text = text

        class Res:
            def __init__(self, text):
                self.draft = Draft(text)

        short = ("The study read the errors of models that pull facts out of papers. Relations between a "
                 "paper's minor entities came out worse than those of its main one. The gap held across "
                 "several collections.")
        longer = paper.body.split(" Source:")[0] + " and on and on without a stop for many more words than before"
        orig = iw._verdict
        iw._verdict = lambda *a, **k: ""
        try:
            assert iw._worth_it(Res(short), paper, papers=True) == ""
            assert iw._worth_it(Res(longer), paper, papers=True) == "its sentences are no shorter to say"
            # Without the switch the same rewrite tells less, and the item stays.
            assert iw._worth_it(Res(short), paper) == "it tells no more than the item did"
        finally:
            iw._verdict = orig


# --- 3. Modern Investing: the brief asks for no picture and no length --------

class TestModernInvestingBrief:
    def _text(self):
        return (PROMPTS / "modern_investing_podcast.txt").read_text(encoding="utf-8")

    def test_no_segment_has_a_count_or_a_clock(self):
        text = self._text()
        assert not re.search(r"\d+-\d+ sentences", text)
        assert not re.search(r"\[[^\]\n]*\d+-\d+ seconds\]", text)
        assert "no segment has a number of sentences to reach" in text
        for gone in ("PACING & PRIORITIZATION", "14 minutes", "Spend 5-8 sentences",
                     "Target: 90-120 seconds of audio"):
            assert gone not in text, gone

    def test_a_picture_is_the_briefings_or_it_is_not_spoken(self):
        text = self._text()
        assert "A PICTURE IS THE BRIEFING'S OR IT IS NOT SPOKEN" in text
        assert "A THING IS NAMED BEFORE IT IS POINTED AT" in text
        assert "never reasoned out afresh" in text
        # What asked for an invented scene, a forced link or a forced pairing.
        for gone in ("friend over drinks", "feel like they're in the trade", "make the abstract concrete",
                     "CONTRAST creates interest", "Connect to historical context",
                     "Connect each tool to the day's strategy in your own words",
                     "Deliver the \"pro tip\" with conviction"):
            assert gone not in text, gone

    def test_the_sentence_that_aired_word_for_word_is_not_supplied(self):
        # Ep280 (Jan 1 2027) spoke the prompt's own specimen inside the pick.
        assert "this is a simulated trade for learning purposes" not in self._text()

    def test_what_the_show_must_say_is_still_asked_for(self):
        text = self._text()
        for kept in ("Patrick: Quick reminder, this show is education and entertainment, not financial advice.",
                     "I'm not a licensed financial advisor and this isn't financial advice.",
                     "{nasdaq_benchmark_line}", "{closing_block}", "speak it IN FULL",
                     "never cut", "The script never runs past 2,200 spoken words"):
            assert kept in text, kept


# --- 4. Финансы Просто and Привет, Русский! ---------------------------------

class TestARetryBarOfTheShowsOwn:
    """The script retry fired at an absolute 600 words, above both of the
    floors Финансы Просто pins (hard 450, publish 500): two of its four
    Mondays since Dec 1 2026."""

    def _bar(self, slug):
        from engine.config import load_config
        from engine.generator import _podcast_expansion_retry_threshold as bar
        llm = load_config(str(ROOT / "shows" / f"{slug}.yaml")).llm
        return bar(llm.min_podcast_words,
                   expand_below_target=bool(getattr(llm, "podcast_expand_below_target", False)),
                   publish_floor=int(getattr(llm, "min_podcast_publish_words", 0) or 0),
                   hard_floor=int(getattr(llm, "min_podcast_word_floor", 600) or 600))

    def test_the_default_is_what_it_was(self):
        from engine.generator import _podcast_expansion_retry_threshold as bar
        assert bar(1000) == bar(1000, hard_floor=600) == 660
        assert bar(800) == 600 and bar(800, hard_floor=0) == 600
        assert bar(1600, expand_below_target=True, hard_floor=450) == 1600

    def test_a_lower_hard_floor_lowers_the_bar_and_never_under_the_publish_line(self):
        from engine.generator import _podcast_expansion_retry_threshold as bar, publication_floor
        assert bar(1000, publish_floor=500, hard_floor=450) == 550
        for hard in (300, 450, 540, 550, 600, 700):
            for publish in (0, 400, 500, 540):
                got = bar(1000, publish_floor=publish, hard_floor=hard)
                assert got >= int(publication_floor(1000, publish) * 1.1)
                assert got >= min(600, int(hard * 1.1))

    def test_the_russian_shows(self):
        assert self._bar("finansy_prosto") == 550
        # Привет's hard floor is 550: its bar stays where the cut-off was.
        assert self._bar("privet_russian") == 600

    def test_the_call_hands_the_floor_over(self):
        code = (ROOT / "engine" / "generator.py").read_text(encoding="utf-8")
        at = code.index("_retry_threshold = _podcast_expansion_retry_threshold(")
        assert 'hard_floor=int(getattr(config.llm, "min_podcast_word_floor", 600) or 600)' in code[at:at + 600]

    def test_the_last_call_reads_the_same_bar(self):
        # The Jan 2 rehearsal: no retry at 567 words, then the publication
        # re-roll fired at its own absolute 600 and spent a call on a draft
        # every floor of the show would publish.
        code = (ROOT / "engine" / "generator.py").read_text(encoding="utf-8")
        at = code.index("_pub_band = ")
        band = code[at:at + 400]
        assert band.startswith("_pub_band = _podcast_expansion_retry_threshold(")
        assert "min_podcast_word_floor" in band and "min_podcast_publish_words" in band
        assert "max(600" not in band


class TestAWordsHistoryIsThePlans:
    def test_the_lesson_adds_nothing_to_an_origin_or_a_stress(self):
        text = (PROMPTS / "privet_russian_podcast.txt").read_text(encoding="utf-8")
        assert "say nothing about the word's history that the plan does not state" in text
        assert "a stress the plan does not mark is never guessed" in text
        assert "never a claim about where the word comes from" in text
        assert "Expand it into a fun spoken story" not in text
        assert "mini-adventure story" not in text
        # The chapter anchor stays.
        assert "something really cool about one of today's words" in text


# --- 7b. the second reading: two lines put right do not say one thing twice --

class TestPutRightOnce:
    A_OLD = "Defenses remain incomplete once an attacker can sustain high query volume."
    B_OLD = "The post notes that current mitigation approaches fail when query volume stays high for extended periods."
    A_NEW = "Defenses help, yet a September 2026 paper shows some fail once the copy gets more training."
    B_NEW = ("The post outlines how the technique copies model abilities without permission and notes some "
             "defenses fail once the copy gets more training.")
    FIRST = "A distillation attack sends large volumes of prompts to a target model and trains a rival on the answers."

    def _story(self, mended, sentences=None):
        from engine import second_reading as sr
        s = sr.Standing(headline="Distillation attacks: MarkTechPost",
                        sentences=sentences or [self.FIRST, self.A_OLD, self.B_OLD], unread=set())
        s.mended = dict(mended)
        return sr, s

    def test_a_run_of_the_same_words(self):
        from engine import second_reading as sr
        assert sr.same_run(self.A_NEW, self.B_NEW)
        assert not sr.same_run(self.FIRST, self.B_NEW)
        # A name six words long is not a statement.
        a = "It ran on a Texas Instruments TI-84 Plus CE Graphing Calculator last week."
        b = "The Texas Instruments TI-84 Plus CE Graphing Calculator has a slow processor."
        assert not sr.same_run(a, b)

    def test_of_two_lines_put_right_the_shorter_goes(self):
        sr, s = self._story({self.A_OLD: self.A_NEW, self.B_OLD: self.B_NEW})
        sr._once(s)
        assert s.mended == {self.A_OLD: "", self.B_OLD: self.B_NEW}
        assert s.refused == [(self.A_NEW, "the line beside it says it")]

    def test_a_line_put_right_onto_a_standing_line_goes(self):
        standing = "Some defenses fail once the copy gets more training, a September paper found."
        sr, s = self._story({self.A_OLD: self.A_NEW}, sentences=[self.FIRST, standing, self.A_OLD])
        sr._once(s)
        assert s.mended == {self.A_OLD: ""}

    def test_lines_that_say_different_things_both_stay(self):
        other = "New York's law now requires developers to report critical incidents within 72 hours."
        sr, s = self._story({self.A_OLD: self.A_NEW, self.B_OLD: other})
        sr._once(s)
        assert s.mended == {self.A_OLD: self.A_NEW, self.B_OLD: other} and not s.refused


class TestThePickIsNotTiedToALessonItDoesNotApply:
    """The Jan 2 rehearsal: an oil producer's pick "borrowing the
    retained-cash screen" the Spotlight had taught on two property trusts."""

    def test_the_tie_is_the_briefings(self):
        text = (PROMPTS / "modern_investing_podcast.txt").read_text(encoding="utf-8")
        assert "a link the briefing does not make is not made" in text
        assert "the pick refers to it by name only when the pick applies it" in text
        assert "Say which technique from today's Strategy Spotlight the pick demonstrates, in one clause." not in text
