"""Drift guards for the Dec 28 2026 video pipeline review.

Review: docs/reviews/video_pipeline_review_2026_12_28.md.

1. **The grade's vignette is a mask, drawn once.** ffmpeg's ``vignette``
   filter has no slice threading, so on a 4-core runner every long-form,
   Short and X clip waited on one core for it (about 13 ms a 1080p
   frame). The same darkening is now a precomputed alpha mask laid on
   with ``overlay``, which is threaded: the real builder rendered a 60 s
   episode 27-32% faster at the same picture (PSNR 49 dB against the old
   graph with the same Ken Burns seed). These guards keep the mask equal
   to the filter it replaced and keep the filter out of every graph.
2. **A spoken share quote is not a fact card while prices are not shown**
   (``engine.share_prices``): every SpaceX and Tesla video put the close
   on screen after the Dec 25 decision took quotes off pages and emails.
"""
from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import fact_cards as fc  # noqa: E402
from engine import video as V  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"),
                                  reason="ffmpeg not installed")


def _w(tokens, step=0.4):
    return [{"word": t, "start": i * step, "end": i * step + 0.3}
            for i, t in enumerate(tokens)]


# ---------------------------------------------------------------------------
# 1. The grade
# ---------------------------------------------------------------------------

class TestVignetteMask:

    def test_mask_is_drawn_at_the_frame_size_and_rate(self):
        src = V._vignette_mask_source(1080, 1920, 30)
        assert "s=1080x1920" in src
        assert ":r=30:" in src
        # One frame, looped: the mask is computed once, never per frame.
        assert ":d=1," in src and src.endswith("loop=loop=-1:size=1:start=0")
        assert f"cos({V._VIGNETTE_ANGLE}*" in src

    def test_grade_lays_the_mask_between_eq_and_deband(self):
        g = V._grade("[0:v]null", tag="bg", width=1920, height=1080, fps=30)
        assert g.index(V._GRADE_EQ) < g.index("[bgvmask]overlay")
        assert g.index("[bgvmask]overlay") < g.index(V._GRADE_DEBAND)
        assert "vignette=" not in g
        assert "noise" not in g

    def test_no_graph_builder_reads_the_old_chain(self):
        """``_GRADE_CHAIN`` stays as the record of the look; a graph that
        read it, or wrote ``vignette=`` itself, would bring the
        single-threaded filter back."""
        tree = ast.parse((ROOT / "engine" / "video.py").read_text(encoding="utf-8"))
        loads = [n for n in ast.walk(tree)
                 if isinstance(n, ast.Name) and n.id == "_GRADE_CHAIN"
                 and isinstance(n.ctx, ast.Load)]
        assert loads == [], "a render path reads _GRADE_CHAIN again"
        allowed = set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "_GRADE_CHAIN"
                    for t in node.targets)):
                allowed.update(id(c) for c in ast.walk(node.value))
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)):
                body = node.body
                if (body and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)):
                    allowed.add(id(body[0].value))
        writers = [n.lineno for n in ast.walk(tree)
                   if isinstance(n, ast.Constant) and isinstance(n.value, str)
                   and "vignette=" in n.value and id(n) not in allowed]
        assert writers == [], f"a filter graph writes vignette= again: {writers}"

    @needs_ffmpeg
    @pytest.mark.parametrize("source", ["color=c=0xb0b0b0:", "testsrc2="])
    def test_mask_matches_the_filter_it_replaced(self, source):
        np = pytest.importorskip("numpy")
        w, h = 480, 270

        def frame(graph):
            cmd = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                   f"{source}s={w}x{h}:r=30:d=1", "-filter_complex", graph,
                   "-map", "[o]", "-frames:v", "1", "-f", "rawvideo",
                   "-pix_fmt", "gray", "-"]
            out = subprocess.run(cmd, capture_output=True, check=True).stdout
            return np.frombuffer(out, dtype=np.uint8).reshape(h, w).astype(np.int16)

        old = frame(f"[0:v]format=yuv444p,vignette=angle={V._VIGNETTE_ANGLE}[o]")
        new = frame(
            f"[0:v]format=yuv444p[g];{V._vignette_mask_source(w, h, 30)}[m];"
            "[g][m]overlay=x=0:y=0:eof_action=pass:shortest=1[o]")
        diff = np.abs(old - new)
        # Measured on ffmpeg 6.1: mean 0.33, max 2 (8-bit levels).
        assert diff.mean() <= 1.0
        assert diff.max() <= 4
        # Over a flat grey the corners are darker than the centre.
        if source.startswith("color="):
            assert new[0, 0] < new[h // 2, w // 2]


# ---------------------------------------------------------------------------
# 2. Share quotes on fact cards
# ---------------------------------------------------------------------------

class TestQuoteCards:

    @pytest.fixture(autouse=True)
    def _prices_off(self, monkeypatch):
        monkeypatch.setattr("engine.share_prices.PRICES_LICENSED", False)

    @pytest.mark.parametrize("tokens", [
        ["TSLA", "closed", "at", "$368", ".16,", "up", "$13", ".73,", "or", "4%."],
        ["T", "-S", "-L", "-A", "closed", "Friday", "at", "$410", ".65,", "down", "$14", ".11."],
        ["SPC", "-X", "closed", "Thursday", "at", "$144", ".76.", "Up", "4%.", "I'm", "Patrick."],
        ["SPCX", "is", "trading", "at", "$149", ".25,", "up", "0", ".6%."],
        ["Tesla", "shares", "ended", "the", "session", "at", "$424", ".59."],
    ])
    def test_a_spoken_quote_is_not_a_card(self, tokens):
        words = _w(["That", "is", "the", "news."] + tokens)
        assert fc.extract_fact_cards(words, open_skip_s=0) == []

    def test_it_comes_back_with_the_licence(self, monkeypatch):
        monkeypatch.setattr("engine.share_prices.PRICES_LICENSED", True)
        words = _w(["TSLA", "closed", "at", "$368", ".16,", "up", "4%."])
        assert [c.figure for c in fc.extract_fact_cards(words, open_skip_s=0)] == ["$368.16"]

    @pytest.mark.parametrize("tokens,figure", [
        (["The", "deal", "closed", "at", "$32", "billion", "on", "March", "11th."], "$32 billion"),
        (["Capital", "Power", "closed", "a", "$350", "million", "offering", "of", "notes."], "$350 million"),
        (["Amazon", "opened", "a", "$130", "million", "battery", "plant", "in", "Vietnam."], "$130 million"),
    ])
    def test_a_deal_or_an_offering_is_still_a_card(self, tokens, figure):
        cards = fc.extract_fact_cards(_w(tokens), open_skip_s=0)
        assert [c.figure for c in cards] == [figure]

    def test_the_rest_of_the_episode_keeps_its_cards(self):
        words = _w(["Starlink", "added", "$2", ".2", "billion", "in", "revenue", "this", "quarter."]
                   + ["filler"] * 120
                   + ["SPCX", "closed", "at", "$137", ".92,", "up", "3", ".2%."])
        figs = [c.figure for c in fc.extract_fact_cards(words, open_skip_s=0)]
        assert figs == ["$2.2 billion"]

    def test_a_real_close_line_leaves_the_frame(self, tmp_path, monkeypatch):
        """Tesla Ep600's close as Whisper wrote it, at the time it was said."""
        said = [("That's", 323.96), ("your", 324.28), ("Tesla", 324.36), ("news", 324.72),
                ("for", 324.94), ("today.", 325.16), ("TSLA", 325.46), ("closed", 326.92),
                ("at", 327.4), ("$368", 327.6), (".16,", 328.84), ("up", 330.62),
                ("$14", 330.72), (".8", 331.34), ("or", 332.16), ("4%.", 332.66),
                ("If", 333.72), ("you", 334.22), ("found", 334.32), ("this", 334.54)]
        ends = [start for _word, start in said[1:]] + [335.0]
        transcript = tmp_path / "ep600_transcript.json"
        transcript.write_text(json.dumps({"segments": [{
            "start": said[0][1], "end": ends[-1], "text": " ".join(w for w, _s in said),
            "words": [{"word": w, "start": a, "end": b} for (w, a), b in zip(said, ends)],
        }]}), encoding="utf-8")
        assert fc.fact_cards_for_episode(transcript) == []
        # The same words are a card once quotes may be shown: the switch did it.
        monkeypatch.setattr("engine.share_prices.PRICES_LICENSED", True)
        assert "$368.16" in [f for _, f, _ in fc.fact_cards_for_episode(transcript)]
