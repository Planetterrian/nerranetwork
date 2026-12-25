"""Nerra Personal: the sports a member follows (Dec 15 2026).

engine/personal_sports.py — research once per team per day, shared by every
member who follows it, composed into each member's segment with no model
call of its own.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import re
import sys
from pathlib import Path

import pytest

from engine import personal_edition as pe
from engine import personal_sports as ps

ROOT = Path(__file__).resolve().parent.parent
DAY = dt.date(2026, 12, 15)

REPLY = (
    "RESULT: The Vancouver Canucks beat the Calgary Flames 4-2 on Sunday night, "
    "with two goals from Elias Pettersson, the NHL reports.\n"
    "NEXT: They host the Edmonton Oilers on Tuesday, according to the Canucks' schedule.\n"
    "NEWS: Sportsnet reports Thatcher Demko is out two weeks with a lower-body injury."
)


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _spec(**kw) -> pe.PersonalSpec:
    raw = {"token": "a" * 32, "shows": ["tesla", "spacex"], "tier": "personal"}
    raw.update(kw)
    spec = pe.validate_spec(raw)
    assert spec is not None
    return spec


class TestMemberSetting:
    def test_validate_caps_to_tier_and_scrubs(self):
        names = ["Vancouver <b>Canucks</b>", "vancouver canucks", "NBA {x}",
                 "Formula 1", "Premier League", "MLB", "NFL", "CFL"]
        base = _spec(sports=names)
        assert base.sports == ["Vancouver Canucks", "NBA x", "Formula 1"]
        pnn = _spec(sports=names, tier="personal_local")
        assert len(pnn.sports) == ps.SPORTS_TIER_MAX["personal_local"]

    def test_detail_is_a_closed_set(self):
        assert _spec(sports=["NHL"], sports_detail="no_scores").sports_detail == "no_scores"
        assert _spec(sports=["NHL"], sports_detail="everything").sports_detail == "full"

    def test_following_a_team_turns_the_addon_on_until_the_member_chooses(self):
        assert "sports" in _spec(sports=["NHL"]).effective_addons()
        assert "sports" not in _spec().effective_addons()
        # A saved choice is the member's: off stays off.
        assert "sports" not in _spec(sports=["NHL"], addons=["weather"]).effective_addons()
        assert "sports" in _spec(sports=["NHL"], addons=["sports"]).effective_addons()

    def test_no_sports_is_byte_identical_spec(self):
        spec = _spec()
        assert spec.sports == [] and spec.sports_detail == "full"


class TestPromptCarriesNoMemberData:
    def test_prompt_names_only_the_team_and_the_date(self):
        prompt = ps.build_sport_prompt(ROOT, "Toronto Raptors", DAY)
        assert "Toronto Raptors" in prompt
        assert "Tuesday, December 15, 2026" in prompt
        assert "{" not in prompt
        for word in ("listener_name", "city", "profile"):
            assert "{" + word not in _read("shows/prompts/nerra_personal_sports.txt")

    def test_prompt_seeds_no_quotable_line(self):
        # De-seed by shape (CLAUDE.md): no example sentence for a label.
        text = _read("shows/prompts/nerra_personal_sports.txt")
        assert not re.search(r"(RESULT|NEXT|NEWS): [A-Z][a-z]+ [a-z]", text)


class TestParse:
    def test_three_lines(self):
        rep = ps.parse_sport_reply(REPLY, "Vancouver Canucks")
        assert rep and rep.result.startswith("The Vancouver Canucks beat")
        assert rep.next and rep.news

    def test_none_and_skip(self):
        rep = ps.parse_sport_reply("RESULT: NONE\nNEXT: none.\nNEWS: NONE", "X")
        assert rep is not None and rep.empty
        assert ps.parse_sport_reply("SKIP", "X") is None
        assert ps.parse_sport_reply("I could not find anything.", "X") is None

    def test_generic_attribution_drops_the_line(self):
        rep = ps.parse_sport_reply(
            "RESULT: NONE\nNEXT: NONE\nNEWS: Reports say the coach was fired after a losing streak.",
            "X")
        assert rep is not None and rep.news == ""


class TestCompose:
    def test_detail_levels(self):
        rep = ps.parse_sport_reply(REPLY, "Vancouver Canucks")
        full = ps.compose_segment([rep], "full")
        assert full.startswith(ps.SEGMENT_OPENER)
        assert "4-2" in full and "Demko" in full
        scores = ps.compose_segment([rep], "scores")
        assert "4-2" in scores and "Demko" not in scores
        later = ps.compose_segment([rep], "no_scores")
        assert "4-2" not in later and "Oilers" in later and "Demko" in later

    def test_nothing_to_say_is_no_segment(self):
        empty = ps.SportReport(name="NHL")
        assert ps.compose_segment([empty, None]) is None
        # A member who watches later and whose only line is a result.
        only_result = ps.SportReport(name="X", result="The X won 2-1, the league reports.")
        assert ps.compose_segment([only_result], "no_scores") is None


class _FakeR2:
    def __init__(self):
        self.store = {}

    def load(self, key):
        return self.store.get(key)

    def save(self, key, data):
        self.store[key] = data


class TestSharedResearch:
    def test_one_call_per_team_per_day_across_members(self):
        calls = []

        def fetch(prompt):
            calls.append(prompt)
            return REPLY

        desk = ps.SportsDesk(ROOT, DAY, fetch)
        a = ps.segment_for(desk, ["Vancouver Canucks", "NBA"], "full")
        b = ps.segment_for(desk, ["vancouver  canucks"], "scores")
        assert a and b
        assert len(calls) == 2   # Canucks once, NBA once

    def test_the_day_cache_survives_a_rebuild(self):
        r2 = _FakeR2()
        calls = []

        def fetch(prompt):
            calls.append(1)
            return REPLY

        ps.SportsDesk(ROOT, DAY, fetch, r2.load, r2.save).report("Vancouver Canucks")
        again = ps.SportsDesk(ROOT, DAY, fetch, r2.load, r2.save).report("Vancouver Canucks")
        assert again and again.result and len(calls) == 1
        # No member data in what is stored: only the name and the lines.
        assert set(r2.store) == {"_sports/2026-12-15.json", "_sports/state.json"}

    def test_off_season_backs_off(self):
        r2 = _FakeR2()
        calls = []

        def quiet(prompt):
            calls.append(1)
            return "RESULT: NONE\nNEXT: NONE\nNEWS: NONE"

        for d in range(ps.QUIET_AFTER_DAYS + 1):
            ps.SportsDesk(ROOT, DAY + dt.timedelta(days=d), quiet, r2.load, r2.save).report("CFL")
        n = len(calls)
        # Now in the quiet stretch: the next days cost nothing …
        later = DAY + dt.timedelta(days=ps.QUIET_AFTER_DAYS + 1)
        ps.SportsDesk(ROOT, later, quiet, r2.load, r2.save).report("CFL")
        assert len(calls) == n
        # … until the weekly re-check.
        recheck = DAY + dt.timedelta(days=ps.QUIET_AFTER_DAYS + ps.QUIET_RECHECK_DAYS)
        ps.SportsDesk(ROOT, recheck, quiet, r2.load, r2.save).report("CFL")
        assert len(calls) == n + 1

    def test_run_cap_researches_the_most_followed_first(self):
        calls = []
        desk = ps.SportsDesk(ROOT, DAY, lambda p: calls.append(p) or REPLY, max_calls=1)
        desk.plan([["NHL", "MLB"], ["MLB"], ["MLB", "NFL"]])
        assert desk.report("NHL") is None
        assert desk.report("MLB") is not None
        assert len(calls) == 1

    def test_a_failed_call_skips_only_that_name(self):
        def boom(prompt):
            raise RuntimeError("timeout")

        desk = ps.SportsDesk(ROOT, DAY, boom)
        assert ps.segment_for(desk, ["NHL"], "full") is None


class TestEdition:
    def test_chapter_sits_after_topics(self):
        spec = _spec(sports=["NHL"])
        pieces = pe._personal_chapter_pieces(
            spec, [], {"intro": 5.0, "topics": 20.0, "sports": 15.0,
                       "markets": 10.0, "signoff": 4.0})
        titles = [t for t, _ in pieces]
        assert titles.index("Your sports") == titles.index("Your topics") + 1
        assert titles.index("Your sports") < titles.index(pe.STOCKS_CHAPTER_TITLE)

    def test_builder_composes_without_a_member_call(self):
        spec_path = ROOT / "scripts" / "build_personal_feeds.py"
        mod_spec = importlib.util.spec_from_file_location("bpf_sports", spec_path)
        mod = importlib.util.module_from_spec(mod_spec)
        sys.modules["bpf_sports"] = mod
        mod_spec.loader.exec_module(mod)
        calls = []
        desk = ps.SportsDesk(ROOT, DAY, lambda p: calls.append(p) or REPLY)
        text = mod.generate_sports(_spec(sports=["Vancouver Canucks"]), desk)
        assert text and "4-2" in text and len(calls) == 1
        assert mod.generate_sports(_spec(), desk) is None
        assert mod.generate_sports(_spec(sports=["NHL"], addons=[]), desk) is None


class TestDrift:
    def test_worker_mirrors_the_limits(self):
        ts = _read("workers/gallery/src/personal.ts")
        assert f"export const SPORTS_MAX = {ps.SPORTS_STORE_MAX};" in ts
        assert f"const SPORT_NAME_MAX = {ps.SPORT_NAME_MAX};" in ts
        block = ts.split("export const SPORTS_DETAIL = [", 1)[1].split("]", 1)[0]
        assert re.findall(r'"([a-z_]+)"', block) == list(ps.SPORTS_DETAIL)

    def test_page_renders_the_field(self):
        page = _read("account.html")
        assert page.count('class="me-input nn-sport"') == ps.SPORTS_STORE_MAX
        for value in ps.SPORTS_DETAIL:
            assert f'name="nn-sports-detail" id="nn-sports-detail-{value}"' in page
        assert '"id": "sports"' in page

    @pytest.mark.parametrize("path", ["templates/account_page.html.j2"])
    def test_page_sends_both_fields(self, path):
        src = _read(path)
        assert "sports: listValues(sportInputs())" in src
        assert "sports_detail: getSportsDetail()" in src
