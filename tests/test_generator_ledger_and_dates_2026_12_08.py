"""Dec 8 2026 code-health pass: three generator defects.

1. ``_strip_hallucinated_timestamps`` matched a date ANYWHERE on a bullet
   or numbered line, so "- Effective date: January 1, 2027. Fines double"
   lost its date. A stamp is only stripped at the line's (or the bold
   span's) tail, and never after a word that names a date.
2. A combined generation that wrote a ledger after BOTH halves left the
   first block's raw JSON in the published digest (only the last block is
   extracted).
3. A kept digest expansion whose ledger was carried over lost the combined
   script (the carry rewrote the text the script is keyed on), so the run
   paid for a second script call.
"""
from __future__ import annotations

import json
import types

import pytest

import engine.generator as g
from engine.claims import extract_claims_block
from engine.generator import _strip_hallucinated_timestamps, split_combined_output


class TestTimestampStampOnlyAtTheTail:
    @pytest.mark.parametrize("line", [
        "- Effective date: January 1, 2027. Fines double after that.",
        "1. **Starship Flight 12: SpaceX** The launch window opens — March 14, 2027, pending the FAA licence.",
        "- Comment deadline: Friday, December 18, 2026 at 5:00 PM",
        "- Comment deadline: December 18, 2026",
        "* Launch window opens: March 14, 2027",
    ])
    def test_real_dates_survive(self, line):
        assert _strip_hallucinated_timestamps(line) == line

    @pytest.mark.parametrize("line, want", [
        ("1. Tesla Semi Incentives Available: May 06, 2026, 9:04 AM PDT",
         "1. Tesla Semi Incentives Available"),
        ("**Tesla announces Q4 results: May 06, 2026, 9:04 AM PDT** (Reuters)",
         "**Tesla announces Q4 results** (Reuters)"),
        ("* Tesla recall affects 200K vehicles: May 6, 2026",
         "* Tesla recall affects 200K vehicles"),
    ])
    def test_invented_stamps_still_go(self, line, want):
        assert _strip_hallucinated_timestamps(line) == want


class TestOneLedgerFromACombinedGeneration:
    def test_both_halves_ledgers_become_one_block(self):
        raw = ('1. Story one happened.\n\n```claims\n[{"id":"c1","claim":"a"}]\n```\n'
               "\nPODCAST SCRIPT\nStory one happened, said the host.\n\n"
               '```claims\n[{"id":"c2","claim":"b"}]\n```\n')
        digest, script = split_combined_output(raw)
        assert script is not None and "```claims" not in script
        assert digest.count("```claims") == 1
        clean, claims = extract_claims_block(digest)
        assert "```" not in clean and '"claim"' not in clean
        assert [c["id"] for c in claims] == ["c1", "c2"]

    def test_extract_removes_every_block_and_keeps_the_last(self):
        text = ('Body.\n\n```claims\n[{"id":"old"}]\n```\n\nMore body.\n\n'
                '```claims\n[{"id":"new"}]\n```\n')
        clean, claims = extract_claims_block(text)
        assert "```claims" not in clean and "More body." in clean
        assert [c["id"] for c in claims] == ["new"]


def test_kept_expansion_with_carried_ledger_keeps_the_combined_script(tmp_path, monkeypatch):
    prompt = tmp_path / "p.txt"
    prompt.write_text("Write a digest. {x}", encoding="utf-8")
    llm = types.SimpleNamespace(
        digest_prompt_file=str(prompt), max_tokens=4000, podcast_max_tokens=4000,
        system_prompt_file="", model="grok-4.3", digest_temperature=0.7,
        podcast_temperature=0.8, stream=False, reasoning_effort="",
        digest_expand_below_target=True, min_digest_words=60,
        digest_expansion_attempts=1, min_digest_facts=0, min_podcast_words=50,
        fallback_model="x")
    cfg = types.SimpleNamespace(
        llm=llm, name="Show", slug="show", keywords=(),
        source_integrity=types.SimpleNamespace(enabled=True),
        narrative_mode=False, tts=None)
    script = " ".join(f"Sentence {a} {b} about item {i}." for i, (a, b) in enumerate(
        (a, b) for a in "abcdefghijklmnopqrst" for b in "uvwxyz0123"))
    words = ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo "
             "lima mike november oscar papa quebec romeo sierra tango").split()

    def body(n):
        return "\n".join(
            f"{i + 1}. **Story {words[i]} headline: Outlet** The {words[i]} {words[i + 1]} "
            f"council voted {i * 7 + 3} to {i + 2} on {words[i + 2]} {words[i + 3]} plans "
            f"in {words[i + 4]}." for i in range(n))

    ledger = "```claims\n" + json.dumps([{
        "id": "c1", "claim": "x", "episode_span": "The alpha bravo council",
        "source_url": "https://a.b/c", "supporting_quote": "q"}]) + "\n```"
    calls = []

    def fake(prompt, **kw):
        calls.append(1)
        if len(calls) == 1:
            return body(2) + "\n\n" + ledger + "\n\nPODCAST SCRIPT\n" + script, {"finish_reason": "stop"}
        return body(6) + "\n\n```claims\n[]\n```\n\nPODCAST SCRIPT\n" + script, {"finish_reason": "stop"}

    monkeypatch.setattr(g, "_call_grok", fake)
    monkeypatch.setattr(g, "_validate_llm_output", lambda *a, **k: 0)
    monkeypatch.setattr(g, "_publication_floor_for", lambda c, m: 0)
    g.take_combined_script()  # clear any stash from another test
    fn = getattr(g.generate_digest, "__wrapped__", g.generate_digest)
    text = fn({"x": "", "_combined_podcast_prompt": "Write script"}, cfg)
    assert len(calls) == 2 and "foxtrot" in text  # the expansion was kept
    assert g.take_combined_script() is not None
