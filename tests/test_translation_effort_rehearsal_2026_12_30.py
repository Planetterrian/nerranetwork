"""A rehearsal can try translation and titles with less model thinking (Dec 30 2026).

xAI's own books (``docs/xai_spending.md``) showed the translation calls
thinking for about 300,000 tokens a day to write about 60,000, and the
YouTube title call 75,000 to write 1,000. Whether either needs that is a
question a person answers by reading a rehearsal beside what shipped. So the
published request is unchanged (no effort is sent) and only a rehearsal that
sets the variable asks for less.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

from engine import translate, youtube_titles

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import xai_test_budget as budget  # noqa: E402


def _script():
    spec = importlib.util.spec_from_file_location(
        "rehearse_translation", ROOT / "scripts" / "rehearse_translation.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv(translate.EFFORT_ENV, raising=False)
    monkeypatch.delenv(youtube_titles.EFFORT_ENV, raising=False)
    translate.drain_usage()
    yield
    translate.drain_usage()


def _capture(monkeypatch):
    import engine.generator as generator

    seen: list = []

    def fake(*args, **kwargs):
        seen.append(kwargs)
        return "TITLE: A title\n", {"model": "grok-4.6", "usage": {"prompt_tokens": 10}}

    monkeypatch.setattr(generator, "_call_grok", fake)
    return seen


class TestThePublishedRequestIsUnchanged:
    def test_translation_sends_no_effort_by_default(self, monkeypatch):
        seen = _capture(monkeypatch)
        translate._generate("p", "grok-4.6", 100)
        assert "reasoning_effort" not in seen[0]

    def test_titles_send_no_effort_by_default(self, monkeypatch):
        seen = _capture(monkeypatch)
        youtube_titles.generate_title_bundle(
            hook="h", digest_text="d", show_name="S", episode_num=1)
        assert "reasoning_effort" not in seen[0]

    def test_no_workflow_or_show_sets_the_variable(self):
        # Only the rehearsal script may set it, and only in its own process.
        names = (translate.EFFORT_ENV, youtube_titles.EFFORT_ENV)
        for path in list((ROOT / ".github" / "workflows").glob("*.yml")) + \
                list((ROOT / "shows").glob("*.yaml")):
            text = path.read_text(encoding="utf-8")
            for name in names:
                assert name not in text, path.name

    def test_a_word_that_is_not_an_effort_sends_nothing(self, monkeypatch):
        monkeypatch.setenv(translate.EFFORT_ENV, "none")
        monkeypatch.setenv(youtube_titles.EFFORT_ENV, "fast")
        assert translate._effort_kwargs() == {}
        assert youtube_titles._effort_kwargs() == {}


class TestARehearsalAsksForLess:
    def test_translation_takes_the_arm(self, monkeypatch):
        seen = _capture(monkeypatch)
        monkeypatch.setenv(translate.EFFORT_ENV, "low")
        translate._generate("p", "grok-4.6", 100)
        assert seen[0]["reasoning_effort"] == "low"

    def test_titles_take_the_arm_and_hand_back_usage(self, monkeypatch):
        seen = _capture(monkeypatch)
        monkeypatch.setenv(youtube_titles.EFFORT_ENV, "low")
        usage: dict = {}
        bundle = youtube_titles.generate_title_bundle(
            hook="h", digest_text="d", show_name="S", episode_num=1, usage_out=usage)
        assert seen[0]["reasoning_effort"] == "low"
        assert bundle["titles"] == ["A title"]
        assert usage == {"model": "grok-4.6", "usage": {"prompt_tokens": 10}}

    def test_the_default_arm_removes_the_setting(self, monkeypatch):
        mod = _script()
        mod.set_arm("low")
        assert translate._effort_kwargs() == {"reasoning_effort": "low"}
        assert youtube_titles._effort_kwargs() == {"reasoning_effort": "low"}
        mod.set_arm("default")
        assert translate._effort_kwargs() == {}
        assert youtube_titles._effort_kwargs() == {}

    def test_arms_are_a_closed_list_each_once(self):
        mod = _script()
        assert mod.parse_arms("low, default,low,turbo") == ["low", "default"]
        assert mod.parse_arms("") == ["default"]


class TestTheReadout:
    def test_billed_counts_reasoning(self):
        mod = _script()
        got = mod.billed([{"model": "grok-4.6", "usage": {
            "prompt_tokens": 1000, "completion_tokens": 500, "reasoning_tokens": 4000}}])
        assert got["calls"] == 1 and got["reasoning_tokens"] == 4000
        # $2 a million in, $6 a million out, reasoning billed as output.
        assert got["usd"] == pytest.approx(0.002 + 0.003 + 0.024, abs=1e-4)

    def test_compare_names_what_only_one_text_has(self):
        mod = _script()
        was = "Сегодня ракета Старшип взлетела.\nОб этом сообщил Илон Маск."
        new = "Сегодня ракета Старшип взлетела.\nОб этом сообщил Гвинн Шотвелл."
        got = mod.compare(was, new)
        assert got["lines_shipped"] == got["lines_tried"] == 2
        assert "илон" in got["names_only_shipped"] and "гвинн" in got["names_only_tried"]
        assert "старш" not in got["names_only_shipped"] + got["names_only_tried"]
        assert 0 < got["shared_wording"] < 1

    def test_side_by_side_pairs_lines_only_when_they_match(self):
        mod = _script()
        paired = mod.side_by_side("a\nb", "c\nd", "e\nf")
        assert paired.startswith("EN  e\nWAS a\nNEW c")
        whole = mod.side_by_side("a\nb", "c", "e\nf")
        assert whole.startswith("WAS (shipped)") and "NEW (rehearsal)" in whole

    def test_shipped_titles_are_this_episodes(self, tmp_path):
        mod = _script()
        (tmp_path / "youtube_videos.ru.json").write_text(
            '{"videos": [{"episode": 7, "kind": "short", "title": "A"},'
            ' {"episode": 8, "kind": "long", "title": "B"}]}', encoding="utf-8")
        assert mod.shipped_titles(tmp_path, 8, ".ru") == ["long: B"]
        assert mod.shipped_titles(tmp_path, 8, ".fr") == []


class TestTheRehearsalIsATest:
    def _wf(self) -> dict:
        return yaml.safe_load(
            (ROOT / ".github" / "workflows" / "multilingual.yml").read_text(encoding="utf-8"))

    def test_only_a_rehearsal_is_priced(self):
        assert budget._dub_price({"display_title": "Dub rehearsal: spacex Ep207 (x)"}) > 0
        assert budget._dub_price({"display_title": "Generate Multilingual Audio"}) == 0

    def test_every_other_run_keeps_the_workflows_name(self):
        doc = self._wf()
        assert doc["run-name"].endswith("|| 'Generate Multilingual Audio' }}")
        assert "inputs.rehearse_episode != ''" in doc["run-name"]

    def test_the_gate_runs_in_the_rehearsal_job_only(self):
        jobs = self._wf()["jobs"]
        gate = "scripts/xai_test_budget.py"
        assert any(gate in str(s.get("run", "")) for s in jobs["rehearse"]["steps"])
        for name, job in jobs.items():
            if name != "rehearse":
                assert gate not in str(job), name

    def test_the_sweep_keeps_the_shows_key(self):
        jobs = self._wf()["jobs"]
        for name, job in jobs.items():
            if name != "rehearse":
                assert "GROK_API_KEY_TESTING" not in str(job), name
