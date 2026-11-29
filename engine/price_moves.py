"""A stock move an episode opens on is checked against the quote (Nov 29 2026).

Review: docs/reviews/show_content_for_video_2026_11_29.md. Modern Investing
Ep243 opened, and titled its video, on Nvidia's "34 percent Monday gain"
while the stock had moved a few percent and the NASDAQ was down 0.6%. The
figure came from a market-chatter post and passed the claims gate as
``verified_from_fetched``, because the gate checks that a source SAYS a
thing, never that the thing is plausible. A one-day move is one of the few
claims the pipeline can check against a number it already holds.

This module is the whole mechanism and it is deterministic (no model call):

* :func:`stated_moves` finds a one-day share move stated in a sentence: a
  company from the closed :data:`NAME_TICKERS` map, a percent, a move verb
  or a share/stock word, and no period phrase (a year, a peak, a quarter, a
  sales or revenue figure), so a multi-month or business figure is never
  read as a quote.
* :func:`committed_quotes` reads the quote files the network already writes
  (``api/mag7_quotes.json``, ``api/tsla.json``, ``api/spcx.json``) when they
  are fresh. A ticker it does not cover is simply unchecked: unchecked is
  never a pass and never a failure.
* :func:`mismatches` compares each stated move with the quote: a wrong sign,
  or a size off by more than :data:`ABS_TOLERANCE_PP` points AND more than
  :data:`REL_TOLERANCE` of the quote.

``engine.digest_lint`` reads it for the hook (``hook_price_move_measure``
records only; ``hook_price_move`` rides the structural regeneration), and
run_show drops a YouTube title candidate that states a mismatched move.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional

#: Company names as a script or title says them -> the ticker the quote
#: files carry. Closed on purpose: a name not here is never checked.
NAME_TICKERS: Dict[str, str] = {
    "nvidia": "NVDA", "apple": "AAPL", "microsoft": "MSFT",
    "alphabet": "GOOGL", "google": "GOOGL", "amazon": "AMZN",
    "meta": "META", "tesla": "TSLA", "spacex": "SPCX",
}

#: A move is wrong when it is off by more than this many points ...
ABS_TOLERANCE_PP = 2.0
#: ... and by more than this share of the quote's own size.
REL_TOLERANCE = 0.5
#: Quote files older than this are not today's quote.
MAX_QUOTE_AGE_DAYS = 5

_NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}
_PCT_RE = re.compile(
    r"(?P<num>\d+(?:\.\d+)?|(?:[a-z]+[- ])?[a-z]+)\s*(?:%|percent\b|per cent\b)",
    re.IGNORECASE)
_UP_RE = re.compile(
    r"\b(?:rose|rise[sn]?|rising|jump(?:s|ed|ing)?|gain(?:s|ed|ing)?|surg(?:e|es|ed|ing)|"
    r"soar(?:s|ed|ing)?|climb(?:s|ed|ing)?|rall(?:y|ies|ied|ying)|up|higher|added|pop(?:s|ped)?)\b",
    re.IGNORECASE)
_DOWN_RE = re.compile(
    r"\b(?:fell|fall(?:s|ing)?|drop(?:s|ped|ping)?|slid(?:e|es|ing)?|sank|sink(?:s|ing)?|"
    r"plung(?:e|es|ed|ing)|tumbl(?:e|es|ed|ing)|slump(?:s|ed|ing)?|down|lower|lost|los(?:e|es|ing)|"
    r"declin(?:e|es|ed|ing)|shed)\b",
    re.IGNORECASE)
#: The clause must be about the share price: a stock word or a trading day.
_STOCK_RE = re.compile(
    r"\b(?:shares?|stock|stocks|closed?|closes|session|trading|premarket|pre-market|"
    r"monday|tuesday|wednesday|thursday|friday|today|yesterday|intraday)\b",
    re.IGNORECASE)
#: A figure over a period, or about the business rather than the share price.
_PERIOD_RE = re.compile(
    r"\b(?:this year|year[- ]to[- ]date|since|peak|high of|low of|over the|in the past|"
    r"past (?:week|month|year)|month|months|quarter|annual|year[- ]over[- ]year|"
    r"sales|revenue|earnings|margin|profit|deliveries|yield|dividend|market share|"
    r"stake|price cut|prices|guidance|forecast|target|shipments|orders|units|"
    r"registrations|production|output|users|downloads|capacity|valuation)\b",
    re.IGNORECASE)


@dataclass(frozen=True)
class StatedMove:
    name: str
    ticker: str
    pct: float          # signed: + up, - down
    clause: str


def _number(tok: str) -> Optional[float]:
    tok = (tok or "").strip().lower()
    try:
        return float(tok)
    except ValueError:
        pass
    # Spelled numbers: read the number words at the END of the match
    # ("jumped three" -> 3, "thirty-four" -> 34).
    total = 0
    for p in reversed(re.split(r"[- ]", tok)):
        if p not in _NUM_WORDS:
            break
        total += _NUM_WORDS[p]
    return float(total) if total else None


def _clauses(text: str) -> List[str]:
    return [c for c in re.split(r"(?<=[.!?;])\s+|,\s+(?:while|but|as|and)\s+", text or "") if c.strip()]


def stated_moves(text: str) -> List[StatedMove]:
    """Every one-day share move *text* states for a company in the map."""
    out: List[StatedMove] = []
    for clause in _clauses(text):
        if _PERIOD_RE.search(clause):
            continue
        low = clause.lower()
        names = [n for n in NAME_TICKERS if re.search(rf"\b{re.escape(n)}(?:'s|’s)?\b", low)]
        if len(names) != 1:
            continue  # two companies in one clause: whose move it is is unclear
        up, down = bool(_UP_RE.search(clause)), bool(_DOWN_RE.search(clause))
        if up == down or not _STOCK_RE.search(clause):
            continue
        pcts = [m for m in _PCT_RE.finditer(clause)]
        if len(pcts) != 1:
            continue
        val = _number(pcts[0].group("num"))
        if val is None or val <= 0:
            continue
        name = names[0]
        out.append(StatedMove(name, NAME_TICKERS[name], val if up else -val, clause.strip()))
    return out


def _fresh(stamp: str, today: _dt.date) -> bool:
    try:
        d = _dt.date.fromisoformat(str(stamp)[:10])
    except ValueError:
        return False
    return 0 <= (today - d).days <= MAX_QUOTE_AGE_DAYS


def committed_quotes(root: Path, today: Optional[_dt.date] = None) -> Dict[str, float]:
    """``{ticker: change_pct}`` from the quote files, fresh ones only. Never raises."""
    today = today or _dt.date.today()
    out: Dict[str, float] = {}
    api = Path(root) / "api"
    try:
        data = json.loads((api / "mag7_quotes.json").read_text(encoding="utf-8"))
        for q in data.get("quotes") or []:
            if q.get("change_pct") is not None and _fresh(q.get("bar_date") or data.get("updated_at"), today):
                out[str(q["ticker"]).upper()] = float(q["change_pct"])
    except Exception:  # noqa: BLE001 — a missing file is an unchecked ticker
        pass
    for fname, sym, stamp_key in (("tsla.json", "TSLA", "fetched_at"), ("spcx.json", "SPCX", "updated_at")):
        try:
            d = json.loads((api / fname).read_text(encoding="utf-8"))
            price, prev = d.get("price"), d.get("prev_close")
            if price and prev and _fresh(d.get(stamp_key), today):
                out.setdefault(sym, round((float(price) - float(prev)) / float(prev) * 100, 2))
        except Exception:  # noqa: BLE001
            pass
    return out


def is_mismatch(stated: float, actual: float) -> bool:
    if stated * actual < 0 and abs(actual) >= 0.5:
        return True
    diff = abs(stated - actual)
    return diff > ABS_TOLERANCE_PP and diff > REL_TOLERANCE * max(abs(actual), 0.1)


def mismatches(text: str, quotes: Dict[str, float]) -> List[dict]:
    """The stated moves in *text* the quotes contradict, plus how many were checked."""
    bad: List[dict] = []
    for m in stated_moves(text):
        if m.ticker not in quotes:
            continue
        if is_mismatch(m.pct, quotes[m.ticker]):
            bad.append({"ticker": m.ticker, "stated_pct": m.pct, "quote_pct": quotes[m.ticker]})
    return bad


def checked_count(text: str, quotes: Dict[str, float]) -> int:
    return sum(1 for m in stated_moves(text) if m.ticker in quotes)


def drop_mismatched_titles(titles: Iterable[str], quotes: Dict[str, float]) -> List[str]:
    """The title candidates whose stated moves the quotes do not contradict."""
    return [t for t in titles or [] if not mismatches(t, quotes)]
