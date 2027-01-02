"""Every line of a flagship digest is read beside its page (Dec 30 2026).

Tesla Ep710 aired two sentences that the pages they cite contradict: robots
that are expected to ship told as shipped, and a sales figure for 2025 told
as 2026. No writer had written either, so the writers' checker never saw them
(engine/second_reading.py; docs/reviews/flagship_depth_review_2026_12_28.md).
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import pytest
import yaml

from engine import second_reading as sr
from engine.config import load_config

ROOT = Path(__file__).resolve().parent.parent
DAY = dt.date(2026, 12, 29)
PROBE = "https://news.example.com/probe"
ROBOTS = "https://journal.example.com/robots"
CARS = "https://gadget.example.com/ev-sales-2025"
POST = "https://x.com/someone/status/1"

DIGEST = f"""# Tesla Shorts Time
> **Regulators widened the door-handle probe.**

### Top 12 News Items
1. **Regulators widen the door-handle probe** — Example News
   The agency widened its probe to 3.7 million vehicles on Monday. Source: [news.example.com]({PROBE})

2. **China ships 50,000 humanoids as Optimus stays years out** — Journal
   China has shipped 50,000 humanoid robots while Tesla Optimus remains years from public sales. Investors fear a bubble. Source: [journal.example.com]({ROBOTS})

3. **Owner praises the parking view** — Someone
   The owner called the new parking view a joy to use. Source: [x.com]({POST})

---
## Short Spot
**BYD overtakes Tesla with 2.26 million vehicles in 2026** — gadget
BYD sold 2.26 million battery-electric vehicles in 2026. Source: [gadget.example.com]({CARS})

---
### Market Watch
TSLA is at $385.83.
"""
CLAIMS = [
    {"id": "lead1", "episode_span": "The agency widened its probe to 3.7 million vehicles on Monday.",
     "source_url": PROBE},
    {"id": "cov3", "episode_span": "Investors fear a bubble.", "source_url": ROBOTS},
]
ARTICLES = [
    {"url": PROBE, "title": "Probe widened", "source_name": "Example News", "full_text": "The agency said so. " * 20},
    {"url": ROBOTS, "title": "China ships 50,000 humanoid robots", "source_name": "Journal",
     "full_text": "China’s roughly 50,000 humanoid robots expected to ship this year have stirred fears of a bubble. " * 4},
    {"url": CARS, "title": "BYD overtakes Tesla in global EV sales for 2025", "source_name": "Gadget", "description": ""},
    {"url": POST, "title": "Someone", "source_kind": "x_post", "description": "The new parking view is a joy to use."},
]
SHIPPED = "China has shipped 50,000 humanoid robots while Tesla Optimus remains years from public sales."
SOLD = "BYD sold 2.26 million battery-electric vehicles in 2026."
EXPECTED = "roughly 50,000 humanoid robots expected to ship this year"
YEAR = "BYD overtakes Tesla in global EV sales for 2025"


def the_lines(prompt: str) -> list[str]:
    """The numbered lines the checker is shown."""
    return re.findall(r"^\d+\. (.*)$", prompt.split("THE ITEM\n")[1].split("\n\nTHE ARTICLES")[0], re.M)


class Checker:
    """Refuses the lines it is told to, each with the words that are to show it."""

    def __init__(self, faults: dict[str, str]):
        self.faults, self.prompts = faults, []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return json.dumps({"wrong": [
            {"n": n, "quote": self.faults[line], "why": "the page says something else"}
            for n, line in enumerate(the_lines(prompt), 1) if line in self.faults]})


def writer(by_words: dict[str, list[tuple[int, str]]]):
    """Answers with the lines filed under words of the item it is shown."""
    def _write(prompt: str) -> str:
        lines = next((v for k, v in by_words.items() if k in prompt), [])
        return json.dumps({"lines": [{"n": n, "text": text} for n, text in lines]})
    return _write


def read(check, write=writer({}), *, digest=DIGEST, claims=CLAIMS, articles=ARTICLES, **kw):
    return sr.read_again(digest, claims=[dict(c) for c in claims], articles=[dict(a) for a in articles],
                         show_name="Tesla Shorts Time", episode_date=DAY, check=check, write=write, **kw)


class TestWhatIsRead:
    def test_a_story_a_writer_told_is_read_for_its_headline_only(self):
        stories, unseen = sr.to_read(DIGEST, claims=CLAIMS, articles=ARTICLES)
        first = next(s for s in stories if s.finished)
        assert first.lead and first.shown == ["Regulators widen the door-handle probe"]
        assert first.sources[0].text == "The agency widened its probe to 3.7 million vehicles on Monday."
        assert unseen == []

    def test_everything_else_is_read_beside_the_page_it_cites(self):
        stories = {s.name: s for s in sr.to_read(DIGEST, claims=CLAIMS, articles=ARTICLES)[0]}
        robots = stories["China ships 50,000 humanoids as Optimus stays years out"]
        # An entry of the model's own ("cov3") is no reading.
        assert robots.unread == {robots.headline, SHIPPED, "Investors fear a bubble."}
        assert [x.url for x in robots.sources] == [ROBOTS]
        assert stories["Owner praises the parking view"].sources[0].post
        # Its page did not open, and its headline alone shows the year.
        assert stories["BYD overtakes Tesla with 2.26 million vehicles in 2026"].sources[0].title == YEAR
        assert not any("385.83" in line for s in stories.values() for line in s.lines)

    def test_a_story_whose_page_the_run_does_not_hold_is_named(self):
        done = read(Checker({}), articles=[a for a in ARTICLES if a["url"] != ROBOTS])
        assert done.unseen == ["China ships 50,000 humanoids as Optimus stays years out"]
        assert done.digest == DIGEST and done.metrics["second_reading_unseen"] == 1

    def test_two_sentences_of_a_writer_on_one_line_are_read(self):
        known = sr.vouched([{"id": "essay5", "episode_span": "It stands about a foot off at the top of a Saturn V."},
                            {"id": "essay6", "episode_span": "The crawler then drives away."},
                            {"id": "item2-1", "episode_span": "It weighs a lot."},
                            {"id": "4", "episode_span": "The model says so itself."}])
        assert len(known) == 3
        assert not sr._unread("It stands about a foot off at the top of a Saturn V. The crawler then drives away.", known)
        assert sr._unread("It stands about a foot off at the top of a Saturn V, and then it falls over.", known)
        assert sr._unread("The model says so itself.", known)

    def test_posts_and_headlines_are_read_together_and_pages_alone(self):
        check = Checker({})
        read(check)
        assert sorted(len(the_lines(p)) for p in check.prompts) == [1, 2, 2, 3]

    def test_it_opens_a_page_the_run_has_not_read(self):
        opened = []

        def fetch_more(group):
            opened.extend(a["url"] for a in group)
            group[0]["lead_text"] = "BYD sold 2,256,714 fully electric vehicles in 2025. " * 6

        check = Checker({})
        read(check, fetch_more=fetch_more)
        assert opened == [CARS]
        assert any("2,256,714" in p for p in check.prompts)


class TestWhatIsPutRight:
    GOOD = "China is expected to ship about 50,000 humanoid robots this year, while Optimus stays years from public sales."

    def test_a_wrong_line_is_written_again_from_its_page(self):
        done = read(Checker({SHIPPED: EXPECTED}), writer({"humanoid": [(1, self.GOOD)]}))
        assert self.GOOD in done.digest and SHIPPED not in done.digest
        assert "Investors fear a bubble. Source: [journal.example.com]" in done.digest
        entry = next(c for c in done.claims if c["id"] == "reread1")
        assert (entry["episode_span"], entry["source_url"], entry["supporting_quote"]) == (self.GOOD, ROBOTS, EXPECTED)
        assert (done.metrics["second_reading_wrong"], done.metrics["second_reading_corrected"]) == (1, 1)

    def test_its_headline_may_be_said_again_with_it(self):
        done = read(Checker({SHIPPED: EXPECTED}), writer({"humanoid": [
            (0, "China expects to ship 50,000 humanoids this year"), (1, self.GOOD)]}))
        assert "2. **China expects to ship 50,000 humanoids this year** — Journal" in done.digest
        assert done.metrics["second_reading_corrected"] == 1  # what was found wrong is counted

    def test_a_year_is_put_right_from_a_headline_alone(self):
        done = read(Checker({SOLD: YEAR}), writer({"BYD": [(1, "BYD sold more electric vehicles than Tesla in 2025.")]}))
        assert "BYD sold more electric vehicles than Tesla in 2025." in done.digest and SOLD not in done.digest

    @pytest.mark.parametrize("text", [
        "", SHIPPED, "China is expected to ship 60,000 humanoid robots this year.",
        "China and Boston Dynamics are expected to ship humanoid robots this year."])
    def test_what_cannot_be_put_right_goes(self, text):
        done = read(Checker({SHIPPED: EXPECTED}), writer({"humanoid": [(1, text)]}))
        assert "humanoid robots" not in done.digest
        assert "2. **China ships 50,000 humanoids as Optimus stays years out** — Journal\n   Investors fear a bubble." in done.digest
        assert done.metrics["second_reading_left_out"] == 1

    def test_the_new_line_is_read_once_more(self):
        check = Checker({SHIPPED: EXPECTED, self.GOOD: EXPECTED})
        done = read(check, writer({"humanoid": [(1, self.GOOD)]}))
        assert self.GOOD not in done.digest and SHIPPED not in done.digest

    def test_what_is_still_wrong_goes_back_once(self):
        """A trial line put the robots right and kept "years from public sales",
        which the page puts at one; the story was lost with it."""
        still = "China is expected to ship about 50,000 humanoid robots this year, and Optimus is years away."
        asked = []

        def _write(prompt):
            asked.append(prompt)
            return json.dumps({"lines": [{"n": 1, "text": self.GOOD if still in prompt else still}]})

        done = read(Checker({SHIPPED: EXPECTED, still: EXPECTED}), _write)
        assert self.GOOD in done.digest and still not in done.digest and len(asked) == sr.ROUNDS == 2
        assert f"1. {still} [WRONG:" in asked[1] and SHIPPED not in asked[1]

    def test_a_line_that_cannot_be_used_goes_back_with_the_reason(self):
        asked = []

        def _write(prompt):
            asked.append(prompt)
            return json.dumps({"lines": [{"n": 1, "text": self.GOOD if asked[1:] else self.GOOD.replace("50", "60")}]})

        assert self.GOOD in read(Checker({SHIPPED: EXPECTED}), _write).digest
        assert "And not this either (figure: 60,000): China is expected to ship about 60,000" in asked[1]

    def test_the_same_mistake_in_another_line_goes_with_it(self):
        """The checker names a mistake once: BYD's headline lost its wrong year
        and the sentence under it kept one."""
        headline = "BYD overtakes Tesla with 2.26 million vehicles in 2026"

        def _check(prompt):
            lines = the_lines(prompt)
            return Checker({next((x for x in (headline, SOLD) if x in lines), ""): YEAR})(prompt)

        def _write(prompt):
            line = 0 if headline in prompt else 1
            return json.dumps({"lines": [{"n": line, "text": (headline, SOLD)[line].replace("2026", "2025")}]})

        done = read(_check, _write)
        assert "**BYD overtakes Tesla with 2.26 million vehicles in 2025** — gadget" not in done.digest  # not the page's figure
        page = [dict(a, title=f"{YEAR} with 2.26 million") if a["url"] == CARS else a for a in ARTICLES]
        done = read(_check, _write, articles=page)
        assert "**BYD overtakes Tesla with 2.26 million vehicles in 2025** — gadget" in done.digest
        assert SOLD.replace("2026", "2025") in done.digest and SOLD not in done.digest
        assert done.metrics["second_reading_corrected"] == done.metrics["second_reading_wrong"] == 2

    def test_a_story_with_nothing_left_goes_with_its_headline_and_its_section(self):
        done = read(Checker({SOLD: YEAR, SHIPPED: EXPECTED, "Investors fear a bubble.": EXPECTED}))
        assert "Short Spot" not in done.digest and "BYD" not in done.digest and "humanoid" not in done.digest
        assert "2. **Owner praises the parking view** — Someone" in done.digest
        assert "### Market Watch\nTSLA is at $385.83." in done.digest

    def test_the_lead_is_never_left_out_whole(self):
        told = CLAIMS[0]["episode_span"]
        done = read(Checker({told: "The agency said so."}), claims=[])
        assert told in done.digest and done.metrics["second_reading_wrong"] == 1

    def test_a_headline_nobody_could_better_stays(self):
        headline = "Regulators widen the door-handle probe"
        done = read(Checker({headline: "widened its probe to 3.7 million vehicles on Monday"}))
        assert done.digest == DIGEST
        assert any(line.startswith(f"WRONG: {headline}") and line.endswith("it stays") for line in sr.report_lines(done))


class TestWhatCountsAsWrong:
    def test_only_a_lines_own_page_can_show_it_wrong(self):
        # The posts are read together, and so are the headlines.
        post = "The owner called the new parking view a joy to use."
        other = {"url": "https://x.com/another/status/2", "title": "Another", "source_kind": "x_post",
                 "description": "I sold the car last week and regret it."}
        digest = DIGEST.replace("\n---\n## Short Spot", "\n4. **Another sells** — Another\n   Another owner sold the car. "
                                f"Source: [x.com]({other['url']})\n\n---\n## Short Spot")
        done = read(Checker({post: "I sold the car last week and regret it."}), digest=digest, articles=ARTICLES + [other])
        assert done.digest == digest and done.metrics["second_reading_wrong"] == 0

    def test_words_that_stand_nowhere_show_nothing(self):
        done = read(Checker({SHIPPED: "the robots were never built at all"}))
        assert done.digest == DIGEST

    def test_a_checker_that_does_not_answer_changes_nothing(self):
        def _down(_prompt):
            raise TimeoutError("no answer")
        assert read(_down).digest == DIGEST

    def test_a_line_known_to_be_wrong_does_not_ship_for_want_of_a_writer(self):
        def _down(_prompt):
            raise TimeoutError("no answer")
        headline = "China ships 50,000 humanoids as Optimus stays years out"
        done = read(Checker({SHIPPED: EXPECTED, headline: EXPECTED}), _down)
        assert SHIPPED not in done.digest
        # A headline is never empty.
        assert f"2. **{headline}** — Journal\n   Investors fear a bubble." in done.digest

    def test_what_came_before_a_failure_is_kept(self):
        good, asked = TestWhatIsPutRight.GOOD, []

        def _write(_prompt):
            asked.append(1)
            if asked[1:]:
                raise TimeoutError("no answer")
            return json.dumps({"lines": [{"n": 1, "text": good}]})
        bubble = "Investors fear a bubble."
        done = read(Checker({SHIPPED: EXPECTED, bubble: EXPECTED}), _write)
        assert good in done.digest and bubble not in done.digest


class TestTheRun:
    def test_the_flagships_opt_in_and_no_other_show(self):
        on = {p.stem for p in (ROOT / "shows").glob("*.yaml")
              if not p.name.startswith("_") and (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("second_reading")}
        # Jan 1 2027: the two science shows as well (non-flagship review).
        # Jan 2 2027: Models & Agents (tests/test_open_items_2027_01_02.py).
        assert on == {"spacex", "tesla", "planetterrian", "fascinating_frontiers", "models_agents"}
        assert load_config(ROOT / "shows" / "tesla.yaml").second_reading is True
        assert load_config(ROOT / "shows" / "omni_view.yaml").second_reading is False

    def test_it_runs_when_every_writer_is_done_and_before_the_opening_line(self):
        source = (ROOT / "run_show.py").read_text(encoding="utf-8")
        essay, again, opening = (source.index(x) for x in (
            "x_thread, _essay_pages = _write_essay(", "x_thread = _read_again(", "x_thread = _true_opening("))
        assert essay < again < opening
        assert 'if getattr(config, "second_reading", False) and not is_deep_dive:' in source[essay:again]

    def test_it_never_costs_an_episode(self, monkeypatch):
        import run_show
        from engine.metrics import PipelineMetrics

        metrics = PipelineMetrics("tesla", 1)
        config = load_config(ROOT / "shows" / "tesla.yaml")
        monkeypatch.setattr(run_show, "_why_not_rewritten", lambda _s: "")
        monkeypatch.setattr(sr, "read_again", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
        assert run_show._read_again(DIGEST, config, metrics, articles=ARTICLES, episode_date=DAY) == DIGEST
        monkeypatch.setattr(run_show, "_why_not_rewritten", lambda _s: "no time left")
        assert run_show._read_again(DIGEST, config, metrics, articles=ARTICLES, episode_date=DAY) == DIGEST

    def test_its_ledger_is_the_one_the_gate_reads(self, monkeypatch):
        import run_show
        from engine import claims
        from engine.metrics import PipelineMetrics

        good = TestWhatIsPutRight.GOOD
        monkeypatch.setattr(run_show, "_why_not_rewritten", lambda _s: "")
        monkeypatch.setattr(run_show, "_story_askers", lambda *a: {
            "research": None, "check": Checker({SHIPPED: EXPECTED}), "write": writer({"humanoid": [(1, good)]})})
        claims.restore_stashed_claims([dict(c) for c in CLAIMS])
        try:
            metrics = PipelineMetrics("tesla", 1)
            out = run_show._read_again(DIGEST, load_config(ROOT / "shows" / "tesla.yaml"), metrics,
                                       articles=[dict(a, lead_text=a.get("full_text") or "") for a in ARTICLES
                                                 if a["url"] != CARS], episode_date=DAY)
            assert good in out
            assert [c["id"] for c in claims.peek_stashed_claims()] == ["lead1", "cov3", "reread1"]
        finally:
            claims.restore_stashed_claims(None)

    def test_the_bench_reads_published_digests_only_when_asked(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/item-bench.yml").read_text(encoding="utf-8"))
        steps = {s.get("name"): s for s in workflow["jobs"]["bench"]["steps"]}
        assert steps["Read again what no writer told"]["if"] == "${{ inputs.standing }}"
        assert steps["Hand the checker its exam"]["if"] == steps["Write the short items of past days"]["if"] == (
            "${{ !inputs.standing }}")
