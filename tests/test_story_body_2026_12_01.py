"""Guards for the story-led long-form body (engine/story_body.py, Dec 1 2026)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from engine import story_body as sb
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
        assert by["Data centers turn to sustainability to unlock faster delivery"] == 4
        assert by["Cerebras and NVIDIA Collaborate to Accelerate Agentic Inference"] == 0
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
    """Patrick, Dec 2 2026: story-led pictures on every UC and FPD episode."""

    def test_the_two_narrative_shows_run_it_on(self):
        from engine.config import load_config
        root = Path(__file__).resolve().parent.parent
        for slug in ("unintended_consequences", "first_principles"):
            cfg = load_config(root / "shows" / f"{slug}.yaml")
            assert sb.mode(cfg) == "on", slug

    def test_on_never_reaches_the_ab_readout(self):
        from scripts.build_youtube_growth import STORY_ARMS
        assert sb.VARIANT_ON not in STORY_ARMS
        assert set(STORY_ARMS) == {sb.VARIANT_STORY, sb.VARIANT_CONTROL}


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
        # ~30 s a picture over the intro and the section, not a news item's 4.
        assert 9 <= len(out.briefs) <= sb.MAX_TOTAL_SHOTS
        sched = sb.plan_story_schedule(
            out.windows, {1: [Path(f"grok_{k:02d}.jpeg") for k in range(len(out.briefs))]},
            [Path("lib.jpg")], 392.1)
        assert abs(sum(d for _p, d in sched) - 392.1) < 1.0

    def test_a_news_show_still_needs_two_stories(self):
        out = sb.plan(self._cfg(False), episode_num=179, chapters=self.CH,
                      audio_duration_s=392.1, headlines=[])
        assert out.variant == sb.VARIANT_FALLBACK
        assert out.reason == "fewer than two story chapters"
