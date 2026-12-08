"""Guards for the Dec 8 2026 overdue-readout fixes (letter e).

1. interview-publish-parity-2026-11-04: Age of AI Ep18 shipped the feed
   title "...agentic-AI advisor maps why…" because no clause of the thesis
   fit and ``fit_first_clause`` clipped it, while the guest's own topic and
   role line, both whole and both short enough, sat unused. The interview
   title now tries those (whole only) before the ellipsis.
2. markets-mira-app-2026-10-29: the GA4 fetch counted ``app_sheet`` by page
   only, so an install press could not be told from a sheet that was only
   shown. The ``action`` parameter is read as ``customEvent:action`` (None,
   never zeros, while it is unregistered) and the funnel carries the app's
   installs beside it.
"""
from __future__ import annotations

import glob
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V = ROOT / "pipelines" / "voices"
sys.path.insert(0, str(V))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import publish_episode as pe  # noqa: E402
from engine.titles import (  # noqa: E402
    ELLIPSIS, PODCAST_EPISODE_TITLE_MAX, fit_first_clause, whole_clause,
)

EP18_THESIS = (
    "A thirty-year Silicon Valley operator turned agentic-AI advisor maps why "
    "organizations must reimagine decision rights around human judgment rather "
    "than retrofit autonomous agent fleets onto legacy structures the river will "
    "not wait for.")
EP18_TOPICS = [
    "Organizations get faster while judgment gets weaker",
    "What AI is quietly doing to the organization",
]


class TestWholeClause:
    def test_whole_clause_never_clips(self):
        assert whole_clause(EP18_THESIS, 77) == ""
        assert fit_first_clause(EP18_THESIS, 77).endswith(ELLIPSIS)

    def test_fit_first_clause_is_unchanged_where_a_clause_fits(self):
        text = "A founder builds verified credentials that replace CVs"
        assert fit_first_clause(text, 50) == whole_clause(text, 50)
        assert fit_first_clause("", 50) == ""
        assert fit_first_clause("anything", 0) == ""


class TestInterviewTitleFallsBackWhole:
    def test_ep18_takes_the_guests_topic_not_an_ellipsis(self):
        title = pe.interview_episode_title(18, "Blaine Mathieu", EP18_THESIS,
                                           topics=EP18_TOPICS,
                                           role="Author, The River Doesn't Wait")
        assert title == ("Ep18: Blaine Mathieu — Organizations get faster "
                         "while judgment gets weaker")

    def test_a_tag_topic_is_skipped_and_the_role_is_next(self):
        title = pe.interview_episode_title(18, "Blaine Mathieu", EP18_THESIS,
                                           topics=["AI", "judgment"],
                                           role="Author, The River Doesn't Wait")
        assert title == "Ep18: Blaine Mathieu — Author, The River Doesn't Wait"

    def test_the_ellipsis_is_the_last_resort(self):
        title = pe.interview_episode_title(18, "Blaine Mathieu", EP18_THESIS)
        assert title.endswith(ELLIPSIS)
        assert len(title) <= PODCAST_EPISODE_TITLE_MAX

    def test_a_thesis_clause_that_fits_still_wins(self):
        thesis = "An Egyptian founder scales risk-first trading education across Arabic markets"
        title = pe.interview_episode_title(16, "Rania Esmael", thesis,
                                           topics=EP18_TOPICS, role="Founder, X")
        assert title == f"Ep16: Rania Esmael — {thesis}"

    def test_the_publish_path_passes_topics_and_role(self):
        src = (V / "publish_episode.py").read_text(encoding="utf-8")
        call = src.split("title = interview_episode_title(", 1)[1].split("\n\n", 1)[0]
        assert "topics=application_topics(app)" in call
        assert "role=" in call

    def test_replay_every_committed_interview_episode(self):
        """Every committed Age of AI and Nerra Voices digest, replayed with
        the topics and role its own About block printed: whatever has a
        whole fallback ends without an ellipsis, and no title outgrows the
        cap."""
        seen = 0
        for show, prefix in (("age_of_ai", "Age_of_AI"), ("nerra_voices", "Nerra_Voices")):
            summ = json.loads((ROOT / "digests" / show / f"summaries_{show}.json")
                              .read_text(encoding="utf-8"))["episodes"]
            for ep in summ:
                n = int(ep["episode"])
                files = glob.glob(str(ROOT / "digests" / show / f"{prefix}_Ep{n:03d}_*.md"))
                md = Path(files[0]).read_text(encoding="utf-8") if files else ""
                m = re.search(r"^> \*\*(.+?)\*\*\s*$", md, re.M)
                thesis = m.group(1) if m else str(ep.get("hook") or "")
                m = re.search(r"\*\*What they came to talk about:\*\*\s*(.+)", md)
                topics = [t.strip() for t in m.group(1).split(";")] if m else []
                m = re.search(r"### About .+?\n\n\*\*(.+?)\*\*", md)
                role = m.group(1) if m else ""
                title = pe.interview_episode_title(n, ep.get("guest", ""), thesis,
                                                   topics=topics, role=role)
                assert len(title) <= PODCAST_EPISODE_TITLE_MAX, title
                if topics or role:
                    assert ELLIPSIS not in title, title
                seen += 1
        assert seen >= 20


class TestAppSheetAction:
    def test_summary_counts_by_action_and_none_when_unread(self):
        import fetch_ga4_stats as g
        assert g.app_sheet_summary(None) is None
        rows = [{"customEvent:action": "shown", "eventCount": 19},
                {"customEvent:action": "install", "eventCount": 2},
                {"customEvent:action": "dismiss", "eventCount": 3},
                {"customEvent:action": "(not set)", "eventCount": 1}]
        s = g.app_sheet_summary(rows)
        assert s == {"shown": 19, "install": 2, "how": 0, "dismiss": 3,
                     "other": 1, "total": 25}

    def test_the_fetch_reads_the_action_dimension_and_names_the_fix(self):
        src = (ROOT / "scripts" / "fetch_ga4_stats.py").read_text(encoding="utf-8")
        assert '"customEvent:action"' in src
        assert '"app_sheet_summary": app_sheet_summary(app_sheet_actions)' in src
        import fetch_ga4_stats as g
        assert "custom dimension" in g.APP_SHEET_UNREGISTERED_HINT
        assert "action" in g.APP_SHEET_UNREGISTERED_HINT
        # nn-app.js sends exactly these actions.
        js = (ROOT / "assets" / "js" / "nn-app.js").read_text(encoding="utf-8")
        sent = set(re.findall(r"track\('app_sheet', \{ action: '(\w+)'", js))
        assert sent == set(g.APP_SHEET_ACTIONS)

    def test_funnel_carries_installs_null_never_zero(self):
        import build_funnel as bf
        unread = bf._app_installs(None)
        assert unread["installed"] is None and unread["sheet"] is None
        ga4 = {"site_events": [
            {"eventName": "app_sheet", "pagePath": "/", "eventCount": 4},
            {"eventName": "app_open", "pagePath": "/", "eventCount": 13}],
            "app_sheet_summary": None}
        out = bf._app_installs(ga4)
        assert out["installed"] == 0 and out["opens"] == 13
        assert out["sheet_events"] == 4
        assert out["sheet_install_presses"] is None  # unregistered, not zero
        ga4["app_sheet_summary"] = {"shown": 3, "install": 1, "how": 0,
                                    "dismiss": 0, "other": 0, "total": 4}
        out = bf._app_installs(ga4)
        assert out["sheet_install_presses"] == 1 and out["sheet_shown"] == 3
        assert "app" in bf._visits(ga4, {})
