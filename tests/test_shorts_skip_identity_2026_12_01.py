"""The hook Short skips the identity line as well as the map (Dec 1 2026)."""

from pathlib import Path

import pytest

from engine import short_furniture as sf
from scripts import build_youtube_growth as g

ROOT = Path(__file__).resolve().parent.parent


def _tx(text):
    words, t = [], 0.0
    for w in text.split():
        words.append({"word": w, "start": round(t, 2), "end": round(t + 0.3, 2)})
        t += 0.35
        if w.endswith("."):
            t += 0.5
    return {"segments": [{"start": 0.0, "end": t, "text": text, "words": words}]}


HOOK = "Falcon 9 landed booster B1082 on its 27th flight."
IDENT = "This is SpaceX Daily, episode 178."
MAP = "After that comes a licence, a crew run to station, and the counterpoint."
STORY = "Yesterday's attempt lifted at night after crews loaded propellant."
MORE = "The flight was the seventh for the network."


class TestCut:
    def test_identity_and_map_go_in_one_cut(self):
        script = "\n".join([HOOK, IDENT, MAP, STORY, MORE])
        tx = _tx(" ".join([HOOK, IDENT, MAP, STORY, MORE]))
        cut = sf.identity_cut(script, tx)
        assert cut is not None
        ws = tx["segments"][0]["words"]
        inside = " ".join(w["word"] for w in ws if cut[0] <= w["start"] < cut[1])
        assert inside == f"{IDENT} {MAP}"
        before = [w["word"] for w in ws if w["start"] < cut[0]]
        assert " ".join(before) == HOOK

    def test_no_map_cuts_the_identity_line_alone(self):
        script = "\n".join([HOOK, IDENT, STORY, MORE])
        tx = _tx(" ".join([HOOK, IDENT, STORY, MORE]))
        cut = sf.identity_cut(script, tx)
        ws = tx["segments"][0]["words"]
        assert " ".join(w["word"] for w in ws if cut[0] <= w["start"] < cut[1]) == IDENT

    def test_a_disclaimer_keeps_the_line(self):
        disc = "This show is education and entertainment, not financial advice."
        script = "\n".join([HOOK, IDENT, disc, STORY, MORE])
        assert sf.identity_cut(script, _tx(" ".join([HOOK, IDENT, disc, STORY, MORE]))) is None

    def test_the_ai_host_disclosure_is_never_cut(self):
        ident = "This is Vancouver Daily, episode seventy. I'm Mira, the Nerra Network's A I host."
        script = "\n".join([HOOK, ident, MAP, STORY, MORE])
        assert sf.identity_cut(script, _tx(" ".join([HOOK, ident, MAP, STORY, MORE]))) is None

    def test_a_show_named_ai_is_not_a_disclosure(self):
        ident = "This is AI Chips & Data Centres, episode 71."
        script = "\n".join([HOOK, ident, MAP, STORY, MORE])
        assert sf.identity_cut(script, _tx(" ".join([HOOK, ident, MAP, STORY, MORE]))) is not None

    def test_no_hook_before_it_is_never_cut(self):
        script = "\n".join([IDENT, STORY, MORE, HOOK])
        assert sf.identity_cut(script, _tx(" ".join([IDENT, STORY, MORE, HOOK]))) is None


class TestArm:
    @pytest.mark.parametrize("mode,arm", [("off", ""), ("", ""), ("on", "identity_cut"),
                                          (True, "identity_cut")])
    def test_modes(self, mode, arm):
        assert sf.shorts_identity_arm(mode, "spacex", 5) == arm

    def test_ab_is_a_hash_half_and_half(self):
        arms = [sf.shorts_identity_arm("ab", "tesla", n) for n in range(1, 401)]
        assert 160 < arms.count("identity_cut") < 240
        odd = [sf.shorts_identity_arm("ab", "tesla", n) for n in range(1, 400, 2)]
        assert 60 < odd.count("identity_cut") < 140


class TestWiring:
    def test_ships_off(self):
        from engine.config import YouTubeConfig
        assert YouTubeConfig().shorts_skip_identity == "off"
        import yaml
        d = yaml.safe_load((ROOT / "shows" / "_defaults.yaml").read_text(encoding="utf-8"))
        # Dec 22 2026: the network runs the A/B (docs/reviews/video_check_2026_12_22.md).
        assert d["youtube"]["shorts_skip_identity"] == "ab"

    def test_run_show_cuts_from_the_episode_and_records_the_arm(self):
        src = (ROOT / "run_show.py").read_text(encoding="utf-8")
        assert "_episode_source = (final_mp3, transcript_path)" in src
        assert "episode_source=_episode_source," in src
        assert 'identity=True)' in src
        assert 'result["shorts_identity_arm"] = "identity_kept"' in src
        for rel in ("scripts/fetch_youtube_analytics.py", "scripts/track_early_reach.py"):
            assert 'v.get("identity")' in (ROOT / rel).read_text(encoding="utf-8")


def _reach(n, avd_cut, avd_kept):
    vids = {}
    for arm, avd in (("identity_cut", avd_cut), ("identity_kept", avd_kept)):
        for i in range(n):
            vids[f"{arm}{i}"] = {"kind": "short", "channel": "en", "window": "hook_open",
                                 "identity": arm, "show": f"s{i % 4}",
                                 "views_by_age": {"3": 10}, "avd_by_age": {"3": avd}}
    return {"videos": vids}


class TestReadout:
    def test_verdicts(self):
        assert g.identity_ab(_reach(5, 16, 13))["verdict"] is None
        assert g.identity_ab(_reach(24, 16, 13))["verdict"] == "cut_ahead"
        assert g.identity_ab(_reach(24, 12, 14))["verdict"] == "kept_ahead"
        assert g.identity_ab(_reach(24, 13, 13))["verdict"] == "no_difference"

    def test_on_the_growth_file(self):
        assert "shorts_identity_ab" in g.build(ROOT)


class TestSectionListIsAMap:
    def test_a_list_naming_a_section_is_the_map(self):
        line = ("Kimbal Musk on Tesla and Space X as one company, Tesla's Powercore "
                "for data centers, and First Principles.")
        assert sf.is_map_line(line, opening=True)
        assert not sf.is_map_line(line)

    def test_one_comma_or_no_section_is_not(self):
        assert not sf.is_map_line("A Deep Dive on stroke order, and Quick Bits.", opening=True)
        assert not sf.is_map_line(
            "Tesla delivered more cars, cut prices in China, and raised output.", opening=True)
