"""Dec 25 2026: no share price on the public site until a licensed source.

One switch decides it
(``engine.share_prices.PRICES_LICENSED``). These guards draw each surface
with the switch off (no price, no script that asks for one, and the page's
own numbers still there) and on (the price is back), so a licensed source is
a one-line change.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import newsroom as N  # noqa: E402
from engine import share_prices as SP  # noqa: E402

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 10, 17, 19, 0, tzinfo=UTC)

#: Anything that would fetch or draw a quote.
QUOTE_MARKUP = ("api/markets", "/api/tsla.json", "/api/spcx.json", "/api/tesla_dashboard.json",
                'id="stock-widget"', 'id="stock-price"', 'id="tslPrice"', 'id="tslArea"',
                'id="spxPx"', "data-live-markets", 'class="lt-quote is-', "loadStock()", "loadSpcx()")

TESLA_MD = """# Tesla Shorts Time
**REAL-TIME TSLA price:** $393.52 ▼ $0.50 (0.1%)

> **Two computers now watch each other.**

### Top 12 News Items
1. **Analyst lifts Tesla target to $475** — Example Wire
TSLA rose 4% after the report. Source: [example.com](https://example.com/a)
"""
MAG7_MD = """# MAG 7 Daily
### The Thread
Seven companies, one story.

### The Tape
December 24, 2026 session: GOOGL $292.91 (+1.2%) · TSLA $393.52 (-0.1%)
"""
MAG7_LINES_MD = """### The Tape
Alphabet (GOOGL): closed at $354.97 (+1.6%) on 2026-09-21
Tesla (TSLA): closed at $375.30 (+3%) on 2026-09-21

---
See you tomorrow.
"""
SPACEX_MD = """### Deep Dive
Why the tower waits.

### Market Watch
{watch}

That's SpaceX Daily for December 24.
"""
ALONE = SPACEX_MD.format(watch="SPCX is at $154.91, +3.0% versus the previous close.")
WITH_NEWS = SPACEX_MD.format(
    watch="SPCX is at $150.35, -1.1% vs the previous close. A member of Congress reported buying "
          "shares. Source: [example.com](https://example.com/b)")
NEWS_BELOW = SPACEX_MD.format(
    watch="SPCX closed at $132.01, down 4.9 percent from the prior session.\n\nSpaceX filed for a new "
          "pad. Source: [example.com](https://example.com/c)")
IN_WORDS = SPACEX_MD.format(
    watch="SPCX closed at one hundred fifty-eight dollars and ninety-six cents, up six point eight percent.")
NO_QUOTE = SPACEX_MD.format(watch="An analyst set a $220 target on SPCX. Source: [e.com](https://e.com/d)")
DIGESTS = {"tesla": TESLA_MD, "mag7": MAG7_MD, "mag7_lines": MAG7_LINES_MD, "alone": ALONE,
           "with_news": WITH_NEWS, "news_below": NEWS_BELOW, "in_words": IN_WORDS,
           "no_quote": NO_QUOTE, "empty": ""}


def test_the_switch_ships_off():
    """Flip it only with a licence for the data (engine/share_prices.py)."""
    assert SP.PRICES_LICENSED is False


class TestDigestText:
    def test_tesla_price_line_goes_and_the_news_stays(self):
        out = SP.strip_quote_displays(TESLA_MD)
        assert "REAL-TIME" not in out and "393.52" not in out
        # A story that reports a price is news, not a quote display.
        assert "Analyst lifts Tesla target to $475" in out and "TSLA rose 4%" in out

    def test_mag7_tape_goes_whole(self):
        out = SP.strip_quote_displays(MAG7_MD)
        assert "Tape" not in out and "GOOGL" not in out and "one story" in out
        out = SP.strip_quote_displays(MAG7_LINES_MD)
        assert "closed at" not in out and "See you tomorrow." in out

    def test_spacex_quote_goes_with_an_otherwise_empty_section(self):
        for md in (ALONE, IN_WORDS):
            out = SP.strip_quote_displays(md)
            assert "Market Watch" not in out and "SPCX" not in out
            assert "Why the tower waits." in out and "That's SpaceX Daily" in out

    def test_spacex_market_news_keeps_its_section(self):
        out = SP.strip_quote_displays(WITH_NEWS)
        assert "### Market Watch\nA member of Congress" in out and "150.35" not in out
        out = SP.strip_quote_displays(NEWS_BELOW)
        assert "### Market Watch" in out and "filed for a new pad" in out and "132.01" not in out
        assert SP.strip_quote_displays(NO_QUOTE) == NO_QUOTE

    def test_licensed_text_is_untouched(self, prices_licensed):
        for md in DIGESTS.values():
            assert SP.strip_quote_displays(md) == md

    @pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
    @pytest.mark.parametrize("licensed", [False, True])
    def test_the_page_script_does_the_same(self, licensed, monkeypatch):
        """The summaries page redraws its cards from the JSON in the browser."""
        from jinja2 import Environment, FileSystemLoader
        monkeypatch.setattr(SP, "PRICES_LICENSED", licensed)
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        fn = env.from_string('{% from "_macros.html.j2" import quote_filter_js %}'
                             '{{ quote_filter_js(on) }}').render(on=licensed)
        script = fn + ("\nconst d = " + json.dumps(DIGESTS) + ";"
                       "\nconsole.log(JSON.stringify(Object.fromEntries("
                       "Object.entries(d).map(([k, v]) => [k, withoutQuotes(v)]))));")
        got = json.loads(subprocess.run(["node", "-e", script], check=True, capture_output=True,
                                        text=True, encoding="utf-8").stdout)
        assert got == {k: SP.strip_quote_displays(v) for k, v in DIGESTS.items()}

    def test_the_summaries_script_uses_it(self):
        src = (ROOT / "templates" / "summaries_page.html.j2").read_text(encoding="utf-8")
        assert "withoutQuotes(s.content || s.summary || '')" in src
        assert "quote_filter_js(prices_licensed)" in src


class TestArticlesCardsAndEmails:
    def test_article_body(self):
        from engine.blog import clean_digest_for_blog
        assert "393.52" not in clean_digest_for_blog(TESLA_MD)
        assert "The Tape" not in clean_digest_for_blog(MAG7_MD)

    def test_article_body_licensed(self, prices_licensed):
        from engine.blog import clean_digest_for_blog
        assert "393.52" in clean_digest_for_blog(TESLA_MD)
        assert "The Tape" in clean_digest_for_blog(MAG7_MD)

    def _cards(self, tmp_path):
        from engine.summaries_ssr import summary_cards
        p = tmp_path / "summaries.json"
        p.write_text(json.dumps({"summaries": [
            {"date": "2026-12-25", "episode_num": 1, "episode_title": "T", "content": TESLA_MD}]}),
            encoding="utf-8")
        return summary_cards(p, "tesla")[0]["summary_html"]

    def test_summary_cards(self, tmp_path):
        assert "393.52" not in self._cards(tmp_path)

    def test_summary_cards_licensed(self, tmp_path, prices_licensed):
        assert "393.52" in self._cards(tmp_path)

    def test_email_body(self):
        from engine.newsletter_body import transform_email_body
        out = transform_email_body(TESLA_MD, slug="tesla")
        assert "TSLA today" not in out and "393.52" not in out
        assert "The Tape" not in transform_email_body(MAG7_MD, slug="mag7")

    def test_email_tiles_carry_other_numbers(self, tmp_path):
        from engine.newsletter_dashboard import build_dashboard_stats
        files = {"api/spcx.json": {"price": 160.95},
                 "api/spacex_launches.json": {"stats": {"launches_ytd": 70, "launches_last_30d": 9},
                                              "fleet": {"starlink_active": 10544}},
                 "api/tesla_dashboard.json": {"price": 406.43, "change_pct": 0.08},
                 "site/data/tesla_metrics.json": {
                     "deliveries_annual": [{"year": "2025", "vehicles": 1636129}],
                     "deliveries_quarterly": [{"quarter": "2026 Q3", "produced": 464391,
                                               "delivered": 486532, "energy_gwh": 13.7}]}}
        for rel, obj in files.items():
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text(json.dumps(obj), encoding="utf-8")
        assert build_dashboard_stats("spacex", tmp_path) == [
            {"value": "70", "label": "Launches this year"},
            {"value": "9", "label": "In the last 30 days"},
            {"value": "10,544", "label": "Active Starlink sats"}]
        assert build_dashboard_stats("tesla", tmp_path) == [
            {"value": "486,532", "label": "Q3 2026 deliveries"},
            {"value": "13.7 GWh", "label": "Q3 2026 energy storage"},
            {"value": "1.64M", "label": "2025 deliveries"}]


MAG7 = {"quotes": [{"ticker": "TSLA", "close": 354.72, "change_pct": -2.1, "bar_date": "2026-10-16"}]}
SPCX = {"price": 146.03, "prev_close": 148.21, "updated_at": "2026-10-17T09:19:19+00:00"}
LAUNCHES = {"updated_at": "2026-10-17T18:59:55+00:00",
            "next": {"mission": "Bandwagon 5", "rocket": "Falcon 9", "net": "2026-10-19T10:30:00Z"}}


def _strip_html() -> str:
    """The strip's own block of network_page.html.j2, from fixture files."""
    from jinja2 import Environment
    src = (ROOT / "templates" / "network_page.html.j2").read_text(encoding="utf-8")
    start = src.index("{%- set mk = markets -%}")
    block = src[start:src.index("</aside></div>", start)] + "</aside></div>{% endif %}"
    markets = N.market_strip(mag7=MAG7, spcx=SPCX, tsla=None, launches=LAUNCHES, now=NOW)
    return Environment().from_string(block).render(
        markets=markets, path_prefix="",
        live_ticker={"markets_api": N.LIVE_MARKETS_API, "quotes_every_s": 60})


class TestFrontPageStrip:
    def test_only_the_launch_is_left(self):
        html = _strip_html()
        assert "Bandwagon 5" in html and "Next SpaceX launch" in html
        assert not [m for m in QUOTE_MARKUP if m in html]
        assert "$" not in html and "Markets" not in html

    def test_no_launch_and_no_prices_is_no_strip(self):
        assert N.market_strip(mag7=MAG7, spcx=SPCX, tsla=SPCX, launches=None, now=NOW) == {
            "quotes": [], "groups": [], "launch": None}

    def test_licensed_prints_the_quotes(self, prices_licensed):
        html = _strip_html()
        assert "$354.72" in html and "$146.03" in html and "Bandwagon 5" in html
        assert f'data-live-markets="{N.LIVE_MARKETS_API}"' in html

    def test_the_ticker_script_asks_only_for_a_marked_strip(self):
        js = (ROOT / "assets" / "js" / "live-ticker.js").read_text(encoding="utf-8")
        assert "var aside = document.querySelector('[data-live-markets]');" in js
        assert "if (aside) liveQuotes(aside, new Tape(aside));" in js


def _render(name: str, **ctx) -> str:
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(str(ROOT / "templates")), autoescape=False)
    env.globals.update(prices_licensed=SP.prices_shown(), asset_v=lambda path: "0")
    src = (ROOT / "templates" / name).read_text(encoding="utf-8")
    # The page's own blocks, without the site chrome around them.
    body = "".join(re.findall(r"\{% block (?:title|content|scripts) %\}.*?\{% endblock %\}(?=\n|$)",
                              src, re.S))
    return env.from_string(body).render(path_prefix="", **ctx)


TESLA_CTX = dict(
    latest_quarter=None, recent_episodes=[], highlights=[], supercharger_connectors_annual=[],
    metrics_updated_at="2026-12-20", deliveries_quarterly=[],
    deliveries_annual=[{"year": "2025", "vehicles": 1636129}],
    energy_storage_annual_gwh=[{"year": "2025", "gwh": 46.7}])


class TestDashboards:
    def test_tesla_keeps_its_numbers_and_drops_the_price(self):
        html = _render("tesla_dashboard.html.j2", **TESLA_CTX)
        assert not [m for m in QUOTE_MARKUP if m in html]
        for gone in ("TSLA", "52-week", "Market cap", "financial advice", "Yahoo"):
            assert gone not in html, gone
        assert "1636k" in html and "46.7" in html and "animateBars('tslDeliveries')" in html

    def test_spacex_keeps_the_launches_and_drops_the_price(self):
        html = _render("spacex_dashboard.html.j2")
        assert not [m for m in QUOTE_MARKUP if m in html]
        assert "SPCX" not in html and "financial advice" not in html
        assert "Time since last launch" in html and "/api/spacex_launches.json" in html

    def test_the_hub_promises_neither(self):
        html = _render("data_hub.html.j2")
        assert not re.search(r"TSLA|SPCX|Yahoo|market prices", html)
        assert "Booster records" in html and "Quarterly P&amp;D" in html

    def test_licensed_brings_both_back(self, prices_licensed):
        tesla = _render("tesla_dashboard.html.j2", **TESLA_CTX)
        assert 'id="tslPrice"' in tesla and 'id="tslArea"' in tesla and "/api/tesla_dashboard.json" in tesla
        assert "Not financial advice" in tesla
        spacex = _render("spacex_dashboard.html.j2")
        assert 'id="spxPx"' in spacex and "loadSpcx();" in spacex and "/api/markets" in spacex
        assert "SPCX price" in _render("data_hub.html.j2")


class TestRenderedPages:
    """The real generators on the committed data (live_data)."""

    @pytest.mark.parametrize("slug", ["tesla", "spacex", "mag7"])
    def test_show_page(self, slug, tmp_path):
        import generate_html as G
        G.generate_show_page(slug, output_dir=tmp_path)
        html = next(tmp_path.glob("*.html")).read_text(encoding="utf-8")
        assert not [m for m in QUOTE_MARKUP if m in html]
        assert "REAL-TIME TSLA" not in html and "### The Tape" not in html

    def test_show_page_licensed(self, tmp_path, prices_licensed):
        import generate_html as G
        G.generate_show_page("tesla", output_dir=tmp_path)
        html = next(tmp_path.glob("*.html")).read_text(encoding="utf-8")
        assert 'id="stock-widget"' in html and "loadStock();" in html

    def test_front_page(self, tmp_path):
        import generate_html as G
        html = G.generate_network_page(output_dir=tmp_path).read_text(encoding="utf-8")
        assert not [m for m in QUOTE_MARKUP if m in html]
        assert "TSLA close" not in html and "TSLA last quote" not in html
