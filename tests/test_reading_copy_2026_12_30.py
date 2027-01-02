"""SpaceX Daily and Tesla Shorts Time read their finished stories (Dec 30 2026).

The writers tell every story for the ear and a checker reads each sentence
beside its page; the script step then wrote the clear sentences again and
tangled them (docs/reviews/flagship_depth_review_2026_12_28.md, the Dec 29
episodes). It is handed a copy to read from (engine/reading_copy.py) and the
prompt asks for it to be read (shows/prompts/_shared/finished_stories.txt).
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import pytest
import yaml

from engine import reading_copy as rc
from engine.config import load_config

ROOT = Path(__file__).resolve().parent.parent
FLAGSHIPS = ("spacex", "tesla")
#: Jan 1 2027 (non-flagship review): the two science shows read finished
#: stories too (tests/test_stories_from_their_pages_2027_01_01.py).
#: Jan 2 2027: Models & Agents (tests/test_open_items_2027_01_02.py).
READERS = FLAGSHIPS + ("planetterrian", "fascinating_frontiers", "models_agents")
DAY = dt.date(2026, 12, 29)

DIGEST = """# SpaceX Daily
**SPCX:** $155.15
> **SpaceX moved the rocket to the pad on Monday.**

### Top News
1. **Rocket reaches the pad** — Space Daily
   The rocket stands 212 feet tall. Crews rolled it four miles from the hangar on Monday. The trip took nine hours. Source: [spacedaily.example](https://spacedaily.example/rocket)

2. **Musk says one day will beat a year**
   The claim came in response to a chart of launches. SpaceX lifted 1,517 metric tons in nine months. Source: [yahoo.example](https://yahoo.example/claim) · [nota.example](https://nota.example/x)

━━━━━━━━━━━━━━━━━━━━
### Also Today
**Two launches are planned from California:** Vandenberg expects two missions this week. Source: [local.example](https://local.example/two)

### The Counterpoint
A rival builds its own network. Its first 27 satellites are up. Source: [rival.example](https://rival.example/net)

### Engineering Deep Dive
How does a crawler stay level on a slope?

Hydraulic cylinders lift each corner. A laser watches the tilt. Source: [nasa.example](https://nasa.example/crawler)

### Market Watch
SPCX is at $155.15, +0.2% vs the previous close.

That is all for today, see you tomorrow.
"""


def article(url: str, name: str, **kw) -> dict:
    return {"url": url, "source_name": name, **kw}


ARTICLES = [article("https://spacedaily.example/rocket", "Space Daily"), article("https://yahoo.example/claim", "Yahoo"),
            article("https://rival.example/net", "The Rival Report")]


def built(digest: str = DIGEST, **kw) -> rc.ReadingCopy:
    return rc.build(digest, articles=kw.pop("articles", ARTICLES), date=DAY, **kw)


class TestTheCopy:
    def test_every_story_stands_in_its_order_with_its_sentences(self):
        text = built().text
        order = ["DATE: Tuesday, December 29, 2026", "=== Top News ===", "STORY 1\nThe rocket stands 212 feet tall.",
                 "STORY 2", "=== Also Today ===", "ITEM 3", "=== The Counterpoint ===", "STORY 4",
                 "=== Engineering Deep Dive ===", "How does a crawler stay level on a slope?\n\nHydraulic cylinders"]
        assert [text.index(x) for x in order] == sorted(text.index(x) for x in order)

    def test_what_is_never_spoken_is_not_in_it(self):
        text = built().text
        for never in ("http", "Source:", "**", "SPCX", "155.15", "moved the rocket to the pad on Monday", "see you tomorrow", "━"):
            assert never not in text, never

    def test_a_headline_is_lent_only_to_a_first_sentence_that_leans_on_it(self):
        text = built().text
        assert "STORY 2. HEADLINE: Musk says one day will beat a year\nThe claim came in response" in text
        assert text.count("HEADLINE") == 1

    @pytest.mark.parametrize("first, leans", [
        ("The claim came from a chart.", True), ("Both missions are expected to be visible.", True),
        ("On Sunday, the company said so.", True), ("It opened a plant.", True),
        ("The European Union approved it.", False), ("SpaceX opened a plant.", False),
        ("On Sunday, SpaceX opened a plant.", False), ("These Teslas are recalled.", False)])
    def test_what_leans(self, first, leans):
        assert bool(rc._LEANS_RE.match(first)) is leans

    def test_a_line_that_says_less_than_its_headline_gets_it_too(self):
        """"The update is live at the official site." was taken for the name of
        the outlet, and "Eric Berger posted the updated target on X." tells nobody
        which target."""
        for line in ("Eric Berger posted the updated target on X.", "Road closures opened at midday Central time."):
            text = rc.build("### Top News\n1. **A rocket reaches its pad**\n   Crews moved it on Monday. "
                            "Source: [a.example](https://a.example/a)\n\n2. **Blue Origin aims for more than 20 New Glenn "
                            f"launches in 2027** — {line} Source: [b.example](https://b.example/b)\n").text
            assert f"STORY 2. HEADLINE: Blue Origin aims for more than 20 New Glenn launches in 2027\n{line}" in text

    @pytest.mark.parametrize("beside, outlet", [
        ("— 24/7 Wall St.", True), ("— Motor1.com", True), ("— The Globe and Mail", True),
        ("— BASENOR - Tesla Accessories", True), ("— SpaceX Official (X)", True),
        ("— The update is live at the official site.", False),
        ("— NASASpaceflight shared the image on X.", False)])
    def test_an_outlet_and_a_short_story_are_told_apart(self, beside, outlet):
        story = rc.parse(f"### Top News\n1. **A rocket reaches its pad** {beside}\n")[0][0].stories[0]
        assert bool(story.outlet) is outlet and bool(story.paragraphs) is not outlet

    def test_a_headline_told_before_is_not_read_again_and_the_lead_always_is(self):
        told = ["Musk says one day will beat a year", "Rocket reaches the pad"]
        copy = built(aired=told)
        assert "The claim came" not in copy.text and "The rocket stands" in copy.text
        assert "told before: Musk says one day will beat a year" in copy.dropped

    def test_the_posts_that_say_the_most_are_read_in_their_order(self):
        posts = "\n\n".join(f"**Post {i}** — Fan (X)\nNumber{i} {'word ' * (3 + i)}end. Source: [x.com](https://x.com/fan/status/{i})"
                            for i in range(1, 7))
        text = rc.build(f"### Top 12 News Items\n1. **A**\n   A thing happened today. Source: [a.example](https://a.example/a)\n\n"
                        f"## Tesla X Takeover\n{posts}\n").text
        kept = [int(n) for n in re.findall(r"Number(\d)", text)]
        assert kept == [3, 4, 5, 6] and len(kept) == rc.POSTS_READ["Tesla X Takeover"]

    def test_a_post_that_tells_nothing_new_stays_on_the_page(self):
        copy = rc.build(
            "### Top 12 News Items\n1. **A car arrives**\n   Musk replied, “Hope you’re enjoying your new car.” "
            "Source: [a.example](https://a.example/a)\n\n## Tesla X Takeover\n"
            "**Energy gets a boost** — Fan (X)\nThe post notes it is good news for Tesla Energy. Source: [x.com](https://x.com/fan/status/1)\n\n"
            "**Musk hopes** — Musk (X)\nMusk posted “Hope you’re enjoying your new car.” Source: [x.com](https://x.com/m/status/2)\n\n"
            "**A plant opens** — Fan (X)\nThe plant opens in May. Source: [x.com](https://x.com/fan/status/3)\n")
        assert "the plant opens in May." in copy.text and copy.stories == 2
        assert [x for x in copy.dropped if x.startswith("on the page only")] == [
            "on the page only: Energy gets a boost", "on the page only: Musk hopes"]

    def test_a_sentence_with_a_file_name_stays_on_the_page(self):
        copy = built(DIGEST.replace("The trip took nine hours.", "The draft is ECE-TRANS-WP.29_2026-86e.pdf on its site."))
        assert "ECE-TRANS" not in copy.text and any("ECE-TRANS" in x for x in copy.dropped)

    def test_the_real_digests_all_give_a_copy(self):
        for name in ("spacex", "tesla_shorts_time"):
            for path in sorted((ROOT / "digests" / name).glob("*_Ep???_202612*.md"))[-5:]:
                copy = rc.build(path.read_text(encoding="utf-8"))
                assert copy.stories >= 3 and "http" not in copy.text and "**" not in copy.text, path.name


class TestWhatTheRehearsalsRead:
    """The two whole rehearsals of Dec 30, by the digests they wrote."""

    @staticmethod
    def _copy(name, articles=()):
        path = next((ROOT / "tests" / "fixtures" / "flagship_rehearsals").glob(f"{name}_*.md"))
        return rc.build(path.read_text(encoding="utf-8"), articles=articles).text

    def test_spacex(self):
        text = self._copy("SpaceX", [article("https://teslanorth.com/2026/12/29/musk-spacex-nvidia-same-price-vera-rubin-starmind/",
                                             "Tesla North")])
        assert "as everyone else. Nvidia is rigorous about consistent pricing.”" in text and "Tesla North" in text

    def test_tesla(self):
        text = self._copy("Tesla")
        for said in ("are $29,990 before taxes", "Tesla’s proposed $3.1 billion polysilicon plant",
                     "On X, Teslarati says that being on Quiet Screen Mode", "\nCoinpaper examines conditions",
                     "\nAOL calculates real ownership", "\nVisual Capitalist ranks 41 markets"):
            assert said in text, said
        for gone in ("The post", "The article", "The piece", "good news for Tesla Energy", "pivot plans"):
            assert gone not in text, gone


class TestWhatTheFirstEpisodesRead:
    """Tesla Ep711, Dec 30: "The poster believes" aired without a name, and a
    figure the opening line had given was cut out of the middle of a sentence
    ("The agency estimates that as nearly every Tesla sold")."""

    POST = """## Tesla X Takeover: What's Hot Right Now

1. **FSD Navigation in Thai Traffic** — TSLAming
   {} Source: [x.com](https://x.com/tslaming/status/21) Source: [x.com](https://x.com/{}/status/22)
"""

    def test_whoever_posted_it_is_named(self):
        text = rc.build(self.POST.format("The poster believes FSD can handle Bangkok traffic.", "tslaming")).text
        assert "On X, TSLAming believes FSD can handle Bangkok traffic." in text and "poster" not in text

    def test_two_posts_of_one_account_are_one_source(self):
        told = "Full Self-Driving can handle the traffic of Bangkok."
        assert "According to TSLAming on X, " in rc.build(self.POST.format(told, "TSLAming")).text
        assert "TSLAming" not in rc.build(self.POST.format(told, "elonmusk")).text

    def test_an_account_that_is_no_poster_stays(self):
        text = "The account holders wait for a refund of their deposits."
        assert text in rc.build(self.POST.format(text, "elonmusk")).text

    def test_a_sentence_with_something_new_is_read_whole(self):
        prompt = (ROOT / "shows/prompts/_shared/finished_stories.txt").read_text(encoding="utf-8")
        assert "keep only the part" not in prompt and "nothing is cut out of the middle of a sentence" in prompt


class TestWhoReportedIt:
    def test_it_is_said_once_after_the_first_sentence(self):
        text = built().text
        assert "The rocket stands 212 feet tall. Space Daily reports that crews rolled it four miles" in text
        assert text.count("Space Daily") == 1

    def test_the_ledger_says_whose_sentence_it_is(self):
        ledger = [{"episode_span": "SpaceX lifted 1,517 metric tons in nine months.", "source_url": "https://nota.example/x"}]
        copy = built(ledger=ledger, articles=ARTICLES + [article("https://nota.example/x", "Launch Notes")])
        assert "Launch Notes" in copy.text and "Yahoo" not in copy.text

    def test_a_sentence_that_names_its_source_gets_no_second_one(self):
        digest = DIGEST.replace("The trip took nine hours.", "Space Daily said the trip took nine hours.")
        assert built(digest).text.count("Space Daily") == 1

    @pytest.mark.parametrize("name, url, spoken", [
        ("Tikr.com", "https://tikr.com/a", "Tikr"), ("WSJ", "", "The Wall Street Journal"),
        ("https://www.kfgo.com/", "https://kfgo.com/a", "KFGO"), ("technology.org", "https://technology.org/a", "Technology.org"),
        ("r/teslamotors", "", "a post on Reddit"), ("The Mighty 790 KFGO", "", ""), ("howl.link", "https://howl.link/a", ""),
        ("Reuters, AP", "", ""), ("구글 뉴스", "https://news.example.kr/a", "Example"),
        ("Ming highlights Tesla's confidence level", "", "")])
    def test_an_outlet_is_named_as_a_person_says_it(self, name, url, spoken):
        assert rc.said(name, url) == spoken

    @pytest.mark.parametrize("sentence, after", [
        ("Crews rolled it.", "crews rolled it."), ("The trip took nine hours.", "the trip took nine hours."),
        ("SpaceX moved it.", "SpaceX moved it."), ("Booster 24 flew.", "Booster 24 flew."),
        ("Warming the pack takes heat from the grid.", "warming the pack takes heat from the grid."),
        ("Boeing said no.", "Boeing said no.")])
    def test_a_sentence_loses_its_capital_only_where_it_should(self, sentence, after):
        assert rc._within(sentence, frozenset({"crews"})) == after

    def test_no_outlet_stands_inside_what_someone_said(self):
        """"we're paying the same price as everyone else. According to Tesla
        North, Nvidia is rigorous about consistent pricing" (rehearsal, Dec 30)."""
        for a, b in ("“”", '""'):
            digest = DIGEST.replace("The trip took nine hours.",
                                    f"Musk wrote, {a}We pay the same price as everyone. Nvidia is rigorous about prices. "
                                    f"It took 2,975,910 days.{b} The trip took nine hours.")
            text = built(digest).text
            assert f"{a}We pay the same price as everyone. Nvidia is rigorous about prices. It took 2,975,910 days.{b}" in text
            assert text.count("Space Daily") == 1

    @pytest.mark.parametrize("said_so, spoken", [
        ("The post states that Cybercab will be a chauffeur for everyone.",
         "On X, Ann Lee says that Cybercab will be a chauffeur for everyone."),
        ("The post shares an image of the official sticker on a car.",
         "On X, Ann Lee shares an image of the official sticker on a car."),
        ("The post office states that the letter was lost in the storm.",
         "According to Ann Lee on X, the post office states that the letter was lost in the storm.")])
    def test_a_page_that_speaks_of_itself_gives_way_to_who_wrote_it(self, said_so, spoken):
        text = rc.build("### Top News\n1. **A**\n   A thing happened today. Source: [a.example](https://a.example/a)\n\n"
                        f"### Community Buzz\n**A car with a sticker** — Ann Lee (X)\n{said_so} "
                        "Source: [x.com](https://x.com/annlee/status/1)\n",
                        articles=[article("https://x.com/annlee/status/1", "Ann Lee")]).text
        assert spoken in text

    @pytest.mark.parametrize("line, outlet, spoken", [
        ("Visual Capitalist: It ranks 41 markets by months of pay. Source: [visualcapitalist.com](https://www.visualcapitalist.com/a)",
         "Visual Capitalist", "Visual Capitalist ranks 41 markets by months of pay."),
        ("Coinpaper: The article examines what could lift the price to $500. Source: [Coinpaper](https://news.google.com/rss/a)",
         "Coinpaper", "Coinpaper examines what could lift the price to $500."),
        ("PCMag Middle East: The plan will cost $112 per month. Source: [me.pcmag.com](https://me.pcmag.com/a)",
         "PCMag Middle East", "The plan will cost $112 per month."),
        ("The result: a plan that costs $112 per month. Source: [me.pcmag.com](https://me.pcmag.com/a)",
         "", "The result: a plan that costs $112 per month.")])
    def test_an_outlet_that_opens_the_line_is_told_from_the_line(self, line, outlet, spoken):
        digest = ("### Top News\n1. **A**\n   A thing happened today. Source: [a.example](https://a.example/a)\n\n"
                  f"### Also Today\n**A headline of its own today** {line}\n")
        assert rc.parse(digest)[0][1].stories[0].outlet == outlet
        assert f"\n{spoken}" in rc.build(digest).text

    def test_a_post_is_a_post(self):
        text = rc.build("### Top News\n1. **A**\n   A thing happened today. Source: [a.example](https://a.example/a)\n\n"
                        "### Community Buzz\n**The catch was close** — Ann Lee (X)\nThe tower caught it a second late. "
                        "Source: [x.com](https://x.com/annlee/status/1)\n",
                        articles=[article("https://x.com/annlee/status/1", "Ann Lee")]).text
        assert "According to Ann Lee on X, the tower caught it a second late." in text


class TestFiguresForTheEar:
    @pytest.mark.parametrize("written, spoken", [
        ("It recalled 2,975,910 cars.", "It recalled about 3 million cars."),
        ("More than 2,975,910 cars are hit.", "More than 2.97 million cars are hit."),
        ("Nearly 11,164,000 people saw it.", "Nearly 11.2 million people saw it."),
        ("The 2,709,500 cars are safe.", "The 2.7 million cars are safe."),
        ("Grants start at $15,000,000 and rise to $29,603,798.", "Grants start at $15 million and rise to about $29.6 million."),
        ("The count grew from 11,164 to 11,188.", "The count grew from 11,164 to 11,188."),
        ("It has 11,100 parts.", "It has 11,100 parts."),
        ("It cost $1.234 billion.", "It cost about $1.23 billion."),
        ("The code is exactly 2,975,910.", "The code is exactly 2,975,910."),
        ("He wrote “2,975,910 cars”.", "He wrote “2,975,910 cars”."),
        ("Update 2026.44.25.15 is out.", "Update 2026.44 is out."),
        ("It needs 2026.44.25 or later.", "It needs 2026.44.25 or later.")])
    def test_a_long_figure_is_one_a_listener_can_hold(self, written, spoken):
        assert rc._for_the_ear([written]) == spoken

    @pytest.mark.parametrize("written, spoken", [
        # He shaves his head if it sells for $30,000 or less: $29,990 is the news.
        (["He bet it would cost $30,000 or less.", "It costs $29,990."],
         "He bet it would cost $30,000 or less. It costs $29,990."),
        (["The limit of 5,000 cars holds.", "It sold 4,985 cars."], "The limit of 5,000 cars holds. It sold about 4,990 cars."),
        # The same quantity twice is not a limit it could cross.
        (["Nearly 3 million cars are hit.", "China recalled 2,975,910 cars."],
         "Nearly 3 million cars are hit. China recalled about 2.98 million cars."),
        (["Tesla’s proposed $3.108 billion plant advances."], "Tesla’s proposed $3.1 billion plant advances.")])
    def test_a_figure_beside_a_limit_keeps_its_side(self, written, spoken):
        assert rc._for_the_ear(written) == spoken

    @pytest.mark.parametrize("copy, script, spoken", [
        ("Model S from 2013 through 2026, seen in 2020.",
         "Model S from two thousand thirteen through two thousand twenty-six, seen in two thousand twenty.",
         "Model S from twenty thirteen through twenty twenty-six, seen in twenty twenty."),
        ("In 2026, it sold 2,026 cars.", "In 2026, it sold two thousand twenty-six cars.",
         "In 2026, it sold two thousand twenty-six cars."),
        ("It has 2,013 stalls.", "It has two thousand thirteen stalls.", "It has two thousand thirteen stalls."),
        ("It opened in 2009 and 2010.", "It opened in two thousand nine and Two thousand ten.",
         "It opened in two thousand nine and Twenty ten."),
        ("It cost $2026 in 2024.", "It cost two thousand twenty-six dollars in two thousand and twenty-four.",
         "It cost two thousand twenty-six dollars in twenty twenty-four.")])
    def test_a_year_is_said_in_its_two_halves(self, copy, script, spoken):
        assert rc.years_as_said(script, copy) == spoken

    def test_no_rounded_figure_is_further_off_than_a_hundredth(self):
        for value in range(1_001, 9_999_999, 77_777):
            for way in (-1, 0, 1):
                near = rc._near(value, way)
                assert abs(near - value) <= rc.SLACK * value or way, (value, way, near)
                assert (near <= value) if way < 0 else (near >= value) if way > 0 else True


class TestTheTwoGoTogether:
    """The flag hands the script finished stories, the prompt says to read them."""

    @pytest.mark.parametrize("path", sorted((ROOT / "shows").glob("*.yaml")), ids=lambda p: p.stem)
    def test_the_flag_and_the_prompt(self, path):
        config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        prompt = ROOT / "shows" / "prompts" / f"{path.stem}_podcast.txt"
        if path.name.startswith("_") or not prompt.is_file():
            pytest.skip("no script prompt of its own")
        text = prompt.read_text(encoding="utf-8")
        reads = "<<include: _shared/finished_stories.txt>>" in text
        assert reads is bool(config.get("reading_copy")) is (path.stem in READERS)
        if reads:  # the rule it replaces says to write every sentence yourself
            assert "content_discipline.txt" not in text
            assert (config.get("llm") or {}).get("podcast_chain") is False

    def test_the_run_hands_over_the_copy_or_the_cleaned_digest(self, monkeypatch):
        import run_show
        from engine.metrics import PipelineMetrics

        metrics = PipelineMetrics("spacex", 1)
        copy = run_show._finished_stories(DIGEST, metrics, gate=None, articles=ARTICLES, episode_date=DAY)
        assert copy.startswith("DATE: Tuesday") and metrics.counters["reading_copy_stories"] == 4
        monkeypatch.setattr(rc, "build", lambda *a, **k: (_ for _ in ()).throw(ValueError("broken")))
        fallback = run_show._finished_stories(DIGEST, metrics, gate=None, articles=ARTICLES, episode_date=DAY)
        assert fallback == run_show._clean_digest_for_podcast(DIGEST) and metrics.counters["reading_copy_stories"] == 0

    def test_only_a_show_with_the_flag_comes_there(self):
        source = (ROOT / "run_show.py").read_text(encoding="utf-8")
        at = source.index("_finished_stories(x_thread, metrics")
        assert 'if getattr(config, "reading_copy", False)' in source[at:at + 400]
        assert load_config(ROOT / "shows" / "omni_view.yaml").reading_copy is False

    def test_the_opening_and_the_delivery_say_the_same(self):
        from engine.intros import build_cold_open_spec, build_delivery_spec

        reads, writes = build_cold_open_spec(reads_stories=True), build_cold_open_spec()
        assert "is finished" in reads and "how or a why" in reads
        assert "is finished" not in writes and "MAP" in writes
        assert "Write for the ear" in build_delivery_spec() and "Write for the ear" not in build_delivery_spec(reads_stories=True)


class TestTheScriptIsNotDrawnAgainForTheStoriesOwnWords:
    def test_what_the_stories_say_as_often_is_no_tic(self):
        from engine.validation import beyond_source

        source = "According to Reuters, it rained. " * 7
        script = "Patrick: According to Reuters, it rained.\n" * 7 + "What it all means is this, friends. " * 7
        reps = [{"phrase": "according to reuters", "count": 7}, {"phrase": "it all means", "count": 7},
                {"phrase": "twenty twenty six", "count": 9}]
        assert [r["phrase"] for r in beyond_source(reps, script, source)] == ["it all means"]
        assert beyond_source(reps, script, "") == reps


class TestTheMapIsFound:
    def test_a_map_that_opens_on_next(self):
        from engine.short_furniture import is_map_line

        line = "Next, Musk on daily Starship payload, two launches from California, and how a crawler stays level on a slope."
        assert is_map_line(line, opening=True)
        assert not is_map_line("Next to the pad stands the old tower.", opening=False)
