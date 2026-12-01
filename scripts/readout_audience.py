#!/usr/bin/env python3
"""What the audience did around a register entry's ship date (Dec 1 2026).

Fix 7 of the Nov 24 review-loop review: *judge every change by downloads
and retention as well as the audit score*. The register's readouts were
read against their own metric only — an audit score, a share of episodes,
a gate count — so a change that raised the Grok audit's score while its
show's listeners drifted away read as a HIT. The audit score is a proxy;
downloads and retention are what the audience does.

This module attaches one ``audience`` block to every due readout row
(``scripts/readout_register.py``), built from files the nightly already
commits — no new fetch:

* ``downloads`` — the OP3 weekly ledger (``api/op3_history.json``, Sunday
  to Saturday weeks, ``engine.op3_weeks``): the mean of up to
  ``WEEKS`` whole weeks that ended before the ship date against up to
  ``WEEKS`` whole weeks that started after it, for the entry's shows
  summed and for the network, and the show's change NET of the rest of
  the network's (``vs_network_pts``; the entry's own shows are taken out
  of the control, and the control is the shows already live through
  every week before, so a launch cohort's first listeners are not a trend) — a network-wide swing (a SpaceX launch week, an ad
  burst) is not the change's doing;
* ``audit`` — the mean Grok audit score (``api/editorial_score_history.json``)
  over ``DAYS`` days before and after;
* ``retention`` — the median average-percentage-viewed at age 7 of the
  English long-forms and Shorts published ``DAYS`` days before and after
  (``api/youtube_early_reach.json``, read at a fixed age, never the peak).

``flag`` is ``"audit_up_audience_down"`` when, with ``WEEKS`` whole weeks
on both sides, the audit score rose by at least ``AUDIT_UP_POINTS`` and
the show's downloads fell by at least ``DOWN_VS_NETWORK_PTS`` points more
than the network's. It is a prompt to look, never a verdict: the readout's
own ``verdict`` is unchanged.

**Honesty rules (the funnel's):** unmeasured is ``None``, never 0; a side
with too few weeks, episodes or videos carries its ``n`` and a ``None``
value; a network-wide entry carries the network's numbers and no flag
(it has no control). Which shows an entry concerns comes from an explicit
``shows:`` list on the entry when it has one, otherwise from a CLOSED alias
table matched against its id, title and metric (``shows_for_entry``); an
entry that names more than ``MAX_SHOWS`` shows is read as network-wide,
and ``shows: network`` says so outright.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import statistics
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

#: Whole ledger weeks read on each side of the ship date.
WEEKS = 4
#: Days of audit scores and YouTube publishes read on each side.
DAYS = 28
#: Fewest episodes a side needs for an audit mean, videos for a median.
MIN_EPISODES = 5
MIN_VIDEOS = 3
#: A change in weekly downloads is a rate only on at least this many
#: downloads a week before (the funnel report's 30-denominator floor).
MIN_WEEKLY_DOWNLOADS = 30
#: The flag's two thresholds.
AUDIT_UP_POINTS = 0.5
DOWN_VS_NETWORK_PTS = 10.0
#: An entry naming more shows than this is a network-wide pass.
MAX_SHOWS = 4
#: The YouTube read: fixed age, English channel.
RETENTION_AGE = "7"
RETENTION_CHANNEL = "en"

#: The CLOSED alias table: a show is named by its own words, never guessed
#: from a topic. Matched case-insensitively against "<id> <title> <metric>"
#: with the id's hyphens read as spaces. The negative look-aheads keep a
#: desk or the Beginners show from also naming its parent.
SHOW_ALIASES: Dict[str, str] = {
    "tesla": r"\btesla\b|\btst\b",
    "spacex": r"\bspacex\b",
    "modern_investing": r"\bmit\b|\bmodern investing\b",
    "fascinating_frontiers": r"\bff\b|\bfascinating frontiers\b",
    "first_principles": r"\bfpd\b|\bfirst principles\b",
    "unintended_consequences": r"\buc\b|\bunintended consequences\b",
    "models_agents_beginners": r"\bbeginners\b",
    "models_agents": r"\bmodels (?:&|and)? ?agents\b(?! for beginners)(?! beginners)",
    "planetterrian": r"\bplanetterrian\b",
    "env_intel": r"\benv intel\b|\benvironmental intelligence\b",
    "offshore_north": r"\boffshore north\b",
    "omni_view_world": r"\btop world\b|\bomni view world\b",
    "omni_view": (r"\bomni view\b(?! world)(?! top)(?! desk)(?! africa)(?! asia)"
                  r"(?! europe)(?! central)(?! north)(?! latam)"),
    "prediction_markets": r"\bprediction markets\b",
    "ai_chips": r"\bai chips\b",
    "mag7": r"\bmag ?7\b",
    "peptides": r"\bpeptides\b",
    "longevity": r"\blongevity\b",
    "vancouver": r"\bvancouver daily\b|\bvancouver\b",
    "collingwood": r"\bcollingwood\b",
    "dp_pod": r"\bdp pod\b",
    "age_of_ai": r"\bage of ai\b",
    "nerra_daily": r"\bnerra daily\b",
    "finansy_prosto": r"\bfinansy\b|финансы просто",
    "privet_russian": r"\bprivet\b|привет",
}
#: A slate or network pass names shows only as items in a list of fixes;
#: reading it as those shows' change would credit or blame a show for a
#: dozen unrelated edits. Network-wide unless ``shows:`` says otherwise.
NETWORK_PASS_RE = re.compile(
    r"^(?:slate|network|six-month|review)(?:-|$)|(?:^|-)slate(?:-|$)")

_ALIAS_RES = {slug: re.compile(rx, re.IGNORECASE) for slug, rx in SHOW_ALIASES.items()}


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _date(value: Any) -> Optional[_dt.date]:
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    try:
        return _dt.date.fromisoformat(_text(value)[:10])
    except ValueError:
        return None


def shows_for_entry(entry: Dict[str, Any]) -> List[str]:
    """The shows a register entry concerns; ``[]`` is network-wide."""
    explicit = entry.get("shows")
    if explicit == "network":
        return []
    if isinstance(explicit, str):
        explicit = [explicit]
    if isinstance(explicit, list) and explicit:
        return sorted({str(s) for s in explicit})
    metric = _text(entry.get("metric"))
    if NETWORK_PASS_RE.search(_text(entry.get("id"))):
        return []
    for slug in SHOW_ALIASES:
        if metric.endswith("_" + slug):
            return [slug]
    hay = " ".join([_text(entry.get("id")).replace("-", " "),
                    _text(entry.get("title")), metric.replace("_", " ")])
    found = sorted(slug for slug, rx in _ALIAS_RES.items() if rx.search(hay))
    if len(found) > MAX_SHOWS:
        return []
    return found


def _pct(after: Optional[float], before: Optional[float]) -> Optional[float]:
    # The funnel's floor: a rate is null below a 30 denominator, so a
    # launch going from 2 downloads a week to 40 is not "+1,900%".
    if after is None or before is None or before < MIN_WEEKLY_DOWNLOADS:
        return None
    return round(100.0 * (after - before) / before, 1)


def _mean(values: Sequence[float]) -> Optional[float]:
    return round(sum(values) / len(values), 2) if values else None


def download_windows(history: Dict[str, Any], shows: List[str],
                     shipped: _dt.date, today: _dt.date,
                     weeks: int = WEEKS) -> Dict[str, Any]:
    """Mean weekly downloads before and after *shipped*, show and network.

    A ledger week is keyed by the Monday inside it and runs Sunday to
    Saturday. "Before" weeks end before the ship date; "after" weeks start
    after it and have ended by *today*. The ship week itself is neither.
    """
    rows = history.get("weeks") or {}
    before, after = [], []
    for key in sorted(rows):
        monday = _date(key)
        if monday is None:
            continue
        start = monday - _dt.timedelta(days=1)
        end = start + _dt.timedelta(days=6)
        if end < shipped:
            before.append(key)
        elif start > shipped and end < today:
            after.append(key)
    before, after = before[-weeks:], after[:weeks]

    def side(keys: List[str], members: Optional[List[str]],
             exclude: Sequence[str] = ()) -> Optional[float]:
        vals = []
        for k in keys:
            week = rows[k] or {}
            if members is None:
                vals.append(sum(v for s, v in week.items()
                                if isinstance(v, (int, float)) and s not in exclude))
            else:
                present = [week[s] for s in members if isinstance(week.get(s), (int, float))]
                if not present:
                    continue
                vals.append(sum(present))
        return _mean(vals)

    out: Dict[str, Any] = {
        "weeks_before": len(before), "weeks_after": len(after),
        "network_before": side(before, None), "network_after": side(after, None),
    }
    out["network_change_pct"] = _pct(out["network_after"], out["network_before"])
    if shows:
        out["show_before"] = side(before, shows)
        out["show_after"] = side(after, shows)
        out["show_change_pct"] = _pct(out["show_after"], out["show_before"])
        # The control is the REST of the network: SpaceX is ~40% of it, so
        # a SpaceX change read against a total that contains SpaceX would
        # mostly be read against itself.
        # ...and only shows already live through every "before" week: a
        # launch cohort going from 0 to its first listeners is not a trend
        # the change competed with (October's +100% was mostly that).
        established = [s for s in sorted({k for w in before for k in (rows[w] or {})})
                       if s not in shows and all(
                           isinstance((rows[w] or {}).get(s), (int, float))
                           and (rows[w] or {}).get(s) > 0 for w in before)]
        rest = _pct(side(after, established) if established else None,
                    side(before, established) if established else None)
        out["rest_of_network_change_pct"] = rest
        if out["show_change_pct"] is not None and rest is not None:
            out["vs_network_pts"] = round(out["show_change_pct"] - rest, 1)
        else:
            out["vs_network_pts"] = None
    return out


def audit_windows(rows: Iterable[Dict[str, Any]], shows: List[str],
                  shipped: _dt.date, today: _dt.date, days: int = DAYS) -> Dict[str, Any]:
    """Mean audit score over *days* before and after the ship date."""
    lo, hi = shipped - _dt.timedelta(days=days), shipped + _dt.timedelta(days=days)
    before, after = [], []
    for r in rows:
        if shows and r.get("show") not in shows:
            continue
        d = _date(r.get("date"))
        score = r.get("score")
        if d is None or not isinstance(score, (int, float)):
            continue
        if lo <= d < shipped:
            before.append(float(score))
        elif shipped < d <= min(hi, today):
            after.append(float(score))
    b = _mean(before) if len(before) >= MIN_EPISODES else None
    a = _mean(after) if len(after) >= MIN_EPISODES else None
    return {"episodes_before": len(before), "episodes_after": len(after),
            "before": b, "after": a,
            "change": None if a is None or b is None else round(a - b, 2)}


def retention_windows(videos: Dict[str, Any], shows: List[str],
                      shipped: _dt.date, today: _dt.date,
                      days: int = DAYS) -> Dict[str, Any]:
    """Median avp at age 7 of EN longs and Shorts published around ship."""
    lo, hi = shipped - _dt.timedelta(days=days), shipped + _dt.timedelta(days=days)
    acc: Dict[str, Dict[str, List[float]]] = {
        "long": {"before": [], "after": []}, "short": {"before": [], "after": []}}
    for v in (videos or {}).values():
        if v.get("channel") != RETENTION_CHANNEL or v.get("kind") not in acc:
            continue
        if shows and v.get("show") not in shows:
            continue
        pub = _date(v.get("published"))
        avp = (v.get("avp_by_age") or {}).get(RETENTION_AGE)
        if pub is None or not isinstance(avp, (int, float)):
            continue
        # A video is read at age 7, so it counts only once it has one.
        if lo <= pub < shipped:
            acc[v["kind"]]["before"].append(float(avp))
        elif shipped < pub <= min(hi, today - _dt.timedelta(days=7)):
            acc[v["kind"]]["after"].append(float(avp))
    out: Dict[str, Any] = {"age_days": int(RETENTION_AGE)}
    for kind, sides in acc.items():
        b, a = sides["before"], sides["after"]
        mb = round(statistics.median(b), 1) if len(b) >= MIN_VIDEOS else None
        ma = round(statistics.median(a), 1) if len(a) >= MIN_VIDEOS else None
        out[kind] = {"videos_before": len(b), "videos_after": len(a),
                     "before": mb, "after": ma,
                     "change_pts": None if mb is None or ma is None else round(ma - mb, 1)}
    return out


def flag_for(block: Dict[str, Any], weeks: int = WEEKS) -> Optional[str]:
    """``audit_up_audience_down`` or None. Network-wide blocks never flag."""
    if not block.get("shows"):
        return None
    dl, au = block.get("downloads") or {}, block.get("audit") or {}
    if dl.get("weeks_before", 0) < weeks or dl.get("weeks_after", 0) < weeks:
        return None
    rel, change = dl.get("vs_network_pts"), au.get("change")
    if rel is None or change is None:
        return None
    if change >= AUDIT_UP_POINTS and rel <= -DOWN_VS_NETWORK_PTS:
        return "audit_up_audience_down"
    return None


class AudienceSources:
    """The three committed files, read once per run. Missing = empty."""

    def __init__(self, root: Path):
        self.op3_history = self._load(root / "api" / "op3_history.json")
        self.audit_rows = self._load(root / "api" / "editorial_score_history.json").get("rows") or []
        self.videos = self._load(root / "api" / "youtube_early_reach.json").get("videos") or {}

    @staticmethod
    def _load(path: Path) -> Dict[str, Any]:
        try:
            return json.loads(path.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            return {}

    def block(self, entry: Dict[str, Any], today: _dt.date) -> Optional[Dict[str, Any]]:
        shipped = _date(entry.get("shipped"))
        if shipped is None:
            return None
        shows = shows_for_entry(entry)
        block: Dict[str, Any] = {
            "shows": shows or None,
            "scope": "shows" if shows else "network",
            "downloads": download_windows(self.op3_history, shows, shipped, today),
            "audit": audit_windows(self.audit_rows, shows, shipped, today),
            "retention": retention_windows(self.videos, shows, shipped, today),
        }
        block["flag"] = flag_for(block)
        return block


def summary_line(block: Optional[Dict[str, Any]]) -> str:
    """One reader line: downloads (vs network) · audit · long retention."""
    if not block:
        return "audience: unread"
    dl, au = block["downloads"], block["audit"]
    lng = (block.get("retention") or {}).get("long") or {}

    def num(v: Any, unit: str = "") -> str:
        return "—" if v is None else f"{v:+g}{unit}"

    if block.get("shows"):
        dls = (f"downloads {num(dl.get('show_change_pct'), '%')} "
               f"({num(dl.get('vs_network_pts'), ' pts')} vs network)")
    else:
        dls = f"network downloads {num(dl.get('network_change_pct'), '%')}"
    weeks = f"{dl.get('weeks_before', 0)}w/{dl.get('weeks_after', 0)}w"
    return (f"audience [{weeks}]: {dls} · audit {num(au.get('change'))} · "
            f"long avp@7 {num(lng.get('change_pts'), ' pts')}"
            + (f"  ⚑ {block['flag']}" if block.get("flag") else ""))
