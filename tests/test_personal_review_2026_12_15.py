"""Nerra Personal review (Dec 15 2026): a length budget keeps the stories on
the member's own topics, and the feed-health counts carry whether members'
apps still fetch their edition. Review notes in ``docs/nerra_personal.md``
("The Dec 15 2026 review")."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from engine import personal_stories as ps  # noqa: E402
from tests.test_personal_deep_2026_10_18 import _fixture, _spec  # noqa: E402


class TestLengthBudgetKeepsTopics:
    def test_protected_story_is_never_cut_for_length(self):
        st = _fixture()
        plain = ps.plan_length_cuts([st], st.duration + 30 - 1, 30, {})
        assert [c.title for c in plain] == ["Quartz Bank cuts savings rates again"]
        kept = ps.plan_length_cuts([st], st.duration + 30 - 1, 30, {},
                                   protect=[(st.slug, "Quartz Bank cuts savings rates again")])
        assert "Quartz Bank cuts savings rates again" not in {c.title for c in kept}
        assert [c.title for c in kept] == ["Zephyr Airlines orders forty electric seaplanes"]

    def test_no_protect_is_the_old_plan(self):
        st = _fixture()
        assert ps.plan_length_cuts([st], 1, 30, {}) == ps.plan_length_cuts([st], 1, 30, {}, protect=())

    def test_builder_protects_the_member_topics_only(self):
        import build_personal_feeds as bpf
        st = _fixture()
        assert bpf.topic_chapters([st], _spec()) == []
        got = bpf.topic_chapters([st], _spec(tier="personal_local", topics=["Quartz Bank"]))
        assert got == [(st.slug, "Quartz Bank cuts savings rates again")]


class TestAudioFetchCounts:
    def test_feed_health_reader_keeps_the_new_counts(self):
        src = (ROOT / "scripts" / "check_personal_feeds.py").read_text(encoding="utf-8")
        assert '"audio_fetched_7d"' in src and '"audio_not_fetched_7d"' in src

    def test_worker_notes_one_fetch_date_per_member(self):
        src = (ROOT / "workers" / "gallery" / "src" / "personal.ts").read_text(encoding="utf-8")
        assert re.search(r"audioFetchKey\(token\)", src)
        assert "expirationTtl" in src


class TestAccountPage:
    def test_next_edition_is_today_until_it_is_built(self):
        src = (ROOT / "templates" / "account_page.html.j2").read_text(encoding="utf-8")
        assert "t0.date && !t0.built_at" in src
        assert "TSLA + SPCX closes" not in (ROOT / "generate_html.py").read_text(encoding="utf-8")
