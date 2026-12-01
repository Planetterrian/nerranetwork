"""The review agent's applied change must pass the guards that name it
(Dec 1 2026). The Dec 1 Finansy Prosto review removed the show's only
length lever — valid YAML, so the load check passed — and the PR opened
red on two network guards. ``review_changes.apply_and_guard`` now puts
back any change that turns a passing guard red, one change at a time.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


rc = _load("review_changes")
P = "shows/prompts/spacex_digest.txt"


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "shows" / "prompts" / "_shared").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / P).write_text("Keep the hook short.\nClose on the price.\n", encoding="utf-8")
    (tmp_path / "tests" / "test_guard.py").write_text("# reads spacex_digest.txt\n")
    (tmp_path / "tests" / "test_other.py").write_text("# unrelated\n")
    return tmp_path


def _runner(bad_text, already_red=()):
    """A fake pytest: the guard is red whenever the prompt holds *bad_text*."""
    calls = []

    def run(tests, root):
        calls.append(list(tests))
        red = set(already_red)
        if bad_text in (root / P).read_text(encoding="utf-8"):
            red.add("tests/test_guard.py::test_price")
        return red
    run.calls = calls
    return run


CHANGES = [
    {"file": P, "old": "Close on the price.", "new": "Close on the weather."},
    {"file": P, "old": "Keep the hook short.", "new": "Keep the hook under twenty words."},
]


def test_a_change_that_breaks_a_guard_is_put_back_and_its_neighbour_kept(tree):
    out = rc.apply_and_guard("spacex", CHANGES, tree, runner=_runner("weather"))
    assert [r["status"] for r in out] == [rc.BREAKS_GUARDS, rc.APPLIED]
    assert "test_guard.py::test_price" in out[0]["reason"]
    text = (tree / P).read_text()
    assert "Close on the price." in text and "under twenty words" in text


def test_a_guard_already_red_on_main_is_never_blamed(tree):
    run = _runner("never", already_red={"tests/test_guard.py::test_flaky"})
    out = rc.apply_and_guard("spacex", CHANGES, tree, runner=run)
    assert [r["status"] for r in out] == [rc.APPLIED, rc.APPLIED]
    assert "weather" in (tree / P).read_text()


def test_guards_are_the_tests_that_name_the_change(tree):
    assert rc.guard_tests_for(CHANGES[0], tree) == ["tests/test_guard.py"]


def test_yaml_guards_are_selected_by_the_keys_it_rewrites():
    keys = rc.touched_keys("  podcast_expand_below_target: true\n",
                           "  podcast_expand_below_target: false\n")
    assert keys == ["podcast_expand_below_target"]
    # A chapter pattern edit names only generic keys: no guard selection by "pattern".
    assert rc.touched_keys("  - pattern: a|b\n", "  - pattern: a|b|c\n") == []


def test_finansy_prosto_lever_selects_the_two_guards_that_pin_it():
    tests = rc.guard_tests_for({"file": "shows/finansy_prosto.yaml",
                                "old": "  podcast_expand_below_target: true\n",
                                "new": "  podcast_expand_below_target: false\n"}, ROOT)
    assert "tests/test_cost_efficiency_pass.py" in tests
    assert "tests/test_network_quality_pass.py" in tests


def test_no_applied_change_runs_nothing(tree):
    run = _runner("x")
    rc.apply_and_guard("spacex", [{"file": P, "old": "absent", "new": "y"}], tree, runner=run)
    assert run.calls == []


def test_the_agent_calls_the_guarded_apply():
    src = (ROOT / "scripts" / "run_show_review.py").read_text(encoding="utf-8")
    assert "apply_and_guard(slug" in src
