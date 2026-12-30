"""Guards for the story-led long-form body (engine/story_body.py, Dec 1 2026)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from engine import story_body as sb
from engine.scene_briefs import EACH_ALONE, NOTHING_TO_READ
from engine.titles import ELLIPSIS, STORY_LABEL_MAX

CHAPTERS = {"chapters": [
    {"startTime": 0.0, "title": "Introduction"},
    {"startTime": 22.4, "title": "Top Story"},
    {"startTime": 63.6, "title": "CXMT Starts 32 Gb DDR5 Memory Volume Production"},
    {"startTime": 170.4, "title": "Cerebras and NVIDIA Collaborate to Accelerate Agentic Inference"},
    {"startTime": 182.6, "title": "Neighbors of proposed TSMC site speak out"},
    {"startTime": 266.7, "title": "Data centers turn to sustainability to unlock faster delivery"},
    {"startTime": 446.9, "title": "Nvidia China chip export controls: new cloud checks"},
    {"startTime": 530.5, "title": "Also Today"},
    {"startTime": 570.4, "title": "The Teardown"},
    {"startTime": 700.4, "title": "On the Horizon"},
    {"startTime": 725.2, "title": "Closing"},
]}
DUR = 808.0


def _cfg(mode="ab", slug="ai_chips"):
    return SimpleNamespace(slug=slug, name="AI Chips", youtube=SimpleNamespace(
        long_form_story_body=mode, scene_briefs_enabled=False,
        grok_image_descriptor="photo"))


def _shots(windows):
    return {i: [Path(f"grok_{i:02d}_{k}.jpeg") for k in range(w.shots)]
            for i, w in enumerate(windows) if w.shots}


class TestSwitch:
    def test_off_is_nothing(self):
        assert sb.wants_story_body(_cfg("off"), 71) is None
        assert sb.plan(_cfg("off"), episode_num=71, chapters=CHAPTERS,
                       audio_duration_s=DUR, headlines=[]).as_metric() == {}

    def test_ab_is_a_hash_with_both_arms(self):
        arms = {sb.arm_for("ai_chips", ep) for ep in range(1, 40)}
        assert arms == {True, False}
        # Its own salt: not the motion opening's arm.
        from engine.long_form_motion import arm_for as motion_arm
        assert any(sb.arm_for("ai_chips", e) != motion_arm("ai_chips", e)
                   for e in range(1, 40))

    def test_unknown_mode_is_off(self):
        assert sb.mode(_cfg("maybe")) == "off"


class TestWindows:
    def test_pictures_follow_airtime(self):
        ws = sb.plan_windows(CHAPTERS, DUR)
        by = {w.title: w.shots for w in ws}
        assert by["Introduction"] == 0 and by["Also Today"] == 0 and by["Closing"] == 0
        assert by["Data centers turn to sustainability to unlock faster delivery"] == \
            sb.MAX_SHOTS_PER_STORY
        # 84 s: five cuts in an episode this long, and never more pictures.
        assert by["Neighbors of proposed TSMC site speak out"] == 5
        # Told in 12 s, under its own headline: one picture, and its own.
        assert by["Cerebras and NVIDIA Collaborate to Accelerate Agentic Inference"] == 1
        assert by["Top Story"] >= sb.LEAD_MIN_SHOTS
        assert sum(w.shots for w in ws) <= sb.MAX_TOTAL_SHOTS

    def test_budget_is_respected(self):
        ws = sb.plan_windows(CHAPTERS, DUR, max_total=8)
        assert sum(w.shots for w in ws) <= 8
        assert all(w.shots >= 1 for w in ws if w.title == "The Teardown")


class TestSchedule:
    def test_a_story_shows_only_its_own_pictures(self):
        ws = sb.plan_windows(CHAPTERS, DUR)
        shots = _shots(ws)
        plan = sb.plan_story_schedule(ws, shots, [Path("lib.jpeg")], DUR)
        assert abs(sum(d for _p, d in plan) - DUR) < 1.0
        assert len(plan) <= sb.MAX_SLOTS
        t = 0.0
        for path, d in plan:
            mid = t + d / 2
            wi = next(i for i, w in enumerate(ws) if w.start <= mid < w.end)
            if wi in shots:
                assert path in shots[wi], (path, ws[wi].title)
            t += d

    def test_intro_opens_on_the_lead_story(self):
        ws = sb.plan_windows(CHAPTERS, DUR)
        shots = _shots(ws)
        plan = sb.plan_story_schedule(ws, shots, [], DUR)
        lead = min(shots)
        assert plan[0][0] in shots[lead]

    def test_never_the_same_picture_twice_in_a_row_inside_a_story(self):
        ws = sb.plan_windows(CHAPTERS, DUR)
        plan = sb.plan_story_schedule(ws, _shots(ws), [], DUR)
        repeats = sum(1 for a, b in zip(plan, plan[1:]) if a[0] == b[0])
        assert repeats == 0

    def test_owner_map_pairs_by_prompt_index(self):
        m = sb.shot_owner_map([Path("grok_00.jpeg"), Path("grok_02.jpeg")], [3, 3, 5])
        assert m == {3: [Path("grok_00.jpeg")], 5: [Path("grok_02.jpeg")]}


class TestLabels:
    def test_labels_are_whole_and_skip_structure(self):
        ws = sb.plan_windows(CHAPTERS, DUR)
        labels = sb.story_labels(ws)
        texts = [t for _s, _e, t in labels]
        assert "Top Story" not in texts and "Closing" not in texts
        for s, e, t in labels:
            assert len(t) <= STORY_LABEL_MAX and not t.endswith(ELLIPSIS)
            assert e - s >= 8.0

    def test_a_label_never_outlives_its_story(self):
        """AI Chips Ep096: one chapter ran for 404 s over several stories."""
        w = sb.StoryWindow(60.0, 464.0, "Musk Says SpaceX Uses 220,000 Nvidia GPUs", shots=6)
        (start, end, _text), = sb.story_labels([w])
        assert round(end - start, 1) == 75.0 and start < 65.0

    def test_label_waits_for_the_card(self):
        ws = sb.plan_windows(CHAPTERS, DUR)
        lab = {t: s for s, _e, t in sb.story_labels(ws)}
        # Fits the 48-char card: starts after it.
        assert lab["CXMT Starts 32 Gb DDR5 Memory Volume Production"] > 63.6 + 4.0
        # Too long for a card: starts at once.
        assert lab["Data centers turn to sustainability to unlock faster delivery"] < 266.7 + 1.0


class TestBriefsFallback:
    def test_shape_matches_the_request_without_a_model(self):
        briefs, model = sb.generate_shot_briefs(
            [("CXMT starts DDR5 memory production in Hefei", 3),
             ("Neighbors of a proposed TSMC site speak out", 2)], enabled=False)
        assert not model
        assert [len(b) for b in briefs] == [3, 2]
        assert len(set(briefs[0])) == 3

    def test_a_story_one_shot_short_is_seen_from_another_place(self, monkeypatch):
        """Models & Agents Ep276 (Dec 28 2026 rehearsal): the model wrote 31 of
        33 shots, the bare headline filled the other two, and both drew a man
        in a suit with a tablet on a show whose style line asks for neither."""
        import json
        door = "a glass office lobby at noon with a camera above the door, wide view"
        monkeypatch.setattr("engine.generator._call_grok", lambda *a, **k: (json.dumps(
            [[door], ["a wooden bench of hand tools under a window, low angle",
                      "a chisel lifting a curl from a plank, close up"]]), {}))
        briefs, model = sb.generate_shot_briefs(
            [("Transmit Security buys RainGuard", 3), ("Mistral 5 Nano gains 11 points", 2)])
        assert model and [len(b) for b in briefs] == [3, 2]
        assert briefs[0][0] == door and len(set(briefs[0])) == 3
        assert all(b.startswith(door + ", ") for b in briefs[0][1:])
        assert not any("RainGuard" in b for b in briefs[0])

    SCENES = ["a wide red desert valley at dawn seen from a ridge",
              "close view of a silver spacecraft panel in hard sunlight",
              "technicians in white coats around a gold foil lander indoors",
              "a radio dish turning under stars, low angle",
              "ice crystals on dark rock beside a rover wheel, macro",
              "a rocket standing on its pad at blue hour, wide view",
              "a hangar door opening on a white capsule, morning light"]

    def _asked(self, monkeypatch, answers):
        asked = []

        def call(prompt, **kw):
            asked.append(prompt)
            answer = answers[len(asked) - 1]
            if isinstance(answer, Exception):
                raise answer
            return answer, {}

        monkeypatch.setattr("engine.generator._call_grok", call)
        return asked

    def test_every_scene_is_read_by_its_number(self, monkeypatch):
        """Out of order, and one left out: none of the others may move up."""
        import json
        s = self.SCENES
        self._asked(monkeypatch, [json.dumps(
            {"2.2": s[4], "1.1": s[0], "2.1": s[3], "1.3": s[2]})])
        briefs, model = sb.generate_shot_briefs([("Mars rover", 3), ("Dish", 2)])
        assert model
        assert briefs[0][0] == s[0] and briefs[0][2] == s[2]
        assert briefs[1] == [s[3], s[4]]
        assert briefs[0][1].startswith((s[0], s[2]))    # the neighbour's, moved

    def test_scenes_left_out_are_asked_for_and_the_written_ones_stay(self, monkeypatch):
        """Fascinating Frontiers Ep294 (Dec 28 2026 rehearsal): one scene a
        story came back, 10 for 22 places, and the ten were thrown away: the
        whole video was drawn from its headlines."""
        import json
        s = self.SCENES
        asked = self._asked(monkeypatch, [
            json.dumps([[s[0]], [s[3]]]),
            json.dumps({"1.2": s[1], "1.3": s[2], "2.2": s[4], "2.1": s[6]})])
        briefs, model = sb.generate_shot_briefs(
            [("Mars rover", 3), ("Dish", 2)],
            passages=[["the valley", "its panel", "the lander"], ["the dish", "the ice"]])
        assert model and briefs == [[s[0], s[1], s[2]], [s[3], s[4]]]
        assert len(asked) == 2
        assert "each of the numbers 1.2, 1.3, 2.2:" in asked[1]
        assert f"1.1 {s[0]}" in asked[1] and "its panel" in asked[1]
        assert NOTHING_TO_READ in asked[0] and "something in it to read" in asked[1]
        assert all(prompt.endswith(EACH_ALONE) for prompt in asked)

    def test_what_was_written_survives_a_second_call_that_fails(self, monkeypatch):
        import json
        s = self.SCENES
        self._asked(monkeypatch, [json.dumps({"1.1": s[0]}), TimeoutError("slow")])
        briefs, model = sb.generate_shot_briefs([("Mars rover", 3), ("Dish found", 2)])
        assert not model                                 # one of five
        assert [len(b) for b in briefs] == [3, 2]
        assert briefs[0][0] == s[0] and all(b.startswith(s[0]) for b in briefs[0])
        assert len(set(briefs[0])) == 3

    def test_one_or_two_missing_are_not_worth_a_second_call(self, monkeypatch):
        import json
        s = self.SCENES
        asked = self._asked(monkeypatch, [json.dumps({"1.1": s[0], "1.3": s[2], "2.1": s[3]})])
        briefs, model = sb.generate_shot_briefs([("Mars rover", 3), ("Dish", 2)])
        assert len(asked) == 1 and model and [len(b) for b in briefs] == [3, 2]

    def test_a_story_with_no_scene_at_all_is_asked_for(self, monkeypatch):
        import json
        s = self.SCENES
        asked = self._asked(monkeypatch, [
            json.dumps({"1.1": s[0], "1.2": s[1]}), json.dumps({"2.1": s[5]})])
        briefs, _model = sb.generate_shot_briefs([("Mars rover", 2), ("Rocket", 1)])
        assert len(asked) == 2 and briefs == [[s[0], s[1]], [s[5]]]

    def test_an_answer_cut_off_keeps_its_finished_scenes(self, monkeypatch):
        import json
        s = self.SCENES
        cut = json.dumps({"1.1": s[0], "1.2": s[1], "1.3": s[2]})[:-30]
        asked = self._asked(monkeypatch, [cut])
        briefs, model = sb.generate_shot_briefs([("Mars rover", 3)])
        assert len(asked) == 1 and model and briefs[0][:2] == [s[0], s[1]]

    def test_plan_in_the_arm_flattens_in_story_order(self):
        out = sb.plan(_cfg("on"), episode_num=71, chapters=CHAPTERS,
                      audio_duration_s=DUR, headlines=[])
        assert out.active and len(out.briefs) == len(out.owners) == len(out.contexts)
        assert out.owners == sorted(out.owners)
        # "on" is never the A/B's story arm (Dec 2 2026): its own label.
        assert out.as_metric()["long_form_story_body"] == "story_body_on"
        assert out.as_metric()["long_form_story_shots"] == len(out.briefs)

    def test_ab_story_arm_keeps_the_arm_label(self):
        ep = next(n for n in range(1, 200) if sb.arm_for("ai_chips", n))
        out = sb.plan(_cfg("ab"), episode_num=ep, chapters=CHAPTERS,
                      audio_duration_s=DUR, headlines=[])
        assert out.active and out.variant == "story_body"


class TestUcFpdAlwaysOn:
    """Patrick turned it on for UC and FPD on Dec 2 2026, and off again on
    Dec 28 with four other low-view shows (docs/xai_spending.md, option B)."""

    def test_the_two_narrative_shows_no_longer_run_it(self):
        from engine.config import load_config
        root = Path(__file__).resolve().parent.parent
        for slug in ("unintended_consequences", "first_principles"):
            cfg = load_config(root / "shows" / f"{slug}.yaml")
            assert sb.mode(cfg) == "off", slug

    def test_on_never_reaches_the_ab_readout(self):
        from scripts.build_youtube_growth import STORY_ARMS
        assert sb.VARIANT_ON not in STORY_ARMS
        assert set(STORY_ARMS) == {sb.VARIANT_STORY, sb.VARIANT_CONTROL}


class TestSomethingHappens:
    """Dec 28 2026: with a picture for every passage, 54% of Models & Agents'
    pictures and 47% of MAG 7's were things lying on a desk or a table, and a
    third of MAG 7's were screens."""

    def test_both_ways_of_asking_say_it(self):
        assert sb.SOMETHING_HAPPENS in sb._several_shots([("Mars rover", 3)])
        assert "last resort" in sb.SOMETHING_HAPPENS

    @pytest.mark.parametrize("slug, world, stays", [
        ("mag7", "one bold physical comparison",
         "Stay in that one world through all of the story's pictures"),
        # Dec 30 2026: a comparison alone came out as lorries, ports and gates,
        # and nothing in them said AI. Now robots play it.
        ("models_agents", "choose one such job and the real, busy place where it is done",
         "Keep the same robots in that place through all of the story's pictures"),
    ])
    def test_a_story_with_nothing_to_see_gets_one_world_of_its_own(self, slug, world, stays):
        from engine.config import load_config

        path = Path(__file__).resolve().parent.parent / "shows" / f"{slug}.yaml"
        direction = load_config(path).youtube.picture_direction
        assert world in direction and stays in direction


class TestRender:
    def test_overlay_stage_draws_labels(self):
        from engine.video import _has_overlays, _long_form_overlays_stage
        ov = {"story_labels": [(10.0, 40.0, "CXMT Starts DDR5 Production")]}
        assert _has_overlays(ov)
        chain, label = _long_form_overlays_stage("[v]", ov)
        assert "CXMT Starts DDR5 Production" in chain and "between(t,10.00" in chain
        assert label != "[v]"

    def test_no_labels_is_unchanged(self):
        from engine.video import _has_overlays
        assert not _has_overlays({"story_labels": []})


class TestSponsoredHeadline:
    """AI Chips Ep064/Ep071 aired a publisher-labelled sponsored article."""

    def test_a_leading_paid_label_is_dropped_a_story_about_it_is_not(self):
        from engine.utils import NETWORK_EXCLUDE_TITLE_PATTERNS, drop_excluded_titles
        arts = [
            {"title": "Sponsored: Data centers turn to sustainability to unlock faster delivery",
             "url": "https://www.datacenterdynamics.com/en/product-news/x/"},
            {"title": "Nvidia ends sponsored research deal: report", "url": "https://a.example/1"},
            {"title": "Sponsored content rules tighten for influencers", "url": "https://a.example/2"},
        ]
        kept, n = drop_excluded_titles(arts, list(NETWORK_EXCLUDE_TITLE_PATTERNS))
        assert n == 1
        assert [a["title"] for a in kept] == [
            "Nvidia ends sponsored research deal: report",
            "Sponsored content rules tighten for influencers"]


class TestDanglingLabel:
    def test_a_title_ending_on_a_preposition_gets_no_label(self):
        w = sb.StoryWindow(start=100.0, end=200.0,
                           title="Apple releases a five-product collection for 20 years with",
                           shots=2, context="")
        assert sb.story_labels([w]) == []


class TestNarrativeOneStory:
    """Dec 2 2026: FPD Ep179 (Introduction / The First Principle / Closing)
    fell back on the first "on" day. A narrative show tells one story."""

    CH = {"chapters": [
        {"startTime": 0.0, "title": "Introduction"},
        {"startTime": 169.8, "title": "The First Principle"},
        {"startTime": 343.9, "title": "Closing"},
    ]}

    def _cfg(self, narrative):
        return SimpleNamespace(
            slug="first_principles", name="First Principles Daily",
            narrative_mode=narrative, youtube=SimpleNamespace(
                long_form_story_body="on", scene_briefs_enabled=False,
                grok_image_descriptor="photo"))

    def test_one_section_is_enough_on_a_narrative_show(self):
        out = sb.plan(self._cfg(True), episode_num=179, chapters=self.CH,
                      audio_duration_s=392.1, headlines=[])
        assert out.active and out.variant == sb.VARIANT_ON
        # ~15 s a picture over the intro and the section, not a news item's cap.
        assert 2 * sb.MAX_SHOTS_PER_STORY <= len(out.briefs) <= sb.MAX_TOTAL_SHOTS
        sched = sb.plan_story_schedule(
            out.windows, {1: [Path(f"grok_{k:02d}.jpeg") for k in range(len(out.briefs))]},
            [Path("lib.jpg")], 392.1)
        assert abs(sum(d for _p, d in sched) - 392.1) < 1.0

    def test_a_news_show_still_needs_two_stories(self):
        out = sb.plan(self._cfg(False), episode_num=179, chapters=self.CH,
                      audio_duration_s=392.1, headlines=[])
        assert out.variant == sb.VARIANT_FALLBACK
        assert out.reason == "fewer than two story chapters"


class TestEveryCutItsOwnPicture:
    """Dec 28 2026: a picture every 15 s of a story, the real photographs
    counted first, and a closer framing where the pictures run out."""

    CLOSER = staticmethod(lambda p: Path(p).with_name(f"{Path(p).stem}_close.jpg"))

    def test_the_config_and_the_module_say_the_same(self):
        from engine.config import YouTubeConfig
        yt = YouTubeConfig()
        assert (yt.long_form_story_seconds_per_shot, yt.long_form_story_max_shots_per_story,
                yt.long_form_story_max_shots) == (
            sb.SECONDS_PER_SHOT, sb.MAX_SHOTS_PER_STORY, sb.MAX_TOTAL_SHOTS)

    def test_no_frame_comes_back_inside_a_story(self):
        ws = sb.plan_windows(CHAPTERS, DUR)
        shots = _shots(ws)
        plan = sb.plan_story_schedule(ws, shots, [Path("lib.jpeg")], DUR,
                                      closer=self.CLOSER)
        lead, seen, t = min(shots), {}, 0.0
        for path, d in plan:
            mid = t + d / 2
            wi = next(i for i, w in enumerate(ws) if w.start <= mid < w.end)
            seen.setdefault(lead if wi == 0 else wi, []).append(path)
            t += d
        for wi in shots:
            pictures = seen[wi]
            assert len(set(pictures)) == len(pictures), ws[wi].title
            # Every drawn picture is seen whole, in the order it was written.
            assert [p for p in pictures if "_close" not in p.name] == shots[wi]
        assert any("_close" in p.name for p, _d in plan)

    def test_the_intro_begins_what_the_lead_story_goes_on_with(self):
        ws = sb.plan_windows(CHAPTERS, DUR)
        shots = _shots(ws)
        plan = sb.plan_story_schedule(ws, shots, [], DUR, closer=self.CLOSER)
        cut, t = [], 0.0
        for path, d in plan:
            if t + d / 2 < ws[0].end:
                cut.append(path)
            t += d
        after = plan[len(cut)][0]
        assert cut == shots[min(shots)][:len(cut)] and after not in cut

    def test_a_list_section_looks_back_and_never_at_a_closer_closer(self):
        ws = sb.plan_windows(CHAPTERS, DUR)
        plan = sb.plan_story_schedule(ws, _shots(ws), [], DUR, closer=self.CLOSER)
        assert not any(p.stem.endswith("_close_close") for p, _d in plan)

    def test_photographs_are_counted_before_a_picture_is_drawn(self):
        plain = sb.plan_windows(CHAPTERS, DUR)
        lead = next(i for i, w in enumerate(plain) if w.shots)
        third = next(i for i, w in enumerate(plain) if w.shots and i > lead)
        ws = sb.plan_windows(CHAPTERS, DUR, photographed={lead: 9, third: 2, 0: 4})
        assert ws[third].shots == plain[third].shots - 2
        assert ws[lead].shots == sb.LEAD_MIN_SHOTS        # its first picture is drawn
        assert ws[0].shots == 0
        assert all(a.shots == b.shots for i, (a, b) in enumerate(zip(plain, ws))
                   if i not in (lead, third))
        ws = sb.plan_windows(CHAPTERS, DUR, photographed={third: 9})
        assert ws[third].shots == 1
        out = sb.plan(_cfg("on"), episode_num=71, chapters=CHAPTERS, audio_duration_s=DUR,
                      headlines=[], photographed={third: 2})
        assert out.owners.count(third) == plain[third].shots - 2

    def test_a_close_up_is_the_same_picture_nearer(self, tmp_path):
        from PIL import Image
        wide = tmp_path / "grok_07.jpeg"
        im = Image.new("RGB", (2816, 1584), (12, 14, 18))
        im.paste((240, 200, 90), (1700, 560, 2100, 900))    # what stands out
        im.save(wide, quality=95)
        near = sb.close_up(wide)
        with Image.open(near) as got:
            assert got.width / got.height == __import__("pytest").approx(16 / 9, rel=0.01)
            assert got.width >= 1920
            spot = got.convert("RGB").resize((64, 36))
            assert any(spot.getpixel((x, y))[0] > 200 for x in range(20, 44) for y in range(8, 28))
        assert sb.close_up(wide) == near
        # It is never taken for one of the generated set.
        assert sb.shot_owner_map([near], [0] * 10) == {}

    def test_no_close_up_is_the_picture_itself(self, tmp_path):
        assert sb.close_up(tmp_path / "gone.jpeg") == tmp_path / "gone.jpeg"


class TestTheStoryItself:
    """Dec 28 2026: five shows write the outlet after the headline, and the
    picture writer was given that, or nothing, for the story."""

    DIGEST = """### Top 15 Space & Astronomy Stories
1. **Two spacecraft reach Mercury** \u2014 Science Daily
   The orbiters separated in November and begin their survey of the planet in spring.

2. **Webb looks at a dusty disk:** The telescope saw water ice in the disk around a young star.
"""

    def _context(self, title):
        ws = [sb.StoryWindow(0.0, 60.0, title, shots=2)]
        sb.attach_story_context(ws, [], self.DIGEST)
        return ws[0].context

    def test_the_outlet_is_not_the_story(self):
        assert self._context("Two spacecraft reach Mercury") == (
            "Two spacecraft reach Mercury. The orbiters separated in November and "
            "begin their survey of the planet in spring.")

    def test_a_story_on_its_headlines_own_line_still_reads(self):
        assert self._context("Webb looks at a dusty disk").endswith(
            "water ice in the disk around a young star.")


class TestThePictureFollowsTheWords:
    """Dec 28 2026. First Principles' film about a loom of 1924 was drawn from
    "The Opportunity", and a MAG 7 chapter that had moved on to a tablet went on
    showing warehouses: a picture is written from what is said over it."""

    #: A word every half second, a sentence every six.
    WORDS = [{"word": f"w{n}" + ("." if n % 12 == 11 else ""),
              "start": n / 2, "end": n / 2 + 0.4} for n in range(int(DUR * 2))]

    @staticmethod
    def _spoken(passage):
        return [int(w[1:].rstrip(".")) / 2 for w in passage.split() if w[0] == "w"]

    def test_a_story_goes_forward_through_its_pictures(self):
        for pictures in range(1, 9):
            for cuts in range(1, 2 * pictures + 1):
                order = sb.running_order(pictures, cuts)
                whole = [k for k, close in order if not close]
                assert len(order) == cuts and whole == list(range(min(pictures, cuts)))
                assert len(set(order)) == cuts          # no frame twice
                if pictures > 1:
                    assert all(a[0] != b[0] for a, b in zip(order, order[1:])), order
        assert sb.running_order(6, 9)[:2] == [(0, False), (1, False)]
        assert sb.running_order(1, 3) == [(0, False), (0, True), (0, False)]

    def test_the_words_are_those_over_the_picture(self):
        ws = sb.plan_windows(CHAPTERS, DUR, lists=True)
        sb.attach_passages(ws, DUR, self.WORDS)
        shots = _shots(ws)
        plan = sb.plan_story_schedule(ws, shots, [], DUR, transcript_words=self.WORDS,
                                      closer=TestEveryCutItsOwnPicture.CLOSER)
        lead, up, t = min(shots), {}, 0.0
        for path, d in plan:
            wi = next(i for i, w in enumerate(ws) if w.start <= t + d / 2 < w.end)
            if wi in shots or wi == 0:
                up.setdefault(path.stem.replace("_close", ""), []).append((t, t + d))
            t += d
        for i, w in enumerate(ws):
            assert len(w.passages) == w.shots
            for k, passage in enumerate(w.passages):
                spoken = self._spoken(passage)
                assert spoken, (w.title, k)
                on_screen = up[f"grok_{i:02d}_{k}"]
                assert all(any(a - 0.5 <= s < b for a, b in on_screen) for s in spoken)
        # The intro's words are the lead story's first pictures'.
        assert self._spoken(ws[lead].passages[0])[0] == 0.0

    def test_a_number_is_read_in_one_piece(self):
        said = [" 25", " ,846", " ships", " grew", " 10", " .8", "%"]
        words = [{"word": w, "start": i / 2, "end": i / 2 + 0.4} for i, w in enumerate(said)]
        assert sb._words_between(words, 0.0, 9.0) == "25,846 ships grew 10.8%"

    def test_a_list_of_short_items_is_drawn_from_its_words_or_not_at_all(self):
        silent = {w.title: w.shots for w in sb.plan_windows(CHAPTERS, DUR)}
        spoken = {w.title: w.shots for w in sb.plan_windows(CHAPTERS, DUR, lists=True)}
        assert silent["Also Today"] == silent["On the Horizon"] == 0
        assert spoken["Also Today"] >= 2 and spoken["On the Horizon"] >= 1
        assert spoken["Closing"] == 0
        ws = sb.plan_windows(CHAPTERS, DUR, lists=True)
        assert "Also Today" not in [t for _s, _e, t in sb.story_labels(ws)]
        sb.attach_story_context(ws, ["Also Today in chips"], "")
        assert next(w for w in ws if w.title == "Also Today").context == sb.SHORT_ITEMS

    def test_the_photographs_take_their_turns_first(self):
        ws = sb.plan_windows(CHAPTERS, DUR, lists=True)
        third = next(i for i, w in enumerate(ws) if w.title.startswith("CXMT"))
        plain = sb.plan_windows(CHAPTERS, DUR, lists=True, photographed={third: 2})
        sb.attach_passages(plain, DUR, self.WORDS, {third: 2})
        sb.attach_passages(ws, DUR, self.WORDS)
        assert plain[third].shots < ws[third].shots
        assert len(plain[third].passages) == plain[third].shots
        # What is said over a photograph is written for no drawn picture.
        said = {t for p in plain[third].passages for t in self._spoken(p)}
        assert len(said) < len({t for p in ws[third].passages for t in self._spoken(p)})

    def _plan(self, monkeypatch, answer, **kwargs):
        import json
        asked = []

        def grok(prompt, **_k):
            asked.append(prompt)
            return json.dumps(answer(prompt)), {}

        monkeypatch.setattr("engine.generator._call_grok", grok)
        cfg = _cfg("on")
        cfg.youtube.scene_briefs_enabled = True
        cfg.narrative_mode = bool(kwargs.pop("narrative", False))
        out = sb.plan(cfg, episode_num=71, audio_duration_s=DUR, headlines=[], **kwargs)
        return out, asked[0]

    def test_every_passage_is_asked_for_and_keeps_its_place(self, monkeypatch):
        import re

        def answer(prompt):
            places = re.findall(r"^   (\d+)\.(\d+) ", prompt, re.M)
            stories = [[] for _ in range(max(int(i) for i, _k in places))]
            for i, k in places:
                stories[int(i) - 1].append(
                    " ".join(f"thing{i}x{k}y{n}" for n in range(4)) + " in window light")
            stories[0][1] = "a chart"           # breaks a rule
            return stories

        out, prompt = self._plan(monkeypatch, answer, chapters=CHAPTERS, words=self.WORDS)
        assert out.active and out.model_written
        assert "w0 w1 " in prompt and "(no words)" not in prompt
        assert sb.SOMETHING_HAPPENS in prompt
        # The one that broke a rule is its neighbour from another place; the
        # ones after it did not move up.
        assert out.briefs[1].startswith(out.briefs[0] + ", ")
        assert out.briefs[2].startswith("thing1x3y0 ")

    def test_a_show_of_one_story_says_so_and_needs_no_chapter(self, monkeypatch):
        """First Principles Ep195: "Introduction" and "Closing", nothing else."""
        chapters = {"chapters": [{"startTime": 0.0, "title": "Introduction"},
                                 {"startTime": 700.0, "title": "Closing"}]}
        out, prompt = self._plan(
            monkeypatch, lambda _p: [[
                " ".join(f"part{k}x{n}" for n in range(4)) + " on an oak bench"
                for k in range(99)]],
            chapters=chapters, words=self.WORDS, narrative=True,
            hook="A loom that stopped itself")
        assert out.active and "The episode tells ONE story" in prompt
        assert "A loom that stopped itself" in prompt
        assert {out.windows[o].title for o in out.owners} == {"Introduction"}
        assert sb.least_stories(SimpleNamespace(narrative_mode=True)) == 1
        assert sb.least_stories(SimpleNamespace(narrative_mode=False)) == 2
        assert not sb.plan(_cfg("on"), episode_num=71, chapters=chapters,
                           audio_duration_s=DUR, headlines=[], words=self.WORDS).active

    def test_the_quick_cuts_are_the_first_minutes_only(self):
        """They ran to the end of a window that began in it: a five-minute lead
        cut every 8 s showed its six pictures five times each (AI Chips Ep91)."""
        ws = [sb.StoryWindow(0.0, 20.0, "Introduction"),
              sb.StoryWindow(20.0, 320.0, "A long lead", shots=10),
              sb.StoryWindow(320.0, 400.0, "Another story", shots=5)]
        plan = sb.plan_story_schedule(
            ws, {i: [Path(f"grok_{i}_{k}.jpeg") for k in range(w.shots)]
                 for i, w in enumerate(ws) if w.shots}, [], 400.0)
        t = 0.0
        for _p, d in plan:
            assert d <= (8.01 if t < 59.0 else 15.01), t
            assert t < 60.0 or d > 9.0, t
            t += d

    def test_a_long_story_has_the_pictures_for_its_cuts(self):
        """Six at most, whatever its length, came back four times each."""
        chapters = {"chapters": [
            {"startTime": 0.0, "title": "Introduction"},
            {"startTime": 20.0, "title": "A lead of five minutes"},
            {"startTime": 330.0, "title": "Another story"},
            {"startTime": 400.0, "title": "Closing"}]}
        ws = sb.plan_windows(chapters, 450.0)
        assert ws[1].shots > sb.MAX_SHOTS_PER_STORY
        plan = sb.plan_story_schedule(ws, _shots(ws), [], 450.0,
                                      closer=TestEveryCutItsOwnPicture.CLOSER)
        frames = [p for p, _d in plan]
        assert len(set(frames)) == len(frames)

    def test_the_lead_keeps_its_pictures_when_the_budget_is_short(self):
        full = sb.plan_windows(CHAPTERS, DUR)
        tight = sb.plan_windows(CHAPTERS, DUR, max_total=sum(w.shots for w in full) - 4)
        lead = next(i for i, w in enumerate(full) if w.shots)
        assert tight[lead].shots == full[lead].shots


class TestSceneBench:
    """scripts/scene_bench.py: the picture editor on past episodes, no render."""

    def test_it_counts_what_the_first_answer_held(self, monkeypatch, capsys, tmp_path):
        import json
        import re
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        import scene_bench
        chapters = [dict(c, endTime=e) for c, e in zip(
            CHAPTERS["chapters"],
            [c["startTime"] for c in CHAPTERS["chapters"][1:]] + [DUR])]
        (tmp_path / "chapters_ep007.json").write_text(json.dumps({"chapters": chapters}))
        (tmp_path / "Show_Ep007_20261226.md").write_text("**HOOK:** A plant starts\n")
        spoken = [f"word{s}" for s in range(int(DUR))]
        spoken[66] = "Kyiv"
        (tmp_path / "Show_Ep007_20261226_reader.txt").write_text(" ".join(spoken))
        spoken[66] = "Keeve"
        (tmp_path / "Show_Ep007_20261226_transcript.json").write_text(json.dumps(
            {"segments": [{"words": [{"word": f" {w}", "start": s, "end": s + 0.4}
                                     for s, w in enumerate(spoken)]}]}))
        monkeypatch.setattr(scene_bench, "_folder", lambda _config: tmp_path)
        nouns = ("barn crane dish engine field gantry hangar island jetty kiln ladder mast "
                 "nozzle oven pump quarry radar silo tower valve wharf yard zeppelin anvil "
                 "bridge canal drill easel furnace glacier").split()
        asked = []

        def call(prompt, **_kw):
            wanted = re.search(r"each of the numbers ([\d., ]+): the number",
                               prompt).group(1).split(", ")
            asked.append(wanted)
            if len(asked) == 1:
                wanted = wanted[:2]
            return json.dumps({n: " ".join(nouns[(7 * i + j) % len(nouns)] for j in range(7))
                               for i, n in enumerate(wanted)}), {}

        monkeypatch.setattr("engine.generator._call_grok", call)
        assert scene_bench.latest("ai_chips", 1) == [7]
        assert scene_bench.main(["--episodes", "ai_chips:7"]) == 0
        out = capsys.readouterr().out
        assert "== ai_chips Ep7" in out and "first answer 2 scenes" in out
        assert len(asked) == 2 and "1 asked again" in out
        assert re.search(r"<- .*word\d+", out)          # each beside its own words
        assert "Kyiv" in out and "Keeve" not in out     # as the video job reads them
