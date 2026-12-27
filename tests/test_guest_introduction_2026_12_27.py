"""How an episode's page introduces its guest (Dec 27 2026).

Five waiting interviews were published on a private copy before anybody was
asked to approve them. Four of the pages said nothing about who had been
talking, because a guest who books without applying gives only a name and an
address, and the note each guest would have got promised "your links" on a page
that had none and gave an X account no interview is posted from.

The review pages now show a guest what will be printed, in boxes they can
correct (workers/voices/test/how_the_episode_introduces_you_2026_12_27.test.ts).
These read the same rows against the publisher.
"""

import datetime as dt
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
V = ROOT / "pipelines" / "voices"
sys.path.insert(0, str(V))
sys.path.insert(0, str(ROOT))

import publish_episode as pe  # noqa: E402
from engine.brand import NETWORK_X_HANDLE  # noqa: E402
from engine.x_post import NETWORK_X_ENV_PREFIX  # noqa: E402
from shows import get_show  # noqa: E402

CASES = json.loads((ROOT / "tests" / "fixtures" / "guest_introduction.json")
                   .read_text(encoding="utf-8"))
ADA = {"name": "Ada Guest", "email": "g@x.y", "title": "Head of Operations",
       "organization": "Example Freight", "links": {"website": "https://freight.example"}}
BOOKED = {"name": "Ada Guest", "email": "g@x.y"}
INTERVIEW_SHOWS = ("age_of_ai", "nerra_voices")


class TestThePagePrintsWhatTheGuestWasShown:
    @pytest.mark.parametrize("case", CASES, ids=[c["why"] for c in CASES])
    def test_the_same_links_and_the_same_words(self, case):
        intro = pe.guest_introduction(case["app"])
        assert [link["url"] for link in intro["links"]] == case["links"]
        assert bool(intro["bio"]) == case["bio_printed"]

    def _page(self, tmp_path, monkeypatch, app, notes="Ada stopped a line of robots."):
        monkeypatch.setattr(pe, "ROOT", tmp_path)
        path = pe.write_episode_digest(get_show("nerra_voices"), 9, dt.date(2027, 1, 4), "Ep9", {},
                                       app, {"episode_notes": notes}, "https://audio/x.mp3", hook="A broom won")
        return path.read_text(encoding="utf-8")

    def test_the_facts_reach_the_page(self, tmp_path, monkeypatch):
        page = self._page(tmp_path, monkeypatch, {**ADA, "bio": "Ada writes about warehouses."})
        assert "### About Ada Guest\n\n**Head of Operations, Example Freight**\n\nAda writes about warehouses." in page
        assert "- [freight.example](https://freight.example)" in page

    def test_a_bio_that_is_an_address_is_a_link(self, tmp_path, monkeypatch):
        page = self._page(tmp_path, monkeypatch, {**BOOKED, "bio": "ada.example"})
        assert "### Where to find Ada Guest\n\n- [ada.example](https://ada.example)" in page
        assert "Ada Guest joined Mira for this conversation." in page


class TestTheNoteOnPublishDay:
    def _mail(self, slug, app):
        return pe.published_email(get_show(slug), app, {}, 9, when=dt.date(2027, 1, 4))[1]

    @pytest.mark.parametrize("slug", INTERVIEW_SHOWS)
    def test_it_names_the_account_the_interviews_are_posted_from(self, slug):
        cfg = yaml.safe_load((ROOT / "shows" / f"{slug}.yaml").read_text(encoding="utf-8"))
        assert cfg["publishing"]["x_env_prefix"] == NETWORK_X_ENV_PREFIX
        body = self._mail(slug, ADA)
        assert f"{NETWORK_X_HANDLE} on X if you want to tag it" in body
        assert "planetterrian" not in body

    def test_the_site_and_the_note_name_one_account(self):
        import generate_html
        assert generate_html.NETWORK_SOCIAL["x"]["handle"] == NETWORK_X_HANDLE
        assert generate_html.NETWORK_SOCIAL["x"]["url"] == f"https://x.com/{NETWORK_X_HANDLE.lstrip('@')}"

    def test_your_links_only_when_the_page_has_some(self):
        assert "the player, the transcript and your links is here" in self._mail("nerra_voices", ADA)
        bare = self._mail("nerra_voices", BOOKED)
        assert "the player and the transcript is here" in bare
        assert "your links" not in bare and "Where to find you" not in bare
        # An address given as the bio is on the page, so it is in the note.
        assert 'href="https://ada.example"' in self._mail("nerra_voices", {**BOOKED, "bio": "ada.example"})

    def test_where_it_can_be_found_reads_right_with_and_without_the_apps(self):
        voices = self._mail("nerra_voices", ADA)          # not listed under an address of its own yet
        assert "Apple" not in voices and "Spotify" not in voices
        assert "nerra-voices.html</a>. Podcast apps pick a new episode up" in voices
        aoa = self._mail("age_of_ai", ADA)
        show = get_show("age_of_ai")
        assert show.apple_url in aoa and f"{show.spotify_url}</a>. Podcast apps pick" in aoa
        assert "so it is on" not in voices + aoa


class TestTheNotesCarryTodaysLinks:
    """The notes are written with the edit; the guest can correct their links
    a week later, and the feed prints the notes."""

    BODY = "Ada stopped a line at https://freight.example/robots with a broom.\n\n- A bullet"
    AS_WRITTEN = BODY + "\n\nFind Example Freight:\nfreight.example: https://freight.example"

    def test_notes_that_are_right_are_left_as_they_were_written(self):
        assert pe.with_todays_links(self.AS_WRITTEN, ADA) == self.AS_WRITTEN
        assert pe.with_todays_links(self.BODY, ADA) == self.BODY      # publish_one adds a missing block
        assert pe.with_todays_links("", BOOKED) == ""

    def test_a_link_the_guest_corrected(self):
        app = {**ADA, "links": {"website": "https://freight.example", "urls": ["https://ada.example/book"]}}
        assert pe.with_todays_links(self.AS_WRITTEN, app) == (
            self.BODY + "\n\nFind Ada Guest:\n- freight.example: https://freight.example\n"
            "- ada.example: https://ada.example/book")

    def test_a_company_the_guest_corrected(self):
        notes = self.AS_WRITTEN.replace("Find Example Freight", "Find Example Robotics")
        assert pe.with_todays_links(notes, ADA).endswith(
            "\n\nFind Ada Guest:\n- freight.example: https://freight.example")

    def test_links_the_guest_took_out(self):
        assert pe.with_todays_links(self.AS_WRITTEN, {**ADA, "links": None}) == self.BODY

    def test_the_publish_reads_it_before_the_feed_and_the_site(self):
        src = (V / "publish_episode.py").read_text(encoding="utf-8")
        body = src[src.index("def publish_one("):]
        assert body.index("description = with_todays_links(") < body.index("feed_description = description")
