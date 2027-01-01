"""Launch drift guards for SpaceX Daily (June 2026).

The show was scaffolded with every June 2026 lesson baked in at launch;
these pins keep them from regressing:

* chapter markers carry positional ``where`` anchors (Introduction=start,
  Closing=end) — the Tesla/FP chapter-bug class where the closing's brand
  mention re-opened an "Introduction" chapter on the sign-off.
* every closing-pool variant in engine/intros.py is matched by the YAML
  Closing chapter pattern, so no episode ships without a Closing chapter
  (the MAB orphan-closing class).
* ONE unified length target: min_podcast_words floor sits just under the
  prompt's stated 1,900-2,200w target, with the digest-carrying expansion
  retry opted in.
* show memory is registered + enabled so the narrative tracker runs from
  episode 1.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from engine.chapters import parse_chapters  # noqa: E402
from engine.config import load_config  # noqa: E402
from engine.intros import _SHOW_PERSONALITIES, build_closing_block, SPACEX_ASK_A_END_STING  # noqa: E402
from engine.show_memory import SHOW_MEMORY_CONFIGS  # noqa: E402


def _spacex_markers():
    cfg = yaml.safe_load((_ROOT / "shows/spacex.yaml").read_text(encoding="utf-8"))
    return cfg["chapters"]["section_markers"]


def _closing_pattern():
    return next(m["pattern"] for m in _spacex_markers() if m["title"] == "Closing")


class TestConfigLoads:
    def test_full_config_loads(self):
        cfg = load_config(_ROOT / "shows/spacex.yaml")
        assert cfg.name == "SpaceX Daily"
        assert cfg.slug == "spacex"

    def test_one_length_target_with_expand_retry(self):
        cfg = load_config(_ROOT / "shows/spacex.yaml")
        # Recalibrated 1700 -> 1300 after Ep2 skipped on a thin day (grok-4.3
        # plateau + digest ceiling); the Engineering Deep Dive length lever
        # is the quality-preserving fix in the podcast prompt.
        assert cfg.llm.min_podcast_words == 1300
        # Superseded 2026-07-29: length is attacked at the digest stage
        # only — see tests/test_cost_efficiency_pass.py.
        assert cfg.llm.podcast_expand_below_target is False
        assert cfg.llm.digest_expand_below_target is True

    def test_memory_enabled_and_registered(self):
        cfg = load_config(_ROOT / "shows/spacex.yaml")
        assert cfg.memory_enabled is True
        assert "spacex" in SHOW_MEMORY_CONFIGS
        mem = SHOW_MEMORY_CONFIGS["spacex"]
        assert "starship" in mem.default_programs
        assert "starlink" in mem.default_programs


class TestJunkTitleFilter:
    """July 2 2026: a pirate soccer-stream SEO title was laundered into an
    on-air 'fact' — Ep18 shipped "SpaceX Falcon 9 Launches Starlink 6-103
    Fiorentina Vs Genoa (RvpT3PF26j)" and the host spoke "designated
    Fiorentina versus Genoa". The stream-spam class appends a YouTube-style
    video ID in trailing parens; the exclude pattern drops that while
    keeping "(video)" and legit "… vs …" comparison articles."""

    @staticmethod
    def _pats():
        cfg = yaml.safe_load((_ROOT / "shows/spacex.yaml").read_text(encoding="utf-8"))
        return cfg.get("exclude_title_patterns", []) or []

    def test_drops_the_pirate_stream_title(self):
        from engine.utils import drop_excluded_titles
        arts = [{"title": "SpaceX Falcon 9 Launches Starlink 6-103 Fiorentina Vs Genoa (RvpT3PF26j)"}]
        kept, dropped = drop_excluded_titles(arts, self._pats())
        assert dropped == 1 and not kept

    def test_keeps_legit_titles(self):
        from engine.utils import drop_excluded_titles
        keep = [
            "SpaceX's next Starship breathes fire for 1st time in prelaunch test (video)",
            "Starship vs Falcon 9: a full comparison of the two rockets",
            "SpaceX launches 24 Starlink satellites from California, sticks landing",
            "SPCX: Should you Buy the Dip?",
        ]
        kept, dropped = drop_excluded_titles([{"title": t} for t in keep], self._pats())
        survivors = [a["title"] for a in kept]
        assert dropped == 0, f"over-dropped: {[t for t in keep if t not in survivors]}"


class TestChapterPositionalAnchors:
    def test_introduction_anchored_to_start(self):
        by_title = {m["title"]: m for m in _spacex_markers()}
        assert by_title["Introduction"].get("where") == "start"

    def test_closing_anchored_to_end(self):
        by_title = {m["title"]: m for m in _spacex_markers()}
        assert by_title["Closing"].get("where") == "end"

    def test_teaser_anchored_to_end(self):
        by_title = {m["title"]: m for m in _spacex_markers()}
        assert by_title["Tomorrow Teaser"].get("where") == "end"


class TestClosingBeforeMarketWatch:
    """The code-supplied closing block appends the SPCX price, which the
    Market Watch pattern also matches. Closing MUST be listed before Market
    Watch so it wins the sign-off line — otherwise weekly-recap episodes
    (no separate Market Watch segment) ship with the sign-off mis-titled
    'Market Watch' and NO Closing chapter (Ep3 2026-06-14 orphan-closing)."""

    def test_closing_listed_before_market_watch(self):
        titles = [m["title"] for m in _spacex_markers()]
        assert titles.index("Closing") < titles.index("Market Watch"), (
            "Closing must precede Market Watch so the price-carrying sign-off "
            "line is titled Closing, not Market Watch"
        )

    def test_recap_signoff_with_price_gets_closing_chapter(self):
        # Weekly-recap shape: no separate Market Watch segment; the closing
        # carries the SPCX price (the exact Ep3 failure).
        script = (
            "Welcome to SpaceX Daily, episode 3. Let's get into it.\n\n"
            "From an engineering standpoint, the booster catch geometry is "
            "the whole game this week.\n\n"
            "Before we go, the static-fire attempt is the item to watch next week.\n\n"
            "And that's a wrap on today's SpaceX developments. S P C X closed "
            "at one hundred sixty dollars and ninety-five cents. See you next time."
        )
        titles = [c.title for c in parse_chapters(
            script, _spacex_markers(), show_name="SpaceX Daily")]
        assert "Closing" in titles, titles
        assert "Market Watch" not in titles, (
            "no Market Watch segment in a recap — the price-only sign-off must "
            f"not create a spurious Market Watch chapter: {titles}")

    def test_daily_keeps_both_market_watch_and_closing(self):
        # Daily shape: a real Market Watch segment AND a price-carrying close.
        script = (
            "Welcome to SpaceX Daily. Let's get into today's developments.\n\n"
            "From an engineering standpoint, Raptor 3's plumbing is the story.\n\n"
            "And a quick market note: S P C X is at two hundred one dollars, "
            "down two percent.\n\n"
            "That's a wrap on today's SpaceX developments. S P C X is trading "
            "at two hundred one dollars, down two percent. See you tomorrow."
        )
        titles = [c.title for c in parse_chapters(
            script, _spacex_markers(), show_name="SpaceX Daily")]
        assert "Market Watch" in titles and "Closing" in titles, titles


class TestClosingPoolMatchesChapterPattern:
    def test_every_closing_variant_matched(self):
        regex = re.compile(_closing_pattern(), re.IGNORECASE)
        for variant in _SHOW_PERSONALITIES["spacex"]["closings"]:
            assert regex.search(variant), (
                "SpaceX closing-pool variant not matched by the Closing chapter "
                f"pattern — episodes using it ship without a Closing chapter: "
                f"{variant[:80]!r}"
            )

    def test_resolved_closing_block_matched(self):
        regex = re.compile(_closing_pattern(), re.IGNORECASE)
        block = build_closing_block(
            "spacex", episode_num=1, today_str="June 12, 2026",
        )
        assert regex.search(block), block[:120]


class TestRealScriptParsesCleanly:
    """The closing variants mention 'SpaceX' heavily; without the positional
    anchors the Introduction pattern ('SpaceX Daily|welcome to SpaceX') could
    re-open an Introduction chapter on the sign-off."""

    def _build_script(self, closing_idx: int):
        intro = "Hey, welcome to SpaceX Daily, episode one. I'm Patrick in Vancouver."
        body_lines = [
            "Here's what's happening at SpaceX today.",
            "Starship's next flight test is stacking at Starbase this week.",
        ]
        for i in range(36):
            body_lines.append(
                f"This is body sentence number {i} carrying launch detail and "
                f"named hardware forward."
            )
        body_lines.append("From an engineering standpoint, the math favors reuse.")
        body_lines.append("Before we go, tomorrow we watch the static fire window.")
        closing = _SHOW_PERSONALITIES["spacex"]["closings"][closing_idx]
        return "\n".join([intro, "", *body_lines, "", closing])

    def test_single_introduction_first_and_closing_last(self):
        for idx in range(len(_SHOW_PERSONALITIES["spacex"]["closings"])):
            chapters = parse_chapters(
                self._build_script(idx), _spacex_markers(), show_name="SpaceX Daily",
            )
            titles = [c.title for c in chapters]
            assert titles, "no chapters parsed"
            assert titles[0] == "Introduction", titles
            assert titles.count("Introduction") == 1, (
                f"closing brand mention re-opened Introduction: {titles}"
            )
            assert titles[-1] == "Closing", (idx, titles)


class TestPromptContracts:
    def test_prompts_carry_memory_placeholder(self):
        for fname in ("spacex_digest.txt", "spacex_podcast.txt"):
            text = (_ROOT / "shows/prompts" / fname).read_text(encoding="utf-8")
            assert "{narrative_memory_section}" in text, fname

    def test_podcast_prompt_states_one_length_target(self):
        text = (_ROOT / "shows/prompts/spacex_podcast.txt").read_text(encoding="utf-8")
        # Nov 14 2026: 1,500-1,900 / 11-14 min -> 1,300-1,700 / 9-12 min, the
        # deep dive no longer a length lever (remaining-shows review).
        assert text.count("1,700") == 1, (
            "ONE unified length target: the prompt must state the word target "
            "exactly once"
        )

    def test_system_prompt_length_agrees_with_podcast_prompt(self):
        # The system + podcast prompts must state the SAME length window
        # (the contradictory-length class every June 2026 review fixed).
        # Recalibrated to 11-14 min after the Ep2 thin-day skip; 9-12 min on
        # Nov 14 2026 with the podcast prompt's 1,300-1,700 words.
        system = (_ROOT / "shows/prompts/spacex_system.txt").read_text(encoding="utf-8")
        assert "9–12 minutes" in system
        assert "11–14" not in system and "10–12" not in system and "12–14" not in system


class TestXaiEngineeringScope:
    """June 2026 scope broadening: the engineering analysis (Engineering Deep
    Dive + AI & Compute) explicitly covers xAI software-systems engineering and
    the xAI business, not only SpaceX hardware. Chapter-anchor REQUIRED phrases
    stay intact (guarded elsewhere)."""

    def _txt(self, fname):
        return (_ROOT / "shows/prompts" / fname).read_text(encoding="utf-8").lower()

    def test_deep_dive_admits_software_engineering(self):
        for fname in ("spacex_digest.txt", "spacex_podcast.txt"):
            t = self._txt(fname)
            assert "software-engineering" in t or "software engineering" in t, fname
            assert "colossus" in t and ("inference" in t or "gpu" in t), fname

    def test_ai_section_covers_xai_business(self):
        for fname in ("spacex_digest.txt", "spacex_podcast.txt"):
            t = self._txt(fname)
            # business of xAI: funding/valuation/capex + ecosystem economics
            assert "business" in t, fname
            assert ("funding" in t or "valuation" in t or "capex" in t), fname

    def test_system_prompt_widens_engineering_heart(self):
        t = self._txt("spacex_system.txt")
        assert "xai" in t and ("ai-infrastructure" in t or "software-systems" in t), t[:200]

    def test_deep_dive_chapter_anchor_preserved(self):
        # Broadening must not drop the REQUIRED chapter-key phrase. Since
        # Aug 15 2026 the deep-dive anchor is the date-rotated
        # {engineering_anchor} hook variable (every rotation value matches
        # the chapter pattern — see TestEngineeringAnchorRotation).
        t = self._txt("spacex_podcast.txt")
        assert "{engineering_anchor}" in t and "on the ai front" in t


class TestIpoPositioning:
    """June 13 2026 repositioning: the show launched on SpaceX's IPO day
    (Nasdaq: SPCX, June 12 2026) and is the daily companion for following
    the now-public company."""

    def test_prompts_carry_hook_placeholders(self):
        digest = (_ROOT / "shows/prompts/spacex_digest.txt").read_text(encoding="utf-8")
        podcast = (_ROOT / "shows/prompts/spacex_podcast.txt").read_text(encoding="utf-8")
        assert "{spcx_market_block}" in digest
        assert "{ipo_debut_section}" in digest
        assert "{ipo_debut_section}" in podcast

    def test_debut_section_fires_on_episode_one_only(self):
        from shows.hooks.spacex import _ipo_debut_section
        ep1 = _ipo_debut_section(1)
        assert "IPO" in ep1 and "subscribe" in ep1.lower()
        assert _ipo_debut_section(2) == ""
        assert _ipo_debut_section(None) == ""

    def test_market_block_empty_on_invalid_quote(self):
        # Failed/invalid quote must render an EMPTY block — the prompts
        # then omit the price line entirely (never "price unavailable",
        # the Tesla Ep4xx failure mode).
        from shows.hooks.spacex import _build_market_block
        assert _build_market_block(0.0, "") == ""
        block = _build_market_block(161.0, "+19.3%")
        assert "$161.00" in block and "verbatim" in block

    def test_quote_validation_band_and_deviation_guard(self, monkeypatch):
        """Band + deviation guard, pinned against a STUBBED cache.

        The in-band assertion used to read the live committed
        ``api/spcx.json``: once SPCX drifted far enough from the 161.00
        literal (115.07 by 2026-07-25) the deviation guard rejected it and
        this guard failed on price movement rather than on a code change.
        Stub the cache so both halves stay deterministic.
        """
        from shows.hooks import spacex as hook

        monkeypatch.setattr(hook, "_load_cached_price", lambda: None)
        assert not hook._validate(5.0)       # below band
        assert not hook._validate(5000.0)    # above band
        assert hook._validate(161.0)         # in band, no cache to compare

        # With a cache present the deviation guard is what rejects.
        monkeypatch.setattr(hook, "_load_cached_price", lambda: 160.0)
        assert hook._validate(161.0)         # ~0.6% move accepted
        assert not hook._validate(400.0)     # >35% move rejected

    def test_market_watch_chapter_marker(self):
        by_title = {m["title"]: m for m in _spacex_markers()}
        assert "Market Watch" in by_title

    def test_public_markets_program_seeded(self):
        prog = SHOW_MEMORY_CONFIGS["spacex"].default_programs["public_markets"]
        assert "SPCX" in prog["status"]
        assert any("earnings" in q.lower() for q in prog["key_open_questions"])

    def test_descriptions_state_public_company(self):
        cfg = yaml.safe_load((_ROOT / "shows/spacex.yaml").read_text(encoding="utf-8"))
        assert "SPCX" in cfg["description"]
        assert "SPCX" in cfg["publishing"]["rss_description"]


class TestStockClosing:
    """TST-parity spoken closing: date-rotated variants carrying the SPCX
    price, with the price sentence OMITTED when the quote failed
    validation — never 'price unavailable' (Tesla Ep4xx failure mode)."""

    def test_every_hook_closing_variant_matches_closing_pattern(self):
        from shows.hooks.spacex import _CLOSING_VARIANTS
        regex = re.compile(_closing_pattern(), re.IGNORECASE)
        for variant in _CLOSING_VARIANTS:
            rendered = variant.format(price_sentence="")
            assert regex.search(rendered), rendered[:90]

    def test_price_sentence_omitted_on_invalid_quote(self):
        from shows.hooks.spacex import _pick_closing
        import datetime
        closing = _pick_closing(0.0, "", "", date=datetime.date(2026, 6, 13))
        assert "Ess Pee See Ex" not in closing
        assert "S P C X" not in closing
        assert "unavailable" not in closing.lower()

    # A Wednesday at 10:00 New York = a live session; the verb test must
    # not depend on the wall clock the suite happens to run at.
    _SESSION_OPEN = __import__("datetime").datetime(2026, 9, 2, 14, 0, tzinfo=__import__("datetime").timezone.utc)

    def test_price_sentence_phrasing_by_source(self):
        from shows.hooks.spacex import _price_sentence
        closed = _price_sentence(161.0, "+19.2%", "yfinance_history", now=self._SESSION_OPEN)
        assert closed.startswith("Ess Pee See Ex closed at")
        assert "percent" in closed
        live = _price_sentence(161.0, "+19.2%", "yfinance_fast_info", now=self._SESSION_OPEN)
        assert "is trading at" in live and "closed" not in live

    def test_price_sentence_says_closed_outside_a_session(self):
        """Sep 4 2026: the run lands ~07:30 UTC (03:30 New York, before
        pre-market), so fast_info's last trade is the prior close — and
        Ep084 (Sat) / Ep085 (Sun) / Ep086 (Mon) all said "is trading at"
        on Friday's number. The verb follows the clock."""
        import datetime
        from shows.hooks.spacex import _price_sentence, _market_is_open
        run_time = datetime.datetime(2026, 9, 3, 7, 30, tzinfo=datetime.timezone.utc)  # Thu 03:30 ET
        saturday = datetime.datetime(2026, 8, 29, 14, 0, tzinfo=datetime.timezone.utc)
        assert not _market_is_open(run_time)
        assert not _market_is_open(saturday)
        assert _market_is_open(self._SESSION_OPEN)
        assert "closed at" in _price_sentence(141.5, "+1.0%", "yfinance_fast_info", now=run_time)
        # Oct 18 2026: a weekend close names its day.
        assert "closed Friday at" in _price_sentence(141.5, "+1.0%", "yfinance_fast_info", now=saturday)

    def test_zero_move_is_unchanged_never_down_zero(self):
        """Ep080 closed with "down zero percent" (digest: "-0.0% vs the
        previous close"). Rounding happens before the sign is chosen and
        a zero move is spoken as unchanged."""
        from shows.hooks.spacex import _price_sentence
        out = _price_sentence(135.0, "+0.0%", "yfinance_history")
        assert "unchanged" in out and "zero percent" not in out
        out = _price_sentence(135.0, "-0.0%", "yfinance_history")
        assert "unchanged" in out and "down" not in out

    def test_change_str_never_negative_zero(self):
        import shows.hooks.spacex as hook
        captured = {}
        def fake_persist(price, prev_close, change_str, source):
            captured["change_str"] = change_str
        with __import__("unittest.mock").mock.patch.object(hook, "_persist", fake_persist), \
             __import__("unittest.mock").mock.patch.object(hook, "_quote_from_fast_info", lambda: (135.0, 135.04)), \
             __import__("unittest.mock").mock.patch.object(hook, "_validate", lambda p: True):
            price, change_str, source = hook._fetch_spcx_quote()
        assert change_str == "+0.0%", change_str

    def test_market_watch_pattern_matches_session_verbs(self):
        # Ep087 "finished the session higher by nearly two percent" shipped
        # with no Market Watch chapter.
        import re
        import yaml
        cfg = yaml.safe_load((_ROOT / "shows/spacex.yaml").read_text(encoding="utf-8"))
        marker = next(m for m in cfg["chapters"]["section_markers"] if m["title"] == "Market Watch")
        rx = re.compile(marker["pattern"], re.IGNORECASE)
        assert rx.search("Ess Pee See Ex finished the session higher by nearly two percent.")
        assert rx.search("SPCX ended the session down one percent.")

    def test_closing_rotates_by_date(self):
        from shows.hooks.spacex import _pick_closing
        import datetime
        days = [datetime.date(2026, 6, 13) + datetime.timedelta(days=i) for i in range(4)]
        closings = {_pick_closing(161.0, "+1.0%", "yfinance_history", date=d) for d in days}
        assert len(closings) == 4, "closing must rotate daily, not fossilize"

    def test_tone_hint_mapping(self):
        # June 2026 rebalance: lively/engineering-forward by DEFAULT, with
        # only a mild stock flavor — energy never hinges on the ticker.
        from shows.hooks.spacex import _tone_from_change
        for args in [(161.0, "+19.2%"), (150.0, "-3.1%"), (0.0, "")]:
            assert "energy" in _tone_from_change(*args).lower()
        assert "upbeat" in _tone_from_change(161.0, "+19.2%")
        assert "down market day" in _tone_from_change(150.0, "-3.1%")

    def test_spcx_ticker_letter_spelled_for_tts(self):
        # Aug 27 2026: letter-NAME words, not spaced letters — Grok's
        # text_normalization read the "S P" bigram as the S&P index and
        # Ep051 aired "S&P CX closed at $112.20". The map value, the hook's
        # script-save expansion, and the spoken market lines must all agree
        # or the saved _tts.txt stops matching the audio input.
        from shows.hooks.spacex import pronunciation_overrides
        pron = yaml.safe_load(
            (_ROOT / "shows/pronunciation_map.yaml").read_text(encoding="utf-8")
        )
        assert pron["corrections"].get("SPCX") == "Ess Pee See Ex"
        assert pronunciation_overrides()["extra_acronyms"]["SPCX"] == "Ess Pee See Ex"

    def test_spcx_spelling_cannot_trigger_sp_index_merge(self):
        # The regression signature: a spelling whose spoken form starts with
        # the bare "S P" bigram gets merged to "S&P" by Grok's server-side
        # normalizer. Whatever the spelling becomes, it must never reopen that.
        pron = yaml.safe_load(
            (_ROOT / "shows/pronunciation_map.yaml").read_text(encoding="utf-8")
        )
        spoken = pron["corrections"]["SPCX"]
        assert not re.match(r"^S\s+P\b", spoken), (
            f"SPCX spelling {spoken!r} leads with the 'S P' bigram — Grok "
            "text_normalization reads that as the S&P index (Ep051 aired "
            "'S&P CX')"
        )

    def test_new_spcx_spelling_matches_market_watch_pattern(self):
        # Chapter patterns parse the saved script, which now carries the
        # letter-name spelling — Market Watch must fire on it (and the old
        # spaced form stays tolerated for the committed archive).
        markers = _spacex_markers()
        mw = next(m for m in markers if m["title"] == "Market Watch")
        for line in (
            "And a quick market note: Ess Pee See Ex is trading at two "
            "hundred one dollars.",
            "Ess Pee See Ex closed at one hundred sixty dollars.",
            "A quick look at the tape shows S P C X at one hundred forty dollars.",
        ):
            assert re.search(mw["pattern"], line, re.IGNORECASE), line

    def test_tf_thrust_unit_expanded_for_tts(self):
        """Ep2 lesson: "thrust now exceeds 280 tf" was spoken as "280 T F"
        (Whisper transcribed letters, twice). The hook's pronunciation
        override expands the rocket-thrust unit so it reads as a unit, not
        spelled letters. A unit expansion (km→kilometers class), NOT a
        phonetic respelling (landmine #17)."""
        from shows.hooks.spacex import pronunciation_overrides
        from assets.pronunciation import prepare_text_for_tts

        ov = pronunciation_overrides()
        assert ov["extra_words"]["tf"] == "tons-force"
        out = prepare_text_for_tts(
            "Thrust now exceeds 280 tf today.",
            extra_words=ov["extra_words"],
        )
        assert "tons-force" in out
        assert "280 tf " not in out + " "
        # Must not maul real words that merely contain the letters.
        assert "software" in prepare_text_for_tts(
            "the software shipped", extra_words=ov["extra_words"])


class TestEp001RegressionChapters:
    """Ep001 lesson: chapters parse the POST-pronunciation script, where
    assets/pronunciation.py renders 'SpaceX' as 'Space X' — Ep001 shipped
    with NO Introduction chapter because the pattern only knew the written
    form. The patterns must match the real shipped script."""

    def test_real_ep001_script_parses_with_intro_and_closing(self):
        script_path = (
            _ROOT / "digests/spacex/SpaceX_Daily_Ep001_20260613_tts.txt"
        )
        if not script_path.exists():
            import pytest
            pytest.skip("Ep001 artifact not present")
        chapters = parse_chapters(
            script_path.read_text(encoding="utf-8"),
            _spacex_markers(),
            show_name="SpaceX Daily",
        )
        titles = [c.title for c in chapters]
        assert titles[0] == "Introduction", titles
        assert titles[-1] == "Closing", titles
        assert "Market Watch" in titles

    def test_podcast_prompt_requires_chapter_entry_phrases(self):
        # Ep001 spoke the Counterpoint and Engineering Angle content but
        # never used the entry phrases, so those chapters were lost. The
        # prompt now REQUIRES them.
        text = (_ROOT / "shows/prompts/spacex_podcast.txt").read_text(encoding="utf-8")
        assert 'REQUIRED: open the segment with the words "One thing worth watching"' in text
        # Aug 15 2026: the two-item menu became a date-rotated hook
        # variable ({engineering_anchor}) after the first option ran
        # 10/10 for five consecutive reviews.
        assert '"{engineering_anchor}"' in text


class TestLaunchDashboard:
    """SpaceX Launch Dashboard data + page."""

    def test_fetcher_pure_helpers(self):
        import importlib.util
        import datetime as dt
        spec = importlib.util.spec_from_file_location(
            "fetch_spacex_launches", _ROOT / "scripts" / "fetch_spacex_launches.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # _slim_launch reduces a raw record
        raw = {
            "id": "x", "name": "Falcon 9 | Starlink", "net": "2026-06-15T14:00:00Z",
            "status": {"abbrev": "Go", "name": "Go for Launch"},
            "rocket": {"configuration": {"name": "Falcon 9"}},
            "pad": {"name": "SLC-40", "location": {"name": "Cape Canaveral"}},
            "mission": {"name": "Starlink", "description": "d"},
            "launch_service_provider": {"id": 121, "name": "SpaceX"},
        }
        slim = mod._slim_launch(raw)
        assert slim["rocket"] == "Falcon 9" and slim["pad"] == "SLC-40"
        assert mod._is_spacex(raw) is True
        assert mod._is_spacex({"launch_service_provider": {"id": 1}}) is False
        # cadence: 12 month buckets, counts by YYYY-MM
        now = dt.datetime(2026, 6, 13, tzinfo=dt.timezone.utc)
        prev = [{"net": "2026-06-01T00:00:00Z"}, {"net": "2026-06-10T00:00:00Z"},
                {"net": "2026-05-02T00:00:00Z"}]
        cad = mod._monthly_cadence(prev)
        assert len(cad) == 12
        # _monthly_cadence buckets against the real current month, so assert
        # by month key (not position) — cad[-1] shifts on every rollover and
        # made this test a time bomb that broke on the 1st of each month.
        by_month = {b["month"]: b["count"] for b in cad}
        assert by_month.get("2026-06") == 2
        assert by_month.get("2026-05") == 1
        # stats
        st = mod._stats(prev, now)
        assert st["launches_ytd"] == 3
        assert st["launches_last_30d"] >= 2

    def test_dashboard_page_renders(self):
        import generate_html as g
        g.generate_spacex_dashboard(dry_run=True)  # smoke

    def test_dashboard_in_sitemap_and_show_page_links_it(self):
        # show page hero links the dashboard
        html = (_ROOT / "spacex.html").read_text(encoding="utf-8") if (_ROOT / "spacex.html").exists() else ""
        if html:
            assert "spacex-dashboard.html" in html


class TestComprehensiveCoverageAndAISection:
    """June 13 2026: broaden coverage to the whole SpaceX business + a
    dedicated AI section (SpaceX↔xAI/Grok/X), per operator direction.

    July 10 2026: Cursor/Anysphere + full-business narrative programs
    (Starshield, launch infrastructure, xAI/Grok, Cursor) added so the
    AI & Compute beat and memory tracker cover the whole Musk stack.
    """

    def test_keywords_cover_business_breadth_and_ai(self):
        cfg = yaml.safe_load((_ROOT / "shows/spacex.yaml").read_text(encoding="utf-8"))
        kw = {k.lower() for k in cfg["keywords"]}
        for needed in ("xai", "grok", "raptor", "starship", "starlink",
                       "gigabay", "ai satellite", "orbital data center",
                       "cursor", "anysphere", "starshield", "cursor ai"):
            assert needed in kw, needed

    def test_ai_x_accounts_present(self):
        cfg = yaml.safe_load((_ROOT / "shows/spacex.yaml").read_text(encoding="utf-8"))
        handles = {a["handle"].lower() for a in cfg["x_accounts"]}
        assert "xai" in handles and "cursor_ai" in handles
        # Oct 11 2026: @grok reads as a grounded deep-dive LEAD, never an X
        # source (a reply verified against its own text proves nothing).
        assert "grok" not in handles
        assert cfg["grok_leads"]["enabled"] is True

    def test_cursor_and_xai_feeds_and_searches(self):
        cfg = yaml.safe_load((_ROOT / "shows/spacex.yaml").read_text(encoding="utf-8"))
        labels = " ".join(s.get("label", "") for s in cfg["sources"]).lower()
        assert "cursor" in labels and "xai" in labels
        searches = " ".join(cfg["web_search_queries"]).lower()
        assert "cursor" in searches and "anysphere" in searches
        assert "dragon" in searches or "starshield" in searches

    def test_digest_and_podcast_have_ai_section(self):
        digest = (_ROOT / "shows/prompts/spacex_digest.txt").read_text(encoding="utf-8")
        podcast = (_ROOT / "shows/prompts/spacex_podcast.txt").read_text(encoding="utf-8")
        assert "### AI & Compute" in digest
        assert "AI & Compute" in podcast and "On the AI front" in podcast
        # business-breadth instruction present
        assert "COVER THE WHOLE BUSINESS" in digest
        assert "Cursor" in digest and "Cursor" in podcast
        assert "Anysphere" in digest

    def test_narrative_programs_cover_ai_and_full_business(self):
        from engine.show_memory import SHOW_MEMORY_CONFIGS
        mem = SHOW_MEMORY_CONFIGS["spacex"]
        for needed in ("starship", "starlink", "falcon_reuse", "dragon_crew",
                       "raptor_engines", "xai_grok_compute", "cursor_ai",
                       "starshield_gov", "launch_infrastructure", "public_markets"):
            assert needed in mem.default_programs, needed

    def test_cursor_mention_pattern_avoids_mouse_false_positive(self, tmp_path):
        from engine.show_memory import (
            SHOW_MEMORY_CONFIGS, auto_update_narrative_from_digest, load_narrative_tracker,
        )
        cfg = SHOW_MEMORY_CONFIGS["spacex"]
        # Seed tracker with defaults (incl. cursor_ai)
        tracker = load_narrative_tracker(tmp_path, cfg)
        assert "cursor_ai" in tracker["programs"]
        # Mouse-cursor prose must NOT advance Cursor freshness
        auto_update_narrative_from_digest(
            tmp_path, cfg,
            "The operator moved the mouse cursor across the launch dashboard.",
            99, "2026-07-10",
        )
        tracker = load_narrative_tracker(tmp_path, cfg)
        assert tracker["programs"]["cursor_ai"].get("last_mentioned_episode") is None
        # Real Cursor/Grok news must advance it
        auto_update_narrative_from_digest(
            tmp_path, cfg,
            "Grok is now selectable inside the Cursor AI editor from Anysphere.",
            100, "2026-07-10",
        )
        tracker = load_narrative_tracker(tmp_path, cfg)
        assert tracker["programs"]["cursor_ai"]["last_mentioned_episode"] == 100

    def test_ai_chapter_marker_and_tracker(self):
        cfg = yaml.safe_load((_ROOT / "shows/spacex.yaml").read_text(encoding="utf-8"))
        titles = {m["title"] for m in cfg["chapters"]["section_markers"]}
        assert "AI & Compute" in titles
        from engine.content_tracker import SPACEX_SECTION_PATTERNS
        assert "ai_compute" in SPACEX_SECTION_PATTERNS

    def test_ai_section_chapter_parses(self):
        # The marker must match BOTH "AI" and the post-pronunciation "A I"
        # form (the TTS layer spaces acronyms) — Ep2 shipped the AI segment
        # with no chapter because the marker only knew "ai".
        for ai in ("AI", "A I"):
            script = "\n".join([
                "Hey, welcome to SpaceX Daily, episode five. I'm Patrick in Vancouver.",
                "Here's what's happening at SpaceX today.",
                *[f"Body sentence {i} with launch detail." for i in range(20)],
                "One thing worth watching is the FAA timeline.",
                f"On the {ai} front, the orbital data center plan ties into the compute push.",
                "From an engineering standpoint, reuse drives the cost curve.",
                "Before we go, watch the static fire window.",
                "That's a wrap on today's SpaceX developments. See you tomorrow.",
            ])
            chapters = parse_chapters(script, _spacex_markers(), show_name="SpaceX Daily")
            titles = [c.title for c in chapters]
            assert "AI & Compute" in titles, (ai, titles)


class TestResourcesAndDashboardStatsExpansion:
    """June 13 2026: xAI/Cursor/partnership resources + dashboard fleet stats."""

    def test_resources_include_xai_cursor_partnerships(self):
        import generate_html as g
        cats = {c["title"]: c for c in g.NETWORK_SHOWS["spacex"]["resource_categories"]}
        ai = next((c for t, c in cats.items() if "AI" in t and "Compute" in t), None)
        assert ai, list(cats)
        names = {r["name"] for r in ai["resources"]}
        assert "Cursor" in names and any("xAI" in n for n in names)
        assert "Partnerships & Customers" in cats
        part_names = {r["name"] for r in cats["Partnerships & Customers"]["resources"]}
        assert any("NASA" in n for n in part_names)
        for c in g.NETWORK_SHOWS["spacex"]["resource_categories"]:
            for r in c["resources"]:
                assert r["url"].startswith("https://"), r

    def test_fleet_payload_computes(self):
        import importlib.util
        import datetime as dt
        spec = importlib.util.spec_from_file_location(
            "fetch_spacex_launches", _ROOT / "scripts" / "fetch_spacex_launches.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        now = dt.datetime(2026, 6, 13, tzinfo=dt.timezone.utc)
        prev = [
            {"net": "2026-06-01T00:00:00Z", "rocket": "Falcon 9", "name": "Starlink Group 1-1", "status": "Success"},
            {"net": "2026-05-20T00:00:00Z", "rocket": "Falcon 9", "name": "NROL-1", "status": "Success"},
            {"net": "2026-04-10T00:00:00Z", "rocket": "Falcon Heavy", "name": "USSF-1", "status": "Success"},
            {"net": "2026-03-01T00:00:00Z", "rocket": "Starship", "name": "Flight 12", "status": "Failure"},
        ]
        f = mod._fleet_payload(prev, now)
        assert f["by_vehicle"]["Falcon 9"] == 2
        assert f["starlink_launches"] == 1
        assert f["est_satellites_deployed"] == 23  # 1 starlink x 23
        # mass: F9 starlink 17 + F9 other 9 + FH 26 + starship 0 = 52
        assert f["est_mass_to_orbit_tonnes"] == 52
        assert f["success_rate_pct"] == 75.0  # 3/4
        assert f["estimated"] is True


class TestGrowingMetricsDataset:
    """June 13 2026: mass-to-orbit chart + a growing metrics time-series;
    the dashboard's AI 'Musk stack' card moved to the show page."""

    def _mod(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "fetch_spacex_launches", _ROOT / "scripts" / "fetch_spacex_launches.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    def test_monthly_breakdown_has_mass_and_sats(self):
        import datetime as dt
        mod = self._mod()
        now = dt.datetime.now(dt.timezone.utc)
        ym = now.strftime("%Y-%m")
        prev = [{"net": f"{ym}-01T00:00:00Z", "rocket": "Falcon 9", "name": "Starlink Group 1-1", "status": "Success"}]
        mb = mod._monthly_breakdown(prev)
        assert len(mb) == 12
        last = mb[-1]
        assert last["month"] == ym
        assert last["launches"] == 1 and last["satellites"] == 23 and last["mass_t"] == 17

    def test_timeseries_accumulates(self, tmp_path):
        import datetime as dt
        mod = self._mod()
        now = dt.datetime.now(dt.timezone.utc)
        path = tmp_path / "spacex_metrics.json"
        # seed an old month that must survive a refresh of the recent window
        path.write_text('{"months": {"2020-01": {"launches": 5, "mass_t": 80, "satellites": 100, "vehicles": {}}}}')
        mb = mod._monthly_breakdown([{"net": now.strftime("%Y-%m") + "-01T00:00:00Z",
                                      "rocket": "Falcon 9", "name": "Starlink", "status": "Success"}])
        cum, series = mod._update_metrics_timeseries(mb, now, path=path)
        assert isinstance(series, list) and series and "total" in series[-1]
        import json
        data = json.loads(path.read_text())
        assert "2020-01" in data["months"], "old month must persist"
        assert now.strftime("%Y-%m") in data["months"]
        assert cum >= 100  # cumulative includes the seeded old month

    def test_dashboard_has_mass_chart_no_ai_card(self):
        tmpl = (_ROOT / "templates/spacex_dashboard.html.j2").read_text(encoding="utf-8")
        assert 'id="spxMass"' in tmpl
        assert "Mass to orbit" in tmpl
        assert "the Musk stack" not in tmpl  # AI card removed from dashboard

    def test_show_narrative_mentions_ai_compute(self):
        import yaml as y
        meta = y.safe_load((_ROOT / "shows/network_meta.yaml").read_text(encoding="utf-8"))
        about = meta["spacex"]["about_text"].lower()
        assert "ai" in about and ("xai" in about or "compute" in about)


class TestDashboardV2Visuals:
    """June 13 2026 dashboard build-out: cumulative growth area chart,
    recently-flown panel, vehicle-mix segmented bar, animated count-ups."""

    def test_dashboard_template_has_new_panels(self):
        t = (_ROOT / "templates/spacex_dashboard.html.j2").read_text(encoding="utf-8")
        for needle in ('id="spxArea"', 'id="spxRecent"', "Constellation growth",
                       "Recently flown", "function renderArea", "function renderRecent",
                       "function countUp", "spx-mixbar"):
            assert needle in t, needle

    def test_payload_exposes_growth_and_recent(self):
        # _monthly_breakdown + timeseries feed the cumulative series the
        # area chart reads; recent list feeds the recently-flown panel.
        import importlib.util
        import datetime as dt
        spec = importlib.util.spec_from_file_location(
            "fetch_spacex_launches", _ROOT / "scripts" / "fetch_spacex_launches.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        import tempfile
        import pathlib
        now = dt.datetime.now(dt.timezone.utc)
        mb = mod._monthly_breakdown([
            {"net": now.strftime("%Y-%m") + "-01T00:00:00Z", "rocket": "Falcon 9",
             "name": "Starlink", "status": "Success"}])
        with tempfile.TemporaryDirectory() as d:
            cum, series = mod._update_metrics_timeseries(
                mb, now, path=pathlib.Path(d) / "m.json")
        assert series and series[-1]["total"] == cum


class TestLaunchTimePronunciation:
    """SpaceX reports precise launch times (HH:MM:SS local + HHMM:SS UTC).
    Ep8 (2026-06-19) shipped the garble "one fifty A M:45 a.m." and
    "0850:45 U T C" because replace_times() matched only HH:MM and stranded
    the seconds. Guard the fix at the real shipped strings."""

    def _conv(self, text):
        from assets.pronunciation import replace_times, replace_timezones
        return replace_timezones(replace_times(text))

    def test_local_time_with_seconds_no_garble(self):
        out = self._conv("from pad 4E at 1:50:45 a.m. PDT on June 19")
        assert "one fifty A M" in out
        assert "M:" not in out and ":45" not in out

    def test_compact_utc_launch_time_no_garble(self):
        out = self._conv("Liftoff occurred at 0850:45 UTC after checks")
        assert "oh eight fifty U T C" in out
        assert "0850" not in out and ":45" not in out


class TestTitleLabelSanitation:
    """Aug 15 2026 pass — the ``Title:`` junk-chapter class root-caused.

    Four consecutive reviews scored this off the chapters JSONs; the real
    source is the digest FORMATTING template's literal ``**Title: Source
    Name**`` line, which the model periodically reproduces (Ep55/57/58/
    60/66/68/70; on Ep70 it substituted the PUBLISHER for every
    headline). Defense in depth: prompt no longer carries the literal,
    scrub_scaffold repairs the canonical .md, engine.chapters and
    engine.grok_imagine strip the label, and the committed Ep58/Ep60
    chapter files were cleaned in place (URLs unchanged).
    """

    def test_committed_chapter_files_carry_no_title_label(self):
        import json
        for path in sorted((_ROOT / "digests" / "spacex").glob("chapters_ep*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            chapters = data.get("chapters", data) if isinstance(data, dict) else data
            for ch in chapters:
                title = (ch.get("title") or "")
                assert not re.match(r"(?i)^\s*title\s*[:\-—]", title), (
                    f"{path.name}: chapter title {title!r} still carries "
                    "the leaked 'Title:' label"
                )

    def test_chapter_title_helpers_strip_title_label(self):
        from engine.chapters import _clip_title, _first_sentence_as_title
        assert _clip_title("Title: SpaceX knocks out 50th launch") == (
            "SpaceX knocks out 50th launch")
        assert not _first_sentence_as_title(
            "Title: Danuri captures before-and-after images of the site."
        ).lower().startswith("title")

    def test_digest_prompts_have_no_literal_title_source_placeholder(self):
        for name in ("spacex_digest.txt", "dp_pod_digest.txt"):
            text = (_ROOT / "shows" / "prompts" / name).read_text(encoding="utf-8")
            assert "**Title: Source Name**" not in text, (
                f"{name}: the literal placeholder is back — the model "
                "reproduces it verbatim (Ep58/60/66/68/70 class)"
            )

    def test_scrub_repairs_leaked_heading_label(self):
        from engine.newsletter_sanitizer import scrub_scaffold
        out = scrub_scaffold("1. **Title: SpaceX knocks out 50th launch**")
        assert out == "1. **SpaceX knocks out 50th launch**"

    def test_snapshot_audits_digest_headings(self):
        src = (_ROOT / "scripts" / "review_snapshot.py").read_text(encoding="utf-8")
        assert "Digest heading integrity" in src


class TestMarketWatchPatternWiden:
    """Aug 15 2026 — the July prompt de-seed made the model vary its
    market transition daily, and the rotated phrasings (Ep68 "quick note
    on the markets … closing at", Ep70 "quick look at the tape shows
    S P C X at") never matched the old pattern, so those episodes shipped
    with no Market Watch chapter."""

    def _market_watch_pattern(self):
        cfg = yaml.safe_load((_ROOT / "shows" / "spacex.yaml").read_text())
        for marker in cfg["chapters"]["section_markers"]:
            if marker["title"] == "Market Watch":
                return re.compile(marker["pattern"], re.IGNORECASE)
        raise AssertionError("Market Watch marker missing")

    def test_rotated_transitions_match(self):
        rx = self._market_watch_pattern()
        for line in (
            "A quick note on the markets shows S P C X closing at one "
            "hundred forty-six dollars and fifteen cents.",
            "a quick look at the tape shows S P C X at one hundred forty dollars.",
            "A quick market note: S P C X closed at one hundred "
            "thirty-three dollars and eleven cents.",
            "S P C X is trading at one hundred forty dollars",
        ):
            assert rx.search(line), f"Market Watch pattern misses: {line!r}"

    def test_closing_still_listed_before_market_watch(self):
        cfg = yaml.safe_load((_ROOT / "shows" / "spacex.yaml").read_text())
        titles = [m["title"] for m in cfg["chapters"]["section_markers"]]
        assert titles.index("Closing") < titles.index("Market Watch"), (
            "Closing must stay listed before Market Watch (where:end wins "
            "sign-off-only price lines — Ep3/Ep62-64 class)"
        )



class TestEngineeringAnchorRotation:
    """Aug 15 2026 — the Deep Dive opener rotates DATA-side by date
    (prompt-only rotation instructions went 0-for-2 on this show)."""

    def test_every_anchor_matches_the_chapter_pattern(self):
        import importlib
        hook = importlib.import_module("shows.hooks.spacex")
        cfg = yaml.safe_load((_ROOT / "shows" / "spacex.yaml").read_text())
        pattern = next(m["pattern"] for m in cfg["chapters"]["section_markers"]
                       if m["title"] == "The Engineering Angle")
        rx = re.compile(pattern, re.IGNORECASE)
        for anchor in hook._ENGINEERING_ANCHORS:
            assert rx.search(anchor), (
                f"anchor {anchor!r} would not fire the Engineering Angle "
                "chapter — rotation must never cost chapter coverage")

    def test_run_show_defaults_the_anchor(self):
        src = (_ROOT / "run_show.py").read_text(encoding="utf-8")
        assert 'template_vars.setdefault("engineering_anchor"' in src

    def test_market_watch_is_qualitative_price_once(self):
        text = (_ROOT / "shows/prompts/spacex_podcast.txt").read_text(
            encoding="utf-8")
        # Nov 14 2026: the mid-episode note is gone entirely — the closing
        # block carries the one quote. The note had aired as a subject-less
        # fragment ("a little over two percent lower") on 6 of 17 audits and
        # told the move twice with conflicting numbers (Ep152).
        assert "spoken exactly once, by the closing block" in text, (
            "the price-once rule is gone — the same number aired twice "
            "~30s apart for weeks (escalated since 2026-06-13)"
        )
        assert "[Market Watch" not in text


class TestKnownSectionsOnlyChapters:
    """Aug 27 2026 (Ep077): the auto-segment fallback spliced four truncated
    digest-headline chapters ("SpaceX is hiring for natural gas trading to
    support energy…") between Introduction and Counterpoint. SpaceX speaks a
    full fixed section set — chapters must come only from the YAML markers."""

    KNOWN_TITLES = {
        "Introduction", "The Counterpoint", "AI & Compute",
        "The Engineering Angle", "Market Watch", "Tomorrow Teaser", "Closing",
        # Oct 19 2026: the Also Today run (every remaining qualifying story,
        # one sentence each) is a known section, chaptered on its digest text.
        "Also Today",
    }

    def test_yaml_pins_known_sections_only(self):
        cfg = load_config(_ROOT / "shows/spacex.yaml")
        assert cfg.chapters.known_sections_only is True

    def test_marker_titles_are_the_known_set(self):
        assert {m["title"] for m in _spacex_markers()} == self.KNOWN_TITLES

    def test_no_committed_chapters_json_outside_known_set(self):
        # Scoped to Ep077+ — thirteen older files (Ep021-Ep060) carry
        # auto-segment headline chapters from days when the mid-body
        # markers never fired; those ARE that episode's only navigation,
        # so they stay as frozen archive (the review's "cleaned or
        # accepted as frozen archive" split). Ep077 was cleaned; from
        # known_sections_only onward no new file can regress.
        import json
        offenders = {}
        for path in sorted((_ROOT / "digests/spacex").glob("chapters_ep*.json")):
            ep = int(re.search(r"ep(\d+)", path.name).group(1))
            if ep < 77:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            # Oct 12 2026: a story chapter is allowed when its title is one
            # of that episode's digest headlines WHOLE (never clipped).
            allowed = set(self.KNOWN_TITLES)
            digest = list((_ROOT / "digests/spacex").glob(f"*Ep{ep:03d}_*.md"))
            if digest:
                from engine.chapters import lead_section_name
                from engine.grok_imagine import extract_story_headlines
                text = digest[0].read_text(encoding="utf-8")
                # Nov 7 2026: compare as the writer ships them. The chapter
                # writer drops an outlet's SEO tail ("… [2026]", "(TSLA)")
                # via ``_whole_title``; Ep154 shipped "Cursor Rules Linter:
                # 12 Steps, 75 Min" from a "… [2026]" headline and this
                # guard, reading the raw headline, failed main.
                from engine.chapters import _whole_title
                heads = extract_story_headlines(text, max_count=12)
                # Jan 1 2027: the writer is also offered every item heading of
                # the digest (``_title_candidates``), and since the Dec 28
                # writers a SpaceX digest lists more than twelve stories:
                # Ep210's thirteenth and fourteenth headlines were used whole
                # and this guard, stopping at twelve, called them clipped.
                from engine.chapters import _digest_item_titles
                heads = heads + _digest_item_titles(text)
                allowed |= set(heads) | {_whole_title(h) for h in heads}
                # Oct 14 2026: when the hook is too long to title the lead,
                # the lead chapter takes the digest's own section name
                # ("Top News" on Ep134) — a label, never a clipped headline.
                if lead_section_name(text):
                    allowed.add(lead_section_name(text))
                # Dec 22 2026: the episode's own app title names the lead
                # where that section name is a bare label ("Top News"), used
                # whole. The file carries it as "Ep N: <title>".
                allowed.add(_whole_title(
                    re.sub(r"^Ep \d+:\s*", "", data.get("title") or "")))
            bad = [c["title"] for c in data.get("chapters", [])
                   if c.get("title") not in allowed]
            if bad:
                offenders[path.name] = bad
        assert not offenders, (
            "committed spacex chapter files carry non-section titles "
            f"(Ep077 class): {offenders}"
        )

    def test_parse_chapters_does_not_invent_titles(self):
        # A long head span used to trigger auto-segmentation with digest
        # headlines as titles. Oct 12 2026: with known_sections_only the
        # only titles added are digest headlines used WHOLE — never the
        # fixed-interval fallback, never a first-sentence title, never a
        # clipped headline.
        body = " ".join(
            f"filler sentence number {i} about natural gas trading and pads."
            for i in range(120)
        )
        script = (
            "Welcome to SpaceX Daily, episode seventy-seven.\n\n"
            + body + "\n\n"
            + "One thing worth watching is the permitting question.\n\n"
            + "That's a wrap on today's SpaceX developments. See you tomorrow."
        )
        headlines = [
            "SpaceX is hiring for natural gas trading to support energy needs",
            "Cape Canaveral studying impact of future Starship launches",
        ]
        chapters = parse_chapters(
            script, _spacex_markers(), show_name="SpaceX Daily",
            story_headlines=headlines, known_sections_only=True,
        )
        titles = {c.title for c in chapters}
        assert titles <= self.KNOWN_TITLES | set(headlines), titles
        assert not any(t.endswith("…") for t in titles)

    def test_a_lead_told_in_the_deep_dives_words_gets_no_section_chapter(self):
        # Oct 28 2026, SpaceX Ep143: the script told the Raptor 4 lead in the
        # Engineering Deep Dive's own sentences, the story detector filed
        # those lines under the essay, and the essay's raw HEADING became a
        # chapter inside the lead story. On this show an essay is named by
        # its marker or not at all; its marker starts it where it is spoken.
        from engine.grok_imagine import extract_story_headlines
        d = _ROOT / "digests/spacex"
        script_p = d / "SpaceX_Daily_Ep143_20261027_tts.txt"
        digest_p = d / "SpaceX_Daily_Ep143_20261027.md"
        if not (script_p.exists() and digest_p.exists()):
            pytest.skip("SpaceX Ep143 not committed")
        digest = digest_p.read_text(encoding="utf-8")
        headlines = extract_story_headlines(digest, max_count=12)
        chapters = parse_chapters(
            script_p.read_text(encoding="utf-8"), _spacex_markers(),
            show_name="SpaceX Daily", story_headlines=headlines,
            digest_text=digest, known_sections_only=True)
        titles = [c.title for c in chapters]
        assert "Engineering Deep Dive" not in titles
        assert set(titles) <= self.KNOWN_TITLES | set(headlines), titles
        # The section still has its chapter, where the deep dive is spoken,
        # after every news story.
        assert titles.count("The Engineering Angle") == 1
        assert titles.index("The Engineering Angle") > titles.index("Also Today")

    def test_a_headline_too_long_to_fit_whole_gets_no_chapter(self):
        from engine.titles import HEADLINE_CHAPTER_TITLE_MAX
        long_h = ("SpaceX is hiring for natural gas trading to support energy "
                  "needs at the Starbase launch site in South Texas this year and next")
        assert len(long_h) > HEADLINE_CHAPTER_TITLE_MAX
        body = " ".join(
            f"filler sentence number {i} about natural gas trading and pads."
            for i in range(120))
        script = ("Welcome to SpaceX Daily, episode seventy-seven.\n\n" + body
                  + "\n\nThat's a wrap on today's SpaceX developments.")
        chapters = parse_chapters(script, _spacex_markers(), show_name="SpaceX Daily",
                                  story_headlines=["x", long_h], known_sections_only=True)
        assert {c.title for c in chapters} <= self.KNOWN_TITLES


# ---------------------------------------------------------------------------
# Sep 19 2026 — Ask A end-sting (CMO-approved rating CTA)
# ---------------------------------------------------------------------------
# Exact copy after main close, before sister-show / network promo. SpaceX
# Daily only. Old embedded rating lines must not return (would double-ask).

_ASK_A_EXACT = (
    "If SpaceX Daily helps you stay curious without the noise, a quick "
    "rating on Apple Podcasts or Spotify helps other people find it. "
    "No pressure — the show stays free either way."
)


class TestSpacexAskAEndSting:
    def test_approved_copy_is_exact(self):
        assert SPACEX_ASK_A_END_STING == _ASK_A_EXACT

    def test_pick_closing_includes_ask_a(self):
        from shows.hooks.spacex import _pick_closing
        import datetime
        for i in range(4):
            closing = _pick_closing(
                150.0, "+1.0%", "yfinance_history",
                date=datetime.date(2026, 9, 20) + datetime.timedelta(days=i),
            )
            assert SPACEX_ASK_A_END_STING in closing
            low = closing.lower()
            assert low.index("see you") < low.index(SPACEX_ASK_A_END_STING.lower())

    def test_hook_variants_have_no_embedded_rating_or_subscribe_ask(self):
        from shows.hooks.spacex import _CLOSING_VARIANTS
        banned = (
            "saves you time",
            "genuinely helps new listeners",
            "a quick rating on apple podcasts or spotify goes a long way",
            "share this with a fellow spaceflight fan",
            "if you're new here, subscribe",
            "stay curious without the noise",  # Ask A is appended by _pick_closing
        )
        for variant in _CLOSING_VARIANTS:
            rendered = variant.format(price_sentence="").lower()
            for phrase in banned:
                assert phrase not in rendered, (phrase, rendered[:120])

    def test_intros_fallback_carries_ask_a(self):
        for variant in _SHOW_PERSONALITIES["spacex"]["closings"]:
            assert SPACEX_ASK_A_END_STING in variant
            assert "saves you time" not in variant.lower()
            assert "rating or review" not in variant.lower()

    def test_pipeline_appends_ask_a_before_network_promo(self, monkeypatch):
        # The legacy tail (CLOSING_ONE_ASK off); the one-ask tail is
        # tests/test_second_pass_2026_12_01.py.
        monkeypatch.setattr("engine.closing_tail.CLOSING_ONE_ASK", False)
        from types import SimpleNamespace
        from engine.pipeline import build_podcast_template_vars

        config = SimpleNamespace(
            name="SpaceX Daily",
            slug="spacex",
            youtube=SimpleNamespace(enabled=False, channel=""),
            tts=SimpleNamespace(dialogue_mode=False),
        )
        # Simulate the live hook path: closing already carries Ask A.
        main_close = (
            "Patrick: That's your SpaceX news for today. "
            "I'm Patrick in Vancouver. Thanks for listening — see you tomorrow. "
            + SPACEX_ASK_A_END_STING
        )
        out = build_podcast_template_vars(
            config,
            episode_num=106,
            today_str="September 20, 2026",
            effective_hook="hook",
            extra_context={"closing_block": main_close},
            args=SimpleNamespace(show="spacex"),
        )
        closing = out["closing_block"]
        assert closing.count(SPACEX_ASK_A_END_STING) == 1
        ask_at = closing.index(SPACEX_ASK_A_END_STING)
        close_at = closing.index("see you tomorrow")
        assert close_at < ask_at, "Ask A must follow the main close"
        assert "nerranetwork.com" in closing.lower()
        promo_at = closing.lower().index("nerranetwork.com")
        assert ask_at < promo_at, "Ask A must precede sister-show / network promo"

    def test_pipeline_ask_a_is_idempotent(self):
        from types import SimpleNamespace
        from engine.pipeline import build_podcast_template_vars

        config = SimpleNamespace(
            name="SpaceX Daily",
            slug="spacex",
            youtube=SimpleNamespace(enabled=False, channel=""),
            tts=SimpleNamespace(dialogue_mode=False),
        )
        seeded = (
            "Patrick: That's your SpaceX news for today. "
            "I'm Patrick in Vancouver. Thanks for listening — see you tomorrow. "
            + SPACEX_ASK_A_END_STING
        )
        out = build_podcast_template_vars(
            config,
            episode_num=106,
            today_str="September 20, 2026",
            effective_hook="hook",
            extra_context={"closing_block": seeded},
            args=SimpleNamespace(show="spacex"),
        )
        assert out["closing_block"].count(SPACEX_ASK_A_END_STING) == 1

    def test_pipeline_fills_ask_a_when_hook_omitted_it(self, monkeypatch):
        # The legacy tail (CLOSING_ONE_ASK off); the one-ask tail is
        # tests/test_second_pass_2026_12_01.py.
        monkeypatch.setattr("engine.closing_tail.CLOSING_ONE_ASK", False)
        """Defense path: intros/ep1 closings without Ask A still get it."""
        from types import SimpleNamespace
        from engine.pipeline import build_podcast_template_vars

        config = SimpleNamespace(
            name="SpaceX Daily",
            slug="spacex",
            youtube=SimpleNamespace(enabled=False, channel=""),
            tts=SimpleNamespace(dialogue_mode=False),
        )
        bare = (
            "Patrick: That's your SpaceX news for today. "
            "I'm Patrick in Vancouver. Thanks for listening — see you tomorrow."
        )
        out = build_podcast_template_vars(
            config,
            episode_num=106,
            today_str="September 20, 2026",
            effective_hook="hook",
            extra_context={"closing_block": bare},
            args=SimpleNamespace(show="spacex"),
        )
        closing = out["closing_block"]
        assert SPACEX_ASK_A_END_STING in closing
        assert closing.index("see you tomorrow") < closing.index(SPACEX_ASK_A_END_STING)
        assert closing.index(SPACEX_ASK_A_END_STING) < closing.lower().index(
            "nerranetwork.com"
        )

    def test_ask_a_does_not_spray_to_other_shows(self):
        from types import SimpleNamespace
        from engine.pipeline import build_podcast_template_vars

        config = SimpleNamespace(
            name="Tesla Shorts Time",
            slug="tesla",
            youtube=SimpleNamespace(enabled=False, channel=""),
            tts=SimpleNamespace(dialogue_mode=False),
        )
        main_close = (
            "Patrick: That's your Tesla news for today. "
            "I'm Patrick in Vancouver. Thanks for listening."
        )
        out = build_podcast_template_vars(
            config,
            episode_num=600,
            today_str="September 20, 2026",
            effective_hook="hook",
            extra_context={"closing_block": main_close},
            args=SimpleNamespace(show="tesla"),
        )
        assert SPACEX_ASK_A_END_STING not in out["closing_block"]
        assert "stay curious without the noise" not in out["closing_block"]
