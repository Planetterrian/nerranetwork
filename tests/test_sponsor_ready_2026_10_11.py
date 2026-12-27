"""Guards for the Oct 11 2026 sponsor-readiness pass.

The network promised "ad-free" / "no ads" on every surface while the
operator moved to sponsorship. The promise is gone, the sponsor policy has
ONE owner (``engine.brand``), ``sponsor.html`` renders measured numbers, and
the same pass made signups measurable, grounded the narrative queues in
sources, enforced the FR dub gate, backfilled Age of AI videos and fixed
Prediction Markets' Friday Week's Board.
"""

from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_AD_FREE_RE = re.compile(
    r"\bad[- ]free\b|\bno ads\b|\bzero ads\b|\bwithout ads\b|\bnever (?:any )?ads\b"
    # Oct 28 2026: the Personal page's stat strip read "0 / ads, ever".
    r"|\bads,?\s+ever\b"
    r"|без\s+рекламы",
    re.IGNORECASE)
# An outside site's own description (generate_html's health resource list)
# is not a claim about this network.
_ALLOWED = ("Examine.com",)


def _source_files():
    yield from (ROOT / "templates").glob("*.j2")
    yield from (p for p in (ROOT / "engine").glob("*.py") if p.name != "brand.py")
    yield from (ROOT / "shows" / "prompts").rglob("*.txt")
    yield from (ROOT / "shows" / "hooks").glob("*.py")
    yield ROOT / "generate_html.py"
    yield ROOT / "assets" / "js" / "footer-subscribe.js"
    # Oct 18 2026: the places the claim survived the Oct 11 pass. The
    # approved search copy is read at runtime (generate_html.SEO_PAGE_COPY)
    # and put "Ad-Free" in the homepage <title>; the brand-refresh build
    # drew it into the YouTube banner and the old share image.
    yield ROOT / "docs" / "seo-titles-final.md"
    yield from (ROOT / "shows").glob("*.yaml")
    yield from (ROOT / "workers").glob("*/src/*.ts")
    yield ROOT / "scripts" / "build_share_cards.py"
    yield ROOT / "brand-refresh-2026" / "build_assets.py"
    yield from (ROOT / "brand-refresh-2026" / "assets").glob("*.svg")
    # Nov 3 2026: the channel copy the operator pastes into YouTube Studio
    # and the banner builder (the live banner read "100% AD-FREE" for weeks
    # after the ban because its text lived in a script nobody re-ran).
    yield ROOT / "docs" / "youtube_channel_copy.md"
    yield ROOT / "scripts" / "build_youtube_banners.py"


# Nov 3 2026: what a channel surface must never carry, beside "ad-free" — the
# retired TTS vendor the @NerraRU About still named, the ZH track (off since
# Oct 9) and any language count, a typed show count (the site computes it),
# a phone call, a model identifier.
_CHANNEL_COPY_BANNED_RE = re.compile(
    r"elevenlabs"
    r"|\bZH\b"
    r"|\b(?:\d+|four|четыр\w*|quatre)\s+(?:languages?|язык\w*|langues?)\b"
    r"|\b\d+\+?\s+(?:free\s+)?(?:shows?|podcasts?|émissions?|шоу|подкаст\w*)\b"
    r"|\bphones?\b|\btéléphon\w*|\bтелефон\w*"
    r"|\bgrok-\d",
    re.IGNORECASE)


def _channel_copy_surfaces():
    yield ROOT / "docs" / "youtube_channel_copy.md"
    for name in ("nerra-youtube-banner.svg", "nerra-youtube-banner-ru.svg",
                 "nerra-youtube-banner-fr.svg"):
        yield ROOT / "brand-refresh-2026" / "assets" / name


class TestYouTubeChannelCopy:
    """The copy a viewer sees before any video is written from engine.brand."""

    def test_surfaces_exist(self):
        for path in _channel_copy_surfaces():
            assert path.is_file(), path

    def test_no_channel_surface_carries_the_retired_claims(self):
        hits = []
        for path in _channel_copy_surfaces():
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if _CHANNEL_COPY_BANNED_RE.search(line) or _AD_FREE_RE.search(line):
                    hits.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()[:100]}")
        assert not hits, "a channel surface carries a retired claim:\n" + "\n".join(hits)

    def test_the_vocabulary_catches_each_shape(self):
        for bad in ("Daily ad-free shows", "voiced with ElevenLabs", "EN · FR · RU · ZH",
                    "4 languages", "four languages", "на 4 языках", "16 shows",
                    "26 free shows", "Mira phones guests", "grok-4.3"):
            assert _CHANNEL_COPY_BANNED_RE.search(bad) or _AD_FREE_RE.search(bad), bad
        for good in ("STARSHIP · TESLA · ASTRONOMIE", "nerranetwork.com/fr/",
                     "the full episodes and the Shorts", "EN FRANÇAIS"):
            assert not (_CHANNEL_COPY_BANNED_RE.search(good) or _AD_FREE_RE.search(good)), good

    def test_the_doc_carries_the_brand_strings_verbatim(self):
        from engine import brand
        doc = (ROOT / "docs" / "youtube_channel_copy.md").read_text(encoding="utf-8")
        for channel in ("en", "ru", "fr"):
            tagline, strap = brand.youtube_banner_lines(channel)
            assert tagline in doc, (channel, tagline)
            assert strap in doc, (channel, strap)
        assert brand.network_promise_visitor() in doc
        assert "Nerra Network" in doc


class TestNoAdFreePromise:
    def test_no_surface_promises_no_ads(self):
        hits = []
        for path in _source_files():
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if _AD_FREE_RE.search(line) and not any(a in line for a in _ALLOWED):
                    hits.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()[:100]}")
        assert not hits, "ad-free promise still on a surface:\n" + "\n".join(hits)


class TestPublishedArticlesDoNotPromiseNoAds:
    """Oct 18 2026: ads are coming; ad-free is reserved for subscribers and
    paid content. The September debut episodes' ARTICLES had written the
    network as "an independent, ad-free network" — the written page is
    corrected; the transcripts stay the record of what the audio said."""

    _SELF_CLAIM = re.compile(
        r"Nerra Network[^.\n]{0,80}\b(?:ad[- ]free|no ads)\b", re.IGNORECASE)

    def test_no_article_calls_the_network_ad_free(self):
        hits = []
        for path in (ROOT / "digests").rglob("*"):
            if path.suffix not in (".md", ".json") or "_transcript" in path.name:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if self._SELF_CLAIM.search(text):
                hits.append(str(path.relative_to(ROOT)))
        assert not hits, "an article still calls the network ad-free:\n" + "\n".join(hits)


class TestSponsorPolicyHasOneOwner:
    def test_policy_shape(self):
        from engine import brand
        policy = brand.sponsor_policy()
        assert policy["summary"] == brand.SPONSOR_POLICY_SUMMARY
        assert policy["email"] == brand.CONTACT_EMAIL
        assert len(policy["rules"]) >= 4
        text = " ".join(r["title"] + " " + r["body"] for r in policy["rules"]).lower()
        assert "labelled" in text and "free" in text

    def test_templates_render_the_policy_never_type_it(self):
        from engine import brand
        for path in (ROOT / "templates").glob("*.j2"):
            body = path.read_text(encoding="utf-8")
            assert brand.SPONSOR_POLICY_SUMMARY not in body, path.name
            for title, _b in brand.SPONSOR_POLICY_RULES:
                assert title not in body, f"{path.name} types rule {title!r}"


class TestSponsorPage:
    def test_renders_numbers_rules_and_contact(self, tmp_path):
        import generate_html
        from engine import brand
        generate_html.generate_sponsor_page(output_dir=tmp_path)
        html = (tmp_path / "sponsor.html").read_text(encoding="utf-8")
        assert "The audience, measured" in html
        for title, _b in brand.SPONSOR_POLICY_RULES:
            assert title in html
        assert f"mailto:{brand.SPONSOR_EMAIL}" in html
        assert "editorial.html#sponsors" in html

    def test_unmeasured_is_a_dash_never_zero(self, tmp_path, monkeypatch):
        import json
        import generate_html
        api = tmp_path / "api"
        api.mkdir()
        (api / "audience_headline.json").write_text(json.dumps({
            "as_of": "2026-10-11",
            "network": {"downloads_30d": None, "downloads_7d": 120},
        }))
        monkeypatch.setattr(generate_html, "ROOT", tmp_path)
        aud = generate_html._sponsor_audience()
        assert aud["downloads_30d"] == "—"
        assert aud["downloads_7d"] == "120"

    def test_sitemap_footer_and_static_pages_carry_it(self):
        src = (ROOT / "generate_html.py").read_text(encoding="utf-8")
        assert '"sponsor.html"' in src
        assert "generate_sponsor_page(" in src.split("def generate_static_pages", 1)[1]
        base = (ROOT / "templates" / "base.html.j2").read_text(encoding="utf-8")
        assert "sponsor.html" in base

    def test_editorial_page_carries_the_rules(self):
        body = (ROOT / "templates" / "editorial.html.j2").read_text(encoding="utf-8")
        assert 'id="sponsors"' in body and "sponsor_policy.rules" in body


class TestSignupMeasurement:
    def test_footer_form_fires_the_conversion(self):
        js = (ROOT / "assets" / "js" / "footer-subscribe.js").read_text(encoding="utf-8")
        assert "fireGa('newsletter_signup'" in js
        assert "transport_type: 'beacon'" in js

    def test_fetcher_reads_every_conversion_event(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import fetch_ga4_stats
        assert "newsletter_signup" in fetch_ga4_stats.CONVERSION_EVENTS
        assert "gallery_subscribe" in fetch_ga4_stats.CONVERSION_EVENTS
        assert "select_personal_upsell" not in fetch_ga4_stats.CONVERSION_EVENTS


class TestRestockGrounding:
    def _load(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import restock_topic_queues
        return restock_topic_queues

    def test_keeps_only_sourced_candidates(self):
        mod = self._load()
        results = {
            "A": [{"url": "https://a.org/1"}, {"url": "https://b.org/2"}],
            "B": [{"url": "https://x.com/someone/status/1"}, {"url": "https://c.org/3"}],
            "C": RuntimeError("search down"),
        }

        def research(title, brief, max_results=6):
            r = results[title]
            if isinstance(r, Exception):
                raise r
            return r

        entries = [{"title": t, "brief": "b"} for t in ("A", "B", "C")]
        kept = mod.ground_candidates(entries, 3, research=research)
        assert [e["title"] for e in kept] == ["A"]
        assert kept[0]["sources"] == ["https://a.org/1", "https://b.org/2"]

    def test_stops_at_needed(self):
        mod = self._load()
        entries = [{"title": str(i), "brief": "b"} for i in range(5)]
        kept = mod.ground_candidates(
            entries, 2, research=lambda *a, **k: [{"url": "https://a.org"}, {"url": "https://b.org"}])
        assert len(kept) == 2


class TestQueueSourceAudit:
    @pytest.mark.parametrize("name", ["unintended_consequences", "first_principles"])
    def test_audited_entries_carry_their_sources(self, name):
        data = yaml.safe_load((ROOT / "shows" / "topic_queues" / f"{name}.yaml").read_text())
        topics = data["queue"] if isinstance(data, dict) else data
        audited = [t for t in topics if t.get("source_audit")]
        assert audited, f"{name}: no audited entries"
        for t in audited:
            assert t["source_audit"] in ("keep", "fix"), t["id"]
            assert t.get("sources"), t["id"]
            if t["source_audit"] == "fix":
                # A dated note, the Oct 11 shape — later audits carry their
                # own date (the first was 2026-10-11; Oct 18 added one).
                assert re.search(r"SOURCE AUDIT \(\d{4}-\d{2}-\d{2}\)", t["brief"]), t["id"]

    def test_restock_prompts_ban_unsourced_figures(self):
        for name in ("unintended_consequences_restock.txt", "first_principles_restock.txt"):
            body = (ROOT / "shows" / "prompts" / name).read_text(encoding="utf-8").lower()
            assert "never invent" in body


class TestDubGateEnforce:
    def test_only_calibrated_languages_enforce(self):
        from engine.spoken_text_gate import CALIBRATED_LANGUAGES, resolve_gate_mode
        assert "fr" in CALIBRATED_LANGUAGES
        assert "ru" not in CALIBRATED_LANGUAGES
        assert resolve_gate_mode("enforce", "fr") == "enforce"
        assert resolve_gate_mode("enforce", "ru") == "shadow"


class TestAgeOfAiVideoBackfill:
    def test_plan_skips_recorded_episodes(self, tmp_path, monkeypatch):
        # The voices pipeline has a module called "shows", like the repo's own
        # shows/ folder. Import it on its own and put things back afterwards,
        # or whichever test in this process asks first decides for the others.
        import json
        theirs = {k: m for k, m in sys.modules.items() if k == "shows" or k.startswith("shows.")}
        for k in theirs:
            monkeypatch.delitem(sys.modules, k)
        monkeypatch.syspath_prepend(str(ROOT / "pipelines" / "voices"))
        import backfill_videos as bv
        if "shows" not in theirs:
            monkeypatch.delitem(sys.modules, "shows")

        class Show:
            slug = "age_of_ai"
            name = "The Age of AI"
            audio_subdir = "digests/age_of_ai"
            summaries_path = tmp_path / "summaries.json"

        Show.summaries_path.write_text(json.dumps({"episodes": [
            {"episode": 1, "date": "2026-09-01", "guest": "A", "audio_url": "https://x/1.mp3"},
            {"episode": 2, "date": "2026-09-08", "guest": "B", "audio_url": "https://x/2.mp3"},
            {"episode": 3, "date": "2026-09-15", "guest": "C"},
        ]}))
        (tmp_path / "digests" / "age_of_ai").mkdir(parents=True)
        (tmp_path / "digests" / "age_of_ai" / "youtube_videos.json").write_text(
            json.dumps([{"episode": 1}]))
        monkeypatch.setattr(bv, "ROOT", tmp_path)
        rows = bv.plan(Show)
        assert [r["episode"] for r in rows] == [2]


class TestWeekBoard:
    """Prediction Markets' Friday Week's Board was empty on 10-02 and 10-09:
    the parser wanted ``Question: NN% implied probability`` and the Board is
    written as prose."""

    def test_prose_board_lines_parse(self):
        from engine.board_week import board_lines
        md = (
            "### The Board\n"
            "1. Which party wins the Senate: Democrats at a 62 percent implied "
            "probability, down 3 points; Kalshi; 1.6 million contracts.\n"
            "2. Will one party sweep both chambers? On Polymarket, a sweep was "
            "priced at 61 cents, a 61 percent implied probability.\n"
        )
        rows = board_lines(md)
        assert [(r["prob"], r["venue"]) for r in rows] == [(62.0, "Kalshi"), (61.0, "Polymarket")]

    @pytest.mark.parametrize("friday", ["2026-10-02", "2026-10-09"])
    def test_committed_fridays_have_a_board(self, friday):
        from engine.board_week import week_board_block
        out = week_board_block(ROOT / "digests" / "prediction_markets",
                               dt.date.fromisoformat(friday), [])
        # Oct 16 2026: a question read once is counted in one line, not
        # listed as a row (Ep024 spoke eighteen "one reading" lines running).
        import re
        once = re.search(r"do not list or price them\): (\d+)", out)
        tracked = out.split("Tracked this week:")[1].split("Read once")[0].count("\n- ")
        assert tracked + (int(once.group(1)) if once else 0) >= 4
