"""Dec 22 2026 workflow review: the app title and the lead chapter.

1. The app-title follow-up ran on the show's own model. On the grok-4.7
   shows that call timed out at 60 s, so 21 of their 134 feed titles from
   Dec 2 to Dec 22 shipped as the clipped hook, against 0 of 179 on the
   grok-4.3 English shows. The call now runs on ``FOLLOWUP_MODEL``.
2. AI Chips, Models & Agents, Beginners and Prediction Markets write their
   lead under a bare "### Top Story" heading with no headline, and their
   hooks run past the 80-character chapter budget, so 31 of their last 40
   lead chapters shipped as the label the publish guard flags. The
   episode's app title now names that chapter; a named section keeps its
   name.
"""

from __future__ import annotations

from pathlib import Path

from engine.chapters import Chapter, _lead_story_split, parse_chapters  # noqa: F401
from engine.titles import HEADLINE_CHAPTER_TITLE_MAX

ROOT = Path(__file__).resolve().parent.parent


class _Cfg:
    def __init__(self, model="grok-4.7"):
        class _Llm:
            pass
        self.llm = _Llm()
        self.llm.model = model
        self.llm.digest_prompt_file = ""
        self.app_title_followup = True
        self.slug = "ai_chips"


HOOK = ("Chinese hyperscalers ordered two million Crescent Island GPUs, "
        "a twenty-billion-dollar Nvidia replacement.")
DIGEST = (
    "# AI Chips & Data Centres Daily\n> **" + HOOK + "**\n\n"
    "### Top Story\nChinese hyperscalers have secured about two million Intel "
    "Crescent Island GPUs worth $20 billion, TechPowerUp reported. "
    "Source: [techpowerup.com](https://www.techpowerup.com/x)\n\n"
    "### Silicon\n**HBM profit share to fall below 10%: TrendForce**\nBody. "
    "Source: [trendforce.com](https://www.trendforce.com/x)\n"
)


class TestFollowupRunsOnTheNetworkModel:
    def test_the_call_never_uses_the_shows_reasoning_model(self):
        from engine.app_title import FOLLOWUP_MODEL, followup_app_title
        seen = []

        def call(prompt, **kw):
            seen.append(kw)
            return "Chinese Giants Order Two Million Intel GPUs", {}

        title = followup_app_title(_Cfg("grok-4.7"), DIGEST, HOOK, call=call)
        assert title == "Chinese Giants Order Two Million Intel GPUs"
        assert len(seen) == 1 and seen[0]["model"] == FOLLOWUP_MODEL == "grok-4.3"
        assert seen[0]["timeout"] <= 60


class TestLeadChapterNeedsTitle:
    def test_only_a_long_hook_over_a_bare_generic_lead(self):
        from engine.app_title import lead_chapter_needs_title
        cfg = _Cfg()
        assert lead_chapter_needs_title(cfg, HOOK, DIGEST)
        # A hook that fits the chapter budget titles the chapter itself.
        assert not lead_chapter_needs_title(cfg, "Chinese firms order Intel GPUs", DIGEST)
        # A lead that opens on its own bold headline is titled by it.
        with_head = DIGEST.replace(
            "### Top Story\n", "### Top Story\n**Chinese firms order Intel GPUs: Reuters**\n")
        assert not lead_chapter_needs_title(cfg, HOOK, with_head)
        # A named section is not a label (Modern Investing's Strategy Spotlight).
        named = DIGEST.replace("### Top Story", "### Strategy Spotlight")
        assert not lead_chapter_needs_title(cfg, HOOK, named)
        # A show that never asked for app titles makes no call.
        off = _Cfg()
        off.app_title_followup = False
        assert not lead_chapter_needs_title(off, HOOK, DIGEST)


def _script():
    return (
        HOOK + "\n\n"
        "This is AI Chips and Data Centres Daily, I'm Mira.\n\n"
        "Chinese hyperscalers have secured about two million Intel Crescent Island "
        "GPUs worth twenty billion dollars, TechPowerUp reported, with ByteDance "
        "and Alibaba among the buyers. " * 3 + "\n\n"
        "In silicon, TrendForce says HBM profit share will fall below ten percent. " * 4
        + "\n\nThat's the show for today.\n"
    )


def _markers():
    from engine.config import SectionMarker
    return [
        SectionMarker(pattern="This is AI Chips", title="Introduction", where="start"),
        SectionMarker(pattern="In silicon", title="Silicon"),
        SectionMarker(pattern="That's the show", title="Closing", where="end"),
    ]


class TestTheAppTitleNamesTheLeadChapter:
    def test_label_without_and_app_title_with(self):
        kw = dict(show_name="AI Chips", story_headlines=[HOOK], digest_text=DIGEST)
        before = [c.title for c in parse_chapters(_script(), _markers(), **kw)]
        after = [c.title for c in parse_chapters(
            _script(), _markers(), lead_title="Chinese Giants Order Two Million Intel GPUs", **kw)]
        assert "Top Story" not in after
        assert "Chinese Giants Order Two Million Intel GPUs" in after
        # Dec 28 2026: without an app title a hook that fits a chapter whole
        # names the lead; one that does not still leaves the label.
        assert "Top Story" not in before and HOOK.rstrip(".") in before
        long_hook = HOOK.rstrip(".") + " for the chips they can no longer buy"
        assert len(long_hook) > HEADLINE_CHAPTER_TITLE_MAX
        bare = [c.title for c in parse_chapters(
            _script(), _markers(), show_name="AI Chips", story_headlines=[long_hook],
            digest_text=DIGEST.replace(HOOK, long_hook))]
        assert "Top Story" in bare

    def test_a_named_section_keeps_its_name(self):
        named = DIGEST.replace("### Top Story", "### Strategy Spotlight")
        kw = dict(show_name="AI Chips", story_headlines=[HOOK], digest_text=named)
        before = [c.title for c in parse_chapters(_script(), _markers(), **kw)]
        after = [c.title for c in parse_chapters(
            _script(), _markers(), lead_title="Chinese Giants Order Two Million Intel GPUs", **kw)]
        assert before == after

    def test_an_over_budget_app_title_is_never_used(self):
        kw = dict(show_name="AI Chips", story_headlines=[HOOK], digest_text=DIGEST)
        long_title = "Chinese " * 20
        after = [c.title for c in parse_chapters(_script(), _markers(), lead_title=long_title, **kw)]
        assert all(len(t) <= HEADLINE_CHAPTER_TITLE_MAX for t in after)

    def test_run_show_passes_the_title_to_the_chapters(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "lead_chapter_needs_title(config, hook, x_thread)" in src
        assert "lead_title=lead_chapter_title," in src
        # The feed title is never the chapter-only answer.
        i = src.index("lead_chapter_title = title_hook if title_hook != hook else \"\"")
        assert "title_hook =" not in src[i:i + 900].split("lead_chapter_title = title_hook")[1]
