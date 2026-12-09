"""The Week's Board — Prediction Markets Daily's Friday scoring segment.

Sep 23 2026 (launch-cohort review, market read). Every credible forecasting
programme scores itself on a fixed clock — Risky Business's January
predictions and December scoring, the forecasting tournaments' resolution
tables — and the show that reads prices as forecasts should too. On
Fridays the hook reads the week's COMMITTED Board sections (Monday to
Thursday, plus whatever today's venues returned), pairs each question with
its later price where the same market recurs, and supplies the digest a
data-side block for a ``### The Week's Board`` section. Nothing is looked up
by the model: a question with no later reading is reported as "no later
reading", never as resolved.

Data-side and deterministic. A week with no committed Boards produces no
block and no section (the validator treats the section as optional).
"""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

BOARD_HEADER_RE = re.compile(r"^###\s+The Board\s*$", re.MULTILINE)
NEXT_HEADER_RE = re.compile(r"^###\s+", re.MULTILINE)
_LINE_RE = re.compile(
    r"^(?P<question>[^:\n]{8,}?):\s*(?P<prob>\d{1,3}(?:\.\d+)?)%\s*implied probability"
    r"(?P<rest>.*)$", re.IGNORECASE)
_VENUE_RE = re.compile(r"\b(Polymarket|Kalshi|Manifold)\b")
# Oct 11 2026: the committed digests write the Board as prose — "Which party
# wins the U.S. Senate: Democrats at a 62 percent implied probability, …;
# Kalshi; …" or "Will one party sweep both chambers…? On Kalshi, a
# Democratic sweep was priced at 61 cents, a 61 percent implied probability"
# — and _LINE_RE (``Question: NN% implied probability``) matched none of it,
# so the Friday Week's Board was empty on 10-02 and 10-09. The question is
# the text up to the first colon or question mark; the reading is the FIRST
# "NN% / NN percent implied probability" on the line (the leading outcome).
_DIGEST_QUESTION_RE = re.compile(r"^(?P<question>[^:?\n]{8,}?)[:?]")
_DIGEST_PROB_RE = re.compile(
    r"(?P<prob>\d{1,3}(?:\.\d+)?)\s*(?:%|percent)\s+implied probability"
    # Dec 8 2026 (fact-check, Ep064): "at a price implying 45.5 percent" and
    # "priced at an implied 93.5 percent" parsed as no reading at all, so the
    # Wednesday Board was missing from Ep066's Week's Board.
    r"|(?<=implying )(?P<prob2>\d{1,3}(?:\.\d+)?)\s*(?:%|percent)"
    r"|(?<=implied )(?P<prob3>\d{1,3}(?:\.\d+)?)\s*(?:%|percent)", re.IGNORECASE)
_DATE_IN_NAME_RE = re.compile(r"_(\d{8})\.md$")

#: How many committed days feed the Friday block (Mon–Thu of the same week
#: on a normal week; the window is by date so a holiday week still works).
WEEK_DAYS = 6


def board_lines(digest_md: str) -> List[Dict[str, object]]:
    """Parse one committed digest's Board into ``[{question, prob, venue}]``."""
    m = BOARD_HEADER_RE.search(digest_md or "")
    if not m:
        return []
    rest = digest_md[m.end():]
    nxt = NEXT_HEADER_RE.search(rest)
    body = rest[:nxt.start()] if nxt else rest
    out: List[Dict[str, object]] = []
    for raw in body.splitlines():
        line = raw.strip().lstrip("-*• ").strip()
        lm = _LINE_RE.match(line)
        if lm:
            question, prob, rest_text = lm.group("question"), lm.group("prob"), lm.group("rest")
            outcome = ""
        else:
            pm = _DIGEST_PROB_RE.search(line)
            if not pm:
                continue
            head = line[:pm.start()]
            if not pm.group("prob"):
                head = re.sub(r"\b(?:a\s+)?price\s+implying\s*$|\ban?\s+implied\s*$", "",
                              head, flags=re.IGNORECASE)
            question, outcome = _question_and_outcome(head)
            if len(question) < 8:
                continue
            prob = pm.group("prob") or pm.group("prob2") or pm.group("prob3")
            rest_text = line
        vm = _VENUE_RE.search(rest_text)
        question = question.strip()
        if not outcome:
            # "When will P versus NP be resolved, before 2028: priced at …"
            # — the date bucket is the outcome, not part of the question.
            bm = _QUESTION_BUCKET_RE.match(question)
            if bm:
                question, outcome = bm.group("q").strip(), bm.group("b").strip()
        own = _MARKET_URL_RE.search(line)
        out.append({
            "question": question,
            "outcome": outcome,
            "prob": float(prob),
            "venue": vm.group(1) if vm else "",
            "market_id": market_id(own.group(0)) if own else "",
            "buckets": _bucket_readings(line),
        })
    _assign_source_ids(out, body)
    return out


# ---------------------------------------------------------------------------
# Dec 8 2026 (fact-check, Ep066): a market is matched across days by its
# venue id first. The word-overlap test alone read "Democratic presidential
# nominee 2028" and "Republican presidential nominee 2028" as one market
# (Jaccard exactly 0.6), so Vance's Republican price aired as leading the
# Democratic contract; and it split "P vs NP" from "P versus NP" (0.5), so
# the week's move stopped at Tuesday. Every committed Board ends with one
# ``Source:`` link per market, in the order of its lines.
# ---------------------------------------------------------------------------

_MARKET_URL_RE = re.compile(
    r"https?://(?:www\.)?(?:polymarket\.com/event|kalshi\.com/markets|manifold\.markets)"
    r"/[^\s)\]>,;]+", re.IGNORECASE)
_SOURCE_URL_RE = re.compile(r"Source:\s*\[[^\]]*\]\((?P<url>[^)\s]+)\)")
_VENUE_HOST = {"Polymarket": "polymarket.com", "Kalshi": "kalshi.com",
               "Manifold": "manifold.markets"}


def market_id(url: str) -> str:
    """A venue market's stable id from its URL: ``polymarket:<event slug>``,
    ``kalshi:<series ticker>``, ``manifold:<market slug>``; "" otherwise."""
    m = re.match(r"https?://(?:www\.)?([^/]+)/(.*)$", (url or "").strip())
    if not m:
        return ""
    host, path = m.group(1).lower(), [p for p in m.group(2).split("?")[0].split("#")[0]
                                       .split("/") if p]
    if host == "polymarket.com" and len(path) >= 2 and path[0] == "event":
        return "polymarket:" + path[1].lower()
    if host == "kalshi.com" and len(path) >= 2 and path[0] == "markets":
        return "kalshi:" + path[1].lower()
    if host == "manifold.markets" and len(path) >= 2:
        return "manifold:" + path[-1].lower()
    return ""


def _assign_source_ids(lines: List[Dict[str, object]], body: str) -> None:
    """Give each Board line its market id from the section's Source links:
    the n-th link to a venue belongs to the n-th line on that venue. Done
    only when the counts per venue agree; otherwise lines keep "" (and the
    text fallback decides)."""
    urls = [u.group("url") for u in _SOURCE_URL_RE.finditer(body)]
    by_venue: Dict[str, List[str]] = {}
    for u in urls:
        for venue, host in _VENUE_HOST.items():
            if host in u.lower():
                by_venue.setdefault(venue, []).append(u)
    for venue in _VENUE_HOST:
        rows = [ln for ln in lines if ln["venue"] == venue and not ln["market_id"]]
        links = by_venue.get(venue, [])
        if rows and len(rows) == len(links):
            for ln, u in zip(rows, links):
                ln["market_id"] = market_id(u)


#: A cumulative DATE bucket: "before 2029", "by December 31", "through
#: November 30". "before 2029" contains "before 2028", so two buckets of one
#: question are never rival outcomes and never a change of leader.
_BUCKET_WORDS = r"(?:before|by|through)"
_BUCKET_DATE = r"(?:\d{4}|[A-Za-z]+\s+\d{1,2}(?:,?\s*\d{4})?)"
_BUCKET_RE = re.compile(rf"^{_BUCKET_WORDS} {_BUCKET_DATE}$", re.IGNORECASE)
_QUESTION_BUCKET_RE = re.compile(
    rf"^(?P<q>.{{8,}}?),\s*(?P<b>{_BUCKET_WORDS}\s+{_BUCKET_DATE})\s*$", re.IGNORECASE)
_BUCKET_READ_RE = re.compile(
    rf"\b(?P<b>{_BUCKET_WORDS}[- ]{_BUCKET_DATE})\b[^;.\d%]{{0,40}}?"
    r"(?P<p>\d{1,3}(?:\.\d+)?)\s*(?:%|percent)", re.IGNORECASE)


def _bucket_readings(line: str) -> Dict[str, float]:
    """Every date bucket priced on one Board line ("before 2028 is at 80
    percent") — a ladder line prints several, the leader first."""
    out: Dict[str, float] = {}
    for m in _BUCKET_READ_RE.finditer(line or ""):
        out.setdefault(_norm_outcome(m.group("b")), float(m.group("p")))
    return out


#: Where a prose Board line's question ends. Oct 16 2026: the question used
#: to run to the first colon, and on a line with none before the price that
#: colon was the reading time ("read at 11:20 UTC"), so the question carried
#: the day's price and the same market was a new question every day — Ep024's
#: Week's Board read one ceasefire market twice as "one reading" and named no
#: outcome on 18 lines running.
_QUESTION_END_RE = re.compile(
    r":|\?|\s[—–]\s|,?\s+(?:is\s+|was\s+)?priced at\b|,\s+(?=(?:Yes|No)\b)")
_OUTCOME_TAIL_RE = re.compile(
    r"[\s,;—–-]*(?:\b(?:is|was)\s+)?(?:\bleading\b.*|\bpriced at\b.*|\bat\s+an?\b.*|\bat\s*$)",
    re.IGNORECASE | re.DOTALL)


def _question_and_outcome(head: str) -> Tuple[str, str]:
    """Split the text before a Board line's first price into the question
    and the outcome the price is for ("Yes", "the Democratic Party", "no
    Hormuz agreement"). The outcome is "" when the line names none."""
    head = (head or "").strip()
    m = _QUESTION_END_RE.search(head)
    if not m:
        return head.rstrip(" ,;:—–-"), ""
    question = head[:m.start()].strip()
    tail = head[m.start():]
    tail = re.sub(r"^\s*(?::|\?|[—–]|,)\s*", "", tail)
    outcome = _OUTCOME_TAIL_RE.sub("", tail).strip(" ,;:—–-")
    # "Democrats sweep, a 66 percent implied probability": the article
    # before the price is not part of the outcome (Oct 30 2026).
    outcome = re.sub(r"[,\s]+an?$", "", outcome).strip(" ,;:—–-")
    return question, " ".join(outcome.split()[:8])


def committed_boards(digests_dir: Path, today: _dt.date,
                     days: int = WEEK_DAYS) -> List[Tuple[_dt.date, List[Dict[str, object]]]]:
    """``[(date, lines)]`` for the show's digests dated inside the window,
    oldest first, today excluded (today's board comes from the live venues)."""
    out: List[Tuple[_dt.date, List[Dict[str, object]]]] = []
    if not digests_dir.exists():
        return out
    for path in sorted(digests_dir.glob("*_Ep*_*.md")):
        dm = _DATE_IN_NAME_RE.search(path.name)
        if not dm:
            continue
        try:
            d = _dt.datetime.strptime(dm.group(1), "%Y%m%d").date()
        except ValueError:
            continue
        if d >= today or (today - d).days > days:
            continue
        try:
            lines = board_lines(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        if lines:
            out.append((d, lines))
    return out


def _key(question: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", question.lower()).strip()


_Q_STOP = frozenset("will the a an of in on by to for is be does do which who what when "
                    "wins win won winner continue continues through before after us u s".split())

#: Dec 8 2026: wordings of one word that the script alternates between.
_Q_SYNONYMS = {"vs": "versus", "v": "versus"}

#: A token that decides WHICH side a question is about. Two questions that
#: differ in one of these are two markets however many words they share.
_SIDE_TOKENS = frozenset(
    "democratic democrat democrats republican republicans gop labour labor conservative "
    "conservatives liberal liberals green greens yes not never without fail fails "
    "lose loses lost below under above over less more fewer higher lower up down".split())
_MONTHS = frozenset("january february march april may june july august september october "
                    "november december".split())


def _q_tokens(question: str) -> frozenset:
    words = [_Q_SYNONYMS.get(w, w) for w in _key(question).split()]
    return frozenset(w for w in words
                     if w not in _Q_STOP and (len(w) >= 3 or w.isdigit()))


#: Two wordings of one market share at least this share of their key words
#: (Jaccard). The script rewrites the question daily: "Does the U.S.-Iran
#: ceasefire continue through October 31" and "US-Iran ceasefire continues
#: through October 31" are one market. Since Dec 8 2026 this is only the
#: FALLBACK when a line carries no venue id, and it never pairs two
#: questions that differ in a side token or a date.
SAME_QUESTION_JACCARD = 0.6


def _same_market(a: Tuple[frozenset, str], b: Tuple[frozenset, str]) -> bool:
    (ta, va), (tb, vb) = a, b
    if va != vb or not ta or not tb:
        return False
    diff = ta ^ tb
    if any(w in _SIDE_TOKENS or w in _MONTHS or w.isdigit() for w in diff):
        return False
    return len(ta & tb) / len(ta | tb) >= SAME_QUESTION_JACCARD


def _same_id_or_text(entry_id: str, entry_sig: Tuple[frozenset, str],
                     line_id: str, line_sig: Tuple[frozenset, str]) -> bool:
    if entry_id and line_id:
        return entry_id == line_id
    return _same_market(entry_sig, line_sig)


#: Oct 30 2026: the outcome a binary question's price is for, however the
#: line words it. Ep037 wrote the ceasefire row "…through October 31 — that
#: date at 96.7 percent", the week's first reading said "Yes", and the two
#: were treated as different outcomes: Ep038's Friday recap stopped at
#: Monday's 85.5 while the same episode's Board said 91, down from 96.7.
_YES_OUTCOMES = frozenset({"yes", "that date", "that day", "the yes side", "yes side",
                          "that contract", "the contract", "this contract"})
#: Dec 8 2026 (Ep066): a label that names no outcome at all. "leading
#: outcome" on Saturday and "through November 30" on Tuesday were read as
#: two outcomes and aired as "a different outcome led" at the same price.
_UNNAMED_OUTCOMES = frozenset({"", "leading outcome", "the leading outcome", "leader",
                               "the leader"})
_OUTCOME_TAIL_WORDS = ("leads", "leading", "led", "contract", "price", "is")


def _norm_outcome(outcome: str) -> str:
    o = re.sub(r"[^a-z0-9]+", " ", (outcome or "").lower()).strip()
    words = o.split()
    while words and words[-1] in _OUTCOME_TAIL_WORDS and len(words) > 1:
        words.pop()
    if words and words[0] in ("a", "an", "the") and " ".join(words) not in _YES_OUTCOMES:
        words = words[1:]
    return " ".join(words)


def _same_outcome(a: str, b: str) -> bool:
    """Two keys name one outcome: equal, or one is the other with the
    question's words in front ("actor cast as james bond aaron taylor
    johnson" / "aaron taylor johnson")."""
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return bool(short) and len(short.split()) >= 2 and long_.endswith(" " + short)


def _outcome_key(outcome: str, question_keys: Sequence[str] = ()) -> str:
    """The outcome a price is for, however the line words it: "yes" for the
    question's own outcome (including its own date phrase — "through
    November 30" on a question that ends "through November 30"), "" when
    the line names no outcome, else the normalised label."""
    raw = " ".join((outcome or "").lower().split()).strip(" .,;:")
    if raw in _UNNAMED_OUTCOMES:
        return ""
    if raw in _YES_OUTCOMES:
        return "yes"
    o = _norm_outcome(outcome)
    if o in _UNNAMED_OUTCOMES:
        return ""
    if o in _YES_OUTCOMES:
        return "yes"
    if any(f" {o} " in f" {qk} " for qk in question_keys if qk):
        return "yes"
    return o


def _is_bucket(okey: str) -> bool:
    return bool(okey) and bool(_BUCKET_RE.match(okey))


def _leader_note(change: Optional[Tuple[_dt.date, float, str]], last: _dt.date) -> str:
    if not change or change[0] <= last:
        return ""
    d2, p2, o2 = change
    return (f"; on {d2.strftime('%A')} a different outcome led, {o2} at {p2:g}% — "
            "say so")


_ARTICLE_OUTCOME_RE = re.compile(
    r"^-\s*(?P<label>[^:\n]+):\s*(?P<prob>\d{1,3}(?:\.\d+)?)%\s*implied probability",
    re.IGNORECASE)


def week_board_block(digests_dir: Path, today: _dt.date,
                     todays_articles: Optional[Sequence[Dict[str, object]]] = None) -> str:
    """The Friday instruction block, or "" when the week has no boards.

    Each question that appeared on a committed board this week is listed
    with its FIRST reading and, where the same question recurs on a later
    board or in today's venue articles, its LATEST reading — so the digest
    can say what the price did, in points, over the week. A question with
    one reading gets "no later reading" and is described as such."""
    boards = committed_boards(digests_dir, today)
    if not boards:
        return ""
    first: Dict[str, Tuple[_dt.date, float, str, str]] = {}
    latest: Dict[str, Tuple[_dt.date, float]] = {}
    outcome: Dict[str, str] = {}
    okeys: Dict[str, str] = {}
    changed: Dict[str, Tuple[_dt.date, float, str]] = {}
    nested: Dict[str, Tuple[_dt.date, str]] = {}
    markets: Dict[str, Tuple[str, Tuple[frozenset, str]]] = {}
    for d, lines in boards:
        for ln in lines:
            mid = str(ln.get("market_id") or "")
            sig = (_q_tokens(str(ln["question"])), str(ln["venue"]))
            k = next((key for key, (eid, esig) in markets.items()
                      if _same_id_or_text(eid, esig, mid, sig)),
                     mid or _key(str(ln["question"])))
            out_now = str(ln.get("outcome") or "")
            prob = float(ln["prob"])
            if k not in first:
                markets[k] = (mid, sig)
                first[k] = (d, prob, str(ln["venue"]), str(ln["question"]))
                outcome[k] = out_now
                okeys[k] = _outcome_key(out_now, (_key(str(ln["question"])),))
                continue
            if mid and not markets[k][0]:
                markets[k] = (mid, markets[k][1])
            qkeys = (_key(first[k][3]), _key(str(ln["question"])))
            now_key = _outcome_key(out_now, qkeys)
            tracked = okeys[k]
            buckets = ln.get("buckets") or {}
            if not now_key or not tracked or _same_outcome(now_key, tracked):
                # Only a reading of the SAME outcome is a price move; a
                # different leader is a different number, not a change.
                latest[k] = (d, prob)
                if not outcome[k] and out_now:
                    okeys[k] = now_key
                    if now_key != "yes":  # "that contract" names nothing new
                        outcome[k] = out_now
                changed.pop(k, None)
            elif tracked in buckets:
                # A ladder line prints the tracked bucket after its leader.
                latest[k] = (d, float(buckets[tracked]))
                changed.pop(k, None)
            elif _is_bucket(tracked) and _is_bucket(now_key):
                # Dec 8 2026 (Ep066): "before 2029" leading where Saturday's
                # line printed "before 2028" is a cumulative bucket of one
                # question, never a new leader.
                nested[k] = (d, out_now)
            else:
                # Oct 30 2026: a different outcome now leads (Ep036 put
                # Netanyahu at 44.5 on a question Monday's board led with
                # Eizenkot; Friday's recap reported only Eizenkot's move).
                changed[k] = (d, prob, out_now)
    # Today's live board articles: matched by the venue id in their URL and
    # read for the tracked outcome's own line.
    for art in todays_articles or []:
        text = f"{art.get('title', '')}\n{art.get('content_text') or art.get('description') or ''}"
        aid = market_id(str(art.get("url") or ""))
        k = next((key for key, (eid, _s) in markets.items() if aid and eid == aid), "")
        if k:
            qkeys = (_key(first[k][3]), _key(str(art.get("title") or "")))
            readings = {}
            for raw in text.splitlines():
                om = _ARTICLE_OUTCOME_RE.match(raw.strip())
                if om:
                    readings.setdefault(_outcome_key(om.group("label"), qkeys),
                                        float(om.group("prob")))
            want = okeys[k] or "yes"
            if want in readings:
                latest[k] = (today, readings[want])
                changed.pop(k, None)
            continue
        for raw in text.splitlines():
            lm = _LINE_RE.match(raw.strip())
            if not lm:
                continue
            vm = _VENUE_RE.search(lm.group("rest") or "")
            sig = (_q_tokens(lm.group("question")), vm.group(1) if vm else "")
            k = next((key for key, (eid, esig) in markets.items()
                      if _same_id_or_text(eid, esig, aid, sig)), "")
            if k in first:
                latest[k] = (today, float(lm.group("prob")))
    rows: List[str] = []
    once: List[str] = []
    for k, (d0, p0, venue, question) in first.items():
        label = f" — {outcome[k]}" if outcome.get(k) else ""
        if k in latest:
            d1, p1 = latest[k]
            delta = p1 - p0
            sign = "+" if delta > 0 else ""
            rows.append(f"- {question}{label} ({venue}): {p0:g}% on {d0.strftime('%A')} → "
                        f"{p1:g}% on {d1.strftime('%A')} ({sign}{delta:g} points)"
                        + _leader_note(changed.get(k), d1))
        elif k in nested:
            d2, o2 = nested[k]
            once.append(f"{question}{label} ({venue}) — later boards printed only the "
                        f"{o2} bucket, a cumulative date bucket of the same question, "
                        "not a rival outcome")
        elif k in changed:
            d2, p2, o2 = changed[k]
            rows.append(f"- {question} ({venue}): {outcome[k] or 'the first outcome'} led at "
                        f"{p0:g}% on {d0.strftime('%A')}; {o2} led at {p2:g}% on "
                        f"{d2.strftime('%A')} — a different outcome now leads, which is the "
                        "change to report, never a price move of one outcome")
        else:
            once.append(f"{question}{label} ({venue})")
    # Oct 16 2026: Ep024 spoke eighteen "one reading" questions in a row —
    # a percentage tape that scored nothing. A question read once this week
    # is counted, never read out one by one.
    tracked = ("\n".join(rows) if rows else
               "- No question was read on two days this week.")
    single = (f"\nRead once this week (count them in one sentence; do not list or price "
              f"them): {len(once)} — " + "; ".join(once)) if once else ""
    return (
        "### THE WEEK'S BOARD DATA (instruction — do not include in output; Fridays only)\n"
        "Today's digest carries a section headed exactly `### The Week's Board`, placed after "
        "The Board. It is the show's scoring ritual: for each TRACKED question below, one "
        "sentence saying what the price of the named outcome did over the week in points, "
        "with the venue and the outcome named. When no question was read twice, the section "
        "says so in one sentence. Say an outcome occurred ONLY when a news article above "
        "reports it; otherwise the price move is the whole fact. No recommendation, no view "
        "on which reading was right.\nTracked this week:\n"
        + tracked + single
    )
