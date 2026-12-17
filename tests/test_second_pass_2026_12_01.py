"""Dec 1 2026 second script pass: what each prompt change pins.

Rehearsed before/after on the same news day (Actions "Run show", rehearse);
register `second-pass-scripts-2026-12-01`.
"""

from pathlib import Path

PROMPTS = Path(__file__).resolve().parent.parent / "shows" / "prompts"


def _read(name: str) -> str:
    return (PROMPTS / name).read_text()


def test_mit_names_an_account_only_where_it_changes_the_arithmetic():
    text = _read("modern_investing_podcast.txt")
    assert "reference TFSA/RRSP implications" not in text
    assert "only where the account changes the arithmetic" in text
    assert "An item without an Action line ends on its last fact." in text


def test_mit_digest_quick_hits_action_is_optional_only():
    text = _read("modern_investing_digest.txt")
    assert "EVERY item MUST include a concrete portfolio action" not in text


def test_uc_script_speaks_the_cold_open_before_the_backstory():
    text = _read("unintended_consequences_podcast.txt")
    assert "[The Cold Open's turn" in text
    assert text.index("[The Cold Open's turn") < text.index("[The Good Intention]\nEstablish")


def test_uc_brief_quotes_no_frame():
    assert "This was designed to [X]" not in _read("unintended_consequences_episode.txt")


def test_top_world_both_sides_is_never_a_ten_story():
    text = _read("omni_view_world_digest.txt")
    assert "The question is never one an item in The Ten already told" in text


def test_fpd_research_asks_for_input_prices_in_the_one_search():
    import sys
    root = PROMPTS.parent.parent
    sys.path.insert(0, str(root))
    from engine.config import load_config
    fpd = load_config(root / "shows" / "first_principles.yaml")
    assert fpd.narrative_research == 12 and fpd.fetch_full_text >= 10
    assert "PRICES of the raw inputs" in fpd.narrative_research_focus
    uc = load_config(root / "shows" / "unintended_consequences.yaml")
    # Dec 17 2026 (tests/test_narrative_story_2026_12_17.py): UC now asks
    # for sources that tell the case through its people.
    assert "through the people" in uc.narrative_research_focus
    src = (root / "engine" / "fetcher.py").read_text()
    body = src[src.index("def fetch_topic_research_articles"):]
    body = body[:body.find("\ndef ", 10)]
    assert body.count("grok_generate_text(") == 1
    assert "focus" in body


class TestOneAskAfterTheLastStory:
    """Dec 1 2026, operator pick 10a: about 20 seconds after the last story."""

    def _closings(self):
        import datetime
        import sys
        sys.path.insert(0, str(PROMPTS.parent.parent))
        from engine.closing_tail import one_ask_closing
        from engine.intros import build_closing_block
        for day in range(1, 8):
            d = datetime.date(2026, 12, day)
            for slug in ("tesla", "first_principles", "planetterrian",
                         "omni_view_world", "models_agents", "vancouver",
                         "unintended_consequences", "modern_investing"):
                closing = build_closing_block(slug, episode_num=1, today_str="x", date=d)
                yield slug, closing, one_ask_closing(closing, slug, d)

    def test_one_ask_and_a_short_tail(self):
        from engine.closing_tail import ASK_SENTENCE_RE
        for slug, _, out in self._closings():
            assert out is not None, slug
            assert len(out.split()) <= 50, (slug, out)
            sentences = [s for s in out.split(". ") if ASK_SENTENCE_RE.search(s)]
            assert len(sentences) <= 2, (slug, out)  # one ask, maybe two sentences

    def test_the_price_line_is_never_stripped(self):
        from engine.closing_tail import strip_asks
        close = ("Patrick: That's your Tesla news for today. T S L A is trading at "
                 "four hundred dollars, up two percent. A quick rating on Apple "
                 "Podcasts helps. I'm Patrick in Vancouver.")
        out = strip_asks(close)
        assert "trading at four hundred dollars" in out and "rating" not in out

    def test_russian_and_dialogue_shows_keep_their_tail(self):
        import datetime
        from engine.closing_tail import one_ask_closing
        d = datetime.date(2026, 12, 2)
        assert one_ask_closing("Олья: Спасибо.", "finansy_prosto", d) is None
        assert one_ask_closing("PATRICK: Bye.\nDAN: Bye.", "dp_pod", d) is None

    def test_spacex_keeps_ask_a_as_its_one_ask(self):
        import datetime
        from engine.closing_tail import one_ask_closing
        from engine.intros import SPACEX_ASK_A_END_STING
        close = ("Patrick: That's your SpaceX news for today. I'm Patrick in "
                 "Vancouver. " + SPACEX_ASK_A_END_STING)
        out = one_ask_closing(close, "spacex", datetime.date(2026, 12, 2))
        assert out.count(SPACEX_ASK_A_END_STING) == 1
        assert "nerranetwork" not in out.lower()

    def test_the_pipeline_uses_it(self):
        src = (PROMPTS.parent.parent / "engine" / "pipeline.py").read_text()
        assert "one_ask_closing(" in src
        assert '_show_slug and _one_ask is None' in src


def test_fewer_deeper_stories_on_planetterrian_and_ff():
    for name in ("planetterrian_digest.txt", "fascinating_frontiers_digest.txt"):
        d = _read(name)
        assert "At most 7 items" in d and "at most nine" in d
    assert "FEWER STORIES, EACH EXPLAINED" in _read("planetterrian_digest.txt")


class TestNarrativeRetryFillsFromTheBrief:
    """9a: the narrative expansion retry adds what the brief carries, with a ceiling."""

    def test_no_sentence_multiplying_and_a_ceiling(self):
        from engine.generator import (
            NARRATIVE_RETRY_CEILING_WORDS, _build_expansion_retry_prompt,
        )
        p = _build_expansion_retry_prompt(896, 1200, "BRIEF", "SCRIPT", narrative=True)
        assert "two or three full" not in p and "several minutes" not in p
        assert f"{NARRATIVE_RETRY_CEILING_WORDS:,} words" in p
        assert "SAY EACH FACT ONCE" in p
        assert "skipped or compressed" in p


class TestNewsRetryNeverNamesTheOutletAlone:
    def test_no_sentence_quota_and_no_outlet_sentence(self):
        from engine.generator import _build_expansion_retry_prompt
        p = _build_expansion_retry_prompt(834, 1600, "DIGEST", "SCRIPT")
        assert "5-7 fact-bearing" not in p
        assert "only content is which outlet" in p
        assert "MORE STORIES AT FULL DEPTH" in p
