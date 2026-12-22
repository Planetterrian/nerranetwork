#!/usr/bin/env python3
"""Grok-powered Show Review Agent — the near-free replacement for the
Claude-Opus `claude-code-action` review job.

The scheduled `show-review.yml` workflow used to spend ~$6-9/run driving
Claude Opus 4.8 through the `/review-show` playbook. The cost was dominated by
cache-reads of the 125 KB `CLAUDE.md` replayed across a long agentic loop. This
script does the same job for ~$0.30/run on Grok-4.3 (xAI; `GROK_API_KEY`,
already configured for the podcast pipeline) by:

  1. Gathering the review context deterministically (reusing
     `scripts/review_snapshot.build_snapshot`, the ledger, CLAUDE.md, prompts,
     and the last ~10 episodes' transcripts/chapters).
  2. Making ONE Grok-4.3 call with the `.claude/commands/review-show.md`
     playbook as the system prompt, requesting a structured JSON analysis.
  3. Writing the review doc + ledger entry + advancing the rotation, then
     opening a DRAFT PR.

Nov 24 2026 — the agent APPLIES its changes to its own branch. Until then
every proposal sat in the PR body and nine merged reviews changed no show. Now
each proposed change to the reviewed show's own prompts or YAML is applied by
``scripts/review_changes.apply_proposals`` (exact-once ``old`` text, the file
must still load; anything else stays a proposal with its reason), the
workflow dispatches a rehearsal of the branch (Actions "Run show",
``rehearse: true``), and the PR stays a DRAFT whose merge waits for the
operator's listen — the A/B-listen gate (landmine #17) is the merge, not the
edit. The PR's merge tier (``review_changes.tier_for_paths``) goes in its
body and in ``.review_result.json`` for the workflow and the weekly slate.

Usage:
    python scripts/run_show_review.py tesla
    python scripts/run_show_review.py tesla --dry-run     # no git/PR; prints to stdout
    python scripts/run_show_review.py network             # cross-cutting meta review
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

# engine.generator pulls in heavy CI-only deps (tenacity) and the full fetch
# stack — import it lazily inside run_grok_review so this module loads (and its
# gather/parse/write logic is unit-testable) without those installed.
from engine.tracking import _estimate_grok_cost, billed_usage  # noqa: E402

# grok-4.5 (2026-07-08): +16 points on the Artificial Analysis index over
# 4.3 — the largest generation jump xAI has posted — with configurable
# reasoning effort. Its worse confident-hallucination profile matters for
# the news digests (which stay on grok-4.3) but not here: the reviewer
# ANALYZES committed transcripts and its proposals are operator-gated
# behind a draft PR, so a sharper analyst is pure upside. Cost moves
# ~$0.30 -> ~$0.75/run at 2 runs/week. Env-overridable for rollback.
REVIEW_MODEL = os.environ.get("REVIEW_MODEL", "grok-4.5")

# Context caps so a huge show can't blow past Grok's window or run up cost.
MAX_EPISODES = 10
MAX_TRANSCRIPT_WORDS = 4000      # per transcript
MAX_PRIOR_REVIEW_DOCS = 2        # most-recent prior review docs to include
MAX_PRIOR_REVIEW_CHARS = 8000    # per prior review doc

# ---------------------------------------------------------------------------
# Context gathering
# ---------------------------------------------------------------------------


def _read(path: Path, limit: int | None = None) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if limit is not None and len(text) > limit:
        text = text[:limit] + f"\n…[truncated, {len(text)} chars total]…"
    return text


def _episode_num(path: Path) -> int | None:
    m = re.search(r"[Ee]p(\d+)", path.name)
    return int(m.group(1)) if m else None


def _latest(paths, count: int):
    numbered = [(n, p) for p in paths if (n := _episode_num(p)) is not None]
    numbered.sort()
    return [p for _, p in numbered[-count:]]


def _truncate_words(text: str, max_words: int) -> str:
    words = text.split()
    if len(words) <= max_words:
        return text
    return " ".join(words[:max_words]) + f"\n…[truncated to {max_words} words]…"


def _claude_md_section(slug: str) -> str:
    """Pull the slug's quality-pass paragraphs + the Known Landmines block
    from CLAUDE.md instead of shipping the whole 125 KB file."""
    text = _read(ROOT / "CLAUDE.md")
    if not text:
        return ""
    chunks: list[str] = []
    # The per-show notes live as bolded "**XX** (Models & Agents) …" bullets and
    # "**<date> quality pass**" paragraphs; grab paragraphs mentioning the slug
    # or its likely display tokens.
    needles = {slug, slug.replace("_", " ")}
    for para in re.split(r"\n\n+", text):
        low = para.lower()
        if any(n in low for n in needles):
            chunks.append(para.strip())
    # Always include the Landmines header region (guardrail context).
    m = re.search(r"## Known Landmines.*?(?=\n## |\Z)", text, re.DOTALL)
    if m:
        chunks.append(m.group(0)[:6000])
    return "\n\n".join(chunks)[:20000]


def gather_show_context(slug: str, episodes: int = MAX_EPISODES) -> str:
    """Pack everything a show review reads into one prompt body."""
    from review_snapshot import build_snapshot

    parts: list[str] = []

    parts.append("## DETERMINISTIC SNAPSHOT\n" + build_snapshot(slug, episodes))

    section = _claude_md_section(slug)
    if section:
        parts.append("## CLAUDE.md — relevant notes + landmines\n" + section)

    ledger = ROOT / "docs" / "reviews" / "ledger" / f"{slug}.yaml"
    if ledger.exists():
        parts.append("## LEDGER (score the pending predictions; honor do_not_retry)\n"
                     + _read(ledger))
    else:
        parts.append("## LEDGER\n(no ledger yet — this is the first recorded review)")

    # Most-recent prior review docs.
    prior = sorted((ROOT / "docs" / "reviews").glob(f"{slug}_review_*.md"))
    prior += sorted((ROOT / "docs").glob(f"{slug}_review_*.md"))
    for doc in prior[-MAX_PRIOR_REVIEW_DOCS:]:
        parts.append(f"## PRIOR REVIEW: {doc.name}\n"
                     + _read(doc, MAX_PRIOR_REVIEW_CHARS))

    # Config + prompts.
    parts.append(f"## shows/{slug}.yaml\n" + _read(ROOT / "shows" / f"{slug}.yaml"))
    for prompt in sorted((ROOT / "shows" / "prompts").glob(f"{slug}_*.txt")):
        parts.append(f"## PROMPT {prompt.name}\n" + _read(prompt, 12000))
    hook = ROOT / "shows" / "hooks" / f"{slug}.py"
    if hook.exists():
        parts.append(f"## HOOK shows/hooks/{slug}.py\n" + _read(hook, 12000))

    # Last N episodes: digests, scripts, transcripts (the "ears"), chapters.
    out_dir = ROOT / "digests" / slug
    if out_dir.exists():
        for path in _latest(out_dir.glob("*_transcript.txt"), episodes):
            parts.append(f"## TRANSCRIPT {path.name}\n"
                         + _truncate_words(_read(path), MAX_TRANSCRIPT_WORDS))
        for path in _latest(out_dir.glob("chapters_ep*.json"), episodes):
            parts.append(f"## CHAPTERS {path.name}\n" + _read(path, 4000))
        # Digests only if no transcripts were found (avoid double-paying tokens).
        if not _latest(out_dir.glob("*_transcript.txt"), episodes):
            for path in _latest(out_dir.glob("*.md"), 3):
                parts.append(f"## DIGEST {path.name}\n"
                             + _truncate_words(_read(path), MAX_TRANSCRIPT_WORDS))

    return "\n\n".join(parts)


_PENDING_PREDICTION_RE = re.compile(
    r"^(?P<indent>[ \t]*)-\s*metric:\s*(?P<metric>.+?)\s*$", re.M)


def pending_predictions(ledger_path: Path) -> list[dict]:
    """The ledger's ``verdict: pending`` predictions, each with the review
    date it was made on. ``yaml.safe_load`` first; three committed ledgers
    carry unquoted ``: `` inside list items, so a parse failure falls back to
    a line scan that pairs each ``- metric:`` with the next ``verdict:``."""
    text = _read(ledger_path)
    if not text:
        return []
    out: list[dict] = []
    try:
        data = yaml.safe_load(text) or {}
        for review in data.get("reviews") or []:
            if not isinstance(review, dict):
                continue
            for p in review.get("predictions") or []:
                if isinstance(p, dict) and str(p.get("verdict", "")).strip() == "pending":
                    out.append({
                        "date": str(review.get("date", "")),
                        "metric": " ".join(str(p.get("metric", "")).split()),
                        "baseline": " ".join(str(p.get("baseline", "")).split()),
                        "expected": " ".join(str(p.get("expected", "")).split()),
                    })
        return out
    except yaml.YAMLError:
        pass
    date = ""
    current: dict | None = None
    for line in text.splitlines():
        dm = re.match(r"^\s*-\s*date:\s*['\"]?(\d{4}-\d{2}-\d{2})", line)
        if dm:
            date = dm.group(1)
            continue
        mm = _PENDING_PREDICTION_RE.match(line)
        if mm:
            current = {"date": date, "metric": mm.group("metric").strip(" '\""),
                       "baseline": "", "expected": ""}
            continue
        if current is None:
            continue
        for key in ("baseline", "expected"):
            km = re.match(rf"^\s*{key}:\s*(.*)$", line)
            if km:
                current[key] = km.group(1).strip(" '\"")
        vm = re.match(r"^\s*verdict:\s*(\S+)", line)
        if vm:
            if vm.group(1).strip(" '\"") == "pending":
                out.append(current)
            current = None
    return out


def gather_network_context() -> str:
    """Cross-cutting meta review: aggregate every ledger + workflow list.

    Nov 3 2026: the network ledger's PENDING predictions lead the context in
    full. Each ledger is truncated to 6,000 characters below and the network
    ledger is ~1,000 lines, so the predictions at its tail — 70 pending of
    94, with three empty ``scored_prior_predictions`` blocks — never reached
    the model, and the one writer of that block had nothing to score.
    """
    parts: list[str] = []
    # _claude_md_section already appends the Known Landmines block.
    section = _claude_md_section("network")
    if section:
        parts.append("## CLAUDE.md — network notes + landmines\n" + section)
    parts.append("## Workflows\n" + "\n".join(
        f"- {p.name}" for p in sorted((ROOT / ".github" / "workflows").glob("*.yml"))))
    pending = pending_predictions(ROOT / "docs" / "reviews" / "ledger" / "network.yaml")
    if pending:
        lines = [f"## NETWORK LEDGER — {len(pending)} PENDING PREDICTIONS "
                 "(score each one in scored_prior_predictions: hit | partial | miss, "
                 "with one line of today's evidence from the committed record)"]
        for p in pending:
            lines.append(f"- [{p['date']}] metric: {p['metric']}")
            if p["baseline"]:
                lines.append(f"  baseline: {p['baseline']}")
            if p["expected"]:
                lines.append(f"  expected: {p['expected']}")
        parts.append("\n".join(lines))
    for ledger in sorted((ROOT / "docs" / "reviews" / "ledger").glob("*.yaml")):
        parts.append(f"## LEDGER {ledger.name}\n" + _read(ledger, 6000))
    # Nov 3 2026: the network target's deterministic snapshot (the audience
    # headline and the Nerra Daily email line), as a show review reads its own.
    try:
        from review_snapshot import build_snapshot
        parts.append("## DETERMINISTIC SNAPSHOT\n" + build_snapshot("network"))
    except Exception as exc:  # noqa: BLE001 — the review runs without it
        parts.append(f"## DETERMINISTIC SNAPSHOT\n(unavailable: {exc})")
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Grok call
# ---------------------------------------------------------------------------

_OUTPUT_CONTRACT = """\

## YOUR OUTPUT (REQUIRED — read carefully)

You are running as a non-interactive script, NOT an autonomous coding agent.
You produce ONE JSON object and nothing else — no markdown fences, no prose
outside the JSON.

The script APPLIES your proposed changes to the reviewed show's own prompt
files (shows/prompts/<slug>_*.txt) and its own YAML (shows/<slug>.yaml) in a
draft branch, then rehearses the episode for the operator to listen to before
merging. Each change applies only when "old" is copied EXACTLY from the file
as shown in the context and occurs exactly once — copy a whole line or more,
never a paraphrase. Changes to any other file (code, _shared prompts,
_defaults.yaml) stay proposals for the operator. Never claim anything
"shipped". Describe the wanted shape in a prompt, never a quotable example
sentence (CLAUDE.md: de-seed by shape). Cite evidence with file:line or a
transcript quote for every finding. A P0 must be true in this week's
files: cite a count from the snapshot or a file dated in the last 7 days. A
prior miss that today's files no longer show is scored in
scored_prior_predictions, never carried forward as a P0.

Return exactly this JSON shape:

{
  "summary": "<one sentence: what this pass found>",
  "review_markdown": "<the full review document body in markdown: an Evidence
     section, a Scoring table for the prior predictions, then P0 / P1 / P2
     findings with file:line or transcript-quote citations, then Deferred. Do
     NOT include a top-level H1 title — the script adds it.>",
  "scored_prior_predictions": [
     {"metric": "<the prior prediction's metric>",
      "verdict": "hit|partial|miss",
      "evidence": "<one line of today's evidence>"}
  ],
  "new_predictions": [
     {"metric": "<measurable metric>", "baseline": "<today's value>",
      "expected": "<what should be true at the next review>"}
  ],
  "proposed_changes": [
     {"file": "shows/prompts/<slug>_podcast.txt", "kind": "prompt|config|code",
      "ab_listen_required": true,
      "old": "<exact current text/snippet>", "new": "<proposed replacement>",
      "rationale": "<why>"}
  ],
  "deferred": ["<recommendation not proposed this pass, carried forward>"],
  "do_not_retry_additions": ["<operator-rejected/reverted idea, if any learned>"]
}

Any change touching a prompt, the spoken script, chapter markers that alter the
audio, or TTS settings MUST have "ab_listen_required": true. Code-only,
metadata-only fixes set it to false. If you propose nothing, return empty lists.
"""


def run_grok_review(slug: str, context: str) -> tuple[dict, dict]:
    from engine.generator import _call_grok  # heavy import deferred to call time

    playbook = _read(ROOT / ".claude" / "commands" / "review-show.md")
    system_prompt = (
        playbook
        + "\n\n---\n\nYou are reviewing target: "
        + slug
        + ".\n"
        + _OUTPUT_CONTRACT
    )
    user_prompt = (
        f"Here is the full review context for `{slug}`. Work through Phase 0-4 "
        f"of the playbook above, then emit the single JSON object specified in "
        f"YOUR OUTPUT.\n\n{context}"
    )
    text, meta = _call_grok(
        user_prompt,
        model=REVIEW_MODEL,
        system_prompt=system_prompt,
        temperature=0.4,
        max_tokens=12000,
        timeout=600.0,
    )
    return _parse_envelope(text), meta


def _parse_envelope(text: str) -> dict:
    """Robust JSON extraction (mirrors engine.synthesizer._parse_envelope)."""
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    candidate = fence.group(1) if fence else text
    parsed = None
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        brace = re.search(r"\{.*\}", candidate, re.DOTALL)
        if brace:
            try:
                parsed = json.loads(brace.group(0))
            except json.JSONDecodeError:
                parsed = None
    if not isinstance(parsed, dict) or "review_markdown" not in parsed:
        # Grok ignored the contract — keep the raw text as the review body so
        # the run still produces a usable (operator-readable) PR.
        return {
            "summary": "Grok did not return the JSON envelope; raw output kept.",
            "review_markdown": text,
            "scored_prior_predictions": [],
            "new_predictions": [],
            "proposed_changes": [],
            "deferred": [],
            "do_not_retry_additions": [],
            "_envelope_ok": False,
        }
    parsed.setdefault("scored_prior_predictions", [])
    parsed.setdefault("new_predictions", [])
    parsed.setdefault("proposed_changes", [])
    parsed.setdefault("deferred", [])
    parsed.setdefault("do_not_retry_additions", [])
    parsed.setdefault("summary", "")
    parsed["_envelope_ok"] = True
    return parsed


# ---------------------------------------------------------------------------
# Artifact writing (safe, deterministic — no audio-affecting edits)
# ---------------------------------------------------------------------------


def write_review_doc(slug: str, result: dict, today: datetime.date) -> Path:
    doc = ROOT / "docs" / "reviews" / f"{slug}_review_{today.strftime('%Y_%m_%d')}.md"
    body = result.get("review_markdown", "").strip()
    header = (
        f"# {slug} — quality review ({today.isoformat()})\n\n"
        f"_Generated by the Grok Show Review Agent "
        f"(`scripts/run_show_review.py`). Changes to this show's own prompts "
        f"and YAML are applied in the review branch and rehearsed; the "
        f"operator listens before merging (landmine #17). The rest are "
        f"listed in the PR body as proposals._\n\n"
    )
    doc.write_text(header + body + "\n", encoding="utf-8")
    return doc


def _yaml_block(obj) -> str:
    """safe_dump with wrapping disabled (width-wrapped plain scalars don't
    round-trip in PyYAML) and proper quoting of any ``: ``-containing string."""
    return yaml.safe_dump(obj, sort_keys=False, allow_unicode=True, width=10**9)


def _indent(text: str, spaces: int) -> str:
    pad = " " * spaces
    return "".join((pad + ln if ln.strip() else ln) + "\n" for ln in text.splitlines())


def _list_indent(text: str, key: str, default: int = 2) -> int:
    """Indentation of the first list item under top-level *key* in *text*.

    Falls back to the ``reviews:`` list's indentation (one ledger style per
    file), then to *default*, when *key* has no items yet."""
    m = re.search(rf"(?m)^{re.escape(key)}:[ \t]*\n((?:[ \t]*#.*\n|[ \t]*\n)*)( *)- ", text)
    if m:
        return len(m.group(2))
    if key != "reviews":
        return _list_indent(text, "reviews", default)
    return default


def update_ledger(slug: str, result: dict, doc: Path, cost: float,
                  today: datetime.date, applied: list[dict] | None = None) -> Path:
    """Append a new review entry by TEXT-SPLICE — never reserialize the
    existing file. Three committed ledgers contain unquoted ``: `` inside list
    items (a latent YAML bug that some PyYAML builds reject), and re-dumping a
    loaded ledger can corrupt long plain scalars via line-wrapping. Splicing
    our own (always-validly-quoted) entry sidesteps both."""
    path = ROOT / "docs" / "reviews" / "ledger" / f"{slug}.yaml"
    entry = {
        "date": today.isoformat(),
        "pr": None,
        "doc": str(doc.relative_to(ROOT)),
        "generated_by": REVIEW_MODEL,
        "summary": result.get("summary", "").strip() or "Grok review pass.",
        # Verdicts on the previous entry's pending predictions — kept on the new
        # entry (not mutated in place) so the operator reconciles on merge.
        "scored_prior_predictions": result.get("scored_prior_predictions", []),
        # The Grok script proposes rather than applies, so nothing "shipped".
        "shipped": [],
        "deferred": result.get("deferred", []),
        "predictions": [
            {
                "metric": p.get("metric", ""),
                "baseline": p.get("baseline", ""),
                "expected": p.get("expected", ""),
                "verdict": "pending",
                "evidence": None,
            }
            for p in result.get("new_predictions", [])
        ],
        "proposed_changes_in_pr": [
            {
                "file": c.get("file", ""),
                "kind": c.get("kind", ""),
                "ab_listen_required": bool(c.get("ab_listen_required", True)),
                "rationale": c.get("rationale", ""),
                # Nov 24 2026: applied in the branch, or why not.
                "status": (applied[i]["status"] if applied and i < len(applied)
                           else "proposed"),
            }
            for i, c in enumerate(result.get("proposed_changes", []))
        ],
        "agent_cost_usd": round(cost, 4),
    }
    dnr_items = [
        {"idea": item, "evidence": f"flagged {today.isoformat()} (Grok review)"}
        for item in result.get("do_not_retry_additions", [])
    ]

    if not path.exists():
        data = {"reviews": [entry], "do_not_retry": dnr_items}
        path.write_text(_yaml_block(data), encoding="utf-8")
        return path

    text = path.read_text(encoding="utf-8")
    # Match the file's OWN list indentation. Ledgers exist in both styles
    # (``reviews:\n- date:`` and ``reviews:\n  - date:``); always nesting
    # by two spaces made the 2026-10-02 models_agents and 2026-10-03
    # planetterrian entries unparseable once merged (Oct 5 2026).
    entry_block = _indent(_yaml_block([entry]), _list_indent(text, "reviews"))
    dnr_block = (_indent(_yaml_block(dnr_items), _list_indent(text, "do_not_retry"))
                 if dnr_items else "")

    m = re.search(r"(?m)^do_not_retry:.*$", text)
    if m:
        head, dnr_line, tail = text[: m.start()], m.group(0), text[m.end():]
        new_dnr = dnr_line
        if dnr_items:
            if re.match(r"do_not_retry:\s*\[\s*\]\s*$", dnr_line):
                new_dnr = "do_not_retry:\n" + dnr_block.rstrip("\n")
                tail = "\n" + tail.lstrip("\n") if tail.strip() else "\n"
            else:
                # existing block (last top-level key) — append our items to it
                tail = tail.rstrip("\n") + "\n" + dnr_block
        if not head.endswith("\n"):
            head += "\n"
        text = head + entry_block + new_dnr + tail
    else:
        # No do_not_retry key — append entry, then add the key.
        text = text.rstrip("\n") + "\n" + entry_block
        text += "do_not_retry:\n" + dnr_block if dnr_items else "do_not_retry: []\n"

    path.write_text(text, encoding="utf-8")
    return path


# NOTE (July 21 2026): the rotation is no longer advanced here. The ledger
# entry this script appends carries the review date, and
# scripts/pick_review_target.py reads the effective last-reviewed date as
# max(review_state seed, latest ledger entry) — so merging the PR advances
# the rotation without touching the shared review_state.yaml. Two
# concurrently-open review PRs used to conflict on that file every time
# (PRs #845/#856).


# ---------------------------------------------------------------------------
# PR body + git
# ---------------------------------------------------------------------------


def build_pr_body(slug: str, result: dict, cost: float, meta: dict,
                  pytest_summary: str | None, applied: list[dict] | None = None,
                  tier: str = "", rehearse: bool = False) -> str:
    lines: list[str] = []
    lines.append(result.get("summary", "").strip() or f"Grok review pass for {slug}.")
    lines.append("")
    lines.append(f"_Generated on **{REVIEW_MODEL}** by "
                 f"`scripts/run_show_review.py` (replaces the Claude-Opus review "
                 f"agent). Estimated cost: **${cost:.4f}**._")
    lines.append("")

    scored = result.get("scored_prior_predictions", [])
    if scored:
        lines.append("## Scored prior predictions")
        lines.append("| Prediction | Verdict | Evidence |")
        lines.append("|---|---|---|")
        for s in scored:
            lines.append(f"| {_cell(s.get('metric'))} | {_cell(s.get('verdict'))} "
                         f"| {_cell(s.get('evidence'))} |")
        lines.append("")

    changes = result.get("proposed_changes", [])
    applied = applied or []
    status = {i: a for i, a in enumerate(applied)}
    done = [c for i, c in enumerate(changes)
            if status.get(i, {}).get("status") == "applied"]
    rest = [(c, status.get(i)) for i, c in enumerate(changes)
            if status.get(i, {}).get("status") != "applied"]
    ab = [c for c, _s in rest if c.get("ab_listen_required")]
    safe = [c for c, _s in rest if not c.get("ab_listen_required")]

    if tier:
        from review_changes import TIER_NAMES
        lines.append(f"**Merge tier: {tier} ({TIER_NAMES.get(tier, '?')})** — "
                     "see docs/REVIEW_AGENT.md, \"Merge tiers\".")
        lines.append("")

    lines.append("## Applied in this branch — listen before merging (landmine #17)")
    if done:
        lines.append("These changes are committed on this branch. "
                     + ("A rehearsal of the episode was dispatched on this branch "
                        "(Actions → \"Run show\", rehearse); listen to its artifact, "
                        "then merge or close."
                        if rehearse else
                        "No rehearsal was dispatched for this target; render one "
                        "before merging."))
        for c in done:
            lines.append("")
            lines.append(f"**`{c.get('file','?')}`** ({c.get('kind','?')}) — "
                         f"{c.get('rationale','').strip()}")
    else:
        lines.append("None.")
    lines.append("")

    lines.append("## ⚠️ A/B-listen required — NOT applied (landmine #17)")
    if ab:
        lines.append("These prompt/audio changes could not be applied by the agent "
                     "(reason under each). Apply them yourself, render/listen, then "
                     "merge if they sound right.")
        for c in ab:
            lines.append("")
            lines.append(f"**`{c.get('file','?')}`** ({c.get('kind','?')}) — "
                         f"{c.get('rationale','').strip()}")
            why = next((s for cc, s in rest if cc is c and s), None)
            if why:
                lines.append(f"_Not applied: {why.get('status')} — {why.get('reason')}_")
            lines.append("```diff")
            for ol in str(c.get("old", "")).splitlines() or [""]:
                lines.append(f"- {ol}")
            for nl in str(c.get("new", "")).splitlines() or [""]:
                lines.append(f"+ {nl}")
            lines.append("```")
    else:
        lines.append("None.")
    lines.append("")

    if safe:
        lines.append("## Code/metadata-only proposals (no A/B needed)")
        for c in safe:
            lines.append(f"- **`{c.get('file','?')}`** ({c.get('kind','?')}): "
                         f"{c.get('rationale','').strip()}")
        lines.append("")

    deferred = result.get("deferred", [])
    if deferred:
        lines.append("## Deferred (carried forward)")
        for d in deferred:
            lines.append(f"- {d}")
        lines.append("")

    if pytest_summary:
        lines.append("## Drift-guard status")
        lines.append("```")
        lines.append(pytest_summary.strip())
        lines.append("```")
        lines.append("")

    usage = meta.get("usage") or {}
    if usage:
        lines.append(f"<sub>tokens: {usage.get('prompt_tokens','?')} in / "
                     f"{usage.get('completion_tokens','?')} out</sub>")
    if not result.get("_envelope_ok", True):
        lines.append("")
        lines.append("> ⚠️ Grok did not return the structured envelope; the review "
                     "doc holds its raw output and the structured sections above "
                     "may be empty. Re-run if needed.")
    return "\n".join(lines)


def _cell(value) -> str:
    return str(value or "").replace("\n", " ").replace("|", "\\|")


def run_show_pytest(slug: str) -> str | None:
    test_file = ROOT / "tests" / f"test_{slug}_quality_pass.py"
    if not test_file.exists():
        return None
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", str(test_file), "-q", "--no-header"],
            cwd=ROOT, capture_output=True, text=True, timeout=300,
        )
        return (proc.stdout + proc.stderr).strip()[-1500:]
    except Exception as exc:  # noqa: BLE001
        return f"(could not run {test_file.name}: {exc})"


def open_draft_pr(slug: str, files: list[Path], pr_body: str,
                  today: datetime.date) -> str:
    branch = f"agent/review-{slug}-{today.strftime('%Y%m%d')}"
    title = f"[show-review] {slug} quality pass ({today.isoformat()})"
    # Commit the PR body into the review branch BEFORE attempting gh pr create:
    # it holds the ONLY copy of the proposed A/B prompt edits, and `gh pr
    # create` is org-blocked in some configs — without this, a failed PR open
    # unlinked the body and the proposals were lost (Jun-Jul 2026).
    pending = (ROOT / "docs" / "reviews" / "pending"
               / f"{slug}_{today.strftime('%Y_%m_%d')}_pr_body.md")
    pending.parent.mkdir(parents=True, exist_ok=True)
    pending.write_text(pr_body, encoding="utf-8")
    body_file = ROOT / f".pr_body_{slug}.md"
    body_file.write_text(pr_body, encoding="utf-8")
    try:
        _git("config", "user.name", "github-actions[bot]")
        _git("config", "user.email", "github-actions[bot]@users.noreply.github.com")
        _git("checkout", "-b", branch)
        _git("add", *[str(f.relative_to(ROOT)) for f in [*files, pending]])
        _git("commit", "-m", title)
        # Three attempts: a transient rejection ("fatal error in commit_refs")
        # is the one failure this push has, and the review is lost with it.
        for _attempt in range(3):
            try:
                _git("push", "-u", "origin", branch)
                break
            except subprocess.CalledProcessError:
                if _attempt == 2:
                    raise
                time.sleep(5 * (_attempt + 1))
        proc = subprocess.run(
            ["gh", "pr", "create", "--draft", "--base", "main", "--head", branch,
             "--title", title, "--body-file", str(body_file)],
            cwd=ROOT, capture_output=True, text=True,
        )
        print(proc.stdout.strip() or proc.stderr.strip())
        if proc.returncode != 0:
            print("::warning::gh pr create returned non-zero "
                  "(branch is pushed; open the PR manually if needed)")
            _post_webhook(
                f"⚠️ Show Review Agent: gh pr create failed for {slug} — the "
                f"review is stranded on branch {branch}. Proposals are saved "
                f"at docs/reviews/pending/{pending.name} on that branch; open "
                f"a PR from it manually."
            )
    finally:
        body_file.unlink(missing_ok=True)
    return branch


def _post_webhook(text: str) -> None:
    """Best-effort operator alert (post_run_summary.py contract): clean no-op
    when NOTIFICATION_WEBHOOK_URL is unset, warns loudly but never raises."""
    webhook = (os.getenv("NOTIFICATION_WEBHOOK_URL") or "").strip()
    if not webhook:
        print("(NOTIFICATION_WEBHOOK_URL unset — stranded-review alert not posted)")
        return
    try:
        import requests
        resp = requests.post(webhook, json={"text": text}, timeout=15)
        if resp.status_code >= 300:
            print(f"::warning::Review webhook returned {resp.status_code} (non-blocking)")
    except Exception as exc:  # noqa: BLE001
        print(f"::warning::Review webhook failed: {exc} (non-blocking)")


def _git(*args: str) -> None:
    """Run one git command. A failure prints git's own stderr before raising:
    the Oct 18 2026 mag7 run lost a $0.13 review to a push whose rejection
    nobody could read (``check=True`` swallowed it)."""
    proc = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if proc.returncode == 0:
        return
    print(f"::warning::git {' '.join(args)} failed: "
          f"{(proc.stderr or proc.stdout).strip()[-800:]}")
    raise subprocess.CalledProcessError(proc.returncode, proc.args,
                                        output=proc.stdout, stderr=proc.stderr)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug", help="show slug, or 'network'")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the review + JSON; write/commit nothing")
    parser.add_argument("--episodes", type=int, default=MAX_EPISODES)
    parser.add_argument("--no-apply", action="store_true",
                        help="propose only: apply no change (the pre-Nov-24 behaviour)")
    args = parser.parse_args()
    slug = args.slug

    today = datetime.date.today()
    print(f"[review] gathering context for {slug}…")
    context = (gather_network_context() if slug == "network"
               else gather_show_context(slug, args.episodes))

    print(f"[review] calling {REVIEW_MODEL} ({len(context)} chars of context)…")
    result, meta = run_grok_review(slug, context)
    usage = meta.get("usage") or {}
    billed = billed_usage(usage)
    cost = billed.get("cost_usd") or _estimate_grok_cost(
        REVIEW_MODEL,
        int(usage.get("prompt_tokens", 0)),
        int(usage.get("completion_tokens", 0)) + billed.get("reasoning_tokens", 0),
    )
    print(f"[review] grok done — ~${cost:.4f} "
          f"({usage.get('prompt_tokens','?')} in / "
          f"{usage.get('completion_tokens','?')} out)")

    if args.dry_run:
        print("\n===== REVIEW MARKDOWN =====\n")
        print(result.get("review_markdown", ""))
        print("\n===== STRUCTURED =====\n")
        print(json.dumps({k: v for k, v in result.items()
                          if k != "review_markdown"}, indent=2))
        return 0

    from review_changes import apply_and_guard, tier_for_paths

    doc = write_review_doc(slug, result, today)
    applied = ([] if args.no_apply
               else apply_and_guard(slug, result.get("proposed_changes", [])))
    changed = sorted({ROOT / a["file"] for a in applied if a["status"] == "applied"})
    for a in applied:
        print(f"[review] {a['status']}: {a['file']} {a['reason']}".rstrip())
    ledger = update_ledger(slug, result, doc, cost, today, applied)
    pytest_summary = run_show_pytest(slug)
    files = [doc, ledger, *changed]
    pending = (ROOT / "docs" / "reviews" / "pending"
               / f"{slug}_{today.strftime('%Y_%m_%d')}_pr_body.md")
    tier = tier_for_paths(str(f.relative_to(ROOT)) for f in [*files, pending])
    rehearse = bool(changed) and slug in rehearsable_slugs()
    pr_body = build_pr_body(slug, result, cost, meta, pytest_summary,
                            applied, tier, rehearse)

    print(f"[review] wrote {doc.relative_to(ROOT)}, "
          f"{ledger.relative_to(ROOT)}; tier {tier}; "
          f"{len(changed)} file(s) changed")
    branch = open_draft_pr(slug, files, pr_body, today)
    write_result(slug, branch, tier, applied, rehearse)
    return 0


def rehearsable_slugs() -> set[str]:
    """Shows Actions "Run show" can rehearse: the run_show shows. The Age of
    AI runs outside run_show (Nerra Voices) and Nerra Daily is assembled."""
    try:
        from engine.config import discover_show_slugs
        return set(discover_show_slugs()) - {"age_of_ai"}
    except Exception:  # noqa: BLE001 — no rehearsal is the safe answer
        return set()


def write_result(slug: str, branch: str, tier: str, applied: list[dict],
                 rehearse: bool) -> Path:
    """``.review_result.json`` for the workflow's rehearsal step (never
    committed: the leading dot and the path are in no add list)."""
    path = Path(os.environ.get("REVIEW_RESULT_FILE") or ROOT / ".review_result.json")
    path.write_text(json.dumps({
        "slug": slug, "branch": branch, "tier": tier, "rehearse": rehearse,
        "applied": [a for a in applied if a["status"] == "applied"],
        "not_applied": [a for a in applied if a["status"] != "applied"],
    }, indent=2) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    raise SystemExit(main())
