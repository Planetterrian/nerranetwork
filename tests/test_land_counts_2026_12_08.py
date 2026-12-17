"""First-party landing and signup counts (Dec 8 2026).

GA4 runs in Consent Mode and never turns a first visit that did not accept
cookies into a session, so a week of the Nerra Daily ask read as 0 clicks.
The gallery Worker now counts tagged and spoken landings and new signups by
campaign with no identifier; these guards pin the two copies of the shapes
and how the funnel reads them.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(rel: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _js_list(src: str, name: str) -> set:
    m = re.search(name + r"\s*=\s*\[(.*?)\]", src, re.S)
    assert m, name
    return set(re.findall(r"'([^']+)'", m.group(1)))


def _ts_set(src: str, name: str) -> set:
    m = re.search(name + r"\s*=\s*new Set<string>\(\[(.*?)\]\)", src, re.S)
    assert m, name
    return set(re.findall(r'"([^"]+)"', m.group(1)))


class TestTwoCopies:
    def test_spoken_paths_match(self):
        js = _js_list(_read("assets/js/footer-subscribe.js"), "SPOKEN_PATHS")
        ts = _ts_set(_read("workers/gallery/src/landings.ts"), "SPOKEN_PATHS")
        assert js == ts and "/nerra-daily" in js and "/join" in js

    def test_every_spoken_address_is_counted(self):
        """Every nerranetwork.com/<path> a promo says on air is a counted path."""
        promo = _read("engine/network_promo.py")
        said = {"/" + p for p in re.findall(r"nerranetwork\.com/([a-z][a-z-]+)", promo)}
        js = _js_list(_read("assets/js/footer-subscribe.js"), "SPOKEN_PATHS")
        assert said <= js, said - js

    def test_browser_and_worker_accept_the_funnel_campaigns(self):
        from engine import funnel as F
        camp = F.campaign_id("tesla", 700, kind="long", variant=F.SIGNUP_VARIANT)
        js_re = re.search(r"OUR_CAMPAIGN = /(.*)/;", _read("assets/js/footer-subscribe.js")).group(1)
        ts_re = re.search(r"NN_CAMPAIGN_RE = /(.*)/;", _read("workers/gallery/src/landings.ts")).group(1)
        assert re.match(js_re.replace("\\d", r"\d"), camp)
        assert re.match(ts_re, camp)
        assert re.match(js_re, "lw_x_nerra")

    def test_beacon_carries_no_identifier(self):
        src = _read("assets/js/footer-subscribe.js")
        body = src[src.index("function landingCount"):src.index("landingCount();")]
        for banned in ("document.cookie", "referrer:", "href", "localStorage.setItem"):
            assert banned not in body, banned


class TestALandingTouchedThePage:
    """Dec 17 2026: day one of the counter held 125 landings on 69 keys, every
    link published that day opened once or twice by something that runs
    JavaScript. A landing is now a visit that scrolled, tapped or typed."""

    def _body(self):
        src = _read("assets/js/footer-subscribe.js")
        return src[src.index("function landingCount"):src.index("landingCount();")]

    def test_the_beacon_waits_for_a_touch(self):
        body = self._body()
        gate = body.index("onFirstTouch(")
        assert gate < body.index("navigator.sendBeacon(LAND_URL")
        assert body.count("navigator.sendBeacon(LAND_URL") == 1
        assert "payload.touch = 1" in body and "landingAutomated()" in body

    def test_load_is_never_one_of_the_events(self):
        events = _js_list(_read("assets/js/footer-subscribe.js"), "LAND_TOUCH_EVENTS")
        assert {"scroll", "pointerdown", "keydown"} <= events
        assert not events & {"load", "DOMContentLoaded", "pageshow", "visibilitychange"}

    def test_the_worker_refuses_an_untouched_beacon_and_reads_the_new_prefix(self):
        ts = _read("workers/gallery/src/landings.ts")
        handler = ts[ts.index("export async function handleLanding("):ts.index("export async function countSignup")]
        assert "touch !== 1" in handler
        assert handler.index("touch !== 1") < handler.index("bump(")
        assert 'LAND_PREFIX = "landt:"' in ts
        # "landsub:" must never fall under the landing prefix scan.
        assert not "landsub:".startswith("landt:")


class TestFunnelReadsThem:
    def test_unmeasured_is_not_zero(self):
        bf = _load("scripts/build_funnel.py", "bf_lc")
        out = bf._first_party(None, 30)
        assert out["configured"] is False and "landings_total" not in out

    def test_window_and_surfaces(self):
        bf = _load("scripts/build_funnel.py", "bf_lc2")
        today = dt.date(2026, 12, 20)
        lc = {
            "fetched_at": "2026-12-20T07:00:00+00:00",
            "landings_by_day": {
                "2026-12-19": {"nn-tesla-en-long-ep700-email~description": 3,
                                "spoken:/nerra-daily": 2,
                                "nn-spacex-en-episode-ep185-email~shownotes": 1},
                "2026-10-01": {"nn-tesla-en-long-ep600-email~description": 99},
            },
            "signups_by_day": {
                "2026-12-19": {"nn-tesla-en-long-ep700-email~description": 1},
            },
        }
        out = bf._first_party(lc, 30, today=today)
        assert out["landings_total"] == 6
        assert out["signups_total"] == 1
        assert out["email_ask"]["landings"] == 4
        assert out["email_ask"]["signups"] == 1
        assert out["email_ask"]["landing_to_signup_pct"] is None  # under the floor
        assert out["by_surface"]["email/long/description"] == {"landings": 3, "signups": 1}
        assert out["by_surface"]["spoken:/nerra-daily"]["landings"] == 2
        assert out["by_show"]["tesla"]["landings"] == 3


class TestWiring:
    def test_nightly_fetches_before_the_funnel_and_commits_it(self):
        wf = _read(".github/workflows/nightly-maintenance.yml")
        assert wf.index("fetch_land_counts.py") < wf.index("scripts/build_funnel.py")
        assert "api/land_counts.json" in wf

    def test_worker_routes(self):
        idx = _read("workers/gallery/src/index.ts")
        assert '"POST /api/land"' in idx and '"GET /api/land-counts"' in idx


class TestYouTubeAskPlacement:
    """Dec 8 2026: the ask where a viewer can see it and tap it."""

    def _cfg(self):
        from types import SimpleNamespace
        return SimpleNamespace(slug="tesla", newsletter=SimpleNamespace(delivery="nerra_daily"))

    def test_a_short_gives_a_typed_address_not_a_dead_link(self):
        from engine.video_metadata import email_signup_line
        from engine import funnel as F
        line = email_signup_line(self._cfg(), 700, kind="short", typed=True)
        assert F.NERRA_DAILY_TYPED_ADDRESS in line and "utm_" not in line
        assert "/" + F.NERRA_DAILY_TYPED_ADDRESS.split("/", 1)[1] in _js_list(
            _read("assets/js/footer-subscribe.js"), "SPOKEN_PATHS")
        src = _read("engine/video_metadata.py")
        short = src[src.index('kind="short", placement="description"'):][:120]
        assert "typed=True" in short

    def test_long_form_asks_right_under_the_hook(self):
        src = _read("engine/video_metadata.py")
        head = src[src.index("pieces: List[str] = []\n    if hook:"):][:400]
        assert head.index("_email_line") < head.index("subscribe_line")

    def test_pinned_comment_asks_first(self):
        src = _read("engine/video_metadata.py")
        assert "pinned = email + " in src

    def test_channel_profile_link_parses(self):
        from engine import funnel as F
        url = F.channel_profile_signup_link()
        camp = url.split("utm_campaign=")[1].split("&")[0]
        parsed = F.parse_campaign_id(camp)
        assert parsed and parsed.show == "network" and parsed.variant == F.SIGNUP_VARIANT
        assert "utm_content=channel" in url


class TestSeeOneFirst:
    """Dec 8 2026: the signup form shows a real email before asking."""

    def test_recent_email_is_a_real_send(self):
        import generate_html as G
        rec = G._nerra_daily_recent_email()
        assert rec == {} or (rec["url"].startswith("https://buttondown.com/")
                             and " · Nerra Daily" not in rec["subject"])

    def test_the_form_links_it_and_the_event_is_read(self):
        macro = _read("templates/_macros.html.j2")
        hero = macro[macro.index("macro hero_email_signup"):]
        hero = hero[:hero.index("endmacro")]
        assert "nerra_daily_recent_email" in hero and "newsletter_sample_open" in hero
        assert '"newsletter_sample_open"' in _read("scripts/fetch_ga4_stats.py")
