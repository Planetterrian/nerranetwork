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
2. **No picture is a real person's likeness.** The brief writer was told
   people were fine "when the story is about a person", and the image
   model then painted photoreal CEOs and heads of state doing things no
   source reported. Every still and every motion prompt now says no real
   or recognisable person.
3. **A spoken share quote is not a fact card while prices are not shown**
   (``engine.share_prices``): every SpaceX and Tesla video put the close
   on screen after the Dec 25 decision took quotes off pages and emails.
"""
from __future__ import annotations

import ast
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
        # The corners are darker than the centre in both.
        assert new[0, 0] < new[h // 2, w // 2]


# ---------------------------------------------------------------------------
# 2. No real person's likeness
# ---------------------------------------------------------------------------

PHRASE = "no real or recognisable person"


class TestNoRealPeople:

    def test_every_still_prompt_says_it(self):
        from engine.grok_imagine import NO_REAL_PEOPLE_HINT, build_image_prompts
        assert NO_REAL_PEOPLE_HINT.startswith(PHRASE)
        briefed = build_image_prompts(
            hook="h", image_queries=["rocket on a pad"], count=4,
            scene_briefs=["A steel launch tower at dawn, telephoto"])
        filled = build_image_prompts(
            hook="h", image_queries=["rocket on a pad", "factory floor"],
            count=5, aspect="9:16")
        assert briefed and filled
        for p in briefed + filled:
            assert NO_REAL_PEOPLE_HINT in p

    def test_the_picture_editor_is_never_told_people_are_fine(self, monkeypatch):
        from engine import scene_briefs as sb
        seen = {}

        def _fake(prompt, **kw):
            seen["prompt"] = prompt
            return ('["An empty boardroom table with a pen beside a signed '
                    'contract, window light, wide shot"]', {})
        monkeypatch.setattr("engine.generator._call_grok", _fake)
        sb.generate_scene_briefs(["A chief executive signs the merger agreement"])
        p = seen["prompt"]
        assert "never a real, named or recognisable person" in p
        assert "unless the story is about a person" not in p

    def test_motion_prompts_say_it(self):
        from engine import hook_short_motion as hsm
        from engine import long_form_motion as lfm
        assert PHRASE in hsm.motion_prompt("a launch tower at dawn", "h")
        assert PHRASE in hsm.animate_prompt("a launch tower at dawn", "h")
        assert lfm._SUFFIX.endswith(PHRASE)

    def test_the_hint_never_reads_as_a_style_to_the_retention_prior(self):
        """``scripts/build_gallery_retention.py`` ranks comma phrases of up
        to four words as styles; every chunk of the hint is longer, so the
        rule can never be credited with (or blamed for) retention."""
        sys.path.insert(0, str(ROOT / "scripts"))
        import build_gallery_retention as bgr
        from engine.grok_imagine import NO_REAL_PEOPLE_HINT
        assert bgr._prompt_phrases(NO_REAL_PEOPLE_HINT) == []


# ---------------------------------------------------------------------------
# 3. Share quotes on fact cards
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

    def test_a_real_close_line_leaves_the_frame(self):
        t = ROOT / "digests/tesla_shorts_time/Tesla_Shorts_Time_Pod_Ep600_20260909_transcript.json"
        if not t.exists():
            pytest.skip("transcript not in this checkout")
        cards = fc.fact_cards_for_episode(t) or []
        assert "$368.16" not in [f for _, f, _ in cards]
