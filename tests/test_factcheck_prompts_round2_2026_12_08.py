"""Fact-check Nov 24-30 (round 2, Dec 8 2026): the prompt slots that still
produced invented facts after the Dec 1-7 pass.

Each class pins the CAUSE the fact-check traced, by shape:

- Models & Agents "On the Horizon" was a fixed 3-4 bullet slot and the script
  was told to "build anticipation" with a date: ~11 invented forecasts and
  dates in one week (Workday Q1 2027, Solana's 120 teams recast as a
  forecast). Now zero to three bullets, each a next step a source names.
- Beginners: the "Can I try something?" requirement, the strongest
  try-it-yourself selection rule and the Cool Stuff access slots outranked
  TRY-THIS FROM THE SOURCE (five HIGH errors: invented eligibility, a
  non-existent ChatGPT feature). The Big Story's 8-12 sentence ladder
  invented consequences.
- SpaceX: the deep dive was "the licensed-knowledge length lever" with a
  280-360 word floor; "Prefer the date ("yesterday" ...)" put "yesterday" on
  callbacks three days old.
- Tesla: the First Principles essay's 400-500 word floor.
- Planetterrian: the Deep Dive had no Source line and a general-knowledge
  licence; hedge VERBS and bounds were not covered by the certainty rule.
- DP Pod: the 6-8 sentence item template and the Lever's licence for
  "conservative, clearly-hedged ranges".
- The shared hook rule checked a figure's presence, never its scope.
- Env Intel named the default statute (the IAA) for a challenge the article
  placed under another Act.
- Collingwood (weekly) said "also today" for a Wednesday event on Friday.
"""
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "shows" / "prompts"


def _p(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    nxt = text.find("\n###", start + len(heading))
    nxt2 = text.find("━━━━", start + len(heading))
    ends = [e for e in (nxt, nxt2) if e != -1]
    return text[start:min(ends) if ends else len(text)]


class TestModelsAgentsHorizon:
    def test_digest_horizon_is_sourced_and_optional(self):
        block = _section(_p("models_agents_digest.txt"), "### On the Horizon")
        assert "3-4 bullets" not in block
        assert "Zero to three bullets" in block
        assert "a source in today's list names" in block
        assert "LEAVE THIS SECTION OUT" in block
        assert "never an item already released" in block

    def test_podcast_never_asks_for_anticipation_or_a_date(self):
        pod = _p("models_agents_podcast.txt")
        assert "Build anticipation" not in pod
        assert "when it's expected" not in pod
        assert "On the Horizon (1 sentence each for 2-3 items)" not in pod
        seg = pod[pod.index("[On the Horizon"):pod.index("[Under the Hood")]
        assert "skip this segment entirely" in seg
        assert "a date only when the bullet carries one" in seg

    def test_teaser_carries_no_forecast_of_its_own(self):
        pod = _p("models_agents_podcast.txt")
        assert "never a forecast, expectation or date of your own" in pod
        # The chapter anchor survives.
        assert 'Open with "Before we go"' in pod


class TestBeginnersTryThisFromTheSource:
    def test_the_forced_try_slots_are_gone(self):
        d = _p("mab_digest.txt")
        assert 'EVERY item MUST answer: "What is this?" → "Why does it matter to ME?" → "Can I try something?"' not in d
        assert 'always pick the one with the stronger "try it yourself" angle' not in d
        assert "Who should try it. How to access it" not in d
        assert "TRY-THIS FROM THE SOURCE" in d

    def test_try_this_outranks_every_slot(self):
        d = _p("mab_digest.txt")
        assert "outranks every other line of this prompt" in d
        assert "outranks every slot in this section" in d
        assert "makes no claim about who can use it" in d
        # A brand campaign is never a product.
        assert "is a campaign, not a product" in d
        assert "any paid plan or no account can use it unless the source says so" in d

    def test_big_story_count_follows_facts(self):
        d = _p("mab_digest.txt")
        big = _section(d, "### The Big Story")
        assert "8-12 sentences" not in big
        assert not re.search(r"Sentence \d+-\d+:", big), "no per-sentence ladder"
        assert "Sentence count follows the source's facts" in big
        assert "at most twelve" in big
        assert "only when the source names it" in big

    def test_podcast_and_weekly_follow(self):
        pod = _p("mab_podcast.txt")
        assert "If possible, end with something actionable" not in pod
        assert "only the effect on the listener that the briefing names" in pod
        weekly = _p("mab_weekly.txt")
        assert "Go to [website name]" not in weekly
        assert "never a forecast of your own" in weekly


class TestSpaceXDeepDiveAndDayWords:
    def test_deep_dive_has_no_floor_or_licence(self):
        for name in ("spacex_digest.txt", "spacex_podcast.txt"):
            t = _p(name)
            assert "licensed-knowledge" not in t, name
            assert "Licensed knowledge means" not in t, name
            assert "280–360" not in t and "250–350" not in t, name
            assert "short stub" not in t, name
            assert "LENGTHEN the Engineering Deep Dive" not in t, name
            assert "mandatory even on quiet days" not in t, name
        d = _p("spacex_digest.txt")
        assert "a short essay built from what the sources state is correct" in d
        assert "at most ~360 words" in d
        pod = _p("spacex_podcast.txt")
        assert "may use your own engineering and economics knowledge" not in pod

    def test_day_words_are_computed_never_preferred(self):
        for name in ("spacex_digest.txt", "spacex_podcast.txt"):
            t = _p(name)
            assert '"yesterday" / the covered date' not in t, name
            assert "Prefer the date" not in t, name
            assert "calendar date or weekday" in t, name
            assert "Date line" in t, name
        assert "never copied" in _p("spacex_digest.txt")


class TestTeslaEssayCeiling:
    def test_essay_word_count_is_a_ceiling(self):
        d = _p("tesla_digest.txt")
        assert "400–500" not in d
        assert "5–7 sentences each" not in d
        assert "at most 500 words" in d
        assert "a day whose article gives few figures writes a short essay" in d

    def test_headline_only_items_add_nothing(self):
        d = _p("tesla_digest.txt")
        assert "keep the item to 2 sentences or drop it" in d
        assert "a headline-only item adds no explanation" in d


class TestPlanetterrianDeepDiveAndHedges:
    def test_deep_dive_has_a_source_line_and_no_memory_licence(self):
        d = _p("planetterrian_digest.txt")
        dd = _section(d, "### Science Deep Dive")
        assert "from your knowledge of biology" not in dd
        assert "Source: [EXACT URL FROM PRE-FETCHED]" in dd
        assert "no background fact" in dd
        # The pinned length spec is untouched (tests/test_slate_readout_2026_10_14.py).
        assert "450-550 words" in dd

    def test_certainty_rule_reaches_verbs_and_bounds(self):
        d = _p("planetterrian_digest.txt")
        assert "CERTAINTY AND SCOPE TRAVEL WITH THE FINDING" in d
        assert "VERB and BOUNDS" in d
        assert "never rounded into a point value" in d
        assert "theoretical, projected" in d


class TestDpPodCountsAndLever:
    def test_item_count_follows_facts(self):
        d = _p("dp_pod_digest.txt")
        papers = _section(d, "### The Positive Papers\n")
        assert "6–8 sentences" not in papers
        assert "Sentence count follows fact count" in papers
        assert "written only when the article names it" in papers

    def test_lever_never_estimates_a_range(self):
        d = _p("dp_pod_digest.txt")
        assert "conservative, clearly-hedged ranges" not in d
        assert "hedged honesty" not in d
        assert "say the return is not measured" in d
        # Today's earlier multiplication fix is kept.
        assert "never assume an audience size" in d


class TestHookKeepsScope:
    def test_shared_hook_rule_carries_scope(self):
        rule = _p("_shared/hook_supported.txt")
        assert "keeps the scope words the item attaches to it" in rule
        assert "up to" in rule and "so far" in rule and "which arm" in rule
        assert "never written as the number of people affected" in rule
        # Still shape-only (tests/test_content_followups_2026_10_17.py).
        assert not re.search(r"\d", rule) and '"' not in rule


class TestEnvIntelStatute:
    def test_statute_comes_from_the_article(self):
        d = _p("env_intel_digest.txt")
        lead = _section(d, "### Lead Story")
        assert "STATUTE FROM THE ARTICLE" in lead
        assert "names no Act" in lead
        assert "never from your knowledge of which regime usually applies" in d


class TestCollingwoodWeeklyDayWords:
    def test_podcast_never_licenses_also_today(self):
        pod = _p("collingwood_podcast.txt")
        assert 'The words "also today" may sit inside' not in pod
        assert "This is a WEEKLY show" in pod
        assert "DAY WORDS:" in pod

    def test_digest_dates_the_also_today_items(self):
        d = _p("collingwood_digest.txt")
        assert "WEEKLY DAY WORDS: on this weekly show each Also Today sentence carries the day the event happened" in d

    def test_chapter_still_anchors_without_the_phrase(self):
        # The marker falls back to the digest section when "also today" is
        # not spoken, so dropping the phrase never loses the chapter.
        yml = (ROOT / "shows" / "collingwood.yaml").read_text(encoding="utf-8")
        block = yml[yml.index("pattern: also today"):][:200]
        assert "digest_section: Also Today" in block


@pytest.mark.parametrize("name", [
    "models_agents_digest.txt", "models_agents_podcast.txt", "mab_digest.txt",
    "mab_podcast.txt", "mab_weekly.txt", "spacex_digest.txt", "spacex_podcast.txt",
    "tesla_digest.txt", "planetterrian_digest.txt", "dp_pod_digest.txt",
    "env_intel_digest.txt", "collingwood_digest.txt", "collingwood_podcast.txt",
])
def test_no_new_placeholders(name):
    """The edits add no {placeholder} a renderer would have to supply."""
    text = _p(name)
    head = (ROOT / ".git").exists()
    import subprocess
    if not head:
        pytest.skip("no git checkout")
    old = subprocess.run(["git", "show", f"HEAD:shows/prompts/{name}"], cwd=ROOT,
                         capture_output=True, text=True)
    if old.returncode != 0:
        pytest.skip("file not in HEAD")
    pat = re.compile(r"\{[a-z_]+\}")
    assert set(pat.findall(text)) <= set(pat.findall(old.stdout)), name
