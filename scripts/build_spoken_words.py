#!/usr/bin/env python3
"""Count how ordinary a word is on the network: ``data/spoken_words.json``.

``engine/story_library.py`` shows an older picture when the words it was drawn
from are being said, and "charged", "five" or "deep" say nothing about a
picture: taken at face value they put charging cables over an indictment. A
word is ordinary when many different shows say it, so this counts, for every
word, the shows that use it in at least a fifth of their recent episodes (a
word that one show says every day is that show's subject, not an ordinary one).

The table changes slowly: run it again when a show starts to sound different,
never on a schedule.

    python scripts/build_spoken_words.py            # prints what would change
    python scripts/build_spoken_words.py --write
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.story_library import SPOKEN_WORDS, _content, _plain, _spoken  # noqa: E402

#: The digests read of each show, and the fewest that say anything about it.
EPISODES = 40
FEWEST = 8
#: The share of a show's episodes that have a word for the show to count.
SHARE = 0.2
#: A word that one show alone says often is not listed: it is that show's own.
LEAST_SHOWS = 2


def recent_digests(root: Path) -> Dict[str, List[Path]]:
    """The newest digests of every show, by its folder."""
    out: Dict[str, List[Path]] = {}
    for folder in sorted((root / "digests").iterdir()):
        dated = [(m.group(1), p) for p in folder.glob("*.md")
                 if (m := re.search(r"_Ep\d+_(\d{8})", p.name))] if folder.is_dir() else []
        if len(dated) >= FEWEST:
            out[folder.name] = [p for _d, p in sorted(dated, reverse=True)[:EPISODES]]
    return out


def count(root: Path) -> dict:
    shows: Counter = Counter()
    digests = recent_digests(root)
    for paths in digests.values():
        words: Counter = Counter()
        for path in paths:
            text = re.sub(r"https?://\S+", "", path.read_text(encoding="utf-8", errors="ignore"))
            words.update(set(_content(_plain(text))))
        shows.update(w for w, n in words.items() if n >= SHARE * len(paths))
    return {"shows": len(digests),
            "words": {w: n for w, n in sorted(shows.items()) if n >= LEAST_SHOWS}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="replace the committed table")
    args = ap.parse_args()
    table = count(ROOT)
    old_shows, old = _spoken()
    changed = sorted(w for w in {*old, *table["words"]}
                     if abs(old.get(w, 0) - table["words"].get(w, 0)) > 3)
    print(f"{table['shows']} shows, {len(table['words'])} words (committed: {old_shows}, "
          f"{len(old)}); {len(changed)} moved by more than three shows: {' '.join(changed[:40])}")
    if args.write:
        SPOKEN_WORDS.write_text(json.dumps(table, separators=(",", ":")) + "\n",
                                encoding="utf-8")
        print(f"wrote {SPOKEN_WORDS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
