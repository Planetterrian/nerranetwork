"""Translation is recorded at what xAI billed (Dec 30 2026).

``engine.translate._generate`` threw the reply's usage away, and a translated
track's text was recorded by a formula: characters / 4 at list price, with no
reasoning. The first reading of xAI's own books put the unrecorded grok-4.6
calls at about 66 and $2.25 a day, most of it reasoning. The calls keep their
usage now and the three places that own a credit file take it: the track's
own file, the dub publish, and the show run (a Short's headline).
"""

from __future__ import annotations

import json
import types
from pathlib import Path

import pytest

from engine import multilingual, translate
from engine.tracking import create_tracker, record_translation_usage

ROOT = Path(__file__).resolve().parent.parent
USAGE = {"prompt_tokens": 1000, "completion_tokens": 500, "cached_tokens": 0,
         "reasoning_tokens": 4000}


@pytest.fixture(autouse=True)
def _empty():
    translate.drain_usage()
    yield
    translate.drain_usage()


def _pend(n: int = 1) -> None:
    for _ in range(n):
        translate._keep_usage({"model": "grok-4.6", "usage": dict(USAGE)}, "grok-4.6")


class TestTheCallKeepsItsUsage:
    def test_generate_keeps_the_reply_usage(self, monkeypatch):
        import engine.generator as generator

        monkeypatch.setattr(
            generator, "_call_grok",
            lambda *a, **k: (" texte ", {"model": "grok-4.6", "usage": dict(USAGE)}))
        assert translate._generate("p", "grok-4.6", 100) == "texte"
        taken = translate.drain_usage()
        assert taken == [{"model": "grok-4.6", "usage": USAGE}]
        assert translate.drain_usage() == []  # recorded once

    def test_a_reply_without_usage_keeps_nothing(self):
        translate._keep_usage({"model": "grok-4.6"}, "grok-4.6")
        translate._keep_usage(None, "grok-4.6")
        assert translate.drain_usage() == []

    def test_the_source_no_longer_throws_it_away(self):
        src = (ROOT / "engine" / "translate.py").read_text(encoding="utf-8")
        assert "_keep_usage(_meta, model)" in src


class TestRecordedAtWhatWasBilled:
    def test_reasoning_is_in_the_price(self):
        tracker = create_tracker("Demo", 1)
        _pend(2)
        assert record_translation_usage(tracker, "dub_titles") == 2
        step = tracker["services"]["grok_api"]["dub_titles"]
        assert step["reasoning_tokens"] == 8000 and step["model"] == "grok-4.6"
        # 2 x (1,000 in at $2 + 4,500 out at $6 a million)
        assert step["estimated_cost_usd"] == pytest.approx(0.058, abs=1e-6)
        assert record_translation_usage(tracker, "dub_titles") == 0

    def test_no_tracker_leaves_the_calls_for_the_next_one(self):
        _pend()
        assert record_translation_usage(None, "short_title") == 0
        assert len(translate.drain_usage()) == 1

    def test_the_show_run_records_a_shorts_headline(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert 'record_translation_usage(tracker, "short_title")' in src


class TestTheTrackFile:
    def test_no_usage_means_the_formula(self):
        mini = {"services": {"grok_api": {}}}
        assert multilingual._take_translation_usage(mini) is None

    def test_usage_is_taken_and_counted(self):
        mini = {"services": {"grok_api": {}}}
        _pend(3)
        billed = multilingual._take_translation_usage(mini)
        assert billed == pytest.approx(0.087, abs=1e-6)
        step = mini["services"]["grok_api"]["translation"]
        assert step["calls"] == 3 and step["reasoning_tokens"] == 12000
        # far above what the formula gave the same text
        formula = multilingual._estimate_track_cost(10000, 11000) - multilingual._tts_cost(11000)
        assert billed > 3 * formula

    def test_the_file_carries_the_detail_inside_the_same_total(self, tmp_path):
        cfg = types.SimpleNamespace(name="Demo", slug="demo")
        mini = {"services": {"grok_api": {}}}
        _pend()
        billed = multilingual._take_translation_usage(mini)
        multilingual._write_ml_usage(
            tmp_path, cfg, 7, "2026-12-30", 0.5 + billed, 21000, ["fr", "ru"],
            llm=mini["services"]["grok_api"]["translation"])
        data = json.loads((tmp_path / "credit_usage_2026-12-30_ep007_multilingual.json").read_text())
        ml = data["services"]["multilingual"]
        assert ml["estimated_cost_usd"] == pytest.approx(0.529, abs=1e-6)
        assert ml["llm"]["reasoning_tokens"] == 4000 and ml["llm"]["calls"] == 1
        assert "grok_api" not in data["services"]  # never counted twice by the rollup

    def test_without_usage_the_file_is_as_it_was(self, tmp_path):
        cfg = types.SimpleNamespace(name="Demo", slug="demo")
        multilingual._write_ml_usage(tmp_path, cfg, 7, "2026-12-30", 0.12, 21000, ["fr"])
        data = json.loads((tmp_path / "credit_usage_2026-12-30_ep007_multilingual.json").read_text())
        assert "llm" not in data["services"]["multilingual"]


class TestTheDubPublish:
    def test_save_takes_the_title_calls(self, tmp_path):
        from engine.dub_shorts import DubSpend

        spend = DubSpend(tracker=create_tracker("Demo", 7))
        _pend()
        path = spend.save(tmp_path, "2026-12-30", 7)
        assert path is not None
        data = json.loads(path.read_text())
        assert data["services"]["image_api"]["estimated_cost_usd"] == pytest.approx(0.029, abs=1e-6)
        assert translate.drain_usage() == []


class TestAWeeklyLimitNeverCountsIt:
    """The limits (``max_weekly_cost_usd``) were chosen against the old
    figures and a show over its limit skips its episode: what is counted for
    the first time goes into ``newly_counted_usd``, which the breaker
    subtracts."""

    def test_the_show_run_marks_the_whole_call(self):
        tracker = create_tracker("Demo", 1)
        _pend()
        record_translation_usage(tracker, "short_title")
        cost = tracker["services"]["grok_api"]["short_title"]["estimated_cost_usd"]
        assert tracker["newly_counted_usd"] == pytest.approx(cost, abs=1e-6)

    def test_the_track_file_marks_what_the_formula_missed(self, tmp_path):
        cfg = types.SimpleNamespace(name="Demo", slug="demo")
        multilingual._write_ml_usage(tmp_path, cfg, 7, "2026-12-30", 0.4, 100, ["fr"],
                                     newly_counted=0.25)
        data = json.loads((tmp_path / "credit_usage_2026-12-30_ep007_multilingual.json").read_text())
        assert data["newly_counted_usd"] == 0.25

    def test_the_dub_publish_marks_its_title_calls(self, tmp_path):
        from engine.dub_shorts import DubSpend

        spend = DubSpend(tracker=create_tracker("Demo", 7))
        _pend()
        data = json.loads(spend.save(tmp_path, "2026-12-30", 7).read_text())
        assert data["newly_counted_usd"] == pytest.approx(0.029, abs=1e-6)
