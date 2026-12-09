"""Guards for the Dec 8 2026 pass over the network review list and the
register readouts (docs/reviews/readouts_2026_12_08.md)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestWeeklyShowsProbeOnTheirRunDay:
    """A weekly show's every run is its weekly probe (DP Pod hashed to
    Tuesday, ran Mondays, shipped nothing on YouTube for ten weeks)."""

    def test_dp_pod_probes_on_a_monday(self):
        from engine.youtube_policy import _is_probe_day
        monday = dt.date(2026, 12, 7)
        assert monday.weekday() == 0
        assert _is_probe_day(monday, slug="dp_pod", channel="en")

    def test_every_weekly_show_probes_on_its_run_day(self):
        from engine.cadence import cadence_adjective, schedule_for_slug
        from engine.youtube_policy import _is_probe_day
        for slug in ("dp_pod", "env_intel", "offshore_north", "peptides",
                     "longevity", "collingwood", "finansy_prosto"):
            assert cadence_adjective(schedule_for_slug(slug)) == "weekly", slug
            for d in range(7):
                assert _is_probe_day(dt.date(2026, 12, 7) + dt.timedelta(days=d),
                                     slug=slug, channel="en")

    def test_a_daily_show_keeps_one_sharded_day(self):
        from engine.youtube_policy import _is_probe_day
        days = [d for d in range(7)
                if _is_probe_day(dt.date(2026, 12, 7) + dt.timedelta(days=d),
                                 slug="mag7", channel="en")]
        assert len(days) == 1

    def test_dead_shorts_weekly_show_ships_its_short(self):
        from engine.youtube_policy import resolve_publish_plan
        policy = {"channels": {"en": {"dp_pod": {
            "tier": "C", "shorts_per_episode": 0, "publish_long_form": False,
            "shorts_probe_weekly": True}}}}
        plan = resolve_publish_plan(
            policy, slug="dp_pod", channel="en", yaml_publish_long=True,
            yaml_shorts=1, smart_mode=False, adaptive_enabled=True,
            probe_today=dt.date(2026, 12, 7))
        assert plan["shorts"] == 1
        assert plan["publish_long"] is True


class TestSecondEpisodeOnADateGetsItsVideo:
    def _write(self, path: Path, ep: int):
        path.write_text(json.dumps({"show": "spacex", "episode_num": ep,
                                    "date": "2026-11-10"}), encoding="utf-8")

    def test_done_marker_covers_only_its_own_episode(self, tmp_path):
        from engine.video_markers import done_covers
        done = tmp_path / ".video_done_20261110.json"
        pending = tmp_path / ".video_pending_20261110.json"
        self._write(done, 157)
        self._write(pending, 158)
        assert not done_covers(done, pending)
        self._write(pending, 157)
        assert done_covers(done, pending)

    def test_old_meaning_when_a_marker_has_no_episode(self, tmp_path):
        from engine.video_markers import done_covers
        done = tmp_path / ".video_done_20261110.json"
        pending = tmp_path / ".video_pending_20261110.json"
        done.write_text("{}", encoding="utf-8")
        self._write(pending, 158)
        assert done_covers(done, pending)
        assert not done_covers(tmp_path / "missing.json", pending)

    def test_the_sweep_lists_the_second_episode(self, tmp_path, monkeypatch):
        import scripts.video_job as vj
        show = tmp_path / "digests" / "spacex"
        show.mkdir(parents=True)
        self._write(show / ".video_done_20261110.json", 157)
        pending = show / ".video_pending_20261110.json"
        pending.write_text(json.dumps({
            "show": "spacex", "episode_num": 158, "date": "2026-11-10",
            "created_at": "2026-11-10T22:01:38+00:00"}), encoding="utf-8")
        monkeypatch.setattr(vj, "ROOT", tmp_path)
        due = vj.due_handoffs(dt.datetime(2026, 11, 10, 23, tzinfo=dt.timezone.utc))
        assert [(s, d) for s, d, _ in due] == [("spacex", "2026-11-10")]

    def test_every_reader_uses_the_episode_check(self):
        for rel in ("run_show.py", "scripts/video_job.py", "scripts/followup_dispatch.py"):
            assert "done_covers(" in (ROOT / rel).read_text(encoding="utf-8"), rel


class TestHookItemPromoterReadsTheLabel:
    """run_show promotes before the hook becomes a blockquote, so the
    promoter must read the model's ``**HOOK:**`` line (it never fired)."""

    DIGEST = (
        "# Tesla Shorts Time\n\n"
        "**HOOK:** Optimus robots will demonstrate capabilities at Battersea "
        "Power Station this weekend.\n\n"
        "### Top News\n\n"
        "1. **Supercharger upgrade at a winery** — The Driven\n"
        "   A winery site now charges at 415 kW.\n\n"
        "2. **Model Y battery at 400,000 miles** — Supercar Blondie\n"
        "   The pack held up.\n\n"
        "3. **Optimus robots come to Battersea Power Station in London** — Pillitteri\n"
        "   Optimus robots will demonstrate capabilities at Battersea this weekend.\n"
    )

    def test_label_hook_is_read(self):
        from engine.hook_item import digest_hook
        assert digest_hook(self.DIGEST).startswith("Optimus robots will demonstrate")

    def test_label_hook_item_is_promoted(self):
        from engine.hook_item import promote_hook_item
        out, moved = promote_hook_item(self.DIGEST)
        assert moved == 3
        assert out.index("Battersea Power Station in London") < out.index("winery")

    def test_blockquote_still_wins(self):
        from engine.hook_item import digest_hook
        text = "> **The blockquote hook sentence here.**\n\n**HOOK:** other\n"
        assert digest_hook(text) == "The blockquote hook sentence here."


class TestRussianOutletsSpokenByName:
    def test_known_and_unknown_domains(self):
        from engine.spoken_outlets import speak_outlet_names
        out, n = speak_outlet_names(
            "Согласно kalkine.ca, рынок вырос. По данным theglobeandmail dot com, "
            "компании растут. Обзор на somesite.ca.")
        assert out == ("Согласно Kalkine, рынок вырос. По данным The Globe and Mail, "
                       "компании растут. Обзор на somesite.")
        assert n == 3

    def test_urls_handles_numbers_and_our_address_untouched(self):
        from engine.spoken_outlets import speak_outlet_names
        for text in ("https://kalkine.ca/x", "@fool.ca", "1.5 млн.",
                     "Подписывайтесь на nerranetwork.com", "т.д. и т.п."):
            assert speak_outlet_names(text) == (text, 0), text

    def test_russian_only(self):
        from engine.spoken_outlets import applies_to
        assert applies_to("ru") and applies_to("ru-RU")
        assert not applies_to("en") and not applies_to("")

    def test_wired_after_the_source_scaffold_scrub(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        i = src.index("podcast_script = _strip_source_scaffold_lines(podcast_script)")
        j = src.index("speak_outlet_names(podcast_script)")
        assert 0 < j - i < 1200


class TestEmptyPriceMoveWeekIsReadable:
    def test_no_stated_move_records_zero_checked(self):
        from engine.digest_lint import run_digest_lints
        digest = "> **Nvidia ships a new chip for data centres.**\n\n### Top\n\n1. **x** — y\n"
        ctx = {"quotes": {"NVDA": {"price": 100.0, "prev_close": 99.0}}}
        fired, metrics = run_digest_lints(digest, ["hook_price_move_measure"], context=ctx)
        assert fired == []
        assert metrics.get("hook_price_move_checked") == 0

    def test_no_quotes_records_nothing(self):
        from engine.digest_lint import run_digest_lints
        fired, metrics = run_digest_lints("> **A hook.**\n", ["hook_price_move_measure"], context={})
        assert "hook_price_move_checked" not in metrics


class TestNerraDailyHandoffNamesDecide:
    """A handoff is a bridge: the outgoing story's last line, then the next
    show. Scored on words alone, Ep093 (Nov 21) moved every handoff from
    MAG 7 on one slot early; the show a handoff names now decides."""

    SHOWS = [
        ("omni_view_world", "Omni View Top World News", "Missiles fell in Poland, testing NATO."),
        ("mag7", "MAG 7 Daily", "YouTube is preparing to pay three billion dollars to settle school addiction claims."),
        ("modern_investing", "Modern Investing Techniques", "Canada's main index entered correction territory."),
        ("ai_chips", "AI Chips & Data Centres Daily", "Forty-four billion dollars in notes fund the Vera Rubin purchase."),
        ("models_agents_beginners", "Models & Agents for Beginners", "Talk to your computer and watch it build an app."),
        ("omni_view", "Omni View", "Denmark gives Russia's defence attache seven days to leave."),
    ]
    BRIDGES = [
        "The strikes hit Polish soil during the overnight attack on Ukraine.",
        "The settlement would add new teen safeguards for YouTube if it closes.",
        "The Bank of Canada governor speaks later this week on the correction.",
        "High-bandwidth memory claims nearly thirty percent of wafer starts for Vera Rubin.",
        "The spoken app approach builds the tool in minutes.",
    ]

    def _segments(self):
        from engine.daily_edition import Segment
        segs = []
        for i, (slug, name, hook) in enumerate(self.SHOWS):
            # The digest carries the line its bridge OUT is written from.
            content = hook + " " + (self.BRIDGES[i] if i < len(self.BRIDGES) else "")
            segs.append(Segment(slug=slug, show_name=name, episode_num=1,
                                episode_title=hook, hook=hook, date="2026-11-21",
                                audio_url="", content=content, digest_dir=ROOT,
                                transcript_path=None, music_intro_offset=0.0))
        return segs

    def _handoffs(self):
        return [f"{self.BRIDGES[i]} {self.SHOWS[i + 1][1]} follows with the next story."
                for i in range(len(self.SHOWS) - 1)]

    def test_correct_bridges_are_left_alone(self):
        from engine.daily_edition import realign_handoffs
        handoffs = self._handoffs()
        out = realign_handoffs({"handoffs": list(handoffs)}, self._segments())
        assert out["_handoffs_realigned"] == 0
        assert out.get("handoffs", handoffs) == handoffs

    def test_a_missing_handoff_moves_the_named_ones_back(self):
        from engine.daily_edition import realign_handoffs
        good = self._handoffs()
        # The model skipped MAG 7's handoff and padded the end (Oct 16 shape).
        # handoffs[i] is spoken before segments[i + 1]: good[0] introduces MAG 7.
        shifted = good[1:] + ["Age of AI did not air today."]
        out = realign_handoffs({"handoffs": shifted}, self._segments())
        new = out["handoffs"]
        assert new[0].startswith("Next: MAG 7 Daily.")
        assert new[1:] == good[1:]

    def test_longest_show_name_wins(self):
        from engine.daily_edition import _named_segment
        segs = self._segments()
        assert _named_segment("Omni View Top World News takes it up.", segs) == 0
        assert _named_segment("Omni View closes the edition.", segs) == 5
        assert _named_segment("Then Models and Agents for Beginners.", segs) == 4
        assert _named_segment("No show named here.", segs) is None


class TestVoicesNoteRatesReachTheCommittedFile:
    def test_note_rates_are_medianed(self, monkeypatch):
        import importlib.util
        import sys
        monkeypatch.syspath_prepend(str(ROOT / "pipelines" / "voices"))
        spec = importlib.util.spec_from_file_location(
            "bvm_dec8", ROOT / "scripts" / "build_voices_metrics.py")
        bm = importlib.util.module_from_spec(spec)
        sys.modules["bvm_dec8"] = bm
        spec.loader.exec_module(bm)
        rows = [
            {"interview_id": "a", "notes": {"one_liner_rate": 0.4, "bare_question_rate": 0.2}},
            {"interview_id": "b", "notes": {"one_liner_rate": 0.2, "label_open_rate": 0.1}},
            {"interview_id": "c", "notes": None},
        ]
        seen = {}

        def select(table, query):
            seen["q"] = query
            return rows
        block = bm.audio_block(bm.Reader(select), [{"interview_id": i} for i in "abc"])
        assert "notes" in seen["q"]
        med = block["medians"]
        assert med["one_liner_rate"] == 0.4  # upper median of [0.2, 0.4], the builder's rule
        assert med["bare_question_rate"] == 0.2
        assert med["label_open_rate"] == 0.1
