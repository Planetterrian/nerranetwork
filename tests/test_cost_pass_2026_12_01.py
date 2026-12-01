"""Dec 1 2026 cost pass (operator-directed, from the security and running-cost audit).

* The language tracks nobody measured a listen on are off: MIT's RU/FR (its
  dubs were culled Sep 2) and the FR tracks on Models & Agents, First
  Principles and Env Intel (never in OP3). The feeds are frozen, not deleted.
* Seven shows under 1,000 YouTube views a month make 4 fresh 16:9 and 2
  portrait scenes instead of 8 and 5.
* Age of AI rehearsals stop at a monthly budget unless ``over_budget`` is set.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.config import load_config  # noqa: E402

TRACKS_OFF = ("modern_investing", "models_agents", "first_principles", "env_intel")
LOW_VIEW_SHOWS = ("modern_investing", "unintended_consequences", "planetterrian",
                  "first_principles", "omni_view", "models_agents_beginners", "mag7")


def test_unmeasured_language_tracks_are_off():
    for slug in TRACKS_OFF:
        assert load_config(ROOT / "shows" / f"{slug}.yaml").multilingual.enabled is False, slug
    for slug in ("tesla", "spacex", "fascinating_frontiers"):
        ml = load_config(ROOT / "shows" / f"{slug}.yaml").multilingual
        assert ml.enabled is True and ml.languages == ["fr", "ru"], slug


def test_low_view_shows_make_fewer_scenes():
    for slug in LOW_VIEW_SHOWS:
        yt = load_config(ROOT / "shows" / f"{slug}.yaml").youtube
        assert (yt.scenes_per_episode, yt.short_scenes_per_episode) == (4, 2), slug
    for slug in ("tesla", "spacex"):
        yt = load_config(ROOT / "shows" / f"{slug}.yaml").youtube
        assert yt.scenes_per_episode == 8, slug


def _credit(tmp: Path, name: str, cost: float) -> None:
    (tmp / name).write_text(json.dumps(
        {"services": {"voice_agent": {"estimated_cost_usd": cost}}}), encoding="utf-8")


def test_rehearsal_budget(tmp_path):
    from scripts.rehearsal_budget import check, month_to_date

    _credit(tmp_path, "credit_usage_2026-11-25_rehearsal_a.json", 9.0)
    _credit(tmp_path, "credit_usage_2026-11-26_rehearsal_b.json", 7.0)
    _credit(tmp_path, "credit_usage_2026-10-31_rehearsal_c.json", 50.0)
    _credit(tmp_path, "credit_usage_2026-11-26_ep015.json", 50.0)
    nov = dt.date(2026, 11, 30)
    assert month_to_date(nov, tmp_path) == (16.0, 2)
    assert check(nov, over_budget=False, budget=15.0, credit_dir=tmp_path) is False
    assert check(nov, over_budget=True, budget=15.0, credit_dir=tmp_path) is True
    assert check(nov, over_budget=False, budget=0, credit_dir=tmp_path) is True
    assert check(dt.date(2026, 12, 1), over_budget=False, budget=15.0,
                 credit_dir=tmp_path) is True


def test_the_rehearsal_workflow_checks_the_budget_before_any_room():
    doc = yaml.safe_load((ROOT / ".github/workflows/nerra_voices_rehearsal.yml")
                         .read_text(encoding="utf-8"))
    on = doc.get(True) or doc.get("on")
    assert on["workflow_dispatch"]["inputs"]["over_budget"]["type"] == "boolean"
    names = [s.get("name", "") for s in doc["jobs"]["rehearse"]["steps"]]
    assert names.index("Check this month's rehearsal budget") < names.index(
        "Check xAI accepts requests")
