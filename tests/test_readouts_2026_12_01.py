"""Dec 1 2026 readouts: the fixes three overdue readouts called for.

* memory-statuses-from-claims-2026-11-13 (MISS, 20 of 95 programs): the
  ledger lookup asked for ``_Ep70_`` while the files are ``_Ep070_``, so no
  show under episode 100 ever wrote a status (engine.show_memory).
* ff-review-2026-11-13: the Spotlight and the Deep Dive lost their story to
  the cross-section dedupe on Fascinating Frontiers and its twin
  Planetterrian; both sections now claim it, as Tesla's Short Spot does.
* weekly-review-2026-11-19: SpaceX aired a reporter's posts about his own
  Tesla; the two reporters' posts must name a SpaceX keyword or a space-
  industry word (XAccountConfig.topic_keywords).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import show_memory as sm  # noqa: E402
from engine.digest_overlap import dedupe_cross_section_items  # noqa: E402
from engine.fetcher import filter_x_posts_on_topic  # noqa: E402


def _ledger(path: Path, claim: str) -> None:
    path.write_text(json.dumps({"claims": [
        {"claim": claim, "status": "verified_from_fetched",
         "source_url": "https://example.com/a"}]}), encoding="utf-8")


class TestLedgerFoundUnderEpisode100:
    def test_padded_name_is_found(self, tmp_path):
        p = tmp_path / "AI_Chips_Ep070_20261130_claims.json"
        _ledger(p, "x")
        assert sm.find_episode_ledger(tmp_path, 70) == p

    def test_unpadded_name_still_found(self, tmp_path):
        p = tmp_path / "Show_Ep70_20261130_claims.json"
        _ledger(p, "x")
        assert sm.find_episode_ledger(tmp_path, 70) == p

    def test_three_digit_episode_unchanged(self, tmp_path):
        p = tmp_path / "SpaceX_Daily_Ep179_20261201_claims.json"
        _ledger(p, "x")
        assert sm.find_episode_ledger(tmp_path, 179) == p
        assert sm.find_episode_ledger(tmp_path, 17) is None

    def test_members_folder_still_read(self, tmp_path):
        (tmp_path / "members").mkdir()
        p = tmp_path / "members" / "Desk_Ep061_20261201_claims.json"
        _ledger(p, "x")
        assert sm.find_episode_ledger(tmp_path, 61) == p

    def test_status_is_written_on_a_two_digit_episode(self, tmp_path):
        cfg = sm.get_config("ai_chips")
        assert cfg is not None
        tracker = sm.load_narrative_tracker(tmp_path, cfg)
        prog_key, prog = next(iter(tracker["programs"].items()))
        words = list(prog.get("keywords") or [prog["display_name"]])
        claim = f"{' and '.join(words[:3])} shipped the new part this week."
        _ledger(tmp_path / "AI_Chips_Ep071_20261201_claims.json", claim)
        updated = sm.update_statuses_from_ledger(tmp_path, cfg, 71, "2026-12-01")
        assert prog_key in updated


_FF = """# Fascinating Frontiers

### Top 12 Space & Astronomy Stories

1. **Comet Lemmon brightens past magnitude four — Space.com**
   Comet Lemmon brightened past magnitude four this week, observers reported from three continents. Source: https://a.example/comet

2. **Triple white dwarf system should not exist — Nautilus**
   Astronomers found a second white dwarf orbiting the red dwarf Welopoai, a triple system no formation model explains. Source: https://b.example/triple

3. **Dragonfly rotorcraft gains seven cameras for Titan — autoevolution**
   NASA added seven DragonCam cameras to the Dragonfly rotorcraft bound for Titan's dunes and haze. Source: https://c.example/dragonfly

### Cosmic Spotlight
Astronomers found a second white dwarf in the Welopoai triple system, the closest triple with two white dwarfs, and no formation model explains how the red dwarf survived. What would reveal its history? Source: https://b.example/triple

### Cosmic Deep Dive: Why seven cameras matter on Titan
Dragonfly's seven DragonCam cameras will map Titan's dunes through its orange haze, and the rotorcraft will hop between sites to read how methane shapes the surface. Source: https://c.example/dragonfly
"""


class TestSpotlightAndDeepDiveKeepTheirStory:
    def test_default_empties_both_sections(self):
        out = dedupe_cross_section_items(_FF)
        assert "no formation model explains how" not in out.text
        assert "orange haze" not in out.text

    def test_claiming_keeps_them_and_drops_the_top_items(self):
        cfg = yaml.safe_load((ROOT / "shows" / "fascinating_frontiers.yaml").read_text())
        out = dedupe_cross_section_items(
            _FF, claiming_sections=cfg["digest_overlap_claiming_sections"])
        assert "no formation model explains how" in out.text
        assert "orange haze" in out.text
        assert "a triple system no formation model explains" not in out.text
        assert "bound for Titan's dunes" not in out.text
        assert "1. **Comet Lemmon" in out.text   # the lead stays

    def test_the_lead_is_never_given_up(self):
        spot = ("### Cosmic Spotlight\nComet Lemmon brightened past magnitude four, "
                "observers on three continents reported this week. Source: https://a.example/comet")
        lead_reused = _FF.split("### Cosmic Spotlight")[0] + spot + "\n"
        out = dedupe_cross_section_items(
            lead_reused, claiming_sections=["Cosmic Spotlight", "Cosmic Deep Dive"])
        assert "observers reported from three continents" in out.text

    def test_twin_shows_name_their_own_sections(self):
        for slug, names in (("fascinating_frontiers", ["Cosmic Spotlight", "Cosmic Deep Dive"]),
                            ("planetterrian", ["Planetterrian Spotlight", "Science Deep Dive"])):
            data = yaml.safe_load((ROOT / "shows" / f"{slug}.yaml").read_text())
            assert data["digest_overlap_claiming_sections"] == names
            prompt = (ROOT / "shows" / "prompts" / f"{slug}_digest.txt").read_text()
            for n in names:
                assert f"### {n}" in prompt, (slug, n)

    def test_the_config_reads_it(self):
        from engine.config import load_config
        cfg = load_config(str(ROOT / "shows" / "planetterrian.yaml"))
        assert cfg.digest_overlap_claiming_sections == ["Planetterrian Spotlight",
                                                        "Science Deep Dive"]


class TestReportersStayOnSpace:
    def _cfg(self):
        from engine.config import load_config
        return load_config(str(ROOT / "shows" / "spacex.yaml"))

    def _words(self, handle):
        cfg = self._cfg()
        acc = {a.handle: a for a in cfg.x_accounts}[handle]
        assert acc.on_topic_only
        return list(cfg.keywords) + list(acc.topic_keywords)

    def test_ep170_fsd_post_is_dropped(self):
        post = {"text": "Full Self-Driving on the Model 3 I bought this summer keeps "
                        "getting better; the latest update is even more capable."}
        assert filter_x_posts_on_topic([post], self._words("SciGuySpace")) == []

    def test_competitor_context_is_kept(self):
        for text in ("Blue Origin will not bid on NASA's commercial LEO destination contract.",
                     "Ariane 6 meets Europe's institutional needs but not heavy-lift cadence.",
                     "Rocket Lab's spacecraft assembly is impressive engineering."):
            assert filter_x_posts_on_topic([{"text": text}], self._words("thesheetztweetz"))

    def test_no_short_word_that_hides_inside_others(self):
        words = self._words("SciGuySpace")
        for short in ("iss", "ula", "sls", "vast"):
            assert short not in words

    def test_official_accounts_read_whole(self):
        acc = {a.handle: a for a in self._cfg().x_accounts}
        assert not acc["SpaceX"].on_topic_only
        assert not acc["NASASpaceflight"].on_topic_only

    def test_topic_keywords_only_add(self):
        # An account without topic_keywords filters on the show's keywords
        # alone, exactly as before.
        from engine.config import XAccountConfig
        assert XAccountConfig(handle="x").topic_keywords == []
        src = (ROOT / "engine" / "fetcher.py").read_text()
        assert 'getattr(account, "topic_keywords", [])' in src


class TestAppTitleWhenTheHookIsClipped:
    """ff-followup-2026-11-13: 6 of 14 FF feed titles ended in an ellipsis."""

    def _cfg(self, slug):
        from engine.config import load_config
        return load_config(str(ROOT / "shows" / f"{slug}.yaml"))

    def test_long_hook_asks(self):
        from engine.app_title import hook_needs_title
        hook = ("BepiColombo reached stable orbit around Mercury after an eight-year "
                "journey despite a thruster fault that forced a new arrival plan")
        assert hook_needs_title(self._cfg("fascinating_frontiers"), hook, 263)

    def test_fitting_hook_stays_the_title(self):
        from engine.app_title import hook_needs_title
        hook = "The faintest supernova on record stayed visible nearly a year."
        assert not hook_needs_title(self._cfg("fascinating_frontiers"), hook, 267)

    def test_prompt_shows_always_ask(self):
        from engine.app_title import hook_needs_title
        assert hook_needs_title(self._cfg("spacex"), "Short hook.", 179)

    def test_russian_shows_opt_out(self):
        from engine.app_title import hook_needs_title
        for slug in ("finansy_prosto", "privet_russian"):
            cfg = self._cfg(slug)
            assert cfg.app_title_followup is False
            assert not hook_needs_title(cfg, "x" * 200, 95)

    def test_run_show_uses_the_gate(self):
        src = (ROOT / "run_show.py").read_text()
        assert "hook_needs_title(config, hook, episode_num)" in src
