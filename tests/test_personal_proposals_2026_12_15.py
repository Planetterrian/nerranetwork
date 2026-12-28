"""Nerra Personal review proposals A-I (operator's go, Dec 15 2026). The review
is ``docs/reviews/nerra_personal_review_2026_12_15.md``; the notes are in
``docs/nerra_personal.md`` ("Proposals A-I, Dec 15 2026").

A  the show format is the default; classic is the opt-out.
B  a free Sunday edition for free accounts (Worker /api/admin/weekly-specs).
D  one My Nerra line a week in Nerra Daily's sign-off (prompt text, Saturday).
E  the public sample is rebuilt weekly (personal-sample.yml).
F  the length budget trims the least-theirs story first.
G  more like this / less like this on My Nerra's story cards.
H  a silent-feed warning in the daily audit, only after a full counter window.
"""

from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from engine import personal_show as sh  # noqa: E402
from engine import personal_stories as ps  # noqa: E402
from engine.personal_edition import (  # noqa: E402
    STORY_VOTES_MAX,
    EditionContext,
    clean_story_votes,
    personal_context_blocks,
)
from tests.test_personal_deep_2026_10_18 import _fixture, _spec  # noqa: E402

WORKER = ROOT / "workers" / "gallery" / "src" / "personal.ts"
ZEPHYR = "Zephyr Airlines orders forty electric seaplanes"
QUARTZ = "Quartz Bank cuts savings rates again"


class TestAShowFormatIsTheDefault:
    def test_default_and_opt_out(self, monkeypatch):
        monkeypatch.delenv(sh.FORMAT_ENV, raising=False)
        assert sh.edition_format() == sh.SHOW
        assert sh.edition_format("classic") == sh.CLASSIC


class TestFRankedLengthBudget:
    def test_none_is_the_old_order(self):
        st = _fixture()
        target = st.duration + 30 - 1
        assert [c.title for c in ps.plan_length_cuts([st], target, 30, {})] == [QUARTZ]

    def test_empty_scores_tie_breaks_like_the_old_order(self):
        st = _fixture()
        target = st.duration + 30 - 1
        assert [c.title for c in ps.plan_length_cuts([st], target, 30, {}, scores={})] == [QUARTZ]

    def test_least_theirs_goes_first(self):
        st = _fixture()
        target = st.duration + 30 - 1
        got = ps.plan_length_cuts([st], target, 30, {},
                                  scores={(st.slug, ZEPHYR): -4, (st.slug, QUARTZ): 5})
        assert [c.title for c in got] == [ZEPHYR]

    def test_protect_still_wins(self):
        st = _fixture()
        got = ps.plan_length_cuts([st], 1, 30, {}, protect=[(st.slug, ZEPHYR)],
                                  scores={(st.slug, ZEPHYR): -9})
        assert ZEPHYR not in {c.title for c in got}
        assert all(not ch.lead for ch in st.chapters if ch.title in {c.title for c in got})

    def test_builder_passes_scores(self):
        src = (ROOT / "scripts" / "build_personal_feeds.py").read_text(encoding="utf-8")
        assert "scores=scores" in src and "pshow.story_scores(" in src


class TestGStoryVotes:
    def test_clean_votes(self):
        raw = [{"t": "Zephyr Airlines expands", "v": 1}, {"t": "zephyr airlines expands", "v": -1},
               {"t": "<b>Bad</b>", "v": 2}, {"t": "", "v": 1}, "nope"]
        assert clean_story_votes(raw) == [("Zephyr Airlines expands", 1)]
        many = [{"t": f"Story number {i}", "v": 1} for i in range(50)]
        assert len(clean_story_votes(many)) == STORY_VOTES_MAX
        assert clean_story_votes(None) == []

    def test_spec_carries_votes(self):
        spec = _spec(story_votes=[{"t": "Zephyr Airlines expands", "v": -1}])
        assert spec.story_votes == [("Zephyr Airlines expands", -1)]

    def test_more_like_this_is_a_reason_less_is_never_a_hit(self):
        st = _fixture()
        more = _spec(story_votes=[{"t": "Zephyr Airlines expands its fleet", "v": 1}])
        hits = {h.title: h for h in sh.listener_hits([st], more)}
        assert hits[ZEPHYR].weight == sh.W_MORE
        assert "more stories like" in hits[ZEPHYR].reasons[0]
        less = _spec(story_votes=[{"t": "Zephyr Airlines expands its fleet", "v": -1}])
        assert ZEPHYR not in {h.title for h in sh.listener_hits([st], less)}
        assert sh.story_scores([st], less)[(st.slug, ZEPHYR)] == sh.W_LESS

    def test_one_shared_word_is_not_a_likeness(self):
        st = _fixture()
        spec = _spec(story_votes=[{"t": "Zephyr wins an award", "v": 1}])
        assert ZEPHYR not in {h.title for h in sh.listener_hits([st], spec)}

    def test_worker_route_and_page(self):
        src = WORKER.read_text(encoding="utf-8")
        assert "export const STORY_VOTES_MAX = %d;" % STORY_VOTES_MAX in src
        assert "story_votes: cleanStoryVotes(rec.story_votes)" in src
        idx = (ROOT / "workers" / "gallery" / "src" / "index.ts").read_text(encoding="utf-8")
        assert '"POST /api/account/story-vote"' in idx
        page = (ROOT / "templates" / "account_page.html.j2").read_text(encoding="utf-8")
        assert "/api/account/story-vote" in page and "More like this" in page


class TestBFreeWeekly:
    def test_weekly_specs_are_narrowed(self):
        import build_personal_feeds as bpf
        raw = [{"token": "ab" * 16, "shows": ["tesla", "spacex"], "first_name": "Sam",
                "tier": "personal_local", "topics": ["Nvidia"], "tickers": ["NVDA"],
                "addons": ["markets", "local_news"], "target_minutes": 60}]
        (spec,) = bpf.weekly_free_specs(raw)
        assert spec.weekly_free and spec.tier == "personal"
        assert spec.target_minutes == bpf.WEEKLY_FREE_MINUTES
        assert spec.effective_addons() == [] and spec.topics == [] and spec.tickers == []
        assert not spec.is_taster

    def test_sunday_only_and_never_on_one_member_rebuild(self):
        src = (ROOT / "scripts" / "build_personal_feeds.py").read_text(encoding="utf-8")
        assert "WEEKLY_FREE_WEEKDAY = 6" in src
        assert "not args.only and (args.weekly_free or (" in src

    def test_mira_closes_the_free_edition_differently(self):
        spec = _spec()
        spec.weekly_free = True
        block = personal_context_blocks(spec, EditionContext())["edition_block"]
        assert "FREE WEEKLY EDITION" in block and "until next Sunday" in block
        assert "FREE WEEKLY" not in personal_context_blocks(_spec(), EditionContext())["edition_block"]

    def test_worker_serves_weekly_tokens_only_for_their_record(self):
        src = WORKER.read_text(encoding="utf-8")
        assert "weeklytok:${token}" in src
        assert "member.weekly_token === token && !member.weekly_off" in src
        # A verified record only: an unverified form never gets an edition.
        assert 'rec.status !== "active" && rec.created_iat === undefined' in src
        assert "isFreeAccount(rec) && !rec.weekly_off" in src


class TestDNerraDailyAsk:
    def test_saturday_only(self):
        from engine.daily_edition import personal_ask_line
        sat, fri = dt.date(2026, 12, 19), dt.date(2026, 12, 18)
        assert "My Nerra" in personal_ask_line(sat)
        assert personal_ask_line(fri) == ""

    def test_the_ask_is_facts_never_a_quotable_sentence(self):
        from engine.brand import NERRA_DAILY_PERSONAL_ASK
        assert '"' not in NERRA_DAILY_PERSONAL_ASK and "$" not in NERRA_DAILY_PERSONAL_ASK

    def test_prompt_placeholder_sits_before_the_goodbye(self):
        src = (ROOT / "shows" / "prompts" / "nerra_daily_links.txt").read_text(encoding="utf-8")
        assert "{personal_ask}- Say goodbye until tomorrow" in src


class TestESampleWorkflow:
    def test_weekly_schedule_same_key(self):
        wf = (ROOT / ".github" / "workflows" / "personal-sample.yml").read_text(encoding="utf-8")
        assert re.search(r"cron: '\d+ \d+ \* \* 1'", wf)
        assert "scripts/build_personal_sample.py" in wf
        assert "runs-on: ubuntu-26.04" in wf


class TestHSilentFeed:
    def test_waits_a_full_window_after_the_counter_starts(self):
        import check_personal_feeds as cpf
        feeds = {"audio_not_fetched_7d": 1, "audio_counter_since": "2026-12-16"}
        assert cpf.silent_warning(feeds, dt.date(2026, 12, 20)) is None
        assert "1 paying member" in cpf.silent_warning(feeds, dt.date(2026, 12, 23))
        assert cpf.silent_warning({**feeds, "audio_not_fetched_7d": 0}, dt.date(2027, 1, 5)) is None
        assert cpf.silent_warning({"audio_not_fetched_7d": 2}, dt.date(2027, 1, 5)) is None

    def test_who_is_bearer_only_and_never_in_the_repo(self):
        src = WORKER.read_text(encoding="utf-8")
        i = src.index("export async function handleSilentMembers")
        body = src[i:i + 1500]
        assert "PERSONAL_ADMIN_TOKEN" in body and "PERSONAL_DEMAND_TOKEN" not in body
        cpf = (ROOT / "scripts" / "check_personal_feeds.py").read_text(encoding="utf-8")
        assert "personal-silent\"" not in cpf  # the audit never fetches the names
