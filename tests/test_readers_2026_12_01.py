"""Dec 1 2026 — what a reader gets from the email and the episode page.

* The Nerra Daily email's scheduled fallback sends only on the Eastern day
  it is for, inside the morning-to-evening window. GitHub delivered its
  12:25 UTC cron fourteen hours late on Nov 23 and Nov 30; the run took
  the next UTC date, mailed that day's two evening shows at night and its
  marker cancelled the next morning's email.
* A card whose hook does not repeat its item's headline still gets a deck,
  from the one item whose own words carry the hook's distinctive words.
* An episode page's Sources name the story each link backs (and Nerra
  Daily's name the segment), never eighteen cards reading the same domain.
* A narrative show's headings drop the writer's "Segment N —" label.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from engine import landing_test as lt
from engine import nerra_daily_email as nde

ROOT = Path(__file__).resolve().parent.parent
UTC = dt.timezone.utc


class TestTheFallbackWindow:
    def test_the_nov_30_late_cron_reads_the_eastern_day(self):
        late = dt.datetime(2026, 12, 1, 2, 35, tzinfo=UTC)  # 21:35 ET Nov 30
        assert nde.eastern_today(late) == dt.date(2026, 11, 30)
        # Asked for Dec 1 (the old UTC default), it refuses.
        assert "not 2026-12-01" in nde.fallback_send_refusal(dt.date(2026, 12, 1), late)

    def test_the_intended_slots_send(self):
        day = dt.date(2026, 12, 1)
        assert nde.fallback_send_refusal(day, dt.datetime(2026, 12, 1, 12, 25, tzinfo=UTC)) == ""
        assert nde.fallback_send_refusal(day, dt.datetime(2026, 12, 1, 13, 25, tzinfo=UTC)) == ""
        # Summer time: 12:25 UTC is 08:25 EDT.
        assert nde.fallback_send_refusal(dt.date(2026, 7, 1),
                                         dt.datetime(2026, 7, 1, 12, 25, tzinfo=UTC)) == ""

    def test_before_the_hold_and_after_the_evening_it_waits(self):
        day = dt.date(2026, 12, 1)
        early = dt.datetime(2026, 12, 1, 11, 40, tzinfo=UTC)  # 06:40 ET
        assert "before the edition's hold" in nde.fallback_send_refusal(day, early)
        night = dt.datetime(2026, 12, 1, 23, 30, tzinfo=UTC)  # 18:30 ET
        assert "after the fallback closes" in nde.fallback_send_refusal(day, night)

    def test_the_workflow_marks_cron_runs_and_takes_the_eastern_date(self):
        wf = (ROOT / ".github" / "workflows" / "nerra-daily-email.yml").read_text()
        assert 'ZoneInfo("America/New_York")' in wf
        assert "EVENT: ${{ github.event_name }}" in wf
        assert 'if [ "$EVENT" = "schedule" ]; then ARGS="$ARGS --scheduled"; fi' in wf

    def test_a_scheduled_run_outside_the_window_composes_nothing(self, monkeypatch):
        import scripts.send_nerra_daily_email as script

        class Frozen(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return dt.datetime(2026, 12, 1, 2, 35, tzinfo=UTC)

        monkeypatch.setattr(script.dt, "datetime", Frozen)
        monkeypatch.setattr(script.nde, "read_marker", lambda *a, **k: None)

        def boom(*a, **k):
            raise AssertionError("composed outside the window")

        monkeypatch.setattr(script.nde, "compose", boom)
        assert script.main(["--date", "2026-12-01", "--allow-no-edition", "--scheduled"]) == 0


HOOK = "Tesla charges $0.22 per kWh at Megachargers, above the 14 cent commercial average."
DIGEST = """# Tesla Shorts Time

> **""" + HOOK + """**

### Top News

1. **Samsung to unveil its first humanoid robot** — Example
   Samsung will show the robot in January at its keynote. Source: [a](https://a.example/robot)

2. **Tesla Megacharger rates exceed typical business electricity** — Electrek
   Tesla lists Megacharger pricing at $0.22 per kWh for Semi operators. The commercial average is about 14 cents. Source: [b](https://b.example/mega?ref=feed)

3. **Toyota announces a range-extended Highlander** — Example
   The SUV is built for the Chinese market. Source: [c](https://c.example/toyota)
"""


class TestTheDeckReadsTheItemsProse:
    def test_the_megacharger_hook_gets_its_items_sentences(self):
        deck = lt.story_deck(DIGEST, HOOK)
        assert deck.startswith("Tesla lists Megacharger pricing at $0.22 per kWh")

    def test_an_item_that_only_mentions_the_story_is_not_it(self):
        digest = DIGEST.replace("Tesla Megacharger rates exceed typical business electricity",
                                "Unusual Whales Options Flow")
        assert lt.story_deck(digest, HOOK) == ""

    def test_two_items_on_the_words_print_nothing(self):
        twin = DIGEST.replace(
            "3. **Toyota announces a range-extended Highlander** — Example\n"
            "   The SUV is built for the Chinese market.",
            "3. **Tesla fleet operators question Megacharger rates** — Other\n"
            "   Operators say Tesla lists $0.22 per kWh against a 14 cent commercial average.")
        assert lt.story_deck(twin, HOOK) == ""


class TestSourcesNameTheirStory:
    def test_each_url_maps_to_its_items_headline(self):
        from engine.blog import _story_titles_by_url, _url_without_query
        titles = _story_titles_by_url(DIGEST)
        assert titles["https://a.example/robot"] == "Samsung to unveil its first humanoid robot"
        # The page strips tracking parameters; the path still names the story.
        assert titles[_url_without_query("https://b.example/mega")] == (
            "Tesla Megacharger rates exceed typical business electricity")

    def test_nerra_daily_names_the_segment(self):
        from engine.blog import _story_titles_by_url
        md = ("## Today's rundown\n\n### SpaceX Daily — Starship stacking in five minutes\n\n"
              "[Full episode notes](/blog/spacex/ep179.html) · [SpaceX Daily](/spacex.html)\n")
        titles = _story_titles_by_url(md)
        assert titles["https://nerranetwork.com/blog/spacex/ep179.html"] == (
            "SpaceX Daily — Starship stacking in five minutes")

    def test_the_template_prints_the_story_over_the_domain(self):
        tpl = (ROOT / "templates" / "blog_post.html.j2").read_text()
        assert "{{ src.story }}" in tpl and "source-domain--sub" in tpl


class TestNarrativeHeadings:
    def test_the_segment_label_goes_and_the_anchor_stays(self):
        from engine.blog import convert_md_to_blog_html
        body, toc = convert_md_to_blog_html("### Segment 3 — The Implementation\n\nText here.\n")
        assert 'id="segment-3-the-implementation">The Implementation<' in body
        assert toc[0]["text"] == "The Implementation"

    def test_other_headings_are_untouched(self):
        from engine.blog import convert_md_to_blog_html
        body, _ = convert_md_to_blog_html("### Top News\n\nText.\n")
        assert ">Top News<" in body


class TestKeyFacts:
    """The box under the player: verified claims with a number, one per
    source first, never a flagged claim or a stock quote."""

    @staticmethod
    def _c(text, dom, ok=True):
        return {"claim": text, "is_verified": ok, "source_url": f"https://{dom}/a",
                "source_domain": dom}

    def test_it_picks_checked_numbers_one_source_first(self):
        from engine.blog import key_facts
        claims = [
            self._c("Philippine agencies acknowledged 6,252 deaths in the drug war campaign.", "a.com"),
            self._c("ICC prosecutors said as many as 30,000 people were killed in the campaign.", "a.com"),
            self._c("Hormuz oil traffic has gone down by 40 percent in the past couple of weeks.", "b.com"),
            self._c("A flagged sentence that carries 12 numbers and was not verified.", "c.com", ok=False),
            self._c("Musk posted that users should hire Grok like an exceptional employee.", "d.com"),
            self._c("SPCX is at $133.59, +4.8% vs the previous close.", "e.com"),
            self._c("Inbound Gulf transits reached 237 in October despite 50 attacks reported.", "f.com"),
        ]
        picked = [c["source_domain"] for c in key_facts(claims)]
        assert picked == ["a.com", "b.com", "f.com"]

    def test_the_template_renders_it_above_the_body_with_a_link_to_the_panel(self):
        tpl = (ROOT / "templates" / "blog_post.html.j2").read_text()
        box = tpl.index('class="blog-key-facts"')
        assert box < tpl.index('<div class="blog-body-lang" data-lang="en">')
        # The Dec 1 email ask keeps the top of the article (#1788's guard).
        assert tpl.index('class="nn-post-top-signup"') < box
        assert 'href="#verified-claims"' in tpl[box:box + 2000]

    def test_no_claims_no_box(self):
        from engine.blog import key_facts
        assert key_facts([]) == []
