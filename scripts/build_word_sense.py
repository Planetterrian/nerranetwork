#!/usr/bin/env python3
"""Learn what the network's words mean from its own texts (Dec 30 2026).

Two words are near when they keep the same company: every English digest and
every picture's description is read, each word counted with those around it, and
the table of counts folded into ``DIMS`` numbers a word (positive pointwise
mutual information, then a truncated SVD). No model is asked, nothing is
bought; it takes about a minute.

Writes ``data/word_sense.npz`` for ``engine/word_sense.py``. Run it again by
hand when shows on new subjects have joined::

    python scripts/build_word_sense.py
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path
from typing import Iterator, List

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import gallery_library, story_library  # noqa: E402
from engine.word_sense import TABLE  # noqa: E402

DIMS = 48
#: How far apart two words may stand; how many texts a word needs to be learned
#: from, and to be kept.
WINDOW = 12
LEAST_TEXTS = 3
KEEP_TEXTS = 8
MOST_WORDS = 24000
_CYRILLIC = re.compile(r"[а-яА-Я]")


def _words(text: str) -> List[str]:
    return [story_library._root(w)
            for w in story_library._TOKEN.findall(story_library._plain(text))
            if len(w) >= 3 and w.lower() not in story_library._STOP]


def texts() -> Iterator[List[str]]:
    """Every paragraph of the digests, then every picture's description."""
    for path in sorted((ROOT / "digests").glob("*/*.md")):
        text = path.read_text(encoding="utf-8", errors="ignore")
        if path.stem.endswith("_formatted") or len(_CYRILLIC.findall(text)) > 200:
            continue
        for para in re.split(r"\n\s*\n", re.sub(r"https?://\S+", " ", text)):
            words = _words(re.sub(r"(?m)^\s*Sources?:.*$", " ", para))
            if len(words) >= 6:
                yield words
    seen = set()
    for row in gallery_library.load_manifest().get("images", []):
        words = _words(str(row.get("prompt") or "")[:400])
        key = tuple(words[:12])
        if len(words) >= 4 and key not in seen:
            seen.add(key)
            yield words


def learn(paras: List[List[str]]):
    """``(words, one row of DIMS numbers for each)``, the rarest left out."""
    found = Counter(w for p in paras for w in set(p))
    vocab = [w for w, n in found.most_common(MOST_WORDS) if n >= LEAST_TEXTS]
    index = {w: i for i, w in enumerate(vocab)}
    size = len(vocab)
    pairs = np.zeros((size, size), dtype=np.float32)
    for p in paras:
        row = np.array([index[w] for w in p if w in index], dtype=np.int64)
        for gap in range(1, min(WINDOW, len(row) - 1) + 1):
            np.add.at(pairs, (row[:-gap], row[gap:]), 1.0 / (1 + 0.15 * gap))
    pairs += pairs.T
    np.fill_diagonal(pairs, 0)
    each = pairs.sum(1)
    context = each ** 0.75
    context /= context.sum()
    with np.errstate(divide="ignore", invalid="ignore"):
        table = np.log(pairs / (each[:, None] * context[None, :] + 1e-12))
    table[~np.isfinite(table)] = 0
    table = np.maximum(table - 0.7, 0).astype(np.float32)
    basis = np.random.default_rng(1).standard_normal((size, DIMS + 40)).astype(np.float32)
    for _ in range(6):
        basis = np.linalg.qr(table @ basis)[0]
        basis = np.linalg.qr(table.T @ basis)[0]
    left, strength, _right = np.linalg.svd(table @ basis, full_matrices=False)
    kept = [i for i, w in enumerate(vocab) if found[w] >= KEEP_TEXTS]
    rows = left[kept, :DIMS] * np.sqrt(strength[:DIMS])
    return [vocab[i] for i in kept], rows / (np.linalg.norm(rows, axis=1, keepdims=True) + 1e-9)


def main() -> int:
    paras = list(texts())
    vocab, rows = learn(paras)
    TABLE.parent.mkdir(exist_ok=True)
    np.savez_compressed(TABLE, words=np.array("\n".join(vocab)),
                        rows=np.round(rows * 127).astype(np.int8))
    print(f"{len(paras)} texts, {len(vocab)} words -> {TABLE} "
          f"({TABLE.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
