"""Dec 8 2026 code-health pass: direct tests for publishing-path decisions
that were only ever reached through a caller (no test named them).

Each test pins a branch whose failure would lose or mis-publish an episode:
the new item's enclosure and link, an old item's carried enclosure, the
upload retry classifiers, the caption error classifier, the video feed's
item date, and the digest's duplicate-story strip.
"""
from __future__ import annotations

import datetime as dt
import http.client
import ssl
from pathlib import Path

import httplib2
import pytest
from feedgen.feed import FeedGenerator
from googleapiclient.errors import HttpError

from engine import generator as gen
from engine import publisher, video_feed, youtube


def _fg():
    fg = FeedGenerator()
    fg.load_extension("podcast")
    fg.title("S")
    fg.link(href="https://n.com")
    fg.description("d")
    return fg


def _new(fg, tmp_path: Path, **kw):
    mp3 = tmp_path / "ep.mp3"
    args = dict(
        new_guid="show-ep001", episode_title="Ep 1", episode_description="**bold** text",
        episode_date=dt.date(2026, 12, 8), episode_num=1, mp3_filename="ep.mp3",
        mp3_duration=61.0, mp3_path=mp3, base_url="https://n.com", audio_subdir="digests/show",
        audio_url="", channel_image="", format_duration_func=lambda s: "00:01:01",
    )
    args.update(kw)
    publisher._add_new_episode(fg, **args)
    return fg.entry()[-1]


class TestNewEpisodeItem:
    def test_enclosure_is_built_from_base_url_with_real_size(self, tmp_path):
        (tmp_path / "ep.mp3").write_bytes(b"x" * 1234)
        e = _new(_fg(), tmp_path)
        enc = e.enclosure()
        assert enc["url"] == "https://n.com/digests/show/ep.mp3"
        assert enc["type"] == "audio/mpeg" and enc["length"] == "1234"

    def test_audio_url_wins_over_base_url(self, tmp_path):
        e = _new(_fg(), tmp_path, audio_url="https://audio.nerranetwork.com/show/ep.mp3")
        assert e.enclosure()["url"] == "https://audio.nerranetwork.com/show/ep.mp3"

    def test_link_is_the_episode_page_when_given(self, tmp_path):
        e = _new(_fg(), tmp_path, episode_page_url="https://n.com/blog/show/ep1.html")
        assert e.link()[0]["href"] == "https://n.com/blog/show/ep1.html"

    def test_link_falls_back_to_the_audio(self, tmp_path):
        e = _new(_fg(), tmp_path)
        assert e.link()[0]["href"] == "https://n.com/digests/show/ep.mp3"

    def test_pubdate_is_0800_utc_on_the_episode_date(self, tmp_path):
        e = _new(_fg(), tmp_path)
        assert e.pubDate() == dt.datetime(2026, 12, 8, 8, 0, tzinfo=dt.timezone.utc)

    def test_description_is_rendered_not_raw_markdown(self, tmp_path):
        e = _new(_fg(), tmp_path)
        assert "**" not in e.description()


class TestCarriedItem:
    def test_enclosure_type_and_length_default(self):
        fg = _fg()
        publisher._add_existing_entry_to_feed(fg, {
            "guid": "g1", "title": "t", "enclosure": {"url": "https://a/x.mp3"}})
        enc = fg.entry()[-1].enclosure()
        assert enc["type"] == "audio/mpeg" and enc["length"] == "0"

    @pytest.mark.parametrize("link", ["https://a/x.MP3", "https://a/x.m4a"])
    def test_an_audio_link_is_not_carried(self, link):
        fg = _fg()
        publisher._add_existing_entry_to_feed(fg, {"guid": "g1", "title": "t", "link": link})
        assert not fg.entry()[-1].link()

    def test_a_page_link_is_carried(self):
        fg = _fg()
        publisher._add_existing_entry_to_feed(fg, {"guid": "g1", "title": "t", "link": "https://n.com/p.html"})
        assert fg.entry()[-1].link()[0]["href"] == "https://n.com/p.html"

    def test_an_unparseable_pubdate_is_dropped_not_raised(self):
        fg = _fg()
        publisher._add_existing_entry_to_feed(fg, {"guid": "g1", "title": "t", "pubDate": "not a date"})
        assert fg.entry()[-1].pubDate() is None

    def test_an_rfc822_pubdate_is_kept(self):
        fg = _fg()
        publisher._add_existing_entry_to_feed(
            fg, {"guid": "g1", "title": "t", "pubDate": "Mon, 07 Dec 2026 08:00:00 +0000"})
        assert fg.entry()[-1].pubDate() == dt.datetime(2026, 12, 7, 8, 0, tzinfo=dt.timezone.utc)


def _http_error(status: int, msg: str = "x") -> HttpError:
    return HttpError(httplib2.Response({"status": status}), msg.encode())


class TestUploadRetryDecisions:
    @pytest.mark.parametrize("status,retry", [(429, True), (500, True), (503, True),
                                              (400, False), (403, False), (404, False)])
    def test_http_status(self, status, retry):
        assert youtube._is_retryable_upload_error(_http_error(status)) is retry

    @pytest.mark.parametrize("exc", [ConnectionResetError(), BrokenPipeError(), TimeoutError(),
                                     ssl.SSLEOFError(), http.client.IncompleteRead(b""),
                                     http.client.RemoteDisconnected()])
    def test_transport_errors_retry(self, exc):
        assert youtube._is_retryable_upload_error(exc) is True

    def test_a_certificate_failure_never_retries(self):
        assert youtube._is_retryable_upload_error(ssl.SSLCertVerificationError()) is False

    def test_a_value_error_never_retries(self):
        assert youtube._is_retryable_upload_error(ValueError("bad")) is False

    @pytest.mark.parametrize("status,expired", [(404, True), (410, True), (500, False), (400, False)])
    def test_expired_session(self, status, expired):
        assert youtube._is_expired_session_error(_http_error(status)) is expired

    def test_expired_session_ignores_non_http(self):
        assert youtube._is_expired_session_error(ConnectionResetError()) is False


class TestCaptionErrorReason:
    def test_scope_403_is_permanent(self):
        assert youtube._caption_error_reason(_http_error(403, "insufficientPermissions")) == (
            youtube.CAPTION_REASON_SCOPE, False)

    def test_other_403_is_transient(self):
        assert youtube._caption_error_reason(_http_error(403, "quota")) == ("http_403_transient", True)

    @pytest.mark.parametrize("status", [429, 500, 502])
    def test_retryable(self, status):
        reason, retry = youtube._caption_error_reason(_http_error(status))
        assert retry is True and reason == f"http_{status}_transient"

    def test_400_is_the_callers_problem(self):
        assert youtube._caption_error_reason(_http_error(400)) == ("http_400", False)

    def test_no_status_is_unknown(self):
        assert youtube._caption_error_reason(RuntimeError("x")) == ("http_unknown", False)


class TestVideoFeedDate:
    def test_episode_date_at_0800_utc(self):
        assert video_feed._pub_datetime({"date": "2026-11-03T12:00:00"}) == dt.datetime(
            2026, 11, 3, 8, 0, tzinfo=dt.timezone.utc)

    def test_bad_date_is_today(self):
        assert video_feed._pub_datetime({"date": "bad"}).date() == dt.date.today()


class TestDuplicateStoryStrip:
    A = "**Starship flies again**\nSpaceX launched Flight 12 from Starbase on Tuesday and caught the booster."
    B = "**Tesla deliveries**\nTesla reported fourth-quarter deliveries of 512,000 vehicles on Friday morning."
    C = "**Unrelated third story**\nThe FAA closed its mishap investigation into the October flight this week."

    def test_a_later_repeat_is_dropped(self):
        out = gen._strip_duplicate_stories("\n\n".join([self.A, self.B, self.A, self.C]))
        assert out.count("Flight 12") == 1 and "512,000" in out and "mishap" in out

    def test_distinct_blocks_are_kept(self):
        text = "\n\n".join([self.A, self.B, self.C])
        assert gen._strip_duplicate_stories(text) == text

    def test_short_blocks_are_never_dropped(self):
        text = "\n\n".join(["Short line.", self.B, "Short line.", self.C])
        assert gen._strip_duplicate_stories(text).count("Short line.") == 2

    def test_a_section_keeps_its_heading_for_the_stories_after_a_dropped_one(self):
        """SpaceX's rehearsal of Dec 28: AI & Compute opened with the post Also
        Today had told, and its heading went with it."""
        for rule in ("", "━━━━━━━━━━━━━━━━━━━━\n"):
            section = f"{rule}### AI & Compute"
            text = "\n\n".join([self.A, self.B, f"{section}\n{self.A}", self.C, "### Market Watch\nFlat."])
            out = gen._strip_duplicate_stories(text)
            assert out == "\n\n".join([self.A, self.B, section, self.C, "### Market Watch\nFlat."])

    def test_a_section_with_nothing_left_goes_with_its_heading(self):
        text = "\n\n".join([self.A, self.B, f"### AI & Compute\n{self.A}", "━━━━━━━━━━━━━━━━━━━━\n### Market Watch\nFlat."])
        assert "AI & Compute" not in gen._strip_duplicate_stories(text)
