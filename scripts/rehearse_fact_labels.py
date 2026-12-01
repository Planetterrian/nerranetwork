#!/usr/bin/env python3
"""Rehearse model-written fact-card labels (Dec 1 2026) on committed episodes.

For each show's last N episodes: the cards as they ship today (transcript
labels) and as engine.fact_labels would label them, with the spoken sentence.
One Grok text call per episode; publishes nothing. Writes a Markdown table
and a JSON report.

    python scripts/rehearse_fact_labels.py tesla spacex fascinating_frontiers --last 3 --out out
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv=None) -> int:
    from engine import fact_labels
    from engine.config import load_config
    from engine.fact_cards import fact_cards_for_episode
    from engine.visual_reuse import load_transcript_words

    ap = argparse.ArgumentParser()
    ap.add_argument("shows", nargs="+")
    ap.add_argument("--last", type=int, default=3)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    md = ["# Fact-card labels: today vs model-written (checked)\n"]
    report = []
    totals = {"cards": 0, "unlabelled_today": 0, "model_labels": 0, "dropped": 0}
    for slug in a.shows:
        cfg = load_config(ROOT / "shows" / f"{slug}.yaml")
        od = ROOT / cfg.episode.output_dir
        eps = sorted({int(m.group(1)) for p in od.glob("*_transcript.json")
                      if (m := re.search(r"Ep(\d+)_", p.name))})[-a.last:]
        for ep in eps:
            tr = next(od.glob(f"*Ep{ep:03d}_*_transcript.json"))
            ch = od / f"chapters_ep{ep:03d}.json"
            today = fact_cards_for_episode(tr, ch if ch.exists() else None) or []
            words = load_transcript_words(tr)
            after, stats = fact_labels.label_cards(today, words, show_name=cfg.name)
            amap = {round(s, 2): lab for s, _f, lab in after or []}
            md.append(f"\n## {cfg.name} Ep{ep}\n\n| time | figure | today | model (checked) | spoken |\n|---|---|---|---|---|")
            rows = []
            for s, f, lab in today:
                new = amap.get(round(s, 2))
                sent = fact_labels.sentence_at(words, s)
                shown = "(dropped)" if new is None else new
                md.append(f"| {int(s // 60)}:{int(s % 60):02d} | {f} | {lab or '—'} | {shown or '—'} | {sent[:140]} |")
                rows.append({"t": s, "figure": f, "today": lab, "after": new, "sentence": sent})
                totals["cards"] += 1
                totals["unlabelled_today"] += 0 if lab else 1
            totals["model_labels"] += stats["model_labels"]
            totals["dropped"] += stats["dropped"]
            report.append({"show": slug, "episode": ep, "cards": rows, "stats": stats})
    md.insert(1, f"\n{totals['cards']} cards; {totals['unlabelled_today']} carry no label today; "
                 f"{totals['model_labels']} got a checked model label; {totals['dropped']} dropped.\n")
    (out / "fact_labels.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (out / "fact_labels.json").write_text(json.dumps({"totals": totals, "episodes": report},
                                                     indent=2) + "\n", encoding="utf-8")
    print(json.dumps(totals))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
