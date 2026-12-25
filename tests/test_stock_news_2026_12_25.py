"""Dec 25 2026: news about a member's stocks, in place of share prices.

Nerra holds no licence for prices, so the member's list drives the shows' own
stories, SEC filings and GDELT headlines (engine.stock_news). Nothing here
reaches the network.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import pytest

from engine import personal_edition as pe
from engine import personal_show as ps
from engine import stock_news as sn

ROOT = Path(__file__).resolve().parent.parent
TODAY = dt.date(2026, 12, 25)          # a Friday
NOW = dt.datetime(2026, 12, 25, 10, tzinfo=dt.timezone.utc)


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _item(title, kind="news", date="2026-12-25", source="Reuters", url=None, **more):
    return {"title": title, "kind": kind, "date": date, "source": source,
            "url": url or f"https://example.com/{abs(hash(title))}", **more}


def _record(sym, items, checked="2026-12-25T10:00:00Z", **more):
    return {"symbol": sym, "name": sn.company_for(sym).name, "known": True, "items": items,
            "files_with_sec": True,
            "checked": {k: checked for k in ("nerra", "filings", "news")}, **more}


class Reply:
    def __init__(self, payload, status=200):
        self.status_code, self.text, self._p = status, json.dumps(payload), payload

    def json(self):
        return self._p


class Web:
    """Answers as the SEC and GDELT do, and counts what was asked."""

    def __init__(self, articles=(), filings=None, gdelt_status=200, sec_status=200):
        self.asked, self.headers = [], []
        self.articles, self.filings = list(articles), filings or {}
        self.gdelt_status, self.sec_status = gdelt_status, sec_status

    def get(self, url, params=None, timeout=None, headers=None):
        self.asked.append(url)
        self.headers.append(headers or {})
        if url.startswith("https://data.sec.gov/"):
            return Reply({"filings": {"recent": self.filings}}, self.sec_status)
        assert url == sn.GDELT_API
        return Reply({"articles": self.articles}, self.gdelt_status)


def _article(title, domain="reuters.com", day="20261224"):
    return {"title": title, "url": f"https://www.{domain}/{abs(hash(title + domain))}",
            "seendate": f"{day}T101500Z", "language": "English"}


def _refresh(symbols, web, store, tmp_path, now=NOW):
    return sn.refresh(symbols, root=tmp_path, today=now.date(), http=web, load=store.get,
                      save=store.__setitem__, now=now, sleep=lambda s: None)


class TestWhichCompany:
    @pytest.mark.parametrize("sym,name", [
        ("TSLA", "Tesla"), ("SPCX", "SpaceX"), ("SHOP", "Shopify"), ("SHOP.TO", "Shopify"),
        ("BRK.B", "Berkshire Hathaway"), ("BTC-USD", "Bitcoin"), ("AC.TO", "Air Canada")])
    def test_names(self, sym, name):
        assert sn.company_for(sym).name == name

    def test_a_foreign_listing_is_never_guessed(self):
        assert sn.company_for("T.TO").name == "Telus" and sn.company_for("T").name == "AT&T"
        assert sn.company_for("GOLD.L") is None and sn.company_for("ZZZZZZ") is None

    def test_registrant_names_are_spoken_plainly(self):
        assert sn.tidy_name("ENBRIDGE INC") == "Enbridge"
        assert sn.tidy_name("ROYAL BANK OF CANADA") == "Royal Bank of Canada"
        assert sn.tidy_name("VERTEX PHARMACEUTICALS INC / MA") == "Vertex Pharmaceuticals"

    def test_plain_words_need_a_business_word(self):
        target, apple = sn.company_for("TGT"), sn.company_for("AAPL")
        assert not sn.names_company("New Rules Target Drone Exports", target)
        assert sn.names_company("Target names a new CEO", target)
        assert sn.names_company("Apple TV drops eight shows", apple)
        assert not sn.names_company("The best Apple pie in Vermont", apple, strict=True)
        assert not sn.names_company("Advanced packaging grows", sn.company_for("AMD"))


class TestNoPricesNoAdvice:
    @pytest.mark.parametrize("title", [
        "Tesla shares fall after delivery report", "Nvidia stock jumps 4% on earnings",
        "Analyst raises Shopify price target to $180", "3 stocks to buy before January",
        "Palantir Trading 1,679% Higher Than IPO Price", "Apple upgraded to outperform",
        "Vanguard sells 12,000 shares of Enbridge stock", "Enbridge yield reaches nearly 6 percent"])
    def test_left_out(self, title):
        assert sn.is_price_story(title)

    @pytest.mark.parametrize("title", [
        "Amsterdam court halts Meta AI glasses sales over covert recording",
        "Shopify opens a warehouse in Ohio", "FTC asks judge to reject Amazon defense"])
    def test_news_stays(self, title):
        assert not sn.is_price_story(title)

    def test_no_price_source_is_left_in_the_personal_edition(self):
        for rel in ("engine/personal_edition.py", "engine/stock_news.py",
                    "scripts/build_personal_feeds.py", "scripts/build_personal_sample.py"):
            src = _read(rel)
            assert "api/markets" not in src and "yfinance" not in src, rel
        for path in (ROOT / "workers/gallery/src").glob("*.ts"):
            assert "finance.yahoo.com" not in path.read_text(encoding="utf-8"), path.name


class TestOwnShows:
    @pytest.mark.parametrize("line,want", [
        ("**Apple TV drops eight shows: MacRumors**", ("Apple TV drops eight shows", "MacRumors")),
        ("3. **Cybercab gets a range** — Tesla North", ("Cybercab gets a range", "Tesla North")),
        ("**China \'destroyed\' servers: a long look at who sold them on**",
         ("China \'destroyed\' servers: a long look at who sold them on", ""))])
    def test_headline_shapes(self, line, want):
        assert sn.split_headline(line) == want

    def test_only_public_posts_in_english_and_two_per_episode(self, tmp_path):
        for slug, lang in (("alpha", "en"), ("beta", "ru")):
            (tmp_path / "shows").mkdir(exist_ok=True)
            (tmp_path / "shows" / f"{slug}.yaml").write_text(
                f"name: {slug.title()} Daily\nslug: {slug}\nlanguage: {lang}\n")
            (tmp_path / "digests" / slug).mkdir(parents=True)
            (tmp_path / "blog" / slug).mkdir(parents=True)
            for ep in (1, 2):
                (tmp_path / "digests" / slug / f"X_Ep00{ep}_2026122{ep}.md").write_text(
                    "### Top News\n" + "\n\n".join(
                        f"**Shopify opens office number {n}{ep}: Reuters**\nText." for n in range(4)))
            (tmp_path / "blog" / slug / "ep001.html").write_text("x")
        own = sn.own_stories(sn.company_for("SHOP"), sn.network_stories(tmp_path, TODAY))
        assert [i["show"] for i in own] == ["Alpha Daily"] * 2      # ep 2 has no public post
        assert own[0]["url"] == "https://nerranetwork.com/blog/alpha/ep001.html"

    def test_every_show_folder_is_found(self):
        shows = sn._shows(ROOT)
        assert shows["tesla"][1] == "digests/tesla_shorts_time"
        for slug, (_name, folder) in shows.items():
            assert (ROOT / folder).is_dir(), slug


class TestFilings:
    PAYLOAD = {"filings": {"recent": {
        "filingDate": ["2026-12-20", "2026-12-18", "2026-12-15", "2026-12-10", "2026-01-02"],
        "form": ["4", "8-K", "8-K", "10-Q", "10-K"],
        "items": ["", "7.01,9.01", "5.02,9.01", "", ""],
        "accessionNumber": ["0001-26-1", "0001-26-2", "0001-26-3", "0001-26-4", "0001-26-5"],
        "primaryDocument": ["a.xml", "b.htm", "c.htm", "d.htm", "e.htm"]}}}

    def test_only_telling_forms_in_plain_words(self):
        got = sn.filings_from(sn.company_for("SHOP"), self.PAYLOAD, TODAY)
        assert [i["title"] for i in got] == [
            "Shopify reported a change among its directors or senior executives",
            "Shopify filed its quarterly report"]
        assert got[0]["url"] == "https://www.sec.gov/Archives/edgar/data/1594805/0001263/c.htm"

    def test_the_sec_is_told_who_asks(self, tmp_path):
        web = Web()
        _refresh(["SHOP"], web, {}, tmp_path)
        assert "@nerranetwork.com" in web.headers[0]["User-Agent"]


class TestWiderNews:
    def test_named_in_the_headline_one_per_site_and_never_a_trade_note(self):
        got = sn.articles_from(sn.company_for("SHOP"), {"articles": [
            _article("Shopify opens a warehouse in Ohio"),
            _article("Shopify signs a second warehouse lease"),        # same site, same day
            _article("Retailers brace for a slow January", "cnbc.com"),
            _article("Shopify Inc. shares sold by Vanguard", "cnbc.com"),
            _article("Shopify launches a checkout for schools", "marketbeat.com"),
            {**_article("Shopify ouvre un entrepôt en Ohio", "lapresse.ca"), "language": "French"},
        ]}, TODAY)
        assert [(i["title"], i["source"]) for i in got] == [
            ("Shopify opens a warehouse in Ohio", "Reuters")]

    def test_markup_in_a_headline_is_removed(self):
        assert sn.clean_title("Shopify <script>x</script> opens  [an] *office*") == \
            "Shopify x opens an office"

    def test_it_spaces_requests_and_stops_after_two_refusals(self, tmp_path):
        waits, web = [], Web(gdelt_status=429)
        sn.refresh(["SHOP", "NVDA", "AAPL", "MSFT"], root=tmp_path, today=TODAY, http=web,
                   load=lambda k: None, save=lambda k, r: None, now=NOW, sleep=waits.append)
        assert web.asked.count(sn.GDELT_API) == 2
        assert sn.GDELT_SPACING_S in waits and sn.GDELT_SPACING_S >= 5


class TestTheStore:
    def test_news_builds_up_and_old_items_leave(self, tmp_path):
        store = {}
        _refresh(["SHOP"], Web([_article("Shopify opens a warehouse in Ohio")]), store, tmp_path)
        later = NOW + dt.timedelta(days=3)
        rec = _refresh(["SHOP"], Web([_article("Shopify hires a new finance chief", day="20261227")]),
                       store, tmp_path, later)["SHOP"]
        assert [i["title"] for i in rec["items"]] == [
            "Shopify hires a new finance chief", "Shopify opens a warehouse in Ohio"]
        much_later = NOW + dt.timedelta(days=60)
        assert _refresh(["SHOP"], Web(), store, tmp_path, much_later)["SHOP"]["items"] == []

    def test_a_rebuild_an_hour_later_asks_nothing(self, tmp_path):
        store = {}
        _refresh(["SHOP"], Web(), store, tmp_path)
        web = Web()
        _refresh(["SHOP"], web, store, tmp_path, NOW + dt.timedelta(hours=1))
        assert web.asked == []

    def test_a_source_that_failed_is_not_marked_as_checked(self, tmp_path):
        rec = _refresh(["SHOP"], Web(gdelt_status=500, sec_status=403), {}, tmp_path)["SHOP"]
        assert set(rec["checked"]) == {"nerra"} and not sn.fully_checked(rec, TODAY)

    def test_unknown_company_is_said_to_be_unknown(self, tmp_path):
        web, store = Web(), {}
        assert _refresh(["ZZZZZZ"], web, store, tmp_path)["ZZZZZZ"]["known"] is False
        assert web.asked == [] and store[sn.store_key("ZZZZZZ")]["known"] is False


class TestCadence:
    @pytest.mark.parametrize("cadence,day,last,due", [
        ("daily", "2026-12-25", "2026-12-24", True),
        ("weekly", "2026-12-28", "2026-12-21", True),       # Monday
        ("weekly", "2026-12-25", "2026-12-21", False),
        ("weekly", "2026-12-29", "2026-12-21", True),       # Monday had no edition
        ("monthly", "2027-01-01", "2026-12-01", True),
        ("monthly", "2026-12-25", "2026-12-01", False),
        ("monthly", "2026-12-25", "", True)])               # never heard one
    def test_due(self, cadence, day, last, due):
        assert sn.is_due(cadence, dt.date.fromisoformat(day), last) is due

    def test_the_spec_takes_only_known_choices(self):
        base = {"token": "a" * 32, "shows": ["spacex", "tesla"]}
        assert pe.validate_spec(base).stock_news == "daily"
        assert pe.validate_spec({**base, "stock_news": "weekly"}).stock_news == "weekly"
        assert pe.validate_spec({**base, "stock_news": "hourly"}).stock_news == "daily"


class TestWhatMiraSays:
    def test_sources_are_named_and_one_story_a_day(self):
        text, used = sn.spoken_segment(["SHOP", "NVDA"], {
            "SHOP": _record("SHOP", [_item("Shopify opens a warehouse in Ohio"),
                                     _item("Shopify hires a new finance chief", source="CNBC")]),
            "NVDA": _record("NVDA", [_item("Nvidia filed its quarterly report", "filing", "2026-12-24")]),
        }, "daily", TODAY)
        assert text == ("Your stocks. On Shopify, from Reuters: Shopify opens a warehouse in Ohio. "
                        "Nvidia filed its quarterly report with the SEC on December 24.")
        assert len(used) == 2

    def test_a_story_from_a_show_in_the_edition_is_left_for_the_show(self):
        rec = _record("NVDA", [_item("Nvidia ships racks", "nerra", show="AI Chips", slug="ai_chips")])
        text, used = sn.spoken_segment(["NVDA"], {"NVDA": rec}, "daily", TODAY,
                                       shows_today=[("ai_chips", "AI Chips", "Nvidia ships racks.")])
        assert text == "Your stocks. Nvidia comes up in today's AI Chips." and used == []

    def test_nothing_new_is_said_only_when_everything_answered(self):
        quiet = _record("SHOP", [])
        text, _ = sn.spoken_segment(["SHOP"], {"SHOP": quiet}, "weekly", TODAY)
        assert text == "Your stocks this week. Nothing new that we found on Shopify this week."
        failed = _record("SHOP", [], checked="2026-12-01T10:00:00Z")
        assert sn.spoken_segment(["SHOP"], {"SHOP": failed}, "weekly", TODAY) == ("", [])
        # A quiet day is not a segment, and neither is a failed run.
        assert sn.spoken_segment(["SHOP"], {"SHOP": quiet}, "daily", TODAY) == ("", [])
        assert sn.spoken_segment(["SHOP"], {}, "weekly", TODAY) == ("", [])

    def test_the_segment_has_a_ceiling(self):
        syms = ["SHOP", "NVDA", "AAPL", "MSFT", "AMZN", "META", "TSLA", "AMD"]
        recs = {s: _record(s, [_item(f"{sn.company_for(s).name} story {n}", source=f"Paper {n}")
                               for n in range(5)]) for s in syms}
        for cadence, most in sn.SPOKEN_TOTAL.items():
            _t, used = sn.spoken_segment(syms, recs, cadence, TODAY)
            assert 0 < len(used) <= most

    def test_outside_headlines_never_reach_a_prompt(self):
        """market_notes feeds the links call: company, ticker and show names
        only, whatever a headline says."""
        src = _read("engine/personal_edition.py")
        body = src.split("def market_notes(", 1)[1].split("\ndef ", 1)[0]
        assert "title" not in body and "items" not in body

    def test_notes_carry_the_links_and_the_citation(self):
        html = sn.notes_html([_item("A <b>", url="https://example.com/a")], pe._esc)
        assert "https://example.com/a" in html and "<b>" not in html
        assert sn.GDELT_URL in html and "not investment advice" in html
        assert sn.GDELT_URL not in sn.notes_html([_item("A", "filing")], pe._esc)

    def test_followed_stocks_still_weigh_stories(self):
        assert ps.ticker_matches("Shopify opens a warehouse", ["SHOP.TO", "NVDA"]) == ["Shopify"]


class TestOneRuleEverywhere:
    def test_worker_mirrors_the_engine(self):
        ts, personal = _read("workers/gallery/src/stocknews.ts"), _read("workers/gallery/src/personal.ts")
        assert f'STORE_PREFIX = "{sn.STORE_PREFIX}"' in ts
        days = re.search(r"WINDOW_DAYS = \{(.*?)\}", ts).group(1)
        assert {k: int(v) for k, v in re.findall(r"(\w+): (\d+)", days)} == sn.WINDOW_DAYS
        assert tuple(re.findall(r'"(\w+)"', re.search(
            r"STOCK_NEWS = \[(.*?)\]", personal).group(1))) == sn.CADENCES
        assert tuple(re.findall(r'"(\w+)"', re.search(
            r"DEFAULT_TICKERS = \[(.*?)\]", ts).group(1))) == pe.DEFAULT_TICKERS

    def test_page_offers_every_choice_and_cites_gdelt(self):
        page = _read("templates/account_page.html.j2")
        for cadence in sn.CADENCES:
            assert f'name="nn-stock-every" value="{cadence}"' in page
        assert "body.stock_news = state.stockEvery;" in page and sn.GDELT_URL in page

    def test_company_list_is_whole(self):
        rows = json.loads(_read("data/stock_companies.json"))
        assert len(rows) > 9000
        assert all(isinstance(v[0], int) and v[1] and pe.TICKER_RE.match(k) for k, v in rows.items())


def test_the_committed_pages_still_sell_the_plans():
    """A render without the STRIPE_LINK_* settings drops the buy buttons; such
    a page must not be committed."""
    for page in ("account.html", "join.html"):
        html = (ROOT / page).read_text(encoding="utf-8")
        assert html.count("https://buy.stripe.com/") >= 2, page
        assert "launching soon" not in html, page
