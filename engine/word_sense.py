"""How near two texts are in meaning, by the company their words keep
(Dec 30 2026).

``engine/story_library.py`` finds a picture by the words it shares with what is
being said, and a word can mean two things: over "in mouse experiments" stood a
computer mouse, over cocoa farmers a tank farm, over "the key value cache" a
Waste Connections lorry. The network's own digests say which words belong
together: ``scripts/build_word_sense.py`` learned 48 numbers a word from them.

Costs nothing and asks no model. Without the table (or numpy) :func:`sense` is
``None`` and the caller goes by the words alone.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Mapping, Optional

logger = logging.getLogger(__name__)

TABLE = Path(__file__).resolve().parent.parent / "data" / "word_sense.npz"


@lru_cache(maxsize=1)
def _table():
    try:
        import numpy as np

        with np.load(TABLE, allow_pickle=False) as data:
            words = str(data["words"]).split("\n")
            return {w: i for i, w in enumerate(words)}, data["rows"].astype(np.float32) / 127
    except Exception as exc:  # noqa: BLE001 — the words alone still work
        logger.warning("word sense: no table (%s)", exc)
        return None


def sense(weights: Mapping[str, float]):
    """What a text is about: its words (as ``story_library._root`` leaves them),
    each with its weight, as one direction. ``None`` when none is known."""
    table = _table()
    if table is None:
        return None
    import numpy as np

    index, rows = table
    known = [(index[w], weight) for w, weight in weights.items() if weight and w in index]
    if not known:
        return None
    at, weight = zip(*known)
    out = np.asarray(weight, dtype=np.float32) @ rows[list(at)]
    length = float(np.linalg.norm(out))
    return out / length if length else None


def nearness(one, other) -> Optional[float]:
    """-1 to 1 for two :func:`sense` directions; ``None`` when either is not known."""
    return None if one is None or other is None else float(one @ other)
