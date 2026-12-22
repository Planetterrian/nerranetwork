"""The short-script retry asks for what the digest holds (Dec 22 2026).

It fires near the publish floor but asked for the show's full target, so a
thin day was padded by saying things again. Pinned here:

* the ask is a range around the digest's length, never under the band that
  publishes and never over the target;
* a digest that holds the target, or cannot be measured, is asked for exactly
  as before;
* when the fitted ask still lands in the skip band, the one rescue call is the
  full-target expansion the retry used to be, so no episode gets more calls,
  or a weaker last chance, than before.
"""

import json

import pytest

import engine.generator as gen
from engine.config import load_config
from scripts import script_padding_report as report
from tests.test_podcast_floor_reroll import _config, _words

# _config(2000): publish floor 1200, retry threshold and skip band 1320.
THIN_DIGEST = _words(1300, prefix="d")
RICH_DIGEST = _words(2600, prefix="d")


def _run(monkeypatch, responses, digest=THIN_DIGEST):
    calls = []

    def fake_call_grok(prompt, **kwargs):
        calls.append(prompt)
        answer = responses[len(calls) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer, {"finish_reason": "stop"}

    monkeypatch.setattr(gen, "_call_grok", fake_call_grok)
    monkeypatch.setattr(gen, "load_prompt", lambda *a, **k: "PROMPT")
    text = gen.generate_podcast_script({"digest": digest, "episode_num": 1}, _config())
    return text, calls


class TestTheAsk:
    def test_thin_digest_gets_a_range_above_the_band(self):
        low, high = gen._fit_retry_ask(1600, 825, _words(800))
        assert 825 * 1.15 < low < high < 1600

    def test_the_ask_follows_a_fuller_digest(self):
        low, _ = gen._fit_retry_ask(1600, 825, _words(1200))
        assert low == 1200

    def test_a_digest_that_holds_the_target_is_asked_as_before(self):
        assert gen._fit_retry_ask(1600, 825, _words(1700)) == (1600, 0)

    @pytest.mark.parametrize("digest", ["", "Top stories...", None])
    def test_an_unmeasured_digest_is_asked_as_before(self, digest):
        assert gen._fit_retry_ask(1600, 825, digest) == (1600, 0)

    def test_an_error_is_asked_as_before(self, monkeypatch):
        def boom(_text):
            raise RuntimeError("boom")
        monkeypatch.setattr(gen, "digest_prose_word_count", boom)
        assert gen._fit_retry_ask(1600, 825, _words(900)) == (1600, 0)

    @pytest.mark.parametrize("slug", [
        "tesla", "spacex", "planetterrian", "fascinating_frontiers",
        "first_principles", "unintended_consequences", "modern_investing",
        "models_agents_beginners", "mag7", "ai_chips",
    ])
    def test_every_show_is_asked_for_more_than_its_floor(self, slug):
        """Through the real config: the lower bound clears the publish floor
        by 30% on the thinnest digest, and never passes the target."""
        cfg = load_config(f"shows/{slug}.yaml")
        target = cfg.llm.min_podcast_words
        floor = gen._publication_floor_for(cfg, target)
        threshold = gen._podcast_expansion_retry_threshold(
            target, publish_floor=cfg.llm.min_podcast_publish_words)
        low, _high = gen._fit_retry_ask(target, threshold, _words(400))
        assert floor * 1.3 <= low <= target


class TestThePrompt:
    @pytest.mark.parametrize("kwargs", [{}, {"narrative": True}, {"style": "deepen"}])
    def test_every_branch_states_the_range(self, kwargs):
        p = gen._build_expansion_retry_prompt(700, 950, "D", "S", max_words=1092, **kwargs)
        assert "between 950 and 1,092 words" in p
        assert "at least 950" not in p

    def test_without_a_ceiling_the_wording_is_the_old_one(self):
        assert "to at least 1600 words by COVERING MORE STORIES" in (
            gen._build_expansion_retry_prompt(700, 1600, "D", "S"))
        assert "to at least 1600 words by DEEPENING" in (
            gen._build_expansion_retry_prompt(700, 1600, "D", "S", style="deepen"))
        assert "between 1200 and 1,900 words" in (
            gen._build_expansion_retry_prompt(700, 1200, "D", "S", narrative=True))


class TestTheCalls:
    def test_a_fitted_retry_that_clears_the_band_is_the_last_call(self, monkeypatch):
        text, calls = _run(monkeypatch, [_words(950), _words(1500, prefix="x")])
        assert len(calls) == 2
        assert "between 1,584 and 1,821 words" in calls[1]
        assert "xmarker" in text

    def test_the_rescue_is_the_full_target_expansion_of_the_draft(self, monkeypatch):
        draft = _words(950)
        text, calls = _run(monkeypatch, [
            draft, _words(1150, prefix="x"), _words(1500, prefix="y")])
        assert len(calls) == 3
        assert calls[2] == gen._build_expansion_retry_prompt(
            950, 2000, THIN_DIGEST, draft)
        assert "ymarker" in text

    def test_the_rescue_never_costs_the_episode(self, monkeypatch):
        text, calls = _run(monkeypatch, [
            _words(950), _words(1150, prefix="x"), RuntimeError("boom")])
        assert len(calls) == 3 and "xmarker" in text

    def test_a_rich_digest_keeps_the_old_path(self, monkeypatch):
        _text, calls = _run(monkeypatch, [
            _words(950), _words(1150, prefix="x"), _words(1500, prefix="y"),
        ], digest=RICH_DIGEST)
        assert "at least 2000 words" in calls[1]
        assert calls[2] == calls[0], "the fresh re-roll"

    def test_a_publishable_draft_makes_one_call(self, monkeypatch):
        _text, calls = _run(monkeypatch, [_words(1400)])
        assert len(calls) == 1


class TestTheReport:
    PLAIN = ("The rocket lifted off from Texas on Monday. Nine engines burned for "
             "two minutes. Engineers in Ohio tracked the booster by radar. A ship "
             "named Bob waited near Bermuda.")
    PADDED = PLAIN + (" The booster was tracked by radar by engineers. The engines "
                      "burned while the ship waited near the booster.")

    def test_padding_scores_above_plain_text(self):
        assert report.near_restated_share(self.PLAIN) == 0
        assert report.near_restated_share(self.PADDED) > 0

    def test_groups_read_from_committed_file_shapes(self, tmp_path):
        folder = tmp_path / "digests" / "tesla_shorts_time"
        folder.mkdir(parents=True)
        (tmp_path / "api").mkdir()
        (tmp_path / "api/editorial_score_history.json").write_text(json.dumps({"rows": [
            {"date": "2026-12-20", "show": "tesla", "episode": 7, "flags": {"REPETITIVE": True}},
            {"date": "2026-12-01", "show": "tesla", "episode": 6, "flags": {"REPETITIVE": True}},
        ]}))
        (folder / "T_Ep007_20261220_reader.txt").write_text(_words(300))
        (folder / "T_Ep007_20261220.md").write_text(_words(200))
        (folder / "credit_usage_2026-12-20_ep007.json").write_text(json.dumps(
            {"services": {"grok_api": {"podcast_script_retry": {}}}}))
        rows = report.episodes("2026-12-09", "2026-12-22", root=tmp_path)
        assert [r["episode"] for r in rows] == [7]
        got = report.summary(rows)
        assert got["ratio_median"] == 1.5 and got["padded_share"] == 1
        assert got["flagged_share"] == 1 and rows[0]["retried"]

    def test_the_experiment_names_the_report(self):
        text = (report.ROOT / "docs/experiments.yaml").read_text(encoding="utf-8")
        entry = text.split("id: retry-asks-what-the-digest-holds-2026-12-22")[1]
        assert "scripts/script_padding_report.py" in entry
