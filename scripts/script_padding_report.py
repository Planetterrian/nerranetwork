#!/usr/bin/env python3
"""Do thin-day scripts still pad? Read-only, no network, no model.

    python scripts/script_padding_report.py 2026-12-09 2026-12-22

Two groups of episodes over the window: those whose short draft went through
the script expansion retry (``podcast_script_retry`` in the credit file) and
the rest. For each group it prints, from committed files only:

* script words / digest prose words (above 1.3 the script can only repeat);
* the share of sentences that carry no new fact and share at least half their
  content words with the four before them ("near-restated");
* the daily audit's REPETITIVE share.

What the near-restated share is good for (checked Dec 22 2026 against 128
audit-quoted sentences and a hand read of 36): an episode at 5% or more was
flagged 19 times of 22, and 16 of those 22 were retried drafts. It finds
PADDING. It does not find a story told twice in fresh words (it caught 19 of
the 128 quoted sentences), so a low number is not a clean script.

Consumer: the ``retry-asks-what-the-digest-holds-2026-12-22`` readout in
``docs/experiments.yaml``.
"""
from __future__ import annotations

import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.generator import digest_prose_word_count  # noqa: E402
from engine.script_audit import (  # noqa: E402
    _fact_body_sentences, _fact_salient, fact_states,
)

PADDED_RATIO = 1.3
WINDOW, COVER, MIN_WORDS = 4, 0.5, 4
#: The sentence measure reads English only.
SKIP_SHOWS = {"finansy_prosto", "privet_russian"}
SHOW_DIRS = {"tesla": "tesla_shorts_time"}


def near_restated_share(script: str) -> float:
    """Percent of sentences that add no fact and re-use their neighbours' words."""
    sentences = _fact_body_sentences(script)
    states = fact_states(sentences)
    words = [_fact_salient(s) for s in sentences]
    hits = 0
    for i in range(3, len(sentences)):
        if states[i] or len(words[i]) < MIN_WORDS:
            continue
        seen = set().union(*words[max(0, i - WINDOW):i])
        hits += len(words[i] & seen) / len(words[i]) >= COVER
    return 100.0 * hits / max(1, len(sentences))


def episodes(start: str, end: str, root: Path = ROOT) -> list:
    """One row per audited episode of the window that has its files committed."""
    history = json.loads((root / "api/editorial_score_history.json").read_text(encoding="utf-8"))
    out = []
    for row in history["rows"]:
        show, number = row["show"], int(row["episode"])
        if not start <= row["date"] <= end or show in SKIP_SHOWS or not row.get("flags"):
            continue
        folder = root / "digests" / SHOW_DIRS.get(show, show)
        readers = sorted(folder.glob(f"*_Ep{number:03d}_*_reader.txt"))
        credits = sorted(folder.glob(f"credit_usage_*_ep{number:03d}.json"))
        if not readers or not credits:
            continue
        digest = Path(re.sub(r"_reader\.txt$", ".md", str(readers[0])))
        digest_words = digest_prose_word_count(
            digest.read_text(encoding="utf-8")) if digest.exists() else 0
        if not digest_words:
            continue
        script = readers[0].read_text(encoding="utf-8")
        calls = json.loads(credits[0].read_text(encoding="utf-8"))["services"]["grok_api"]
        out.append({
            "date": row["date"], "show": show, "episode": number,
            "retried": "podcast_script_retry" in calls,
            "rescued": "podcast_script_floor_reroll" in calls,
            "ratio": len(script.split()) / digest_words,
            "near_restated": near_restated_share(script),
            "flagged": bool(row["flags"].get("REPETITIVE")),
        })
    return out


def summary(rows: list) -> dict:
    if not rows:
        return {"episodes": 0}
    n = len(rows)
    return {
        "episodes": n,
        "ratio_median": round(statistics.median(r["ratio"] for r in rows), 2),
        "padded_share": round(sum(r["ratio"] >= PADDED_RATIO for r in rows) / n, 2),
        "near_restated_pct": round(statistics.mean(r["near_restated"] for r in rows), 1),
        "flagged_share": round(sum(r["flagged"] for r in rows) / n, 2),
        "second_rescue_calls": sum(r["rescued"] for r in rows),
    }


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    rows = episodes(*argv)
    print("retried    ", summary([r for r in rows if r["retried"]]))
    print("not retried", summary([r for r in rows if not r["retried"]]))
    for r in sorted(rows, key=lambda r: -r["ratio"]):
        if r["retried"]:
            print(f"  {r['date']} {r['show']:<26} Ep{r['episode']:<4} "
                  f"script/digest {r['ratio']:.2f}  near-restated {r['near_restated']:.1f}%"
                  f"  {'flagged' if r['flagged'] else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
