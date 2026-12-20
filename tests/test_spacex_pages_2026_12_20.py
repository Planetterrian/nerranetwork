"""SpaceX's own launch pages as a source (Dec 20 2026).

The operator pointed at spacex.com/launches/starship-flight-16: every flight's
details are published there and the dashboards read none of them. These guard
``engine/spacex_pages.py`` (facts only, a plan is never a result, a failed
read changes nothing) and its wiring into the launch fetcher and dashboard.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from engine import spacex_pages as sp

ROOT = Path(__file__).resolve().parent.parent


def _fetcher():
    spec = importlib.util.spec_from_file_location(
        "fetch_spacex_launches", ROOT / "scripts" / "fetch_spacex_launches.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _mission(slug, *paragraphs):
    return {"missionId": slug, "title": slug,
            "paragraphs": [{"id": i, "content": p} for i, p in enumerate(paragraphs)]}


PREVIEW = _mission(
    "starship-flight-16",
    "The sixteenth flight is preparing to launch as soon as Sunday.",
    "The previous flight deployed its payload; three boosters have been caught.",
    "The ship's goals are deploying 24 Starlink V3 satellites and returning for a catch.")
RECAP = _mission(
    "starship-flight-15",
    "On Friday, Starship lifted off from Starbase on its 15th flight.",
    "After making it to orbit, Starship deployed 26 Starlink V3 satellites.")
FALCON = _mission(
    "sl-15-21",
    "Falcon 9 is targeting the launch of 27 Starlink satellites to low-Earth orbit.",
    "This will be the 10th flight for the first stage booster supporting this mission.")
TILES = [{"title": "USSF-494 Mission", "link": "ussf494"},
         {"title": "Starlink Mission", "link": "sl-15-19"},
         {"title": "Bad", "link": "../../etc"}]


def _fake_fetch(pages):
    calls = []

    def fetch(url):
        calls.append(url)
        if url.endswith("/launches-page-tiles/upcoming"):
            return pages.get("tiles", [])
        return pages.get(url.rsplit("/", 1)[-1])
    fetch.calls = calls
    return fetch


class TestSlug:
    def test_fixed_patterns(self):
        assert sp.mission_slug({"name": "Starship | Starlink Group 31-3 (Starship Flight 16)"}) \
            == "starship-flight-16"
        assert sp.mission_slug({"name": "Falcon 9 Block 5 | Starlink Group 15-21"}) == "sl-15-21"

    def test_other_missions_need_an_exact_title_in_spacexs_list(self):
        launch = {"name": "Falcon 9 Block 5 | USSF-494", "mission": "USSF-494"}
        assert sp.mission_slug(launch, TILES) == "ussf494"
        assert sp.mission_slug(launch, []) is None
        assert sp.mission_slug({"name": "Falcon 9 Block 5 | USSF-49", "mission": "USSF-49"}, TILES) is None

    def test_a_link_that_is_not_a_path_segment_is_never_requested(self):
        assert sp.mission_slug({"name": "x | Bad", "mission": "Bad!"}, TILES) is None
        assert sp.fetch_mission("../../etc", lambda u: {"missionId": "x"}) is None


class TestFactsOnly:
    def test_a_preview_states_a_plan(self):
        facts = sp.read_mission(PREVIEW)
        assert facts["satellites_planned"] == 24
        assert "satellites_deployed" not in facts and "recap" not in facts
        assert facts["payload"] == "24 Starlink V3 satellites"
        assert facts["url"] == "https://www.spacex.com/launches/starship-flight-16"

    def test_a_recap_states_a_result(self):
        facts = sp.read_mission(RECAP)
        assert facts["satellites_deployed"] == 26 and facts["recap"] is True
        assert "satellites_planned" not in facts

    def test_a_recap_with_no_count_plans_nothing(self):
        facts = sp.read_mission(_mission(
            "starship-flight-9", "Starship lifted off.", "It carried 8 Starlink V3 satellites."))
        assert "satellites_planned" not in facts and "satellites_deployed" not in facts

    def test_falcon_page(self):
        facts = sp.read_mission(FALCON)
        assert facts["satellites_planned"] == 27 and facts["booster_flight"] == 10
        assert facts["payload"] == "27 Starlink satellites"

    def test_no_sentence_of_the_page_is_kept(self):
        for page in (PREVIEW, RECAP, FALCON):
            blob = json.dumps(sp.read_mission(page))
            for para in page["paragraphs"]:
                assert para["content"] not in blob

    def test_counts_outside_a_batch_are_ignored(self):
        assert "payload" not in sp.read_mission(
            _mission("x-1", "There are 9000 Starlink satellites; 0 Starlink satellites fly."))


class TestEnrich:
    def test_reads_once_per_mission_and_attaches(self):
        fetch = _fake_fetch({"starship-flight-16": PREVIEW, "tiles": TILES})
        a = {"id": "a", "name": "Starship | X (Starship Flight 16)"}
        b = {"id": "a", "name": "Starship | X (Starship Flight 16)"}
        stats = sp.enrich([a, b, None], fetch=fetch)
        assert a["spacex"]["satellites_planned"] == 24 and b["spacex"] == a["spacex"]
        assert stats["read"] == 2
        assert sum(1 for u in fetch.calls if u.endswith("starship-flight-16")) == 1

    def test_a_failed_read_keeps_the_last_good_reading(self):
        launch = {"id": "z", "name": "Falcon 9 Block 5 | Starlink Group 15-21"}
        kept = {"z": {"source": "spacex.com", "url": "u", "payload": "27 Starlink satellites"}}
        stats = sp.enrich([launch], last_good=kept, fetch=lambda u: None)
        assert launch["spacex"] == kept["z"] and stats == {"read": 0, "kept": 1, "none": 0}

    def test_a_failed_read_with_nothing_kept_leaves_the_launch_alone(self):
        launch = {"id": "q", "name": "Falcon 9 Block 5 | Starlink Group 15-21"}
        sp.enrich([launch], fetch=lambda u: None)
        assert "spacex" not in launch

    def test_last_good_from_a_cache(self):
        cache = {"next": {"id": "n", "spacex": {"url": "u"}}, "upcoming": [{"id": "m"}],
                 "recent": [{"id": "r", "spacex": {"url": "v"}}]}
        assert sp.last_good_from(cache) == {"n": {"url": "u"}, "r": {"url": "v"}}
        assert sp.last_good_from(None) == {}


class TestFetcherWiring:
    def test_falcon_estimate_prefers_spacexs_own_count(self):
        f = _fetcher()
        launch = {"name": "Falcon 9 Block 5 | Starlink Group 15-21", "rocket": "Falcon 9",
                  "mission_description": "A batch of 29 satellites.",
                  "spacex": {"satellites_planned": 27}}
        assert f._satellites_deployed(launch) == 27
        launch.pop("spacex")
        assert f._satellites_deployed(launch) == 29

    def test_starship_count_comes_from_a_recap_never_a_plan(self):
        f = _fetcher()
        curated = {"flights": [
            {"flight": "IFT-15", "date": "2026-11-13", "outcome": "partial", "milestone": "m",
             "satellites_deployed": 26},
            {"flight": "IFT-16", "date": "2026-12-20", "outcome": "success", "milestone": "m",
             "source": "launch_record"}]}
        flown = {"name": "Starship | X (Starship Flight 16)", "rocket": "Starship",
                 "net": "2026-12-20T21:10:45Z", "status": "Success",
                 "spacex": {"url": "https://www.spacex.com/launches/starship-flight-16",
                            "satellites_planned": 24}}
        out = f.merge_starship_record(curated, [flown])
        sixteen = out["flights"][-1]
        assert "satellites_deployed" not in sixteen
        assert sixteen["source_url"].endswith("starship-flight-16")
        flown["spacex"] = {"url": flown["spacex"]["url"], "satellites_deployed": 24, "recap": True}
        out = f.merge_starship_record(curated, [flown])
        assert out["flights"][-1]["satellites_deployed"] == 24
        assert out["flights"][-1]["satellites_source"].endswith("starship-flight-16")

    def test_a_curated_count_is_never_overwritten(self):
        f = _fetcher()
        curated = {"flights": [{"flight": "IFT-15", "date": "2026-11-13", "outcome": "partial",
                                "milestone": "m", "satellites_deployed": 26}]}
        flown = {"name": "Starship | (Starship Flight 15)", "rocket": "Starship",
                 "net": "2026-11-13T00:00:00Z", "status": "Success",
                 "spacex": {"url": "u", "satellites_deployed": 99}}
        assert f.merge_starship_record(curated, [flown])["flights"][0]["satellites_deployed"] == 26

    def test_the_fingerprint_sees_a_page_reading(self):
        f = _fetcher()
        a = {"next": {"id": "n"}}
        b = {"next": {"id": "n", "spacex": {"payload": "24 Starlink V3 satellites"}}}
        assert f.schedule_fingerprint(a) != f.schedule_fingerprint(b)


class TestSurfaces:
    def test_dashboard_shows_the_payload_and_links_the_page(self):
        for name in ("templates/spacex_dashboard.html.j2", "spacex-dashboard.html"):
            html = (ROOT / name).read_text(encoding="utf-8")
            assert 'id="spxPayload"' in html and "Payload (per SpaceX)" in html
            assert "Mission page on spacex.com" in html and "carryOwn" in html

    def test_the_committed_cache_carries_flight_16_as_spacex_states_it(self):
        cache = json.loads((ROOT / "api" / "spacex_launches.json").read_text(encoding="utf-8"))
        pool = [cache.get("next")] + list(cache.get("upcoming") or []) + list(cache.get("recent") or [])
        for launch in pool:
            own = (launch or {}).get("spacex")
            if own:
                assert own["url"].startswith("https://www.spacex.com/launches/")
                assert own.get("source") == "spacex.com"

    def test_curated_recaps_link_spacexs_account(self):
        metrics = json.loads((ROOT / "site" / "data" / "spacex_metrics.json").read_text(encoding="utf-8"))
        by = {f["flight"]: f for f in metrics["starship_flights"]["flights"]}
        for n, sats in ((13, 20), (14, 26), (15, 26)):
            assert by[f"IFT-{n}"]["source_url"] == f"https://www.spacex.com/launches/starship-flight-{n}"
            assert by[f"IFT-{n}"]["satellites_deployed"] == sats
