"""An over-long hook is said again in fewer words; the digest stays.

Flagship depth review, Dec 28 2026 (docs/reviews/flagship_depth_review_2026_12_28.md).
A hook 13 characters over the spoken ceiling sent a whole SpaceX digest back,
and the second one dropped the day's six-outlet lead for an old flight.
"""
import datetime as dt
from functools import partial
from pathlib import Path

import pytest

from engine import hook_fit as hf
from engine.titles import SPOKEN_HOOK_MAX_CHARS

ROOT = Path(__file__).resolve().parent.parent

HOOK = ("Tesla could file for a driverless testing permit in California by March, a step required "
        "before nearly 1,200 unsupervised robotaxis can begin paid rides in the state.")
DIGEST = f"""# Tesla Shorts Time
**HOOK:** {HOOK}

### Top News
1. **Tesla Prepares a California Driverless Permit: Reuters**
Tesla told the DMV it plans to seek the permit by March 31. It would cover up to 1,200 cars in
Los Angeles and Oakland. Waymo and Zoox already hold one.
Source: https://www.reuters.com/tesla-permit

2. **{HOOK}**
Another item.
"""
STORY = hf.lead_story_text(DIGEST)
GOOD = "Tesla could file for a California driverless permit by March, a step nearly 1,200 robotaxis need."


def misfit(line, hook=HOOK, story=STORY):
    return hf.misfit(line, hook, story)


class TestWhatAShorterLineMaySay:
    def test_the_same_news_in_fewer_words(self):
        assert len(HOOK) > SPOKEN_HOOK_MAX_CHARS
        assert misfit(GOOD) == ""

    def test_a_name_from_the_story_may_come_in(self):
        assert misfit("Tesla could file for the driverless permit in California that Waymo already holds.") == ""

    @pytest.mark.parametrize("line, why", [
        (HOOK, "characters"),
        ("Tesla could file by March.", "not a sentence"),
        ("**Tesla** could file for a driverless testing permit in California.", "not a sentence"),
        ("Could Tesla file for a driverless testing permit in California by March?", "not one statement"),
        ("Tesla could file for a California driverless permit by March. Robotaxis need it.",
         "not one statement"),
        ("Tesla could file for a California driverless permit covering 1,500 robotaxis.", "1,500"),
        ("Tesla could file for the driverless permit Aurora holds in California.", "Aurora"),
        ("Tesla could file for California's first driverless testing permit by March.", "first"),
        ("California regulators could have approved a Tesla driverless testing permit.", "approv"),
        ("Tesla could file for a California driverless permit for over 1,200 robotaxis.", "limits 1,200"),
        ("Tesla could file for a California driverless permit for 1,200 robotaxis.", "limits 1,200"),
        ("Tesla files for a driverless testing permit in California by March.", "certain"),
        ("Tesla could join Waymo and Zoox, which hold a DMV permit for Los Angeles and Oakland.",
         "something else"),
    ])
    def test_what_is_refused(self, line, why):
        assert why in misfit(line)

    def test_a_refusal_stays_a_refusal(self):
        hook = "Regulators in Norway did not extend the exemption for assisted driving on city streets."
        assert "done" in misfit("Regulators in Norway extend the exemption for assisted driving.", hook, hook)
        assert misfit("Norway's regulators did not extend the assisted driving exemption.", hook, hook) == ""

    # Bench 13: three usable lines a listener would have stumbled over.
    CHIPS = ("Tesla and SpaceX confirmed a $16.8 billion first phase for the Terafab chip plant that will "
             "target more annual AI compute output than the entire planet currently produces.")
    LANES = ("European regulators approved Tesla assisted driving for hands-free city lane changes after the "
             "company showed 79 percent fewer emergency braking events than manual driving.")
    PADS = ("NROL-95's launch and Redwire's Starfall agreement show how national-security and microgravity "
            "hardware are scaling on the same Falcon and Dragon platforms.")

    @pytest.mark.parametrize("hook, line, why", [
        (CHIPS, "Tesla and SpaceX confirmed a 16.8 billion first phase of the Terafab chip plant.", "counts"),
        (CHIPS, "Tesla and SpaceX confirmed a 16.8 billion dollar first phase of the Terafab chip plant.", ""),
        (LANES, "Tesla assisted driving gained European approval for hands-free city lane changes after 79 "
                "percent fewer emergency braking events.", "fewer than what"),
        (LANES, "European regulators approved hands-free city lane changes for Tesla after 79 fewer emergency "
                "braking events than manual driving.", "counts"),
        (PADS, "NROL-95's launch shows how national-security hardware is scaling on those platforms.",
         "points back"),
        (PADS, "NROL-95's launch shows how national-security hardware is scaling on the same Falcon "
               "platforms.", ""),
    ])
    def test_a_line_nothing_was_said_before(self, hook, line, why):
        wrong = misfit(line, hook, hook)
        assert why in wrong if why else wrong == ""

    def test_a_target_is_not_a_forecast(self):
        # Bench 14: "will target more ... than the planet produces" came back as "will top".
        assert "certain" in misfit("Tesla and SpaceX confirmed a $16.8 billion first phase for Terafab that "
                                   "will top the planet's annual AI compute output.", self.CHIPS, self.CHIPS)
        assert "certain" in misfit("Tesla will file for a California driverless permit by March.")
        ahead = "Tesla will open 40 new Supercharger sites in Norway before the end of the summer."
        assert "ahead" in misfit("Tesla opened 40 new Supercharger sites in Norway this summer.", ahead, ahead)
        assert misfit("Tesla is set to open 40 new Supercharger sites in Norway by the end of summer.",
                      ahead, ahead) == ""

    def test_winning_approval_is_being_approved(self):
        line = ("Tesla won European approval for hands-free city lane changes after showing 79 percent fewer "
                "emergency braking events than manual driving.")
        assert misfit(line, self.LANES, self.LANES) == ""
        sought = "Tesla seeks European approval for hands-free city lane changes this winter."
        assert "approv" in misfit("Tesla gained European approval for hands-free city lane changes.",
                                  sought, sought)
        assert "won" in misfit("Tesla won a European contract for hands-free city lane changes.",
                               self.LANES, self.LANES)

    def test_a_clause_told_without_its_without_is_no_reversal(self):
        hook = ("The satellites will test whether solar arrays can run the racks in orbit without any "
                "ties to the grid on the ground.")
        assert misfit("The satellites will test whether solar arrays can run the racks in orbit.", hook, "") == ""

    def test_a_clause_that_goes_takes_its_doubt_with_it(self):
        hook = ("SpaceX recovered both Starship stages on Flight 16, a result that could cut the price of "
                "every later mission for customers.")
        assert misfit("SpaceX recovered both Starship stages on Flight 16.", hook, hook) == ""

    def test_the_month_is_no_doubt(self):
        hook = "Tesla opened a Model Y line in Berlin in May, adding a third shift to the plant."
        assert misfit("Tesla opened a third Model Y shift at its Berlin plant.", hook, hook) == ""


class TestTheCall:
    def test_the_most_faithful_usable_line_is_used(self):
        seen = {}

        def call(prompt, **kwargs):
            seen.update(kwargs, prompt=prompt)
            return ("1. Tesla files for a driverless permit in California by March.\n"
                    "2. Tesla could file for a California permit by March\n"
                    f"3. **HOOK:** “{GOOD}”\n"), {"usage": {}, "model": "grok-4.3"}

        assert hf.shorter_hook(DIGEST, HOOK, call=call) == GOOD
        assert HOOK in seen["prompt"] and "Los Angeles and Oakland" in seen["prompt"]
        assert "HOOK SHAPE" in seen["prompt"] and "90 to 140 characters" in seen["prompt"]
        assert seen["model"] == hf.HOOK_FIT_MODEL

    def test_a_spoken_line_goes_before_a_headline(self):
        headline = "Tesla could file for California driverless testing permit by March, before robotaxis begin rides."
        spoken = "Tesla could file for a driverless testing permit in California by March."
        assert misfit(headline) == misfit(spoken) == ""
        for answer in (f"{headline}\n{spoken}", f"{spoken}\n{headline}"):
            assert hf.shorter_hook(DIGEST, HOOK, call=lambda *a, answer=answer, **k: (answer, {})) == spoken

    @pytest.mark.parametrize("answer", ["", "Sorry, no.", HOOK])
    def test_no_usable_line_is_none(self, answer):
        assert hf.shorter_hook(DIGEST, HOOK, call=lambda *a, **k: (answer, {})) is None

    def test_an_error_is_none(self):
        def call(*a, **k):
            raise RuntimeError("503")
        assert hf.shorter_hook(DIGEST, HOOK, call=call) is None

    def test_no_call_without_a_story_or_the_time(self):
        def call(*a, **k):
            raise AssertionError("asked")
        assert hf.shorter_hook("**HOOK:** " + HOOK, HOOK, call=call) is None
        assert hf.shorter_hook(DIGEST, HOOK, budget_left_s=hf.MIN_BUDGET_S - 1, call=call) is None


class TestTheLineInTheDigest:
    def test_only_the_hook_line_changes(self):
        new = hf.with_hook(DIGEST, HOOK, GOOD)
        assert new.splitlines()[1] == f"**HOOK:** {GOOD}"
        assert new.replace(GOOD, HOOK) == DIGEST
        assert f"2. **{HOOK}**" in new

    def test_a_hook_that_is_not_there_changes_nothing(self):
        assert hf.with_hook(DIGEST, "Another line.", GOOD) is None
        assert hf.with_hook("### Top News\n" + HOOK, HOOK, GOOD) is None


class _Metrics(dict):
    def record(self, key, value):
        self[key] = value


class TestTheRun:
    def _run(self, monkeypatch, line, script=None, digest=DIGEST):
        import run_show
        from engine import generator
        monkeypatch.setattr(generator, "peek_combined_script", lambda: script)
        monkeypatch.setattr(hf, "shorter_hook", lambda *a, **k: line)
        metrics = _Metrics()
        return run_show._shorten_hook(digest, HOOK, metrics), metrics

    def test_the_digest_keeps_everything_but_the_line(self, monkeypatch):
        (digest, hook), metrics = self._run(monkeypatch, GOOD)
        assert hook == GOOD and digest == hf.with_hook(DIGEST, HOOK, GOOD)
        assert metrics == {"digest_hook_shortened": 1}

    @pytest.mark.parametrize("kwargs", [{"line": None}, {"line": GOOD, "script": "Hook. Script."}])
    def test_without_a_line_it_is_as_before(self, monkeypatch, kwargs):
        """No usable line, or a script that already opens on the old one."""
        result, metrics = self._run(monkeypatch, **kwargs)
        assert result == (DIGEST, HOOK) and metrics == {"digest_hook_shortened": 0}

    def test_the_line_is_tried_before_the_digest_is_judged(self):
        """The lints, the recurrence gate and the lead check read the new
        hook; other shows keep the regeneration (byte-identical)."""
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        block = src[src.index('metrics.record("digest_hook_over_length"'):]
        first = block.index("_shorten_hook(")
        assert "if _lead_tokens is not None and not is_deep_dive:" in block[:first]
        assert first < block.index("run_digest_lints(") < block.index("generate_digest_structural_retry")
        assert "_hook_too_long = len(_hook_now) > _HOOK_MAX" in block[first:first + 200]

    def test_a_retry_with_a_long_hook_is_shortened_too(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        block = src[src.index("x_thread = _candidate\n"):]
        assert "if _lead_tokens is not None and len(_retry_hook) > _HOOK_MAX:" in block[:400]


OLD = "Russian jamming is disrupting Starlink terminals in Ukraine while the export rules stay unclear."
DAY = f"""# SpaceX Daily
**HOOK:** {OLD}

### Top News
1. **Russia Says It Jams Starlink Near Kherson**
   Russian units say they blocked Starlink terminals near Kherson again this week.
   Source: https://a.example/jam

2. **SpaceX Launches 27 Satellites From Vandenberg**
   A Falcon 9 carried 27 satellites from Vandenberg on Sunday. It was the first launch from there in
   57 days. The booster landed at sea for the 14th time.
   Source: https://b.example/launch

3. **Texas Agency Backs a Park at Boca Chica**
   State staff want to buy the land for $18 million and vote in January.
   Source: https://c.example/park

### AI & Compute
1. **Colossus Gets a Second Water Plant**
   The plant would clean 13 million gallons a day.
   Source: https://d.example/water

### Also Today
**Launch pad work:** Crews finished the tower at Pad 37.
"""
NEW = "A Falcon 9 flew from Vandenberg on Sunday, the first launch from there in 57 days."
PARK = "Texas state staff want to buy land at Boca Chica for a park, and they vote in January."


def told(line):
    return "Starlink" in line and "jam" in line.lower()


class TestAnotherOpening:
    """The line opens on another of the day's stories; the digest stays."""

    def _open(self, answer, digest=DAY, **kwargs):
        asked = []

        def call(prompt, **k):
            asked.append(prompt)
            return answer, {}
        return hf.other_opening(digest, OLD, told=told, times=4, call=call, **kwargs), asked

    def test_the_new_story_comes_first_and_every_story_stays(self):
        (digest, line), asked = self._open(f"[1] {NEW}\n[2] {PARK}")
        assert line == NEW and digest.splitlines()[1] == f"**HOOK:** {NEW}"
        assert OLD not in digest
        heads = [i.headline for i in hf.numbered_items(digest)]
        assert heads == ["SpaceX Launches 27 Satellites From Vandenberg", "Russia Says It Jams Starlink Near Kherson",
                         "Texas Agency Backs a Park at Boca Chica", "Colossus Gets a Second Water Plant"]
        assert [i.head.strip()[:2] for i in hf.numbered_items(digest)] == ["1.", "2.", "3.", "1."]
        # The call reads the untold stories of the first section and no other.
        assert "[1] SpaceX Launches 27" in asked[0] and "[2] Texas Agency Backs" in asked[0]
        assert "Jams Starlink" not in asked[0].split("The story, by its number:")[1]
        assert "Colossus" not in asked[0] and "4 recent days" in asked[0]
        assert "HOOK SHAPE" in asked[0] and "another of today's stories" in asked[0]

    def test_the_first_usable_line_is_used(self):
        (digest, line), _ = self._open(
            "[1] A Falcon 9 flew 29 satellites from Vandenberg on Sunday after 57 days.\n"
            "[1] Russia jammed Starlink again as a Falcon 9 flew from Vandenberg on Sunday.\n"
            f"[2] {PARK}")
        assert line == PARK
        assert hf.find_lead_item(digest).headline == "Texas Agency Backs a Park at Boca Chica"

    def test_the_story_most_outlets_carry_is_the_only_choice(self):
        """Number three of the section is the day's lead: nothing else opens."""
        (digest, line), asked = self._open(f"[1] {PARK}", lead=3)
        assert line == PARK and hf.find_lead_item(digest).headline.startswith("Texas Agency")
        assert "opens on the story below" in asked[0] and "four versions of it" in asked[0]
        assert "Falcon" not in asked[0].split("The story, by its number:")[1]

    @pytest.mark.parametrize("answer", ["", "No line.", f"[7] {NEW}", NEW, f"[1] {OLD}"])
    def test_no_usable_line_is_none(self, answer):
        assert self._open(answer)[0] is None

    def test_nothing_is_asked_when_every_story_was_told(self):
        only = DAY[:DAY.index("2. **SpaceX")] + DAY[DAY.index("### AI & Compute"):]
        assert self._open(NEW, digest=only) == (None, [])

    @pytest.mark.parametrize("line, why", [
        (NEW, ""),
        ("A Falcon 9 will fly from Vandenberg on Sunday, the first launch in 57 days.", ""),
        ("A Falcon 9 rocket flew the 27 satellites of a Japanese customer from Vandenberg.", "Japanese"),
        ("SpaceX won the race back to Vandenberg with 27 satellites on a Falcon 9.", "won"),
        ("A Falcon 9 carried twenty-seven satellites from Vandenberg on Sunday.", "spells out twenty-seven"),
        ("Rockets keep crews busy at the coast before the holidays while people watch.", "something else"),
    ])
    def test_the_line_says_what_its_own_story_says(self, line, why):
        item = hf.other_stories(DAY, told)[0]
        wrong = hf.read_choices(f"[1] {line}", [item], told)[0][2]
        assert why in wrong if why else wrong == ""


class TestTheCheckerReadsTheNewLine:
    """A new line is read beside its story by the lead's checker (engine/lead_writer.py)."""
    FALSE = "The first Falcon 9 flight from Vandenberg in 57 days put a booster down at sea for the 14th time."

    def _choices(self, check, answer):
        items = hf.other_stories(DAY, told)
        judge = partial(hf.untrue, show_name="SpaceX Daily", episode_date=dt.date(2026, 12, 28), check=check)
        return hf.read_choices(answer, items, told, judge)

    def test_it_reads_each_line_beside_its_story_and_its_refusal_counts(self):
        asked = []

        def check(prompt):
            asked.append(prompt)
            return ('{"wrong": [{"n": 1, "quote": "The booster landed at sea for the 14th time", '
                    '"why": "This booster has landed 14 times."}]}')
        out = self._choices(check, f"[1] {self.FALSE}\n[1] SpaceX won it.\n[2] {PARK}")
        assert [line for line, _, wrong in out if not wrong] == [PARK]
        assert "landed 14 times" in out[0][2] and out[1][2] == "not a sentence"
        # One call; the line the code refused is not in it.
        assert len(asked) == 1 and "SpaceX won it" not in asked[0]
        assert f"1. {self.FALSE}\n2. {PARK}" in asked[0]
        assert "[1] SpaceX Launches 27" in asked[0] and "[2] Texas Agency Backs" in asked[0]
        assert "first launch from there in" in asked[0] and "SpaceX Daily, Monday, December 28, 2026" in asked[0]

    def test_a_refusal_whose_words_the_story_does_not_hold_is_none(self):
        out = self._choices(lambda _: '{"wrong": [{"n": 1, "quote": "words that stand nowhere at all"}]}', f"[1] {NEW}")
        assert out[0][2] == ""

    def test_no_answer_refuses_nothing(self):
        def check(_):
            raise TimeoutError("late")
        assert self._choices(check, f"[1] {NEW}")[0][2] == ""

    def test_no_line_asks_nothing(self):
        assert self._choices(None, "") == [] and self._choices(None, "[1] SpaceX won it.")[0][2]


class TestAnotherOpeningInTheRun:
    MATCH = {"times": 4, "date": "2026-12-27", "headline": "Russia Jams Starlink"}

    class Index:
        def hook_match(self, line):
            return {"times": 4} if told(line) else None

    def _run(self, monkeypatch, answer=(DAY, NEW), script=None):
        import run_show
        from engine import generator
        from engine.lead_story import StoryTokens
        seen = {}

        def other(digest, hook, **kwargs):
            seen.update(kwargs, hook=hook)
            return answer
        monkeypatch.setattr(generator, "peek_combined_script", lambda: script)
        monkeypatch.setattr(hf, "other_opening", other)
        metrics = _Metrics()
        done = run_show._open_on_another_story(
            DAY, OLD, self.MATCH, self.Index(), [], None, StoryTokens([]), metrics,
            show_name="SpaceX Daily", episode_date=dt.date(2026, 12, 28))
        return done, metrics, seen

    def test_the_line_and_the_digest_change_together(self, monkeypatch):
        opened = DAY.replace(OLD, NEW)
        done, metrics, seen = self._run(monkeypatch, (opened, NEW))
        assert done == (opened, NEW) and metrics == {"digest_hook_moved": 1}
        assert seen["times"] == 4 and seen["lead"] == 0 and seen["hook"] == OLD
        assert seen["told"](OLD) and not seen["told"](NEW)
        assert seen["judge"].keywords["show_name"] == "SpaceX Daily" and seen["judge"].keywords["check"]

    @pytest.mark.parametrize("kwargs", [{"answer": None}, {"answer": (DAY, NEW)}, {"script": "Hook. Script."}])
    def test_otherwise_the_digest_goes_back_as_before(self, monkeypatch, kwargs):
        """No line, a line that is not the digest's own, a script already written."""
        done, metrics, _ = self._run(monkeypatch, **kwargs)
        assert done == (DAY, "") and metrics == {"digest_hook_moved": 0}

    def test_a_failure_costs_nothing(self, monkeypatch):
        import run_show
        assert run_show._open_on_another_story(
            DAY, OLD, self.MATCH, None, None, None, None, _Metrics(), show_name="SpaceX Daily",
            episode_date=dt.date(2026, 12, 28)) == (DAY, "")

    def test_it_comes_before_the_lints_and_only_on_a_lead_story_show(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        block = src[src.index("        _hook_recurrence = None\n        _hr_hook"):]
        opened = block.index("_open_on_another_story(")
        assert "if _hook_recurrence and _lead_tokens is not None:" in block[opened - 120:opened]
        assert opened < block.index("run_digest_lints(") < block.index("generate_digest_structural_retry")
        assert "_hook_now, _hook_too_long, _hook_recurrence = _other_hook, False, None" in block[opened:opened + 500]


class TestTheItemThatMoves:
    def test_the_rest_keep_their_order(self):
        from engine.hook_item import promote_item
        moved = promote_item(DAY, "Texas Agency Backs a Park at Boca Chica")
        assert [i.headline.split()[0] for i in hf.numbered_items(moved)] == ["Texas", "Russia", "SpaceX", "Colossus"]
        assert sorted(moved.split()) == sorted(DAY.split())

    @pytest.mark.parametrize("headline", ["Russia Says It Jams Starlink Near Kherson", "Nowhere",
                                          "Colossus Gets a Second Water Plant"])
    def test_first_already_or_in_no_such_section(self, headline):
        from engine.hook_item import promote_item
        assert promote_item(DAY, headline) == DAY


class TestTheBench:
    def test_past_long_hooks_are_found_newest_first(self, monkeypatch, tmp_path):
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        import lead_bench
        monkeypatch.setattr(lead_bench, "ROOT", tmp_path)
        for show, name, hook in (
                ("spacex", "SpaceX_Daily_Ep185_20261207", HOOK), ("spacex", "SpaceX_Daily_Ep186_20261208", GOOD),
                ("tesla_shorts_time", "Tesla_Shorts_Time_Pod_Ep697_20261216", HOOK),
                ("spacex", "SpaceX_Daily_Ep142_20261026", HOOK)):
            folder = tmp_path / "digests" / show
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{name}.md").write_text(DIGEST.replace(HOOK, hook), encoding="utf-8")
        assert [p.stem[-8:] for p in lead_bench.long_hooks(2)] == ["20261216", "20261207"]
        assert [p.stem[-8:] for p in lead_bench.digests(3)] == ["20261216", "20261208", "20261207"]

    def test_a_past_digest_opens_on_another_of_its_stories(self, monkeypatch, tmp_path):
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        import lead_bench
        from engine import generator
        monkeypatch.setattr(lead_bench, "ROOT", tmp_path)
        checks = []

        def grok(prompt, **k):
            if "THE ARTICLES" in prompt:
                checks.append(prompt)
                return '{"wrong": []}', {}
            return f"[2] {NEW}\n[2] No.", {}
        monkeypatch.setattr(generator, "_call_grok", grok)
        folder = tmp_path / "digests" / "spacex"
        folder.mkdir(parents=True)
        (tmp_path / "shows").symlink_to(ROOT / "shows")
        (folder / "SpaceX_Daily_Ep206_20261228.md").write_text(DAY, encoding="utf-8")
        (folder / "spacex_content_tracker.json").write_text('{"episodes": []}', encoding="utf-8")
        text = lead_bench.other_report(lead_bench.digests(1)[0])
        assert f"--- used ({len(NEW)}): {NEW}" in text and "REFUSED: not a sentence" in text
        assert "item 1 now: SpaceX Launches 27 Satellites" in text
        assert len(checks) == 1  # asked once, printed from the same answer

    @pytest.mark.parametrize("wrong, verdict", [
        ("", "right"), ('{"n": 1, "quote": "Russian units say they blocked", "why": "Russia says so."}', "UNTRUE")])
    def test_a_past_opening_line_is_read_beside_its_story(self, monkeypatch, tmp_path, wrong, verdict):
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        import lead_bench
        from engine import generator
        monkeypatch.setattr(lead_bench, "ROOT", tmp_path)
        monkeypatch.setattr(generator, "_call_grok", lambda prompt, **k: (f'{{"wrong": [{wrong}]}}', {}))
        folder = tmp_path / "digests" / "spacex"
        folder.mkdir(parents=True)
        (tmp_path / "shows").symlink_to(ROOT / "shows")
        path = folder / "SpaceX_Daily_Ep206_20261228.md"
        path.write_text(DAY, encoding="utf-8")
        text = lead_bench.opening_report(path)
        assert f"| {verdict} |" in text and OLD in text
        assert ("its story: Russia Says It Jams" in text) == bool(wrong)
