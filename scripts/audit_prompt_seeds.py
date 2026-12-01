#!/usr/bin/env python3
"""Find prompt SEEDS: a quoted phrase in a show's prompt that its scripts
keep opening sentences with.

CLAUDE.md, "De-seed by shape, never with a quotable example": every seeded
template tic in this network's history came from a prompt supplying the
literal sentence it wanted — or quoting the bad one it banned. Three
generations are in the archive, and the Dec 1 2026 frame-memory pass found
two more still live (Env Intel's Compliance Brief lead-in, 35 of 77
episodes; Offshore North's quest line, 10 of 15). Nothing measured the
class, so each was found by ear.

This is a READ-ONLY instrument (like ``engine/script_audit.py``): it reads
each show's podcast and digest prompts (with their ``<<include:>>``
snippets), takes every quoted span of three or more words, and counts how
many of the show's newest committed scripts open a sentence with that
span's first words. A span whose opener recurs is listed with its file and
line, whether the surrounding text reads as a ban, and the count. It never
edits a prompt: the fix is a description by shape and a listen
(landmine #17).

    python scripts/audit_prompt_seeds.py                # every show, 30 scripts
    python scripts/audit_prompt_seeds.py --show env_intel --scripts 60
    python scripts/audit_prompt_seeds.py --json api/prompt_seeds.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import frame_memory as fm  # noqa: E402

#: How many words of a quoted span make its opener (the frame-memory width).
OPENER_WORDS = fm.FRAME_WORDS
#: Fewest words a quoted span needs to be judged (shorter is a label).
MIN_SPAN_WORDS = 3
#: A span is listed when its opener opens a sentence in at least this many
#: of the scripts read.
MIN_SCRIPTS = 3
#: Words near a quote that make it a ban rather than a request.
_BAN_RE = re.compile(r"\b(never|banned?|don'?t|do not|avoid|instead of|not |no more|stop)\b", re.I)
_QUOTE_RE = re.compile(r"[\"“]([^\"“”\n]{6,240})[\"”]")
_INCLUDE_RE = re.compile(r"<<include:\s*([^>]+?)\s*>>")


def prompt_files(cfg) -> List[Path]:
    """The show's podcast and digest prompt files plus their includes."""
    out: List[Path] = []
    llm = getattr(cfg, "llm", None)
    for attr in ("podcast_prompt_file", "digest_prompt_file", "system_prompt_file",
                 "podcast_system_prompt_file"):
        rel = getattr(llm, attr, "") if llm is not None else ""
        if not rel:
            continue
        path = Path(rel)
        if not path.is_absolute():
            path = ROOT / path
        if path.exists() and path not in out:
            out.append(path)
            for inc in _INCLUDE_RE.findall(path.read_text(encoding="utf-8")):
                inc_path = path.parent / inc.strip()
                if inc_path.exists() and inc_path not in out:
                    out.append(inc_path)
    return out


def quoted_spans(path: Path) -> Iterable[Dict]:
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        for m in _QUOTE_RE.finditer(line):
            span = m.group(1).strip().rstrip(".…").strip()
            words = fm._WORD_RE.findall(span)
            if len(words) < MIN_SPAN_WORDS:
                continue
            if "{" in span:  # a placeholder, not wording
                continue
            context = line[max(0, m.start() - 120):m.start()]
            yield {
                "file": str(path.relative_to(ROOT)),
                "line": lineno,
                "span": span,
                "opener": " ".join(w.lower() for w in words[:OPENER_WORDS]),
                "reads_as_ban": bool(_BAN_RE.search(context)),
            }


def script_openers(paths: List[Path]) -> List[set]:
    """Per script: the normalised openers of its sentences (every width up
    to OPENER_WORDS, so a three-word quote is matched too)."""
    out = []
    for p in paths:
        seen = set()
        for sent in fm._sentences(p.read_text(encoding="utf-8", errors="ignore")):
            words = [w.lower() for w in fm._WORD_RE.findall(sent)]
            for n in range(MIN_SPAN_WORDS, OPENER_WORDS + 1):
                if len(words) >= n:
                    seen.add(" ".join(words[:n]))
        out.append(seen)
    return out


def audit_show(slug: str, n_scripts: int) -> List[Dict]:
    from engine.config import load_config

    cfg = load_config(ROOT / "shows" / f"{slug}.yaml")
    out_dir = Path(fm._config_output_dir(cfg) or "")
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    if not out_dir.is_dir():
        return []
    paths = fm.script_paths(out_dir, window=n_scripts)
    if len(paths) < MIN_SCRIPTS:
        return []
    openers = script_openers(paths)
    anchors = [re.compile(pat, re.I) for pat in fm._exempt_patterns_for(cfg)]
    found: Dict[tuple, Dict] = {}
    for pf in prompt_files(cfg):
        for q in quoted_spans(pf):
            hits = sum(1 for s in openers if q["opener"] in s)
            if hits < MIN_SCRIPTS:
                continue
            key = (q["file"], q["opener"])
            if key not in found:
                # A chapter anchor or a listed requirement is asked for on
                # purpose: the chapter parser needs those words spoken.
                anchor = any(rx.search(q["span"]) for rx in anchors)
                found[key] = dict(q, show=slug, scripts_hit=hits, scripts_read=len(paths),
                                  anchor=anchor)
    return sorted(found.values(), key=lambda r: -r["scripts_hit"])


def show_slugs() -> List[str]:
    return sorted(p.stem for p in (ROOT / "shows").glob("*.yaml") if not p.name.startswith("_"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--show", action="append", help="show slug (repeatable); default every show")
    ap.add_argument("--scripts", type=int, default=30, help="newest scripts read per show")
    ap.add_argument("--json", help="also write the rows to this path")
    ap.add_argument("--all", action="store_true",
                    help="also list chapter anchors and listed requirements (hidden by default)")
    args = ap.parse_args(argv)
    rows: List[Dict] = []
    for slug in args.show or show_slugs():
        try:
            rows.extend(audit_show(slug, args.scripts))
        except Exception as exc:  # noqa: BLE001 — one bad YAML never hides the rest
            print(f"{slug}: skipped ({exc})", file=sys.stderr)
    if not args.all:
        rows = [r for r in rows if not r["anchor"]]
    for r in rows:
        kind = "anchor" if r["anchor"] else ("ban-quote" if r["reads_as_ban"] else "request")
        print(f"{r['show']:26} {r['scripts_hit']:>3}/{r['scripts_read']:<3} {kind:9} "
              f"{r['file']}:{r['line']}  \"{r['span'][:70]}\"")
    if not rows:
        print("no seeded openers found")
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
