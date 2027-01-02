"""Drift guards for the Sep 5 2026 network delivery review.

The operator's complaint: the flagships read as "narrative driven with
repetition that seems redundant". Four transcript audits traced it to
four mechanisms, each now guarded here:

1. The script stage copied the digest nearly verbatim, so a digest
   duplicate was an audio duplicate — `engine.digest_overlap` drops
   cross-section repeats before the script sees the digest.
2. Nothing measured density; `engine.script_audit` now records
   digest-verbatim share, repeated numeric facts, filler shapes and hook
   restatement per episode.
3. The memory section injected a MANDATORY "1-2 sentences of where this
   fits in the arc" on every story, contradicting the one-callback budget.
4. Prompts supplied worked example sentences that shipped verbatim.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import digest_overlap as do  # noqa: E402
from engine import script_audit as sa  # noqa: E402

TESLA_SHAPED = """# Tesla Shorts Time
**Date:** 2026-09-02
**REAL-TIME TSLA price:** $340.00 +1.2%

**Lexus is building a gigacast EV in China by twenty twenty-seven.**

━━━━━━━━━━━━━━━━━━━━
### Top 12 News Items
1. **Lexus will build an EV in China by 2027 using gigacasting tech: Top Gear Philippines**
   Lexus confirmed plans for a next-generation electric vehicle built in China starting 2027. The model will adopt gigacasting for the rear underbody, following Tesla's Model Y approach. Toyota executives said the Shanghai plant will be the first to use the process. Analysts at Bernstein expect the technique to cut part count by seventy percent.
   Source: https://www.topgear.com.ph/news/lexus-china-ev-gigacasting?utm_source=rss

2. **Tesla Now Uses Grok Think Fast 2.0 With Summer Update: Not A Tesla App**
   The Summer 2026 software update, version 2026.26 and later, introduces Grok Think Fast 2.0 for in-cabin voice interaction. Owners report faster responses to navigation and climate requests. The update also adds a new vehicle icon on the mini-map.
   Source: https://www.notateslaapp.com/news/grok-think-fast-summer-update

3. **Austrian Company Builds Automated NACS Charging Dock for Tesla Robotaxis: Not A Tesla App**
   An Austrian supplier demonstrated an automated dock that plugs a NACS connector into a parked robotaxi without a human. The prototype handles a Model Y in ninety seconds and is being pitched to fleet operators.
   Source: https://www.notateslaapp.com/news/austrian-nacs-dock

━━━━━━━━━━━━━━━━━━━━
## Tesla X Takeover: What's Hot Right Now
1. **Lexus adopts gigacasting for 2027 China-built EV** - Lexus confirmed its first use of large-scale casting on a next-generation electric vehicle built in China from 2027, adopting the Model Y rear underbody approach at its Shanghai plant, with Bernstein analysts expecting a seventy percent cut in part count.
2. **Grok Think Fast 2.0 rolls out in Summer 2026 update** - Vehicles on software version 2026.26 and later get Grok Think Fast 2.0 for in-cabin voice interaction, with owners reporting faster navigation and climate responses.
3. **Cybertruck owners report new wiper firmware** - A firmware note describes a revised wiper cadence for heavy rain on the Cybertruck, spotted by owners on the twenty twenty-six point twenty-six build.

━━━━━━━━━━━━━━━━━━━━
## Short Spot
**Automated NACS dock arrives before Tesla's own robotaxi solution: Not A Tesla App**
A third party shipped robotaxi charging automation before Tesla did, which raises the question of who owns the fleet-charging layer.
Source/Post: https://www.notateslaapp.com/news/austrian-nacs-dock

━━━━━━━━━━━━━━━━━━━━
### Tesla First Principles

Gigacasting is not a single machine but a supply-chain decision. The magic-wand number for a rear underbody is the aluminium alone. Every cast that scraps is a full part lost, not a stamping.

━━━━━━━━━━━━━━━━━━━━
Feedback welcome at @teslashortstime.
"""


class TestDigestCrossSectionDedupe:
    def test_drops_url_headline_and_body_duplicates_and_renumbers(self):
        result = do.dedupe_cross_section_items(TESLA_SHAPED, show_name="tesla")
        reasons = {d.title[:20]: d.reason for d in result.removed}
        assert result.count == 3, reasons
        # Same story re-headlined for X Takeover: caught on body vocabulary.
        assert any("Lexus adopts" in d.title and "body" in d.reason for d in result.removed)
        assert any("Grok Think Fast 2.0 rolls" in d.title for d in result.removed)
        # Short Spot re-using story 3's URL: caught on the source URL.
        assert any(d.section == "Short Spot" and d.reason == "same source URL" for d in result.removed)
        # The fresh Takeover item survives and is renumbered to 1.
        assert "1. **Cybertruck owners report new wiper firmware**" in result.text
        assert "Lexus adopts gigacasting" not in result.text
        # Top 12 untouched, essay untouched, sign-off untouched.
        assert "1. **Lexus will build an EV" in result.text
        assert "3. **Austrian Company" in result.text
        assert "Gigacasting is not a single machine" in result.text
        assert "Feedback welcome" in result.text

    def test_preamble_hook_is_not_an_item(self):
        # The bold hook restates the lead story on purpose; it must never be
        # counted as the "first telling" that gets story 1 dropped.
        result = do.dedupe_cross_section_items(TESLA_SHAPED)
        assert "1. **Lexus will build an EV" in result.text

    def test_no_items_returns_text_unchanged(self):
        essay = "# First Principles Daily\n\nA long narrative paragraph with no items.\n\nAnother paragraph.\n"
        assert do.dedupe_cross_section_items(essay).text == essay
        assert do.dedupe_cross_section_items("").text == ""

    def test_canonical_url_ignores_tracking_and_www(self):
        a = do._canonical_url("https://www.example.com/a/b/?utm_source=x&id=1")
        b = do._canonical_url("https://example.com/a/b?id=1")
        assert a == b

    def test_unrelated_items_are_kept(self):
        text = (
            "### Top News\n"
            "1. **Falcon 9 launches 24 Starlink satellites from Vandenberg**\n"
            "   The booster flew for the fifteenth time and landed on the drone ship. Source: https://a.example/1\n\n"
            "2. **FAA closes Starship Flight 13 mishap investigation**\n"
            "   The agency accepted eleven corrective actions covering the Ship's flap hinge seals. Source: https://a.example/2\n\n"
            "## Community Buzz\n"
            "1. **Observers photograph Booster 19 rolling to the pad**\n"
            "   The move came at dawn with new grid-fin actuators visible. Source: https://a.example/3\n"
        )
        assert do.dedupe_cross_section_items(text).count == 0

    def test_committed_tesla_ep592_five_takeover_repeats(self):
        path = ROOT / "digests/tesla_shorts_time/Tesla_Shorts_Time_Pod_Ep592_20260902.md"
        if not path.exists():
            pytest.skip("committed digest not present")
        result = do.dedupe_cross_section_items(path.read_text(encoding="utf-8"))
        takeover = [d for d in result.removed if "Takeover" in d.section]
        assert len(takeover) == 5, [d.title for d in result.removed]


class TestOverlapExemptSections:
    """Sep 24 2026 — MAG 7 Ep2 lost The Counterpoint and On the Calendar
    (headers included) to the same-URL rule: both sections cite the lead's
    article BY CONTRACT, and a header followed directly by its one item is
    one block, so dropping the item dropped the header."""

    MAG7 = (
        "# MAG 7 Daily\n**HOOK:** Amazon puts Prime delivery on MCF.\n\n"
        "### Top News\n"
        "1. **Amazon extends Prime delivery to MCF sellers: About Amazon**\n"
        "   Sellers get the badge from October. Source: https://www.aboutamazon.com/news/retail/mcf\n\n"
        "2. **Meta previews a hundred-gram headset: The Information**\n"
        "   The device weighs a third of the pendant. Source: https://www.theinformation.com/meta-headset\n\n"
        "### Company Desk\n"
        "1. **Alphabet ships Gemini audio models to Studio: Google**\n"
        "   Two TTS models land in AI Studio today. Source: https://blog.google/gemini-audio\n\n"
        "### The Counterpoint\n"
        "**The Prime-on-site offer still lacks a sales result: About Amazon**\n"
        "Amazon has not published a conversion figure for the badge in two quarters. Source: https://www.aboutamazon.com/news/retail/mcf\n\n"
        "### On the Calendar\n"
        "- October 1: MCF Prime badge goes live for enrolled sellers. Source: https://www.aboutamazon.com/news/retail/mcf\n\n"
        "### The Tape\nSep 23 · AMZN 231.10 +0.4%\n"
    )

    def test_exempt_sections_keep_their_items(self):
        r = do.dedupe_cross_section_items(
            self.MAG7, show_name="mag7",
            exempt_sections=["The Counterpoint", "On the Calendar"],
        )
        assert r.count == 0, [d.title for d in r.removed]
        assert r.text == self.MAG7

    def test_without_the_exemption_the_header_survives_the_drop(self):
        r = do.dedupe_cross_section_items(self.MAG7, show_name="mag7")
        assert r.count == 2
        assert {d.section for d in r.removed} == {"The Counterpoint", "On the Calendar"}
        assert "### The Counterpoint" in r.text and "### On the Calendar" in r.text
        assert "still lacks a sales result" not in r.text
        assert "October 1: MCF Prime badge" not in r.text
        assert "### The Tape" in r.text

    def test_exemption_is_case_and_tail_insensitive(self):
        text = self.MAG7.replace("### The Counterpoint", "### The Counterpoint: the sales gap")
        r = do.dedupe_cross_section_items(text, exempt_sections=["the counterpoint"])
        assert not any(d.section.startswith("The Counterpoint") for d in r.removed)

    def test_empty_exemption_is_byte_identical_on_the_tesla_fixture(self):
        a = do.dedupe_cross_section_items(TESLA_SHAPED, show_name="tesla")
        b = do.dedupe_cross_section_items(TESLA_SHAPED, show_name="tesla", exempt_sections=[])
        assert a.text == b.text and a.count == b.count == 3

    def test_run_show_passes_the_config_list(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert 'exempt_sections=getattr(config, "digest_overlap_exempt_sections"' in src


class TestScriptAudit:
    DIGEST = (
        "### Top News\n1. **xAI pins Grok outage on Memphis data center**\n"
        "   xAI attributed the four-hour Grok outage to a fault at its Memphis data center, "
        "where a cooling loop tripped and idled roughly two hundred thousand GPUs.\n"
    )

    def test_verbatim_copy_scores_high_overlap(self):
        script = (
            "Patrick: xAI attributed the four-hour Grok outage to a fault at its Memphis data center, "
            "where a cooling loop tripped and idled roughly two hundred thousand GPUs.\n"
            "Patrick: The company said service returned by evening.\n"
        )
        a = sa.audit_script(script, digest_text=self.DIGEST)
        assert a.digest_overlap_pct is not None and a.digest_overlap_pct > 50

    def test_rewritten_script_scores_low_overlap(self):
        script = (
            "Patrick: Grok went dark for four hours yesterday, and xAI says the cause was a cooling loop "
            "tripping in Memphis.\nPatrick: That fault idled about two hundred thousand GPUs until evening.\n"
        )
        a = sa.audit_script(script, digest_text=self.DIGEST)
        assert a.digest_overlap_pct is not None and a.digest_overlap_pct < 30

    def test_repeated_numeric_fact_and_hook_restatement(self):
        hook = "Grok went dark for four hours because a cooling loop tripped in Memphis."
        script = "\n".join([
            f"Patrick: {hook}",
            "Patrick: This is SpaceX Daily.",
            "Patrick: Starbase is hiring its first police officers this month.",
            "Patrick: The department will start with twelve officers and one chief.",
            "Patrick: On the AI front, Grok went dark for four hours because a cooling loop tripped in Memphis.",
            "Patrick: xAI said the outage lasted four hours and affected roughly two hundred thousand GPUs.",
            "Patrick: The Memphis site houses roughly two hundred thousand GPUs across two halls.",
        ])
        a = sa.audit_script(script, hook=hook)
        assert a.hook_restated >= 1
        assert a.repeated_facts >= 1
        assert any("two hundred thousand" in e for e in a.repeated_fact_examples)

    def test_filler_shapes_are_counted_by_skeleton(self):
        script = "\n".join([
            "Patrick: Observers are watching for a post-incident report from xAI.",
            "Patrick: The move underscores how quickly the compute race is shifting.",
            "Patrick: No specific dollar figures were provided in the filing.",
            "Patrick: Now, shifting to the launch side of the business.",
            "Patrick: Builders should test the new endpoint before the deprecation date.",
            "Patrick: The report frames the change as a response to customer demand.",
            "Patrick: Falcon 9 flew its four hundredth mission of the year on Tuesday.",
        ])
        a = sa.audit_script(script)
        assert a.filler_sentences == 6
        assert set(a.filler_by_shape) >= {"spectator", "underscores", "nothing-to-say", "announcing", "advisory", "frame"}
        assert a.filler_pct == pytest.approx(600 / 7, rel=1e-3)

    def test_closing_plugs_are_excluded(self):
        script = (
            "Patrick: Falcon 9 flew its four hundredth mission of the year on Tuesday.\n"
            "Patrick: Find every show, free, at nerranetwork.com.\n"
            "Patrick: This episode used AI voice synthesis of my voice.\n"
        )
        a = sa.audit_script(script)
        assert a.sentences == 1

    def test_warnings_fire_above_thresholds(self):
        a = sa.ScriptAudit(
            sentences=50, words=800, digest_overlap_pct=70.0, duplicate_sentences=4,
            repeated_facts=7, filler_sentences=8, filler_pct=16.0, hook_restated=2,
            filler_by_shape={"spectator": 8}, repeated_fact_examples=["four hours x3"],
        )
        text = " ".join(a.warnings())
        for token in ("copies the digest", "carry no fact", "near-duplicate", "spoken more than once", "restated"):
            assert token in text
        clean = sa.ScriptAudit(50, 800, 15.0, 0, 1, 2, 4.0, 0, {}, [])
        assert clean.warnings() == []

    def test_metrics_keys(self):
        a = sa.audit_script("Patrick: Falcon 9 flew its fifteenth mission on Tuesday.", digest_text="x")
        keys = set(a.to_metrics())
        assert {"script_sentences", "script_repeated_facts", "script_filler_pct",
                "script_hook_restated", "script_digest_overlap_pct"} <= keys


class TestRunShowWiring:
    SRC = (ROOT / "run_show.py").read_text(encoding="utf-8")

    def test_dedupe_runs_before_validation_and_after_regen(self):
        first = self.SRC.index("x_thread = _dedupe_digest_sections(x_thread, config, metrics)")
        validate = self.SRC.index("_val_passed, _val_issues, _exact_dups = _validate_digest(")
        assert first < validate
        # Sep 30 2026: the regenerated digest is deduped into a CANDIDATE
        # and adopted only when it introduces no lint the original passed
        # (Tesla Ep617); the dedupe still runs on every retry.
        assert "_candidate = _dedupe_digest_sections(_x_struct, config, metrics)" in self.SRC
        assert "x_thread = _candidate" in self.SRC

    def test_audit_runs_before_disclosure_append(self):
        audit = self.SRC.index("_audit_podcast_script(podcast_script, x_thread, hook, config, metrics)")
        disclosure = self.SRC.index('podcast_script = podcast_script.rstrip() + "\\n\\n" + _disclosure')
        assert audit < disclosure
        assert "_collapse_duplicate_tail_lines(podcast_script)" in self.SRC

    def test_collapse_duplicate_tail_lines(self):
        import importlib.util
        # Load the helper without importing run_show's SystemExit guard.
        src = self.SRC
        start = src.index("def _collapse_duplicate_tail_lines(")
        end = src.index("def _strip_source_scaffold_lines(")
        ns: dict = {}
        exec(src[start:end], ns)  # noqa: S102 — test-only extraction
        fn = ns["_collapse_duplicate_tail_lines"]
        plug = "And on the website: every episode's visuals live in our free image gallery."
        script = "\n".join(["line one", "line two", plug, "This episode used AI voice synthesis.", plug])
        out = fn(script)
        assert out.count(plug) == 1
        assert out.endswith("This episode used AI voice synthesis.")
        assert importlib.util is not None


class TestMemoryInstructionsNotMandatory:
    def test_shared_section_no_longer_demands_arc_sentences(self):
        from engine import show_memory
        text = show_memory._SECTION_INSTRUCTIONS
        assert "MANDATORY" not in text
        assert "1-2 natural sentences" not in text
        assert "ONE audible callback" in text
        assert "delta" in text

    def test_tesla_status_block_has_no_quotable_callback(self):
        from engine import tesla_memory as tm
        tracker = {"programs": {"optimus": {"display_name": "Optimus", "status": "Gen 3 hands in testing.",
                                             "key_open_questions": ["When does volume production start?"]}}}
        block = tm.build_narrative_status_block(tracker)
        assert "Remember, we covered" not in block
        assert "never a generic" in block
        assert "bigger arc" not in block.split("Tracked programs")[0] or "Do NOT add" in block
        assert "CONTINUITY BUDGET" in block

    def test_shared_status_block_matches(self):
        from engine import show_memory
        tracker = {"programs": {"p": {"display_name": "P", "status": "s", "key_open_questions": ["q"]}}}
        block = show_memory.build_narrative_status_block(tracker, "X")
        assert "Do NOT add" in block and "Then answer naturally" not in block


class TestPronunciationFixes:
    def test_vs_code_is_spelled_not_versus(self):
        from assets.pronunciation import replace_versus
        assert replace_versus("the Cursor vs. VS Code cold-start test") == "the Cursor versus V S Code cold-start test"
        assert replace_versus("SpaceX vs Blue Origin") == "SpaceX versus Blue Origin"
        assert replace_versus("a VSCode extension") == "a V S Code extension"

    def test_subreddit_path_is_spoken_as_a_name(self):
        from assets.pronunciation import replace_subreddit_paths
        assert replace_subreddit_paths("according to r/teslamotors, owners say") == \
            "according to the teslamotors subreddit, owners say"
        # A URL fragment is left alone (URLs are stripped elsewhere).
        assert replace_subreddit_paths("https://reddit.com/r/spacex") == "https://reddit.com/r/spacex"

    def test_pipeline_order_subreddit_before_slashes(self):
        src = (ROOT / "assets/pronunciation.py").read_text(encoding="utf-8")
        body = src[src.index("def prepare_text_for_tts("):]
        assert body.index("replace_subreddit_paths(text)") < body.index("replace_slashes(text)")


class TestPromptsCarryNoWorkedTransitionSentences:
    """Every seeded tic in this network came from a prompt supplying the
    literal line it wanted; the Sep 5 audits caught four more shipping
    verbatim (FF Ep182 L2, PT Ep172 L5 / Ep173 L2, OV Ep164 L46, Tesla
    Ep594 'There is a challenge worth discussing')."""

    BANNED = {
        "fascinating_frontiers_podcast.txt": ["Now, on a completely different note..."],
        "planetterrian_podcast.txt": ["Now, shifting to a very different area of research...",
                                      "here's something most people get wrong...\" or"],
        "omni_view_podcast.txt": ["\"Now, to really understand this story, there's something most coverage leaves out...\""],
        "tesla_podcast.txt": ["\"There is a challenge worth discussing...\"",
                              "Remember, we covered", "binge-worthy", "MANDATORY NARRATIVE CONTINUITY"],
        "spacex_podcast.txt": ["Meanwhile, on the Starlink side..."],
        "models_agents_podcast.txt": ["Now, speaking of code generation..."],
        "modern_investing_podcast.txt": ["STORYTELLING over lecturing", "treat it like a sports season"],
    }

    @pytest.mark.parametrize("name,phrases", sorted(BANNED.items()))
    def test_prompt_free_of_seeded_lines(self, name, phrases):
        text = (ROOT / "shows/prompts" / name).read_text(encoding="utf-8")
        for phrase in phrases:
            assert phrase not in text, f"{name} still carries the seeded line {phrase!r}"


class TestContentDisciplineShared:
    SHOWS = ("omni_view", "modern_investing", "env_intel", "mab")
    #: Dec 30 2026: the stories of these are written for the ear and checked
    #: before the script, which reads them (tests/test_reading_copy_2026_12_30.py).
    #: Jan 1 2027: the two science shows as well
    #: (tests/test_non_flagship_review_2027_01_01.py).
    #: Jan 2 2027: Models & Agents (tests/test_open_items_2027_01_02.py).
    READ_THEIR_STORIES = ("spacex", "tesla", "planetterrian", "fascinating_frontiers", "models_agents")

    def test_snippet_exists_and_is_shape_only(self):
        text = (ROOT / "shows/prompts/_shared/content_discipline.txt").read_text(encoding="utf-8")
        # Nov 3 2026 (tests/test_flagship_prompts_2026_11_03.py): the words
        # that read as a COUNT ("one sentence per distinct fact", "five facts
        # gets five sentences") left the snippet — the grok-4.6 arms read them
        # as a ticker — and the paragraph now opens on the shape instead.
        for token in ("source material, not a draft", "eight consecutive words", "owner per fact",
                      "Sentences follow facts", "ends on its last fact",
                      "ONE audible callback", "named once"):
            assert token in text, token
        # No quotable specimen sentence anywhere in the snippet.
        assert not re.search(r"^(?:Patrick|Host):", text, re.MULTILINE)

    @pytest.mark.parametrize("slug", SHOWS)
    def test_every_english_news_show_includes_it(self, slug):
        text = (ROOT / "shows/prompts" / f"{slug}_podcast.txt").read_text(encoding="utf-8")
        assert "<<include: _shared/content_discipline.txt>>" in text

    @pytest.mark.parametrize("slug", READ_THEIR_STORIES)
    def test_a_show_that_reads_its_stories_is_not_told_to_write_them_again(self, slug):
        text = (ROOT / "shows/prompts" / f"{slug}_podcast.txt").read_text(encoding="utf-8")
        assert "<<include: _shared/finished_stories.txt>>" in text
        assert "content_discipline.txt" not in text

    def test_rendered_prompts_contain_the_rules(self):
        from engine.generator import load_prompt
        text = load_prompt(ROOT / "shows/prompts/omni_view_podcast.txt")
        assert "source material, not a draft" in text
        assert "<<include" not in text


class TestScriptRewriteGate:
    """Sep 5 evening follow-up: Tesla Ep595 (old prompts) copied 63% of its
    8-word phrases from the digest, Ep596 (new prompts) 51%. The rewrite
    gate this class once pinned was REMOVED on Sep 12 2026 (see
    tests/test_simplification_2026_09_12.py); the measurement it used
    stays, read-only, in engine.script_audit."""

    DIGEST = (
        "### Top News\n1. **Tesla finalizes AI5 and revives Dojo 3 with Intel packaging**\n"
        "   Tesla has finalized development of its Artificial Intelligence 5 automotive processor. "
        "Volume production is now scheduled at both TSMC and Samsung sites. "
        "Intel joins as a key packaging partner using EMIB technology for Dojo modules.\n"
    )
    COPIED = (
        "Patrick: Tesla has finalized development of its Artificial Intelligence 5 automotive processor.\n"
        "Patrick: Volume production is now scheduled at both TSMC and Samsung sites.\n"
        "Patrick: Intel joins as a key packaging partner using EMIB technology for Dojo modules.\n"
        "Patrick: That's your Tesla news for today.\n"
    )
    REWRITTEN = (
        "Patrick: The Artificial Intelligence 5 car chip is done, and Tesla will build it at two foundries, TSMC and Samsung.\n"
        "Patrick: Dojo 3 is back, with Intel packaging the modules on its EMIB process.\n"
        "Patrick: That means two suppliers for inference silicon and a third for training hardware.\n"
        "Patrick: That's your Tesla news for today.\n"
    )

    def test_copied_sentences_names_the_verbatim_ones(self):
        got = sa.copied_sentences(self.COPIED, self.DIGEST)
        assert len(got) == 3
        assert all("nerranetwork" not in s for s in got)
        assert sa.copied_sentences(self.REWRITTEN, self.DIGEST) == []

    def test_tesla_first_principles_must_not_be_a_covered_story(self):
        text = (ROOT / "shows/prompts/tesla_digest.txt").read_text(encoding="utf-8")
        assert "TOPIC DISTINCTNESS" in text and "Short Spot item today" in text


# ---------------------------------------------------------------------------
# Sep 6 2026 readout — first slate with the prompts + gate live
# ---------------------------------------------------------------------------


def _long_body(n_sentences: int = 30) -> str:
    """Distinct filler-free body sentences so the hook check has >= 200 words."""
    return "\n".join(
        f"Patrick: Item number {i} reports a figure of {i * 3} units at the {chr(65 + i % 26)}{i} facility "
        f"according to the {i}th quarterly bulletin from the regional operator."
        for i in range(1, n_sentences + 1)
    )


class TestSep6SectionCopyAndOrphanedHook:
    """SpaceX Ep092 sat at 24% whole-script verbatim while its Engineering
    Deep Dive matched 10 of 13 digest sentences; Tesla Ep597 (59%) had its
    First Principles 13/15; Planetterrian Ep175's Science Deep Dive was
    6/6 — and PT's cold open promised a story the body never told. The
    whole-script number could not see any of it."""

    DEEP_DIVE = (
        "Splitting production into separate booster and upper-stage lines changes the critical-path "
        "logic of the entire manufacturing flow at the site. "
        "When both stages share a single final-assembly hall, every delay on one vehicle idles tooling "
        "and labor allocated to the other vehicle. "
        "Parallel sites remove that serial dependency and let each line optimize its own takt time "
        "without waiting on the neighbouring line. "
        "The transporter now operating at the coastal pad extends the same principle to the East Coast "
        "by allowing stacking and checkout to occur away from the flight-test queue. "
        "From a first-principles standpoint, the dominant cost driver in reusable launch hardware is not "
        "raw material but the calendar time a high-value asset spends waiting between process steps. "
        "By decoupling the two stages, the company reduces the fraction of calendar time any single "
        "vehicle spends in shared facilities, directly lowering the effective cost per flight-ready stack."
    )
    DIGEST = (
        "> **A second transporter reached the coastal pad on Tuesday, the company said.**\n\n"
        "### Top News\n1. **Transporter arrives**\n   A second transporter reached the coastal pad on Tuesday. "
        "It moves both booster and upper stage horizontally without a crane, the company said.\n\n"
        f"### Engineering Deep Dive\n{DEEP_DIVE}\n"
    )
    WORD_SWAPPED = DEEP_DIVE.replace("single", "one").replace("allocated to", "meant for") \
        .replace("optimize", "set").replace("the company", "the firm").replace("directly", "and that")

    def _script(self, deep_dive: str) -> str:
        return (
            "Patrick: A second transporter reached the coastal pad on Tuesday, the company said.\n"
            "Patrick: This is SpaceX Daily, episode ninety-two.\n"
            "Patrick: The new transporter carries a booster or an upper stage lying flat, so no crane is needed.\n"
            + _long_body(14) + "\n"
            + "\n".join(f"Patrick: {s.strip()}" for s in re.split(r"(?<=\.)\s+", deep_dive) if s.strip())
            + "\nPatrick: And that's a wrap on today's SpaceX developments.\n"
        )

    def test_word_swapped_section_is_still_a_copied_section(self):
        hits = sa.copied_sections(self._script(self.WORD_SWAPPED), self.DIGEST)
        assert [h["title"] for h in hits] == ["Engineering Deep Dive"]
        assert hits[0]["sentence_pct"] >= 70 and hits[0]["ngram_pct"] < 80

    def test_fresh_section_is_not_flagged(self):
        fresh = (
            "Two lines instead of one means a stuck booster no longer stalls the ship behind it. "
            "Each hall runs at its own rhythm and the pad on the coast now stacks and checks vehicles "
            "outside the test queue. The expensive part of a reusable rocket is the idle day, not the metal, "
            "so cutting shared-facility time cuts the price of every stack that reaches the mount. "
            "That is the whole argument for splitting the factory in two, and the transporter is its first proof. "
            "The next tests will show how many vehicles the pad can hold at once and how fast they cycle through."
        )
        assert sa.copied_sections(self._script(fresh), self.DIGEST) == []

    def test_short_sections_are_ignored(self):
        assert sa.copied_sections(self._script(self.WORD_SWAPPED), "### Top News\n" + self.DEEP_DIVE[:300]) == []

    def test_orphaned_hook_is_detected_and_a_covered_one_is_not(self):
        orphan = ("Patrick: Archaeologists uncovered projectile points in Uzbekistan matching European designs.\n"
                  "Patrick: This is Planetterrian Daily, episode one hundred seventy-five.\n" + _long_body(20))
        cov = sa.hook_coverage(orphan)
        assert cov is not None and cov < sa.HOOK_ORPHAN_MAX_COVERAGE
        covered = orphan + ("\nPatrick: The Uzbekistan points were dated by archaeologists to eighty thousand years "
                            "and their projectile shape matches the European designs found later in France.")
        cov2 = sa.hook_coverage(covered)
        assert cov2 is not None and cov2 >= sa.HOOK_ORPHAN_MAX_COVERAGE

    def test_identity_line_first_does_not_become_the_hook(self):
        script = ("Patrick: This is Tesla Shorts Time, episode five hundred ninety-seven.\n"
                  "Patrick: Fifty Megapacks now power a two hundred megawatt hour facility in Queensland.\n"
                  + _long_body(20)
                  + "\nPatrick: The Queensland facility uses exactly fifty Megapacks for its two hundred megawatt hour capacity.")
        cov = sa.hook_coverage(script)
        assert cov is not None and cov >= sa.HOOK_ORPHAN_MAX_COVERAGE

    def test_short_scripts_and_thin_hooks_return_none(self):
        assert sa.hook_coverage("Patrick: One two three four five six seven.\nPatrick: Short body here.") is None
        assert sa.hook_coverage("Patrick: It is on.\n" + _long_body(20)) is None

    def test_audit_carries_the_new_metrics_and_warnings(self):
        a = sa.audit_script(self._script(self.WORD_SWAPPED), digest_text=self.DIGEST,
                            hook="A second transporter reached the coastal pad on Tuesday, the company said.")
        m = a.to_metrics()
        assert m["script_copied_sections"] == 1 and "script_hook_coverage_pct" in m
        assert any("read aloud" in w for w in a.warnings())

    def test_snapshot_table_shows_sections_and_hook_coverage(self):
        src = (ROOT / "scripts/review_snapshot.py").read_text(encoding="utf-8")
        assert "copied sections" in src and "hook cov" in src


class TestSep6PromptAndPronunciationFollowups:
    def test_us_dollar_prefix_is_spoken_not_glued(self):
        from assets.pronunciation import prepare_text_for_tts
        out = prepare_text_for_tts("oil slips below US$95 on the ceasefire")
        assert "USninety" not in out and "95 U S dollars" in out
        assert "3 billion U S dollars" in prepare_text_for_tts("worth US$3 billion")
        assert "and fifty cents" in prepare_text_for_tts("US$1,250.50")

    def test_content_discipline_covers_headline_echo_sections_and_hook_promise(self):
        text = (ROOT / "shows/prompts/_shared/content_discipline.txt").read_text(encoding="utf-8")
        assert "headline is a label" in text
        assert "EVERY section of the digest" in text
        assert "cold open is a promise" in text
        assert "whose only content is who covered the story" in text

    def test_mit_prompt_no_longer_seeds_the_three_quotable_lines(self):
        text = (ROOT / "shows/prompts/modern_investing_podcast.txt").read_text(encoding="utf-8")
        for seeded in ("Now, here's something that most retail investors get wrong",
                       "is exactly how you'd screen for setups like this",
                       '"what this teaches us about'):
            assert seeded not in text, seeded
        assert "ONE lesson has ONE owner" in text

    def test_mab_keeps_every_number(self):
        text = (ROOT / "shows/prompts/mab_podcast.txt").read_text(encoding="utf-8")
        assert "Every number the briefing gives a story is spoken" in text


# ---------------------------------------------------------------------------
# Sep 7 2026 readout — first slate with the section/hook gate live
# ---------------------------------------------------------------------------


class TestSep7RewriteKeepsNamesAndLength:
    """Sep 7: the gate fired on every gated show and every rewrite was
    accepted at 0-5% verbatim — but the rewrites paraphrased NAMES
    ("Megapack" -> "the large battery packs"; Tesla kept 53% of the
    digest's entities against 73% the day before, M&A 52% vs 81%), the
    section test read zero sections because the podcast digest has no
    markdown headers, and the scripts shrank toward the stated floor."""

    def test_digest_entities_skip_sentence_initial_capitals(self):
        ents = sa.digest_entities(
            "### Top News\n1. **Chip news**\n   Volume production is scheduled at TSMC and Samsung. "
            "Intel joins as a packaging partner. Source: [reuters.com](https://reuters.com/x)\n"
        )
        assert {"tsmc", "samsung"} <= ents
        assert "volume" not in ents and "intel" not in ents  # sentence-initial only
        assert "reuters" not in ents and "source" not in ents

    def test_entity_retention_counts_spaced_acronyms(self):
        digest = "The TSX Composite and Megapack lines at Giga Texas, per Reuters filings."
        assert sa.entity_retention("Patrick: The T S X Composite fell, per Reuters, while Megapack lines at Giga Texas ran.", digest) == 1.0
        low = sa.entity_retention("Patrick: The index fell while the large battery packs at the Texas plant ran.", digest)
        assert low is not None and low < 0.5

    def test_audit_reports_entity_retention(self):
        a = sa.audit_script(TestScriptRewriteGate.COPIED, digest_text=TestScriptRewriteGate.DIGEST)
        assert a.to_metrics()["script_entity_retention_pct"] >= 85.0  # AI5 lives only in the item title


class TestSep7Pronunciation:
    def test_dataset_names_with_k_suffix_stay_names(self):
        from assets.pronunciation import prepare_text_for_tts
        out = prepare_text_for_tts("trained on Nutrition5k meals and 2.5k samples")
        assert "Nutritionfive" not in out and "Nutrition 5 K" in out
        assert "two thousand five hundred" in out

    def test_gpu_model_numbers_are_spoken_as_pairs(self):
        from assets.pronunciation import prepare_text_for_tts
        out = prepare_text_for_tts("an RTX 5090 machine, an RTX 4070 Super, and a GTX 1080 Ti")
        assert "RTX fifty ninety" in out and "RTX forty seventy Super" in out and "GTX ten eighty Ti" in out
        assert "thousand" not in out

    def test_subreddit_does_not_double_the_article(self):
        from assets.pronunciation import prepare_text_for_tts
        assert "the the" not in prepare_text_for_tts("posted in the r/SpaceXLounge area")
        assert "the SpaceXLounge subreddit" in prepare_text_for_tts("posted on r/SpaceXLounge today")

    def test_mit_pick_numbers_once_and_ma_model_numbers(self):
        mit = (ROOT / "shows/prompts/modern_investing_podcast.txt").read_text(encoding="utf-8")
        assert "The pick's numbers are spoken ONCE" in mit
        ma = (ROOT / "shows/prompts/models_agents_podcast.txt").read_text(encoding="utf-8")
        assert "A product MODEL number is a name" in ma


# ---------------------------------------------------------------------------
# Sep 9 2026 readout — the rewrites stopped copying and started dropping
# ---------------------------------------------------------------------------


class TestSep9DigestCoverageAndGateAttempts:
    """Copied scripts told 77-95% of the digest's sentences; the first
    rewritten week told 43-65% (Tesla Ep599: two stories and nine of
    seventeen numbers gone, 915 words on a 1,400 target). The
    whole-script verbatim number cannot see a thin script; coverage can.
    Tesla's Sep 8 rewrite copied MORE and the draft aired, so the gate
    takes bounded attempts; M&A's rewrite copied less with the same one
    section flagged and was thrown away, so that acceptance softened."""

    D = TestSep6SectionCopyAndOrphanedHook

    # Twelve-fact digest: coverage needs >= 10 scorable sentences.
    FACTS = [
        ("Starlink V3 satellites carry a 60 gigabit downlink per unit", "Each Starlink V3 satellite carries a sixty gigabit downlink"),
        ("Falcon 9 booster B1085 flew its twentieth mission from Vandenberg", "Booster B1085 flew mission twenty from Vandenberg on Falcon 9"),
        ("Raptor 3 hot-fire campaign at McGregor passed 300 cumulative seconds", "The Raptor 3 hot-fire campaign at McGregor passed three hundred cumulative seconds"),
        ("Starship Flight 14 targets a Pacific splashdown near Hawaii", "Flight 14 of Starship targets a Pacific splashdown near Hawaii"),
        ("Dragon Crew-13 hatch closes at 0930 UTC Thursday", "The Crew-13 Dragon hatch closes Thursday at nine thirty UTC"),
        ("Starbase Bay Area orbital pad B tank farm added four methane spheres", "Pad B's tank farm at Starbase added four methane spheres"),
        ("Starshield contract with Space Force worth 720 million dollars", "The Starshield contract with Space Force is worth seven hundred twenty million dollars"),
        ("Polaris program astronauts trained on the new EVA suit gloves", "Polaris astronauts trained on the new EVA suit gloves"),
        ("Cape Canaveral SLC-40 crew tower completed its escape slide test", "The SLC-40 crew tower at Cape Canaveral completed its escape slide test"),
        ("Hawthorne factory shipped its 9000th Merlin engine this week", "Hawthorne shipped its nine thousandth Merlin engine this week"),
        ("Direct-to-cell service reaches 2 million T-Mobile subscribers", "Direct-to-cell service reaches two million T-Mobile subscribers"),
        ("Gwynne Shotwell reiterated a 2027 Mars cargo window at the briefing", "Gwynne Shotwell reiterated the 2027 Mars cargo window at the briefing"),
    ]
    BIG_DIGEST = "### Top News\n" + "\n".join(
        f"{i}. **Item {i}**\n   {d}. Source: https://x.example/{i}" for i, (d, _) in enumerate(FACTS, 1)
    ) + "\n"

    @classmethod
    def _big_script(cls, keep):
        body = "\n".join(f"Patrick: {p}." for _, p in cls.FACTS[:keep])
        return ("Patrick: SpaceX had a full day across the fleet.\n"
                "Patrick: This is SpaceX Daily, episode ninety-nine.\n" + body + "\n" + _long_body(12 - keep + 4)
                + "\nPatrick: And that's a wrap on today's SpaceX developments.\n")

    def test_digest_coverage_separates_full_from_thin_scripts(self):
        full = self._big_script(12)
        thin = self._big_script(4)
        c_full = sa.digest_coverage(full, self.BIG_DIGEST)
        c_thin = sa.digest_coverage(thin, self.BIG_DIGEST)
        assert c_full is not None and c_thin is not None
        assert c_full >= 0.9 and c_thin <= 0.4
        assert sa.digest_coverage("", self.BIG_DIGEST) is None
        assert sa.digest_coverage(full, "") is None
        # a digest too small to score returns None instead of a noisy share
        assert sa.digest_coverage(self.D()._script(self.D.WORD_SWAPPED), self.D.DIGEST) is None

    def test_audit_reports_coverage_and_warns_when_thin(self):
        a = sa.audit_script(self._big_script(4), digest_text=self.BIG_DIGEST)
        assert a.to_metrics()["script_digest_coverage_pct"] <= 40
        assert any("tells only" in w for w in a.warnings())
        full = sa.audit_script(self._big_script(12), digest_text=self.BIG_DIGEST)
        assert not any("tells only" in w for w in full.warnings())

    def test_run_show_records_placeholder_metrics(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert 'metrics.record("digest_placeholder_tokens"' in src
        assert "_lint_digest_placeholders(x_thread, config, metrics)" in src

    def test_digest_placeholder_lint_catches_the_ep167_shape(self):
        import run_show
        rx = run_show._DIGEST_PLACEHOLDER_RE
        assert [m.group(0) for m in rx.finditer("2x t/s decode and 2xxt/s prefill")] == ["2xxt/s"]
        assert not list(rx.finditer("a 2x speedup and 3.5x more throughput"))
        assert list(rx.finditer("about xx percent")) and list(rx.finditer("[number] users"))

    def test_prompt_rule_is_completeness_and_snapshot_has_coverage(self):
        text = (ROOT / "shows/prompts/_shared/content_discipline.txt").read_text(encoding="utf-8")
        assert "EVERY fact is spoken" in text and "floor, not a menu" in text
        snap = (ROOT / "scripts/review_snapshot.py").read_text(encoding="utf-8")
        assert "| coverage |" in snap

    def test_model_numbers_keep_their_hyphen(self):
        from assets.pronunciation import prepare_text_for_tts
        out = prepare_text_for_tts("a Xeon E5-2696 v4 with DDR4-2133 memory")
        assert "E5-2696" in out and "DDR4-2133" in out and " to " not in out
        assert "ten to twenty" in prepare_text_for_tts("prices of 10-20 dollars")
