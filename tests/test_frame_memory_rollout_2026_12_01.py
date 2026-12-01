"""Frame memory finished across the network (Dec 1 2026; network review
2026-11-05, P1 #1, filed three times as "frame-memory rollout completeness").

Six shows were still off rotation memory while their scripts leaned on one
opener week after week: Env Intel's Compliance Brief lead-in (35 of 77
episodes, seeded by the prompt's own quoted frame), Offshore North's quest
line (the same four words in 10 of 15 episodes although the prompt asks for
fresh words every episode, seeded by a quoted Ep1 specimen), Modern
Investing's "The common misconception is" (the successor of a prompt-only
ban). Modern Investing had been held off on Sep 30 because its list was
dominated by lines the run itself supplies; the memory now exempts any
opener found in the run's own wording, and a show lists wording its prompt
REQUIRES in ``frame_memory_exempt``.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import frame_memory as fm  # noqa: E402

NEW_SHOWS = ("modern_investing", "env_intel", "peptides", "longevity", "collingwood",
             "offshore_north")


def _scripts(sentence_for_day):
    return [
        # Mid-line, as in a real script: at a line start a "Word word:"
        # prefix reads as a speaker label and is stripped.
        f"Welcome back to the show for today. {sentence_for_day(i)}\n\n"
        "The company said the change cuts cost by four percent this quarter.\n"
        for i in range(6)
    ]


DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


class TestSuppliedWordingIsNotAFrame:
    def test_an_opener_the_run_supplies_today_is_never_banned(self):
        scripts = _scripts(lambda i: f"Quick tip from the network: try the {DAYS[i].lower()} show next week.")
        assert any(f[0] == "quick tip from the" for f in fm.recurring_frames(scripts))
        supplied = fm.supplied_text_for({"closing_block": "Quick tip from the network: try X next."})
        assert not any(f[0] == "quick tip from the"
                       for f in fm.recurring_frames(scripts, supplied_text=supplied))

    def test_digits_in_the_hook_match_the_words_in_the_script(self):
        """The MIT recall line arrives as "About 14 days ago (Ep231) we
        picked…" and is spoken "About fourteen days ago we picked…"."""
        scripts = _scripts(lambda i: f"About fourteen days ago we picked a stock on {DAYS[i]} and it closed up.")
        supplied = fm.supplied_text_for({"trade_recall": "About 14 days ago (Ep231) we picked AMD"})
        assert not fm.recurring_frames(scripts, supplied_text=supplied)

    def test_a_habit_the_run_never_supplied_is_still_banned(self):
        scripts = _scripts(lambda i: f"The common misconception is that {DAYS[i]} trading is calmer than it looks.")
        supplied = fm.supplied_text_for({"closing_block": "Quick tip from the network: try X next."})
        assert [f[0] for f in fm.recurring_frames(scripts, supplied_text=supplied)] == [
            "the common misconception is"]

    def test_the_prompt_template_is_never_read(self):
        """Prompts quote the phrases they ban: Omni View's
        rotate-the-structures rule quotes "everything turns on whether",
        which opened a sentence in five replay windows. Reading the
        template would have exempted the seed."""
        import inspect
        src = inspect.getsource(fm.supplied_text_for)
        assert "podcast_prompt_file" not in src and "read_text" not in src
        assert fm.supplied_text_for({"digest": "Everything turns on whether X.",
                                     "recent_frames_block": "x"}) == ""

    def test_the_pipeline_passes_the_runs_own_wording(self):
        src = (ROOT / "engine" / "pipeline.py").read_text(encoding="utf-8")
        assert "supplied_text=supplied_text_for(pod_vars, template_vars)" in src


class TestRequiredWordingIsListedByName:
    def test_the_config_carries_the_list(self):
        from engine.config import load_config
        cfg = load_config(ROOT / "shows" / "modern_investing.yaml")
        assert any("simulated trade" in p for p in cfg.frame_memory_exempt)
        assert load_config(ROOT / "shows" / "tesla.yaml").frame_memory_exempt == []

    def test_mits_required_disclosure_is_never_banned(self, tmp_path):
        from engine.config import load_config
        for i in range(6):
            (tmp_path / f"Modern_Investing_Ep{i:03d}_2026110{i}_tts.txt").write_text(
                f"This is a simulated trade for learning purposes, entered on {DAYS[i]}.\n"
                f"The common misconception is that {DAYS[i]} is a quiet session for prices.\n",
                encoding="utf-8")
        cfg = load_config(ROOT / "shows" / "modern_investing.yaml")
        cfg.episode.output_dir = str(tmp_path)
        block = fm.build_recent_frames_block(cfg)
        assert '"the common misconception is …"' in block
        assert "this is a simulated" not in block

    def test_offshore_norths_countdown_spine_stays_and_the_quest_line_rotates(self, tmp_path):
        from engine.config import load_config
        for i in range(6):
            (tmp_path / f"Offshore_North_Ep{i:03d}_2026110{i}_tts.txt").write_text(
                f"Every four years a handful of sailors set out alone, and this {DAYS[i]} one is Canadian.\n"
                f"The campaign's next concrete milestone is the race start on {DAYS[i]} in the spring.\n",
                encoding="utf-8")
        cfg = load_config(ROOT / "shows" / "offshore_north.yaml")
        cfg.episode.output_dir = str(tmp_path)
        block = fm.build_recent_frames_block(cfg)
        assert '"every four years a …"' in block
        assert "next concrete" not in block


class TestTheRolloutIsWired:
    @pytest.mark.parametrize("slug", NEW_SHOWS)
    def test_each_show_is_on_and_renders_the_block(self, slug):
        from engine.config import load_config
        from engine.generator import load_prompt

        class _Forgiving(dict):
            def __missing__(self, key):
                return ""

        cfg = load_config(ROOT / "shows" / f"{slug}.yaml")
        assert cfg.frame_memory is True
        path = Path(cfg.llm.podcast_prompt_file)
        if not path.is_absolute():
            path = ROOT / path
        rendered = load_prompt(str(path), _Forgiving(recent_frames_block="ROTATION MEMORY — x"))
        assert rendered.count("ROTATION MEMORY — x") == 1, slug


class TestThePromptSeedsAreGone:
    """De-seed by shape (CLAUDE.md): a prompt never supplies the sentence it
    wants, and never quotes a bad specimen for the model to copy."""

    def test_env_intel_describes_the_compliance_lead_in_by_shape(self):
        text = (ROOT / "shows" / "prompts" / "env_intel_podcast.txt").read_text(encoding="utf-8").lower()
        assert "if you only note" not in text
        assert "compliance brief" in text and "open on the change itself" in text

    def test_offshore_north_no_longer_quotes_the_quest_specimen(self):
        text = (ROOT / "shows" / "prompts" / "offshore_north_podcast.txt").read_text(encoding="utf-8").lower()
        assert "every four years a" not in text
        assert "fresh words every episode" in text


class TestPipelineCopyIsListed:
    def test_prediction_markets_legal_line_is_never_banned(self):
        from engine.config import load_config
        from engine.prediction_board import VENUE_ACCESS_LINE
        cfg = load_config(ROOT / "shows" / "prediction_markets.yaml")
        import re
        assert any(re.search(p, VENUE_ACCESS_LINE, re.I) for p in cfg.frame_memory_exempt)


class TestSeedAudit:
    """scripts/audit_prompt_seeds.py: the instrument that found the seeds."""

    def _mod(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("audit_prompt_seeds", ROOT / "scripts" / "audit_prompt_seeds.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_quoted_spans_are_found_and_bans_are_told_apart(self, tmp_path):
        mod = self._mod()
        prompt = tmp_path / "p.txt"
        prompt.write_text('- Frame it like "If you only note one thing today: the rule".\n'
                          '- Never open with "Across the region today".\n'
                          '- Copy "{intro_line}" as given.\n', encoding="utf-8")
        orig_root = mod.ROOT
        mod.ROOT = tmp_path
        try:
            spans = list(mod.quoted_spans(prompt))
        finally:
            mod.ROOT = orig_root
        assert [(q["opener"], q["reads_as_ban"]) for q in spans] == [
            ("if you only note", False), ("across the region today", True)]

    def test_script_openers_match_short_and_full_width(self, tmp_path):
        mod = self._mod()
        p = tmp_path / "S_Ep001_20261101_tts.txt"
        p.write_text("Intro words here today. If you only note one thing today, it is the rule.\n", encoding="utf-8")
        seen = mod.script_openers([p])[0]
        assert "if you only" in seen and "if you only note" in seen

    def test_it_never_writes_a_prompt(self):
        src = (ROOT / "scripts" / "audit_prompt_seeds.py").read_text(encoding="utf-8")
        assert "write_text" in src  # only the optional --json report
        assert src.count("write_text") == 1 and "args.json" in src.split("write_text")[0][-200:]


class TestDpPodAndOmniViewSeeds:
    """DP Pod's prompt supplied its reaction lines ("…the part that gets me"
    aired in 26 of 67 episodes) — CLAUDE.md already bans example jokes and
    concession phrases there; Omni View quoted the mechanism opener it
    wanted (5 of the last 30 scripts, and the memory then banned it)."""

    def test_dp_pod_supplies_no_reaction_or_catchphrase(self):
        for name in ("dp_pod_podcast.txt", "dp_pod_system.txt"):
            text = (ROOT / "shows" / "prompts" / name).read_text(encoding="utf-8").lower()
            for seed in ("the part that gets me", "genuinely wild", "say that number again",
                         "here's how this fails", "ha — fair", "number survive scrutiny\" test"):
                assert seed not in text, (name, seed)

    def test_omni_view_names_the_mechanism_by_shape(self):
        text = (ROOT / "shows" / "prompts" / "omni_view_podcast.txt").read_text(encoding="utf-8").lower()
        assert "everything turns on whether" not in text
        assert "lead with the mechanism" in text
