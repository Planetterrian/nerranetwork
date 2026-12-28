"""Drift guards for July 2026 depth + network-discovery pass.

See ``docs/reviews/depth_and_network_discovery_2026_07_09.md``.
"""

from __future__ import annotations

import re
import datetime as dt
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SHOWS = ROOT / "shows"

_DAY = dt.date(2026, 7, 9)


# ---------------------------------------------------------------------------
# Digest-depth pilots
# ---------------------------------------------------------------------------

_DEPTH_PILOTS = {
    # Nov 29 2026: tesla and spacex floors became thin-day tripwires
    # (tests/test_open_names_its_story_2026_11_29.py, natural-length).
    "tesla": 1000,
    "fascinating_frontiers": 1400,
    "spacex": 640,
    "models_agents": 1300,
}


class TestDigestExpandPilots:
    @pytest.mark.parametrize("slug,floor", list(_DEPTH_PILOTS.items()))
    def test_pilot_opts_into_digest_expand(self, slug, floor):
        data = yaml.safe_load(
            (SHOWS / f"{slug}.yaml").read_text(encoding="utf-8")
        ) or {}
        llm = data.get("llm") or {}
        # Dec 28 2026: where the items are written from their own pages
        # (engine/item_writer.py), lengthening them in the digest call takes
        # them out of its reach, and a second reader adds the missing stories.
        written_later = bool(data.get("item_writer") and data.get("missed_stories"))
        assert llm.get("digest_expand_below_target") is not written_later, slug
        assert llm.get("min_digest_words") == floor, slug

    @pytest.mark.parametrize("slug", list(_DEPTH_PILOTS))
    def test_pilot_digest_prompt_has_depth_over_breadth(self, slug):
        path = SHOWS / "prompts" / f"{slug}_digest.txt"
        text = path.read_text(encoding="utf-8")
        # Dec 28 2026: SpaceX's digest lists the day's stories and the pages
        # behind them tell them (engine/item_writer.py).
        assert ("EVERY STORY, EACH ONCE" if slug == "spacex" else "DEPTH OVER BREADTH") in text, slug
        assert "continuity" in text.lower() or "tracked program" in text.lower()

    def test_news_digest_expansion_prompt_mentions_deep_dive_lever(self):
        from engine.generator import _build_digest_expansion_retry_prompt

        prompt = _build_digest_expansion_retry_prompt(
            800, 1400, "short draft", narrative=False,
        )
        assert "licensed deep-dive" in prompt.lower() or "deep-dive" in prompt
        assert "continuity" in prompt.lower()
        assert "invent" in prompt.lower()


# ---------------------------------------------------------------------------
# Network discovery promo
# ---------------------------------------------------------------------------

class TestNetworkDiscoverySurfaces:
    def test_first_principles_and_dp_pod_in_rotation(self):
        from engine.network_promo import ENGLISH_ORDER, ENGLISH_SHOWS

        assert "first_principles" in ENGLISH_SHOWS
        assert "dp_pod" in ENGLISH_SHOWS
        # Both joined in July 2026 and must keep the order they were
        # appended in. Not pinned to the tail — later shows append after
        # them (offshore_north, Aug 2026) without disturbing this pair.
        assert ENGLISH_ORDER.index("first_principles") < ENGLISH_ORDER.index("dp_pod")

    def test_promo_includes_surface_sentence(self):
        from engine.network_promo import (
            NETWORK_SURFACES,
            build_network_promo,
            pick_featured_surface,
        )

        promo = build_network_promo("tesla", _DAY)
        assert "Nerra Network" in promo
        assert "nerranetwork.com" in promo
        surface = pick_featured_surface("tesla", _DAY)
        assert surface is not None
        assert surface["spoken"] in promo
        # No chapter-marker landmines in any surface spoken copy.
        for s in NETWORK_SURFACES:
            low = s["spoken"].lower()
            assert " under the hood" not in low
            assert "next time" not in low

    def test_surface_rotation_covers_all(self):
        from engine.network_promo import (
            NETWORK_SURFACES,
            _weighted_surface_pool,
            pick_featured_surface,
        )

        # Walk the weighted pool (gallery weight 3) so every unique id appears.
        pool_len = len(_weighted_surface_pool())
        seen = {
            pick_featured_surface("tesla", _DAY + dt.timedelta(days=i))["id"]
            for i in range(pool_len * 2)
        }
        assert seen == {s["id"] for s in NETWORK_SURFACES}

    def test_gallery_is_weighted_above_peers(self):
        from engine.network_promo import (
            _weighted_surface_pool,
            pick_featured_surface,
        )

        pool = _weighted_surface_pool()
        gallery_slots = sum(1 for s in pool if s["id"] == "gallery")
        peer_slots = sum(1 for s in pool if s["id"] == "blogs")
        # 2 since 2026-09-21 (was 3). The INTENT of this test is that
        # gallery outweighs its peers, which is still true and still
        # asserted below — the floor moved, the property did not.
        assert gallery_slots >= 2
        assert gallery_slots > peer_slots
        # Over a long window gallery should appear more often than blogs.
        counts = {"gallery": 0, "blogs": 0}
        for i in range(len(pool) * 4):
            sid = pick_featured_surface(
                "tesla", _DAY + dt.timedelta(days=i))["id"]
            if sid in counts:
                counts[sid] += 1
        assert counts["gallery"] > counts["blogs"]

    def test_weighted_surface_never_airs_on_consecutive_days(self):
        """Weight must SPREAD a surface, not cluster it.

        The rotation advances one slot per day, so expanding a weight-3
        entry into three adjacent pool slots aired the identical gallery
        paragraph three days running on every show — the repeated-boilerplate
        tic the playbook bans. Copies are interleaved instead.
        """
        from engine.network_promo import (
            ENGLISH_SHOWS,
            _weighted_surface_pool,
            pick_featured_surface,
        )

        pool_len = len(_weighted_surface_pool())
        for slug in ENGLISH_SHOWS:
            ids = [
                pick_featured_surface(slug, _DAY + dt.timedelta(days=i))["id"]
                for i in range(pool_len * 2)
            ]
            repeats = [a for a, b in zip(ids, ids[1:]) if a == b]
            assert not repeats, f"{slug} repeats {repeats} on consecutive days"

    def test_surface_x_reply_has_utm(self):
        from engine.network_promo import build_surface_x_reply

        # Sep 2026: engine.funnel builds the campaign from the episode that
        # carried the reply. The old "network_discovery" was not parseable, so
        # api/funnel.json counted every click these replies earned as
        # unattributed and could not say which surface was worth plugging.
        from engine.funnel import parse_campaign_id

        text = build_surface_x_reply("tesla", _DAY, 604)
        campaign = re.search(r"utm_campaign=([^&\s]+)", text).group(1)
        parsed = parse_campaign_id(campaign)
        assert parsed is not None, campaign
        assert parsed.show == "tesla" and parsed.episode == 604
        assert parsed.variant, "the plugged surface rides in the variant slot"
        assert "nerranetwork.com/" in text
        assert "More from the Nerra Network:" in text

    def test_x_reply_alternates_sibling_and_surface(self):
        import run_show
        from engine.config import load_config

        cfg = load_config("shows/tesla.yaml")
        even = dt.date(2026, 7, 9)  # even toordinal → sibling
        odd = dt.date(2026, 7, 8)   # odd → surface
        assert even.toordinal() % 2 == 0
        assert odd.toordinal() % 2 == 1
        sibling = run_show._build_cross_promo_reply(cfg, even, 604)
        surface = run_show._build_cross_promo_reply(cfg, odd, 604)
        # Both are attributable now, and the campaign's variant is what tells
        # a sibling plug apart from a website-surface plug.
        assert "utm_campaign=nn-tesla-en-post-ep604-sibling_" in sibling
        assert "utm_campaign=nn-tesla-en-post-ep604-" in surface
        assert "sibling_" not in surface.split("utm_campaign=")[1]

    def test_newsletter_footer_links_gallery_and_data(self):
        src = (
            ROOT / "engine" / "newsletter_template.py"
        ).read_text(encoding="utf-8")
        assert "gallery.html" in src
        assert "data.html" in src
        assert "start-here.html" in src

    def test_youtube_description_can_include_discovery(self):
        src = (ROOT / "engine" / "video_metadata.py").read_text(encoding="utf-8")
        assert "pick_featured_surface" in src
        assert "discovery_line" in src


class TestReviewDoc:
    def test_review_doc_present(self):
        path = (
            ROOT / "docs" / "reviews"
            / "depth_and_network_discovery_2026_07_09.md"
        )
        assert path.is_file()
        body = path.read_text(encoding="utf-8")
        assert "digest_expand_below_target" in body
        assert "gallery" in body.lower()
        assert "landmine #17" in body
