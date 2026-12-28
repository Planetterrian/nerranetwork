"""A free account's Sunday edition reaches the reader (Dec 28 2026).

It was promised to every free account from Dec 15 and made for nobody: it is
made only for an address whose owner has opened a sign-in link, none of our
emails signed a new reader in, and My Nerra said "your first one arrives
Sunday" to everybody. The page now asks for the missing step and offers the
feed as soon as it is done.

The Worker's half (the welcome email's links, a feed that answers before the
first Sunday) is ``workers/gallery/test/sunday_edition_2026_12_28.test.ts``.
Nothing here reads what the pipeline committed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from engine import brand
from engine.nerra_welcome_email import compose_welcome
from engine.personal_edition import PersonalSpec, build_personal_feed_xml, cover_signature

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
FEED = f"https://api.nerranetwork.com/api/feed/{'ab' * 16}/feed.rss"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _js(name: str) -> str:
    """One function out of My Nerra's script."""
    page = _read("templates/account_page.html.j2").replace("{{ path_prefix }}", "")
    start = page.index(f"  function {name}(")
    return page[start:page.index("\n  }\n", start) + 5]


def _node(script: str, scenario: dict) -> dict:
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60,
                         env={"SCENARIO": json.dumps(scenario), "PATH": os.environ["PATH"]})
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def _spec(**kw) -> PersonalSpec:
    return PersonalSpec(token="ab" * 16, shows=["tesla", "spacex"], first_name="Ann", **kw)


class TestTheFeedSaysSunday:
    def test_the_free_feed_is_never_called_a_daily(self):
        xml = build_personal_feed_xml(_spec(weekly_free=True), [])
        assert "<title>Ann's Nerra Sunday</title>" in xml
        assert "Nerra Daily" not in xml and "subscription" not in xml

    def test_the_paid_feed_is_unchanged(self):
        xml = build_personal_feed_xml(_spec(), [])
        assert "<title>Ann's Nerra Daily</title>" in xml and "it is your subscription" in xml
        assert _spec(city="Vancouver, BC").feed_title == "Ann's Nerra Daily"
        # A member's cover is drawn again only when this changes.
        assert cover_signature(_spec(city="Vancouver, BC")) == "v1|Ann|Vancouver, BC"
        assert cover_signature(_spec(weekly_free=True)) != cover_signature(_spec())

    def test_the_workers_starter_feed_and_the_builders_are_one_podcast(self):
        """The builder replaces the starter at the same address, so an app
        must not see the podcast change its name or its description."""
        worker = _read("workers/gallery/src/personal.ts")
        xml = build_personal_feed_xml(_spec(weekly_free=True), [])
        described = xml.split("<description>")[1].split("</description>")[0]
        assert described in worker
        assert '`${who} Nerra ${weekly ? "Sunday" : "Daily"}`' in worker


_WEEKLY = r"""
const sc = JSON.parse(process.env.SCENARIO), els = {};
function el(id) { return (els[id] = els[id] || { id, hidden: true, addEventListener() {} }); }
const niceDate = d => 'nice ' + d;
const loadEditions = (url, then) => then({ title: 'Welcome' });
eval(sc.source + '; renderWeekly(sc.weekly);');
console.log(JSON.stringify({
  asks: !els['nn-weekly-confirm'].hidden,
  adds: !els['nn-weekly-add'].hidden,
  says: els['nn-weekly-status'].textContent,
  play: el('nn-weekly-play').hidden ? '' : els['nn-weekly-play'].innerHTML,
  page: el('nn-weekly-page').href || '',
}));
"""


@needs_node
class TestTheCardOnMyNerra:
    def _shown(self, **weekly) -> dict:
        return _node(_WEEKLY, {"source": _js("renderWeekly"), "weekly": {
            "on": True, "needs_link": False, "feed_url": None, "latest": None, **weekly}})

    def test_a_reader_signed_in_by_a_form_is_asked_for_the_link(self):
        out = self._shown(needs_link=True)
        assert out["asks"] and not out["adds"]
        assert out["says"].startswith("One step is left")

    def test_the_feed_can_be_added_before_the_first_sunday(self):
        out = self._shown(feed_url=FEED)
        assert out["adds"] and not out["asks"]
        assert "Hear a sample" in out["play"] and "waiting there" in out["says"]
        assert out["page"] == f"add.html#{'ab' * 16}"

    def test_a_past_edition_plays_and_has_a_readable_date(self):
        out = self._shown(feed_url=FEED, latest="2027-01-03")
        assert "Play it here" in out["play"] and "nice 2027-01-03" in out["says"]

    def test_turned_off_it_asks_for_nothing(self):
        out = self._shown(on=False, needs_link=True)
        assert not out["asks"] and not out["adds"] and out["says"].startswith("Off.")

    def test_a_server_from_before_the_question_is_not_read_as_a_missing_step(self):
        out = _node(_WEEKLY, {"source": _js("renderWeekly"),
                              "weekly": {"on": True, "feed_url": None, "latest": None}})
        assert not out["asks"] and "Sunday morning" in out["says"]


_HOLD = r"""
const sc = JSON.parse(process.env.SCENARIO);
let grew = null, scrolled = 0;
const heard = {};
const part = { offsetHeight: 0, scrollIntoView() { scrolled += 1; } };
const el = id => (id === 'email' ? part : null);
class Watcher {
  constructor(cb) { this.cb = cb; }
  observe() { grew = () => this.cb && this.cb(); }
  disconnect() { this.cb = null; }
}
global.ResizeObserver = Watcher;
global.window = { location: { hash: sc.hash }, ResizeObserver: Watcher,
                  addEventListener: (t, f) => { heard[t] = f; } };
global.document = { body: {} };
global.setTimeout = () => {};
eval(sc.source + '; holdPart();');
const step = () => { if (grew) { grew(); } return scrolled; };
const hiddenYet = step();
part.offsetHeight = 40;
const drawn = step(), grewAgain = step();
if (heard.touchstart) { heard.touchstart(); }
console.log(JSON.stringify([hiddenYet, drawn, grewAgain, step()]));
"""


@needs_node
class TestALinkToAPartOfMyNerra:
    """The daily email's "choose your shows" left the reader at the top of a
    page seventeen screens long."""

    def _scrolls(self, address: str) -> list:
        return _node(_HOLD, {"source": _js("holdPart"), "hash": address})

    def test_the_part_stays_put_while_the_page_fills_until_the_reader_moves(self):
        assert self._scrolls("#email") == [0, 1, 2, 2]

    def test_no_part_or_an_unknown_one_moves_nothing(self):
        for address in ("", "#nowhere", "#<b>"):
            assert self._scrolls(address) == [0, 0, 0, 0], address

    def test_every_part_an_email_or_a_page_links_to_exists(self):
        page = _read("templates/account_page.html.j2")
        sources = [ROOT / "engine" / "nerra_daily_email.py", ROOT / "engine" / "nerra_welcome_email.py",
                   *(ROOT / "templates").glob("*.j2")]
        parts = {tail.split("#", 1)[1]
                 for src in sources
                 for tail in re.findall(r"account\.html#[a-z-]+", src.read_text(encoding="utf-8"))}
        assert {"customize", "email", "nn-edition", "nn-membership"} <= parts
        for part in parts:
            assert f'id="{part}"' in page, part


class TestTheStepBeforeIt:
    def test_the_welcome_email_offers_it_and_links_to_my_nerra(self):
        welcome = compose_welcome()
        assert "Every Sunday Mira" in welcome.body and "It is free" in welcome.body
        assert any("account.html?" in link for link in welcome.links)

    def test_a_link_that_expired_is_explained_where_a_new_one_is_sent(self):
        page = _read("templates/login_page.html.j2")
        worker = _read("workers/gallery/src/handlers.ts")
        assert "login.html?link=expired" in worker
        assert "link=expired" in page and "That sign-in link no longer works." in page

    def test_a_reply_reaches_the_address_the_site_gives(self):
        assert f'REPLY_TO = "{brand.CONTACT_EMAIL}"' in _read("workers/gallery/src/resend.ts")
