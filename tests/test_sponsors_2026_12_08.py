"""Sponsor and affiliate messages (Dec 8 2026): engine.sponsors.

The sponsorship kit sells placements and ``engine.brand.SPONSOR_POLICY_RULES``
promises how a sponsored message behaves; this is the slot that keeps those
promises in code. These guards hold:

1. **Off until booked.** The shipped config books no sponsor, so no show,
   surface or date gets a line, a panel or a read.
2. **Labelled by the code, never the booking.** Every line, panel and read
   opens with ``engine.brand.sponsor_label`` for its kind; an affiliate's says
   Nerra earns a commission.
3. **Attributable.** Every link is convention v1 with the sponsor in the
   destination slot (``<id>_x_nerra``), medium by surface, the show slug as
   ``utm_content``; ``parse_cross_campaign`` reads it back. An affiliate's
   own ref code survives.
4. **Policy refusals.** No booking on The Age of AI, Nerra Daily or a
   members-only show; no studio prefix as a sponsor id; no booking without
   a start date.
5. **Nothing published changes.** Lines exist only inside the booking's
   dates, keyed by the episode's date; the sister-brand line still ships
   beside a sponsor line.
"""

from __future__ import annotations

import datetime as dt
import re
import textwrap
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from engine import funnel as F
from engine import sister_brands as SB
from engine import sponsors as S
from engine.brand import sponsor_label

ROOT = Path(__file__).resolve().parents[1]
IN = dt.date(2027, 1, 10)
BEFORE = dt.date(2027, 1, 4)
AFTER = dt.date(2027, 2, 5)

BOOKED = textwrap.dedent("""
    sponsors:
      examplenews:
        name: Example News
        kind: sponsor
        enabled: true
        url: https://example.com/
        copy:
          en:
            line: Example News, every side of every story.
            blurb: Example News shows how each outlet covered a story.
            button: Try Example News
            spoken: Find it at example dot com.
      examplebroker:
        name: Example Broker
        kind: affiliate
        enabled: true
        url: https://broker.example.com/signup?ref=nerra
        copy:
          en:
            line: Example Broker, a brokerage account for Canadians.
            spoken: Open an account at broker dot example dot com.
    bookings:
      - sponsor: examplenews
        shows: [mag7, tesla]
        from: "2027-01-05"
        until: "2027-02-04"
        surfaces: [podcast, youtube, blog, spoken]
      - sponsor: examplebroker
        show: modern_investing
        from: "2027-01-05"
        surfaces: [podcast, blog]
        push: winter
      - sponsor: examplebroker
        show: mag7
        from: "2027-01-05"
        surfaces: [podcast]
""")


def _query(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def _url_in(text: str) -> str:
    m = re.search(r"https://[^\s)]+", text)
    return m.group(0) if m else ""


@pytest.fixture
def booked(tmp_path, monkeypatch):
    path = tmp_path / "sponsors.yaml"
    path.write_text(BOOKED, encoding="utf-8")
    monkeypatch.setattr(S, "CONFIG_PATH", path)
    S._config.cache_clear()
    yield path
    S._config.cache_clear()


def _write(tmp_path, body: str) -> Path:
    p = tmp_path / "s.yaml"
    p.write_text(textwrap.dedent(body), encoding="utf-8")
    return p


# --------------------------------------------------------------------------
# 1. Off until booked
# --------------------------------------------------------------------------

class TestShipsEmpty:
    def test_shipped_config_books_no_sponsor(self):
        cfg = S.load_config()
        assert cfg.sponsors == {} and cfg.bookings == {}

    def test_no_show_gets_anything(self):
        S._config.cache_clear()
        for yaml_path in sorted((ROOT / "shows").glob("*.yaml")):
            slug = yaml_path.stem
            if slug.startswith("_"):
                continue
            for surface in ("podcast", "youtube"):
                assert S.description_line(slug, 10, surface=surface, on=IN) == ""
            assert S.blog_panel(slug, 10, on=IN) == {}
            assert S.spoken_read(slug, 10, on=IN) == ""

    def test_config_lives_under_contracts(self):
        assert S.CONFIG_PATH.exists()
        assert S.CONFIG_PATH.parent.name == "contracts"
        assert not list((ROOT / "shows").glob("*sponsors*.yaml"))


# --------------------------------------------------------------------------
# 2. Labelled
# --------------------------------------------------------------------------

class TestLabels:
    def test_show_notes_line_opens_with_the_sponsor_label(self, booked):
        line = S.description_line("tesla", 700, surface="podcast", on=IN,
                                  markdown=True)
        assert line.startswith(f"📣 {sponsor_label('sponsor')}: [Example News](")

    def test_affiliate_line_says_nerra_earns_a_commission(self, booked):
        line = S.description_line("modern_investing", 300, surface="podcast",
                                  on=IN, markdown=True)
        assert line.startswith(f"📣 {sponsor_label('affiliate')}:")
        assert "commission" in line

    def test_spoken_read_opens_with_the_label(self, booked):
        read = S.spoken_read("tesla", 700, on=IN)
        assert read.startswith("This episode is sponsored by Example News.")
        assert read.endswith("Find it at example dot com.")

    def test_affiliate_spoken_label_discloses_the_commission(self):
        text = sponsor_label("affiliate", "en", table="spoken").format(name="X")
        assert "commission" in text

    def test_unknown_kind_falls_back_to_the_sponsor_label(self):
        assert sponsor_label("mystery") == sponsor_label("sponsor")

    def test_blog_panel_carries_heading_and_note(self, booked):
        panel = S.blog_panel("modern_investing", 300, on=IN)
        assert panel["heading"] == sponsor_label("affiliate", table="heading")
        assert "commission" in panel["note"]
        # No blurb in the booking: the line stands in.
        assert panel["blurb"].startswith("Example Broker")

    def test_template_escapes_and_marks_the_link_sponsored(self):
        src = (ROOT / "templates" / "blog_post.html.j2").read_text(encoding="utf-8")
        block = src[src.index("{% if sponsor and"):]
        block = block[:block.index("{% endif %}")]
        for field in ("heading", "name", "blurb", "button", "href", "note"):
            assert f"sponsor.{field} | e" in block, field
        assert 'rel="sponsored noopener"' in block


# --------------------------------------------------------------------------
# 3. Attributable
# --------------------------------------------------------------------------

class TestLinks:
    def test_convention_v1_shape(self, booked):
        line = S.description_line("tesla", 700, surface="podcast", on=IN,
                                  markdown=True)
        assert _query(_url_in(line)) == {
            "utm_source": "nerra", "utm_medium": "show_notes",
            "utm_campaign": "examplenews_x_nerra", "utm_content": "tesla"}

    def test_campaign_round_trips(self):
        c = F.sponsor_campaign("examplenews", "winter")
        assert c == "examplenews_x_nerra_winter"
        assert F.parse_cross_campaign(c) == {
            "dest": "examplenews", "sender": "nerra", "push": "winter"}

    def test_affiliate_ref_code_survives(self, booked):
        line = S.description_line("modern_investing", 300, surface="podcast",
                                  on=IN, markdown=True)
        q = _query(_url_in(line))
        assert q["ref"] == "nerra"
        assert q["utm_campaign"] == "examplebroker_x_nerra_winter"

    def test_partner_tracked_link_used_as_given(self):
        url = "https://x.example.com/?utm_source=partner&id=7"
        assert F.sponsor_link(url, "examplex", medium="video",
                              placement="mag7") == url

    def test_medium_follows_the_surface(self, booked):
        yt = S.description_line("tesla", 700, surface="youtube", on=IN)
        assert "<" not in yt and ">" not in yt
        assert _query(yt.rsplit(" ", 1)[1])["utm_medium"] == "video"
        assert _query(S.blog_panel("tesla", 700, on=IN)["href"])["utm_medium"] == "referral"

    @pytest.mark.parametrize("bad", ["sp", "lw", "nerra", "superpools", "ground_news",
                                     "Ground", "", "x-y"])
    def test_refused_ids(self, bad):
        assert not F.sponsor_id_ok(bad)
        assert F.sponsor_link("https://a.example/", bad, medium="video",
                              placement="mag7") == ""

    def test_non_https_or_unknown_medium_gives_no_link(self):
        assert F.sponsor_link("http://a.example/", "abc", medium="video",
                              placement="mag7") == ""
        assert F.sponsor_link("https://a.example/", "abc", medium="banner",
                              placement="mag7") == ""


# --------------------------------------------------------------------------
# 4. Policy refusals
# --------------------------------------------------------------------------

_SPONSOR = """
    sponsors:
      abc:
        name: ABC
        kind: sponsor
        enabled: true
        url: https://abc.example/
        copy: {en: {line: ABC does a thing.}}
"""


class TestRefusals:
    @pytest.mark.parametrize("show", ["age_of_ai", "nerra_daily"])
    def test_never_on_an_interview_or_the_edition(self, tmp_path, show):
        p = _write(tmp_path, _SPONSOR + f"""
    bookings:
      - {{sponsor: abc, show: {show}, from: "2027-01-01", surfaces: [podcast]}}
""")
        with pytest.raises(S.SponsorConfigError, match="never carries"):
            S.load_config(p)

    def test_never_on_a_members_only_show(self, tmp_path):
        p = _write(tmp_path, _SPONSOR + """
    bookings:
      - {sponsor: abc, show: omni_view_europe, from: "2027-01-01", surfaces: [podcast]}
""")
        with pytest.raises(S.SponsorConfigError, match="members-only"):
            S.load_config(p)

    def test_every_members_only_show_is_refused(self):
        for yaml_path in (ROOT / "shows").glob("omni_view_*.yaml"):
            if "members_only" in yaml_path.read_text(encoding="utf-8"):
                assert S._members_only(yaml_path.stem), yaml_path.stem
        assert not S._members_only("mag7")

    @pytest.mark.parametrize("booking,match", [
        ('{sponsor: abc, show: mag7, surfaces: [podcast]}', "from"),
        ('{sponsor: abc, show: mag7, from: "2027-01-01", surfaces: [banner]}', "surface"),
        ('{sponsor: abc, show: mag7, from: "2027-01-01", surfaces: []}', "surface"),
        ('{sponsor: abc, show: nosuchshow, from: "2027-01-01", surfaces: [podcast]}', "no show"),
        ('{sponsor: zzz, show: mag7, from: "2027-01-01", surfaces: [podcast]}', "unknown sponsor"),
        ('{sponsor: abc, show: mag7, from: "2027-02-01", until: "2027-01-01", surfaces: [podcast]}', "before"),
    ])
    def test_malformed_bookings(self, tmp_path, booking, match):
        p = _write(tmp_path, _SPONSOR + f"""
    bookings:
      - {booking}
""")
        with pytest.raises(S.SponsorConfigError, match=match):
            S.load_config(p)

    @pytest.mark.parametrize("field,value,match", [
        ("kind", "advertorial", "kind"),
        ("url", "http://abc.example/", "https"),
    ])
    def test_malformed_sponsors(self, tmp_path, field, value, match):
        body = _SPONSOR.replace(
            f"{field}: " + ("sponsor" if field == "kind" else "https://abc.example/"),
            f"{field}: {value}")
        p = _write(tmp_path, body + "\n    bookings: []\n")
        with pytest.raises(S.SponsorConfigError, match=match):
            S.load_config(p)

    def test_studio_prefix_refused_as_sponsor_id(self, tmp_path):
        p = _write(tmp_path, _SPONSOR.replace("abc:", "sp:") + "\n    bookings: []\n")
        with pytest.raises(S.SponsorConfigError, match="studio"):
            S.load_config(p)

    def test_a_refused_config_places_nothing_and_never_raises(self, tmp_path, monkeypatch):
        p = _write(tmp_path, _SPONSOR + """
    bookings:
      - {sponsor: abc, show: age_of_ai, from: "2027-01-01", surfaces: [podcast]}
""")
        monkeypatch.setattr(S, "CONFIG_PATH", p)
        S._config.cache_clear()
        try:
            assert S.description_line("mag7", 1, surface="podcast", on=IN) == ""
        finally:
            S._config.cache_clear()


# --------------------------------------------------------------------------
# 5. Dates, one per surface, alongside the sister brand
# --------------------------------------------------------------------------

class TestDatesAndOrder:
    def test_only_inside_the_booking(self, booked):
        assert S.description_line("tesla", 1, surface="podcast", on=BEFORE) == ""
        assert S.description_line("tesla", 1, surface="podcast", on=IN)
        assert S.description_line("tesla", 1, surface="podcast",
                                  on=dt.date(2027, 2, 4))  # until is inclusive
        assert S.description_line("tesla", 1, surface="podcast", on=AFTER) == ""

    def test_blog_panel_needs_the_episode_date(self, booked):
        assert S.blog_panel("tesla", 1, on=None) == {}
        assert S.blog_panel("tesla", 1, on=BEFORE) == {}
        assert S.blog_panel("tesla", 1, on="2027-01-10")["href"]

    def test_first_live_booking_wins_then_the_next_takes_over(self, booked):
        during = S.description_line("mag7", 1, surface="podcast", on=IN)
        after = S.description_line("mag7", 1, surface="podcast", on=AFTER)
        assert "Example News" in during and "Example Broker" not in during
        assert "Example Broker" in after

    def test_surface_not_booked_gets_nothing(self, booked):
        assert S.description_line("modern_investing", 1, surface="youtube", on=IN) == ""
        assert S.spoken_read("modern_investing", 1, on=IN) == ""

    def test_disabled_sponsor_pauses_every_booking(self, booked):
        booked.write_text(BOOKED.replace("enabled: true", "enabled: false"),
                          encoding="utf-8")
        S._config.cache_clear()
        assert S.description_line("tesla", 1, surface="podcast", on=IN) == ""
        assert S.spoken_read("tesla", 1, on=IN) == ""

    def test_sister_brand_line_still_ships_beside_a_sponsor(self, booked):
        day = dt.date(2027, 1, 10)
        assert S.description_line("mag7", 1, surface="podcast", on=day)
        assert SB.description_line("mag7", 1, surface="podcast", on=day)


class TestWiring:
    def test_youtube_description_carries_the_line_before_the_disclosure(self, booked):
        from engine.config import load_config
        from engine.video_metadata import build_long_form_metadata

        cfg = load_config(ROOT / "shows" / "tesla.yaml")

        def _desc(day: str) -> str:
            return build_long_form_metadata(
                cfg, episode_num=700, today_str=day, hook="A hook.",
                digest_text="### Top\n\nBody.\n", audio_url="")["description"]

        assert "examplenews_x_nerra" not in _desc("January 4, 2027")
        new = _desc("January 10, 2027")
        assert "utm_campaign=examplenews_x_nerra" in new
        assert "examplenews_x_nerra" not in new.rstrip().split("\n\n")[-1]

    def test_blog_module_reads_the_episode_date(self, booked):
        from engine.blog import _sponsor_panel

        assert _sponsor_panel("tesla", 1, {"date_obj": dt.datetime(2027, 1, 4)}) == {}
        assert _sponsor_panel("tesla", 1, {"date_obj": dt.datetime(2027, 1, 10)})["href"]

    def test_run_show_places_notes_line_and_read_before_the_disclosure(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        # Show notes: sponsor line before the sister-brand line.
        assert src.index("from engine.sponsors import description_line") < \
            src.index("from engine.sister_brands import description_line as _brand_line")
        # Spoken: the read is appended before the AI disclosure.
        read_at = src.index("from engine.sponsors import spoken_read as _sponsor_read\n")
        disclosure_at = src.index("_disclosure = _spoken_disclosure(config, args.show)")
        assert read_at < disclosure_at
