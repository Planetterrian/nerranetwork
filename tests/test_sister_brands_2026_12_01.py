"""Sister-brand cross-promotion (Dec 1 2026): engine.sister_brands.

The studio's other products (Super Pools, Lil Words ...) each keep their own
marketing; Nerra adds ONE labelled line per surface for the product that fits
a show's audience. These guards hold the four promises that make that safe:

1. **Attributable on the brand's side.** Every link is ``engine.funnel.
   cross_brand_link``, the studio's attribution convention v1:
   ``utm_campaign=<dest>_x_nerra``, medium by surface, ``utm_content=<show>``.
2. **Nothing published changes.** A line or panel exists only on episodes
   dated on or after the pairing's ``from`` date.
3. **Labelled, and honest.** Every line opens with the studio label; copy
   carries no wagering vocabulary.
4. **No audio change ships.** Every pairing's spoken read is off.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse


from engine import funnel as F
from engine import sister_brands as SB
from engine.brand import sister_brand_label

ROOT = Path(__file__).resolve().parents[1]
CFG = SB.load_config()
BEFORE = dt.date(2026, 12, 1)
AFTER = dt.date(2026, 12, 3)


def _query(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def _url_in(text: str) -> str:
    m = re.search(r"https://[^\s)]+", text)
    return m.group(0) if m else ""


# --------------------------------------------------------------------------
# The link contract
# --------------------------------------------------------------------------

class TestCrossBrandLink:
    """Convention v1 (planetterrian.com docs/attribution-convention.md)."""

    def test_shape_matches_the_convention_example(self):
        url = F.cross_brand_link("https://www.superpoolsai.com/", "superpools",
                                 medium="show_notes",
                                 placement="prediction_markets",
                                 push="nfl_playoffs")
        assert url == (
            "https://www.superpoolsai.com/?utm_source=nerra&utm_medium=show_notes"
            "&utm_campaign=sp_x_nerra_nfl_playoffs&utm_content=prediction_markets")

    def test_keys_match_convention_v1(self):
        assert F.CROSS_BRANDS == {
            "nerra": ("nerra", "nerra"), "lil_words": ("lw", "lilwords"),
            "avvizo": ("avz", "avvizo"), "bill_saved": ("bs", "billsaved"),
            "relationship_copilot": ("rc", "relcopilot"),
            "superpools": ("sp", "superpools"), "novelky": ("nov", "novelky"),
            "vleagues": ("vl", "vleagues"), "planetterrian": ("pv", "planetterrian"),
        }
        for prefix, source in F.CROSS_BRANDS.values():
            assert "_" not in prefix and "_" not in source

    def test_campaign_round_trips_for_every_brand_and_push(self):
        for brand, (prefix, _src) in F.CROSS_BRANDS.items():
            if brand == F.CROSS_SENDER:
                assert F.cross_campaign(brand) == ""
                continue
            for push in ("", "nfl_playoffs", "launch"):
                parsed = F.parse_cross_campaign(F.cross_campaign(brand, push))
                assert parsed == {"dest": prefix, "sender": "nerra", "push": push}

    def test_cross_campaign_is_never_a_network_campaign(self):
        # build_funnel.py must never read a brand's visit as a Nerra session.
        assert F.parse_campaign_id(F.cross_campaign("superpools")) is None
        assert F.parse_cross_campaign("nn-spacex-en-long-ep045") is None

    def test_values_never_carry_a_dash(self):
        url = F.cross_brand_link("https://x.example/", "lil_words",
                                 medium="video", placement="models-agents",
                                 push="back-to-school")
        q = _query(url)
        for key in ("utm_campaign", "utm_content"):
            assert re.fullmatch(r"[a-z0-9_]+", q[key]), q[key]

    def test_existing_query_is_kept(self):
        url = F.cross_brand_link("https://www.lilwords.com/play?lang=ru",
                                 "lil_words", medium="video",
                                 placement="finansy_prosto")
        q = _query(url)
        assert q["lang"] == "ru" and q["utm_campaign"] == "lw_x_nerra"

    def test_idempotent(self):
        once = F.cross_brand_link("https://x.example/", "superpools",
                                  medium="referral", placement="a")
        assert F.cross_brand_link(once, "superpools", medium="referral",
                                  placement="a") == once

    def test_unknown_brand_or_medium_means_no_link(self):
        assert F.cross_brand_link("https://x.example/", "nope",
                                  medium="video", placement="a") == ""
        assert F.cross_brand_link("https://x.example/", "superpools",
                                  medium="podcast", placement="a") == ""
        assert F.cross_brand_link("", "superpools", medium="video",
                                  placement="a") == ""

    def test_every_surface_maps_to_a_convention_medium(self):
        assert set(SB.SURFACE_MEDIUM) == set(SB.SURFACES)
        assert set(SB.SURFACE_MEDIUM.values()) <= F.CROSS_MEDIA


# --------------------------------------------------------------------------
# The configuration
# --------------------------------------------------------------------------

class TestConfig:
    def test_every_brand_is_a_convention_key(self):
        for b in CFG.brands.values():
            assert b.id in F.CROSS_BRANDS and b.id != F.CROSS_SENDER, b.id

    def test_every_enabled_brand_is_complete(self):
        live = [b for b in CFG.brands.values() if b.enabled]
        assert live, "no brand is enabled"
        for b in live:
            assert b.campaign, b.id
            assert b.url.startswith("https://"), b.id
            assert b.copy.get("en", {}).get("line"), b.id

    def test_every_paired_show_exists_and_is_never_excluded(self):
        for slug, pairings in CFG.shows.items():
            assert (ROOT / "shows" / f"{slug}.yaml").exists(), slug
            assert slug not in SB.EXCLUDED_SHOWS
            for p in pairings:
                assert p.surfaces, slug
                assert p.surfaces <= SB.SURFACES
                assert p.from_date and p.from_date != dt.date.max, slug

    def test_held_brands_stay_off(self):
        # Avvizo is in its early-access hold.
        for bid in ("avvizo",):
            if bid in CFG.brands:
                assert not CFG.brands[bid].enabled

    def test_copy_has_no_wagering_vocabulary(self):
        banned = re.compile(
            r"\b(odds|bet|bets|betting|wager\w*|gambl\w*|cash out|pay ?outs?|"
            r"ставк\w*|пари)\b", re.I)
        for b in CFG.brands.values():
            for lang, copy in b.copy.items():
                for key, text in copy.items():
                    assert not banned.search(text), (b.id, lang, key, text)

    def test_no_pairing_ships_a_spoken_read(self):
        # A spoken read changes the audio (landmine #17): it is switched on
        # per pairing after a rehearsal listen, never in the first PR.
        for pairings in list(CFG.shows.values()) + list(CFG.channels.values()):
            for p in pairings:
                assert p.spoken_every == 0, (p.show or p.channel, p.brand.id)


# --------------------------------------------------------------------------
# The surfaces
# --------------------------------------------------------------------------

class TestDescriptionLine:
    def test_nothing_before_the_start_date(self):
        assert SB.description_line("prediction_markets", 90,
                                   surface="podcast", on=BEFORE) == ""

    def test_markdown_line_for_the_feed(self):
        line = SB.description_line("prediction_markets", 90, surface="podcast",
                                   on=AFTER, markdown=True)
        assert line.startswith(f"🧩 {sister_brand_label('en')}: [Super Pools](")
        q = _query(_url_in(line))
        assert q == {"utm_source": "nerra", "utm_medium": "show_notes",
                     "utm_campaign": "sp_x_nerra_nfl_playoffs",
                     "utm_content": "prediction_markets"}
        assert "nfl-playoff-pools.html" in line

    def test_the_nfl_push_ends_and_the_standing_offer_takes_over(self):
        last = SB.description_line("prediction_markets", 120, surface="podcast",
                                   on=dt.date(2027, 2, 14))
        after = SB.description_line("prediction_markets", 121, surface="podcast",
                                    on=dt.date(2027, 2, 15))
        assert "sp_x_nerra_nfl_playoffs" in last
        assert "utm_campaign=sp_x_nerra&" in after and "NFL" not in after

    def test_plain_line_for_youtube_ends_on_the_url(self):
        line = SB.description_line("prediction_markets", 90, surface="youtube",
                                   on=AFTER)
        assert line.startswith("🧩 ") and "<" not in line and ">" not in line
        q = _query(line.rsplit(" ", 1)[1])
        assert q["utm_medium"] == "video"
        assert q["utm_content"] == "prediction_markets"

    def test_russian_show_gets_russian_copy(self):
        line = SB.description_line("finansy_prosto", 40, surface="podcast",
                                   on=AFTER, language="ru", markdown=True)
        assert line.startswith(f"🧩 {sister_brand_label('ru')}:")
        assert "lang=ru&ui=ru" in line and "utm_campaign=lw_x_nerra" in line

    def test_unpaired_show_and_surface_get_nothing(self):
        assert SB.description_line("tesla", 700, surface="podcast", on=AFTER) == ""
        # privet_russian is not paired on YouTube.
        assert SB.description_line("privet_russian", 70, surface="youtube",
                                   on=AFTER) == ""

    def test_excluded_shows_get_nothing(self):
        for slug in SB.EXCLUDED_SHOWS:
            for surface in SB.SURFACES:
                assert SB.description_line(slug, 1, surface=surface, on=AFTER) == ""

    def test_ru_channel_pairing_covers_every_dubbed_show(self):
        line = SB.description_line("spacex", 120, surface="youtube_ru",
                                   on=AFTER, language="ru", channel="ru")
        q = _query(_url_in(line))
        assert q["utm_campaign"] == "lw_x_nerra"
        # The registry's placement for the dubbed channel is the channel.
        assert q["utm_medium"] == "video" and q["utm_content"] == "youtube_ru"


class TestBlogPanel:
    def test_no_panel_on_an_older_episode(self):
        assert SB.blog_panel("prediction_markets", 80, on=BEFORE) == {}

    def test_no_panel_without_a_date(self):
        # The nightly rebuild must never date a page by the build clock.
        assert SB.blog_panel("prediction_markets", 80, on=None) == {}

    def test_panel_on_a_new_episode(self):
        panel = SB.blog_panel("prediction_markets", 95, on="2026-12-04")
        assert panel["name"] == "Super Pools"
        q = _query(panel["href"])
        assert q["utm_medium"] == "referral" and q["utm_content"] == "prediction_markets"
        assert panel["heading"] == sister_brand_label("en", heading=True)

    def test_panel_carries_the_push_button(self):
        panel = SB.blog_panel("prediction_markets", 95, on="2026-12-04")
        assert panel["button"] == "Start an NFL playoff pool"
        assert panel["blurb"].startswith("Super Pools runs")

    def test_template_renders_the_panel_escaped(self):
        src = (ROOT / "templates" / "blog_post.html.j2").read_text(encoding="utf-8")
        block = src[src.index("{% if sister_brand"):]
        block = block[:block.index("{% endif %}")]
        for field in ("heading", "name", "blurb", "button", "href"):
            assert f"sister_brand.{field} | e" in block, field

    def test_blog_module_reads_the_episode_date(self):
        from engine.blog import _sister_brand_panel

        old = _sister_brand_panel("prediction_markets", 80,
                                  {"date_obj": dt.datetime(2026, 11, 20)})
        new = _sister_brand_panel("prediction_markets", 95,
                                  {"date_obj": dt.datetime(2026, 12, 4)})
        assert old == {} and new.get("href")


class TestSpokenRead:
    def test_off_for_every_shipped_pairing(self):
        for slug in list(CFG.shows):
            for ep in range(1, 15):
                assert SB.spoken_read(slug, ep, on=AFTER) == ""

    @staticmethod
    def _closing(monkeypatch, slug, episode, every):
        """The closing the runner builds, with *slug*'s pairings set to *every*."""
        import dataclasses
        import datetime
        from types import SimpleNamespace

        from engine import pipeline

        shows = {k: tuple(dataclasses.replace(p, spoken_every=every) if k == slug else p
                          for p in v) for k, v in CFG.shows.items()}
        monkeypatch.setattr(SB, "_config", lambda: dataclasses.replace(CFG, shows=shows))

        class _Day(datetime.date):
            @classmethod
            def today(cls):
                return cls(2027, 1, 11)

        monkeypatch.setattr(pipeline.datetime, "date", _Day)
        close = "Patrick: That's your news for today. A quick rating helps. I'm Patrick in Vancouver."
        cfg = SimpleNamespace(slug=slug, name=slug, narrative_mode=False, tts=None)
        out = pipeline.build_podcast_template_vars(
            cfg, episode_num=episode, today_str="January 11, 2027", effective_hook="h",
            extra_context={"closing_block": close})
        return out["closing_block"]

    def test_switched_on_it_takes_the_ask_s_place(self, monkeypatch):
        # Until Dec 26 the one-ask closing skipped the read, so the switch did
        # nothing on any English show.
        for slug in ("tesla", "spacex", "prediction_markets"):
            due = self._closing(monkeypatch, slug, 10, 2)
            assert due.count("From the studio behind Nerra") == 1, (slug, due)
            assert "playoff pool" in due and "rating" not in due, (slug, due)
            assert "nerranetwork.com" not in due, (slug, due)
            assert len(due.split()) <= 60, (slug, due)
            assert "From the studio" not in self._closing(monkeypatch, slug, 11, 2), slug

    def test_switched_off_the_closing_is_untouched(self, monkeypatch):
        from engine.closing_tail import one_ask_closing

        close = "Patrick: That's your news for today. A quick rating helps. I'm Patrick in Vancouver."
        for slug in ("tesla", "spacex", "prediction_markets"):
            assert self._closing(monkeypatch, slug, 10, 0) == \
                one_ask_closing(close, slug, dt.date(2027, 1, 11))

    def test_every_read_opens_on_the_label_the_daily_cuts_at(self):
        # Nerra Daily trims each show's outro at the words of its ask.
        from engine.daily_edition import _one_ask_patterns

        pats = _one_ask_patterns()
        reads = [b.copy["en"]["spoken"] for b in CFG.brands.values() if "en" in b.copy]
        reads += [p.copy["en"]["spoken"] for v in CFG.shows.values() for p in v
                  if p.copy.get("en", {}).get("spoken")]
        assert len(reads) > 3
        for read in reads:
            heard = " ".join(read.lower().replace(":", "").split())
            assert any(p.search(heard) for p in pats), read


class TestWiring:
    def test_youtube_long_form_carries_the_line_from_the_start_date(self):
        from engine.config import load_config
        from engine.video_metadata import build_long_form_metadata

        cfg = load_config(ROOT / "shows" / "prediction_markets.yaml")

        def _desc(day: str) -> str:
            return build_long_form_metadata(
                cfg, episode_num=95, today_str=day, hook="A hook.",
                digest_text="### Top\n\nBody.\n", audio_url="")["description"]

        assert "sp_x_nerra" not in _desc("November 30, 2026")
        new = _desc("December 4, 2026")
        assert "utm_campaign=sp_x_nerra" in new
        # The AI disclosure stays the last block.
        assert "sp_x_nerra" not in new.rstrip().split("\n\n")[-1]

    def test_ru_dub_long_carries_the_channel_line_shorts_do_not(self):
        from engine.config import load_config
        from engine.ru_dub import _ru_long_description

        cfg = load_config(ROOT / "shows" / "spacex.yaml")
        long_new = _ru_long_description(cfg, "Описание", episode_num=120,
                                         kind="long", on="2026-12-04")
        long_old = _ru_long_description(cfg, "Описание", episode_num=100,
                                        kind="long", on="2026-11-20")
        short = _ru_long_description(cfg, "Описание", episode_num=120,
                                     kind="short", on="2026-12-04")
        assert "lw_x_nerra" in long_new
        assert "lw_x_nerra" not in long_old and "lw_x_nerra" not in short
        # The Nerra link stays first and parseable.
        first = re.search(r"utm_campaign=([^&\s]+)", long_new).group(1)
        assert F.parse_campaign_id(first) is not None


def test_config_is_not_read_as_a_show():
    """Every show-YAML glob reads ``shows/*.yaml``; the brand config lives
    under ``shows/contracts/`` so no test or tool mistakes it for a show."""
    from engine import sister_brands

    assert sister_brands.CONFIG_PATH.exists()
    assert sister_brands.CONFIG_PATH.parent.name == "contracts"
    assert not list((ROOT / "shows").glob("*sister_brands*.yaml"))


class TestNovelkyWaitlistWave:
    """Dec 3 2026: the narrative shows carry Novelky's line (waitlist wave,
    then from Dec 15 the App Store, same campaign)."""

    def test_narrative_shows_link_novelky_from_dec_3(self):
        for slug in ("first_principles", "unintended_consequences"):
            assert SB.description_line(slug, 200, surface="podcast",
                                       on=dt.date(2026, 12, 2)) == ""
            line = SB.description_line(slug, 200, surface="podcast",
                                       on=AFTER, markdown=True)
            assert line.startswith(f"🧩 {sister_brand_label('en')}: [Novelky](")
            q = _query(_url_in(line))
            assert q == {"utm_source": "nerra", "utm_medium": "show_notes",
                         "utm_campaign": "nov_x_nerra_launch",
                         "utm_content": slug}
            assert urlparse(_url_in(line)).netloc == "novelky.com"

    def test_copy_promises_only_what_exists(self):
        # Dec 15 2026: the app is live (Dec 13). The line says so and promises
        # the free first preview the site promises; never audiobooks or
        # narration, and never the waitlist that no longer exists.
        copy = CFG.brands["novelky"].copy["en"]
        for text in copy.values():
            assert not re.search(r"audiobook|narrat|waitlist", text, re.I), text
        assert "App Store" in copy["blurb"] and copy["button"] == "Get the app"
