"""Content lake + show memory pass (Dec 1 2026).

Two changes, both measured on the committed record first
(docs/reviews/lake_memory_review_2026_12_01.md):

1. Claim-level cross-section dedupe. A section that holds one item of two or
   more sentences is a FEATURE and is never emptied by the URL rule: it keeps
   its story and the earlier list item goes (never the lead). Beside the lead
   or another feature, what the feature SAYS decides: a different angle
   stays, a second telling goes. Fascinating Frontiers Ep270 (Dec 1) shipped
   a one-sentence Cosmic Deep Dive because the URL rule removed the essay's
   cited paragraph; the run annotations for Nov 28-Dec 1 show the same
   removal on Planetterrian, MIT, OV North America, M&A, DP Pod and
   Offshore North.

2. Running-story notes carry what the show said. The ALREADY-COVERED note
   under a matched article now quotes the first sentence the show aired
   about the closest earlier telling (content lake), dated in words, and
   tells the model to ignore the note when the article is a different
   story. Outlet tails and thousands separators no longer make matches.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.digest_overlap import (  # noqa: E402
    _feature_sections,
    _split_blocks,
    dedupe_cross_section_items,
    restated_share,
)
from engine.story_recurrence import (  # noqa: E402
    RecurrenceIndex,
    ToldLookup,
    annotate_articles,
    annotation_for,
    first_told_sentence,
    headline_tokens,
    speakable_date,
    told_share,
)


# ---------------------------------------------------------------------------
# 1. Features keep their story
# ---------------------------------------------------------------------------

# Fascinating Frontiers Ep270 (Dec 1 2026) as the run had it before the
# dedupe: the Deep Dive is built from the Also Today story and cites its page.
_FF270 = """# Fascinating Frontiers

**HOOK:** Pakistan's first astronaut is home from Tiangong.

### Top 12 Space & Astronomy Stories

1. **Pakistan's first astronaut returns from Tiangong mission: Xinhua**
   Muhammad Zeeshan Ali landed aboard Shenzhou-23 on Monday morning after five days on the station. He ran four experiments, one on cosmic radiation and microalgae. Source: https://english.news.cn/20261201/88b459d7/c.html

2. **Enceladus plume channels tested in the lab: Universe Today**
   Delft researchers pushed water vapour through 3D-printed channels 6 mm, 7.5 mm and 9 mm wide cooled to 230-260 Kelvin and found colder walls make faster jets. Source: https://www.universetoday.com/articles/enceladus-icy-plumes

### Also Today
**Exoplanet hazes may fuel prebiotic chemistry: Universe Today**
Laboratory simulations of water-rich sub-Neptune atmospheres produced thousands of CHNO molecules after hydrolysis, with temperature affecting whether smaller or larger molecules formed. Source: https://www.universetoday.com/articles/exoplanet-hazes-may-fuel-prebiotic-chemistry

### Cosmic Deep Dive: How atmospheric hazes on sub-Neptunes could seed prebiotic chemistry

Sub-Neptunes are the most common planets in the galaxy and have no counterpart in our solar system, so what their skies make matters for where chemistry can start.

Researchers filled chambers with water-rich gas mixtures, ran them under ultraviolet light to build hazes, and then exposed the haze particles to liquid water. Warmer runs favoured smaller molecules and cooler runs larger ones, which means a planet's temperature sets the menu its haze delivers. The finding does not show life; it shows a route by which raw ingredients could rain out of a sky. Source: https://www.universetoday.com/articles/exoplanet-hazes-may-fuel-prebiotic-chemistry
"""


class TestFeaturesAreNeverEmptied:
    def test_ep270_deep_dive_keeps_its_essay(self):
        out = dedupe_cross_section_items(_FF270)
        assert "a route by which raw ingredients could rain out" in out.text
        # the one-line Also Today telling goes instead, header kept
        assert "Laboratory simulations of water-rich" not in out.text
        assert "### Also Today" in out.text
        assert out.count == 1
        assert out.removed[0].section == "Also Today"
        assert out.removed[0].reason.endswith("(claimed)")

    def test_the_lead_is_never_given_up(self):
        out = dedupe_cross_section_items(_FF270)
        assert "1. **Pakistan's first astronaut returns" in out.text

    def test_a_different_angle_on_the_lead_stays(self):
        angle = (
            "### Cosmic Spotlight\n"
            "**Why a five-day Tiangong visit matters for Pakistan's space agency: Xinhua**\n"
            "SUPARCO has flown cubesats but never trained a crew, so the flight gives its "
            "engineers their first hands-on data on life-support logistics. China has offered "
            "seats to partner states since the station opened, and Pakistan's selection followed "
            "a 2024 bilateral agreement on human spaceflight training. "
            "Source: https://english.news.cn/20261201/88b459d7/c.html\n")
        text = _FF270.replace("### Also Today", angle + "\n### Also Today", 1)
        out = dedupe_cross_section_items(text)
        assert "SUPARCO has flown cubesats" in out.text
        assert "1. **Pakistan's first astronaut returns" in out.text
        assert out.kept_angles and "Cosmic Spotlight" in out.kept_angles[0]

    def test_a_second_telling_of_the_lead_still_goes(self):
        retell = (
            "### Cosmic Spotlight\n"
            "**Pakistan's astronaut is back from Tiangong: Xinhua**\n"
            "Muhammad Zeeshan Ali landed aboard Shenzhou-23 on Monday morning after five "
            "days on the station. He ran four experiments on the station, one on cosmic "
            "radiation and microalgae. Source: https://english.news.cn/20261201/88b459d7/c.html\n")
        text = _FF270.replace("### Also Today", retell + "\n### Also Today", 1)
        out = dedupe_cross_section_items(text)
        assert "Pakistan's astronaut is back from Tiangong" not in out.text
        assert "1. **Pakistan's first astronaut returns" in out.text

    def test_a_numbered_list_is_never_a_feature(self):
        digest = """# Tesla Shorts Time

### Top 12 News Items

1. **Cybercab Dallas rides open with forty vehicles: Teslarati**
   Tesla opened public Cybercab rides in Dallas with forty vehicles on Monday. Source: https://a.example/dallas

2. **CLSA raises Tesla price target to $520: Investing.com**
   CLSA raised its Tesla target to five hundred twenty dollars and kept an outperform rating. The note cites robotaxi margins. Source: https://b.example/clsa

### Tesla X Takeover: What's Hot Right Now

1. **CLSA lifts its Tesla target: @SawyerMerritt**
   CLSA raised its Tesla price target to five hundred twenty dollars with an outperform rating. Analysts point to robotaxi margins. Source: https://b.example/clsa
"""
        blocks = _split_blocks(digest)
        _sec, features = _feature_sections(blocks)
        assert not features
        out = dedupe_cross_section_items(digest)
        assert "CLSA lifts its Tesla target" not in out.text   # later list item goes
        assert "2. **CLSA raises Tesla price target" in out.text

    def test_a_brief_section_is_never_a_feature(self):
        digest = _FF270.replace("### Cosmic Deep Dive", "### Also Noted", 1)
        blocks = _split_blocks(digest)
        _sec, features = _feature_sections(blocks)
        names = {blocks[i].strip().split("\n")[0] for i in features}
        assert not any("Also" in n for n in names)

    def test_restated_share_reads_sentences(self):
        a = ("Tesla opened public Cybercab rides in Dallas with forty vehicles on Monday. "
             "The service runs from six in the morning to midnight.")
        assert restated_share(a, a) == 1.0
        other = ("Robotaxi insurance in Texas is written per mile, and the state's 2025 "
                 "autonomous-vehicle law sets the liability floor for fleets like this one.")
        assert restated_share(other, a) == 0.0

    def test_the_config_lists_still_work(self):
        # Shows that named their sections keep the same result.
        out = dedupe_cross_section_items(
            _FF270, claiming_sections=["Cosmic Spotlight", "Cosmic Deep Dive"])
        assert "a route by which raw ingredients could rain out" in out.text


# ---------------------------------------------------------------------------
# 2. Running-story notes say what the show said
# ---------------------------------------------------------------------------

def _lake(tmp_path, rows):
    from engine.content_lake import init_db
    db = tmp_path / "lake.db"
    init_db(db)
    conn = sqlite3.connect(db)
    for i, (date, title, body) in enumerate(rows):
        conn.execute(
            "INSERT INTO items (item_key, show_slug, episode_num, date, position, "
            "section, title, body, urls, kind, story_id, tokens) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"spacex:{i}:0", "spacex", i, date, 0, "Top News", title, body,
             "[]", "news", f"s{i}", "[]"))
    conn.commit()
    conn.close()
    return db


class TestRunningStoryNotes:
    WINDOW = [
        {"date": "2026-11-24", "headlines": [
            "SpaceX sets November 28 target for USSF-380 launch from Vandenberg: Spaceflight Now",
            "What happened (neutral):",
        ]},
        {"date": "2026-11-26", "headlines": [
            "Starlink adds direct-to-cell service in Chile: Reuters",
        ]},
    ]

    def test_note_carries_what_the_show_said(self, tmp_path):
        db = _lake(tmp_path, [(
            "2026-11-24",
            "SpaceX sets November 28 target for USSF-380 launch from Vandenberg",
            "**SpaceX sets November 28 target for USSF-380 launch from Vandenberg: Spaceflight Now**\n"
            "SpaceX set a November 28 evening window to fly the classified USSF-380 payload "
            "on a Falcon 9 from Space Launch Complex 4E. Source: https://x.example/a")])
        told = ToldLookup.from_lake("spacex", "2026-11-10", "2026-11-30", db_path=db)
        idx = RecurrenceIndex(self.WINDOW)
        notes = annotate_articles(
            [{"title": "Falcon 9 launches USSF-380 classified payload from Vandenberg"}],
            idx, told)
        note = notes[0]
        assert note.strip().startswith("[ALREADY-COVERED NOTE")
        assert "Tuesday, November 24" in note
        assert "what the show said then: “SpaceX set a November 28 evening window" in note
        assert "Source" not in note.split("what the show said then")[1].split("”")[0]
        assert "different story, ignore this note" in note
        assert "NEW development" in note and "UPDATE" in note
        assert "never re-tell" in note and "hook" in note
        assert told_share(notes) == (1, 1)

    def test_no_lake_gives_the_old_note(self, tmp_path):
        told = ToldLookup.from_lake("spacex", "2026-11-10", "2026-11-30",
                                    db_path=tmp_path / "missing.db")
        assert len(told) == 0
        idx = RecurrenceIndex(self.WINDOW)
        title = "Falcon 9 launches USSF-380 classified payload from Vandenberg"
        notes = annotate_articles([{"title": title}], idx, told)
        assert notes[0] == annotation_for(idx.match(title))

    def test_label_headlines_never_match(self):
        idx = RecurrenceIndex(self.WINDOW * 3)
        assert idx.match("What happened (neutral): flood barriers") is None

    def test_an_outlet_tail_is_not_a_story(self):
        win = [{"date": f"2026-11-{d:02d}", "headlines": [h]} for d, h in (
            (20, "Pedestrian killed in crash involving off-duty officer: CBC British Columbia"),
            (21, "Transit strike vote set for Greater Victoria: CBC British Columbia"),
            (22, "Surrey council approves rental tower: CBC British Columbia"),
            (23, "Ferry sailings cancelled by wind warning: CBC British Columbia"),
            (24, "School board adopts new budget: CBC British Columbia"),
        )]
        idx = RecurrenceIndex(win)
        assert idx.match("Fencing World Cup moved out of Vancouver over entry ban: CBC British Columbia") is None

    def test_thousands_are_one_number(self):
        assert "000" not in headline_tokens("Nvidia partners plan more than 200,000 GPUs in Israel")
        assert "200000" in headline_tokens("Nvidia partners plan more than 200,000 GPUs in Israel")

    def test_told_sentence_drops_the_headline_and_links(self):
        body = ("**Tesla opens Dallas rides: Teslarati**\nTesla opened public rides in Dallas "
                "with forty vehicles on Monday, per [Teslarati](https://t.example). It runs "
                "until midnight. Source: https://t.example/x")
        s = first_told_sentence(body, "Tesla opens Dallas rides")
        assert s.startswith("Tesla opened public rides in Dallas")
        assert "http" not in s and "[" not in s

    def test_speakable_date(self):
        assert speakable_date("2026-12-01") == "Tuesday, December 1"
        assert speakable_date("not a date") == "not a date"

    def test_run_show_wires_it_behind_a_flag(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "ToldLookup.from_lake(" in src
        assert 'getattr(config, "story_recurrence_told", True)' in src
        assert 'metrics.record("story_recurrence_told"' in src
        from engine.config import load_config
        cfg = load_config(str(ROOT / "shows" / "spacex.yaml"))
        assert cfg.story_recurrence_told is True


class TestToldFromDigests:
    """A members-only desk is not in the lake (its search docs are public),
    so its notes read the show's own committed digests, members/ included."""

    _MD = ("# Desk\n\n### Top Stories\n\n"
           "1. **Ford government spent nearly $46M on two ad campaigns: CBC**\n"
           "   Freedom-of-information documents show Ontario's Ford government spent "
           "nearly 46 million dollars on two ad campaigns. Source: https://cbc.example/a\n\n"
           "2. **Quebec MNAs urged to reject oath to King**\n"
           "   This item is developed at length below.\n")

    def test_members_digest_is_read(self, tmp_path):
        from engine.story_recurrence import ToldLookup
        (tmp_path / "members").mkdir()
        (tmp_path / "members" / "Desk_Ep062_20261129.md").write_text(self._MD)
        t = ToldLookup.from_digests(tmp_path, "2026-11-01", "2026-11-30")
        got = t.get("2026-11-29", "Ford government spent nearly $46M on 2 ad campaigns")
        assert got.startswith("Freedom-of-information documents show")

    def test_window_is_respected(self, tmp_path):
        from engine.story_recurrence import ToldLookup
        (tmp_path / "Desk_Ep062_20261129.md").write_text(self._MD)
        assert len(ToldLookup.from_digests(tmp_path, "2026-11-30", "2026-12-01")) == 0

    def test_a_pointer_is_never_the_told_sentence(self, tmp_path):
        from engine.story_recurrence import ToldLookup
        (tmp_path / "Desk_Ep062_20261129.md").write_text(self._MD)
        t = ToldLookup.from_digests(tmp_path, "2026-11-01", "2026-11-30")
        assert t.get("2026-11-29", "Quebec MNAs urged to reject oath to King") == ""

    def test_missing_dir_is_empty(self, tmp_path):
        from engine.story_recurrence import ToldLookup
        assert len(ToldLookup.from_digests(tmp_path / "nope", "2026-11-01", "2026-11-30")) == 0

    def test_run_show_falls_back_to_digests(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "ToldLookup.from_digests(" in src


class TestToldSentenceShapes:
    def test_bold_label_line_keeps_its_text(self):
        from engine.story_recurrence import first_told_sentence
        body = ("**Hera captures solar eclipse on Didymos asteroid:** Phys.org Space shows the "
                "smaller Dimorphos casting its shadow across the parent body one kilometer away. "
                "Source: [phys.org](https://phys.org/x)\n---")
        got = first_told_sentence(body, "Hera captures solar eclipse on Didymos asteroid: Phys.org "
                                        "Space shows the smaller Dimorphos")
        assert got.startswith("Phys.org Space shows the smaller Dimorphos")
        assert "---" not in got

    def test_numbered_headline_line_still_dropped(self):
        from engine.story_recurrence import first_told_sentence
        body = ("2. **NASA awards $10 billion lunar cargo contract** — NASA JPL\n"
                "   Eight companies are eligible to compete for future lunar surface deliveries.")
        assert first_told_sentence(body, "NASA awards $10 billion lunar cargo contract").startswith(
            "Eight companies")

    def test_rewritten_title_matches_on_the_body(self):
        # The tracker keeps the article's headline, the lake the digest's title.
        from engine.story_recurrence import ToldLookup
        t = ToldLookup([{"date": "2026-11-22",
                         "title": "Isar Aerospace Begins Construction at Spaceport Nova Scotia",
                         "body": "Isar Aerospace has taken operational control of a dedicated launch "
                                 "complex at Spaceport Nova Scotia and started building its own pad "
                                 "for a launch site build-out."}])
        assert t.get("2026-11-22", "Isar Aerospace starts build-out of its launch site at "
                                   "Spaceport Nova Scotia, advancing Canada").startswith("Isar Aerospace")

    def test_fill_missing_dates_only_adds_days(self):
        from engine.story_recurrence import ToldLookup
        a = ToldLookup([{"date": "2026-11-01", "title": "A b c", "body": "lake text here now"}])
        b = ToldLookup([{"date": "2026-11-01", "title": "A b c", "body": "digest text"},
                        {"date": "2026-11-02", "title": "D e f", "body": "digest two"}])
        a.fill_missing_dates(b)
        assert len(a) == 2
        assert a._by_date["2026-11-01"][0][1] == "lake text here now"


class TestToldRewrittenHeadlines:
    """Dec 1, round two: 42 of the last 60 unquoted notes were headlines the
    digest had rewritten; a third of the words is enough when it is clear."""

    def _lookup(self):
        from engine.story_recurrence import ToldLookup
        return ToldLookup([
            {"date": "2026-11-26", "title": "Europa Clipper Swings Past Earth Toward Jupiter",
             "body": "Europa Clipper flew 3,000 kilometres above Earth for a gravity assist toward Jupiter."},
            {"date": "2026-11-26", "title": "Comet Lemmon brightens past magnitude four",
             "body": "Observers on three continents saw the comet pass magnitude four this week."},
        ])

    def test_a_clear_rewrite_is_found(self):
        got = self._lookup().get(
            "2026-11-26", "NASA's Europa Clipper zooming by Earth on way to Jupiter's icy moon")
        assert got.startswith("Europa Clipper flew")

    def test_an_unclear_one_stays_unquoted(self):
        from engine.story_recurrence import ToldLookup
        t = ToldLookup([
            {"date": "2026-11-22", "title": "AI visual models fail a reverse prediction test",
             "body": "Scientists found AI visual models fail against brain data in a new test."},
            {"date": "2026-11-22", "title": "New pancreatic cancer mechanisms mapped",
             "body": "Scientists discover how pancreatic cancer begins, mapped before tumors form."},
        ])
        assert t.get("2026-11-22",
                     "AI may not work like the human brain after all, scientists discover") == ""

    def test_a_title_that_is_the_whole_item_is_still_quoted(self):
        from engine.story_recurrence import first_told_sentence
        body = ("A team at the Trottier Institute discovered an unusual triple-star system "
                "twenty-eight light-years away.\nSource: [x](https://x.example/a)")
        title = ("A team at the Trottier Institute discovered an unusual triple-star system "
                 "twenty-eight light-years away")
        assert first_told_sentence(body, title).startswith("A team at the Trottier")


class TestRunningStoryThread:
    """Round two: the note measures the update from the newest telling."""

    def test_latest_telling_is_quoted_and_anchors_the_update(self):
        from engine.story_recurrence import annotation_for
        m = {"date": "2026-11-28", "headline": "Mexico seeks talks", "times": 2,
             "best_date": "2026-11-24", "best_headline": "Mexico seeks US talks on airspace"}
        note = annotation_for(m, "Mexico asked for talks on airspace use.",
                              latest="Mexico named three officials to lead the talks.")
        assert "Most recently, on Saturday, November 28: “Mexico named three" in note
        assert "what changed since Saturday" in note

    def test_without_a_later_telling_the_note_is_unchanged(self):
        from engine.story_recurrence import annotation_for
        m = {"date": "2026-11-24", "headline": "h", "times": 1,
             "best_date": "2026-11-24", "best_headline": "h"}
        assert annotation_for(m, "Said once.") == annotation_for(m, "Said once.", latest="")
        assert "Most recently" not in annotation_for(m, "Said once.")

    def test_time_words_are_anchored(self):
        from engine.story_recurrence import annotation_for
        m = {"date": "2026-11-24", "headline": "h", "times": 1,
             "best_date": "2026-11-24", "best_headline": "h"}
        assert "meant the day each one aired" in annotation_for(
            m, "Nvidia announced Rubin HPC on Monday at SC26.")
        assert "meant the day" not in annotation_for(m, "Nvidia announced Rubin HPC at SC26.")

    def test_annotate_articles_threads_from_the_lookup(self):
        from engine.story_recurrence import RecurrenceIndex, ToldLookup, annotate_articles
        idx = RecurrenceIndex([
            {"date": "2026-11-24", "headlines": ["Mexico seeks US talks on SpaceX airspace use"]},
            {"date": "2026-11-28", "headlines": ["Mexico airspace talks with SpaceX begin"]},
        ])
        told = ToldLookup([
            {"date": "2026-11-24", "title": "Mexico seeks US talks on SpaceX airspace use",
             "body": "Mexico asked the US for talks on SpaceX use of its airspace for launches."},
            {"date": "2026-11-28", "title": "Mexico airspace talks with SpaceX begin",
             "body": "Talks between Mexico and US officials on SpaceX airspace use began in Mexico City."},
        ])
        notes = annotate_articles([{"title": "Mexico seeks US talks on SpaceX airspace use again"}],
                                  idx, told=told)
        assert "Most recently, on Saturday, November 28" in notes[0]
