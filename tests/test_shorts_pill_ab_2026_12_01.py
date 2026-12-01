"""The EN Shorts subscribe pill as an every-other-episode A/B (Dec 1 2026).

Patrick's call on the Nov 29 video review: the Oct 25 pill readout compared
weeks, so half the episodes now ship their Shorts without it and the
readout compares the same weeks (``shorts_pill_ab``).
"""

from pathlib import Path

from engine.long_form_cards import PILL_ARMS, shorts_pill_arm
from engine import youtube_index
from scripts import build_youtube_growth as g

ROOT = Path(__file__).resolve().parent.parent


class TestArm:
    def test_stable_and_balanced(self):
        arms = [shorts_pill_arm("tesla", n) for n in range(1, 401)]
        assert arms == [shorts_pill_arm("tesla", n) for n in range(1, 401)]
        assert set(arms) == set(PILL_ARMS)
        assert 160 < arms.count("pill") < 240

    def test_not_the_episode_parity(self):
        # The map cut runs on odd episodes: the pill must not line up with it.
        odd = [shorts_pill_arm("spacex", n) for n in range(1, 400, 2)]
        assert 60 < odd.count("pill") < 140

    def test_not_the_release_or_story_arm(self):
        from engine.story_body import arm_for
        same = sum((shorts_pill_arm("ff", n) == "pill") == arm_for("ff", n)
                   for n in range(1, 401))
        assert 140 < same < 260


class TestWiring:
    def test_switch_defaults(self):
        from engine.config import YouTubeConfig
        assert YouTubeConfig().shorts_subscribe_pill_ab is False
        y = (ROOT / "shows" / "_defaults.yaml").read_text(encoding="utf-8")
        assert "shorts_subscribe_pill_ab: true" in y

    def test_run_show_skips_the_pill_on_the_no_pill_arm(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert '_pill_arm != "no_pill"' in src
        assert "pill=_pill_arm," in src
        assert 'result["shorts_subscribe_pill_arm"]' in src

    def test_arm_reaches_the_readout(self):
        for rel in ("scripts/fetch_youtube_analytics.py", "scripts/track_early_reach.py"):
            assert 'v.get("pill")' in (ROOT / rel).read_text(encoding="utf-8")
        assert '"shorts_subscribe_pill_arm"' in (
            ROOT / "engine" / "pipeline.py").read_text(encoding="utf-8")

    def test_index_writes_pill_only_when_set(self, tmp_path):
        p = tmp_path / "idx.json"
        youtube_index.record_video(video_id="a", show_slug="s", episode=1,
                                   kind="short", pill="no_pill", index_path=p)
        youtube_index.record_video(video_id="b", show_slug="s", episode=2,
                                   kind="short", index_path=p)
        import json
        rows = {r["video_id"]: r for r in json.loads(p.read_text())["videos"]}
        assert rows["a"]["pill"] == "no_pill" and "pill" not in rows["b"]


def _reach(n_pill, n_none, subs_pill, subs_none, views=1000):
    vids = {}
    for arm, n, subs in (("pill", n_pill, subs_pill), ("no_pill", n_none, subs_none)):
        for i in range(n):
            vids[f"{arm}{i}"] = {
                "kind": "short", "channel": "en", "window": "hook_open",
                "pill": arm, "show": "tesla",
                "views_by_age": {"3": 50, "7": views},
                "subs_by_age": {"7": subs if i == 0 else 0},
            }
    return {"videos": vids}


class TestReadout:
    def test_null_until_enough(self):
        out = g.pill_ab(_reach(5, 5, 20, 1))
        assert out["verdict"] is None and out["arms"]["pill"]["shorts"] == 5

    def test_null_with_too_few_subscribers(self):
        assert g.pill_ab(_reach(25, 25, 3, 2))["verdict"] is None

    def test_pill_ahead_and_behind(self):
        assert g.pill_ab(_reach(25, 25, 20, 5))["verdict"] == "pill_ahead"
        assert g.pill_ab(_reach(25, 25, 5, 20))["verdict"] == "no_pill_ahead"
        assert g.pill_ab(_reach(25, 25, 10, 10))["verdict"] == "no_difference"

    def test_other_rows_are_not_read(self):
        r = _reach(25, 25, 20, 5)
        r["videos"]["x"] = {"kind": "short", "channel": "ru", "window": "hook_open",
                            "pill": "pill", "views_by_age": {"7": 9}, "subs_by_age": {}}
        assert g.pill_ab(r)["arms"]["pill"]["shorts"] == 25

    def test_on_the_growth_file(self):
        src = (ROOT / "scripts" / "build_youtube_growth.py").read_text(encoding="utf-8")
        assert '"shorts_pill_ab": pill_ab(reach)' in src
