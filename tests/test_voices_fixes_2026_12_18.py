"""Dec 18 2026: the fixes built from the Nerra Voices review.

docs/reviews/nerra_voices_review_2026_12_18.md ranks them. Everything that
reaches Mira's prompt, a guest's questions or the studio page is dated from
Dec 22, the day after the room already booked on the old build.
"""

from __future__ import annotations

import datetime as dt
import importlib
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
VOICES = ROOT / "pipelines" / "voices"
PROMPTS = VOICES / "prompts"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(VOICES))

UTC = dt.timezone.utc
BOOKED_ROOM = dt.datetime(2026, 12, 21, 17, 0, tzinfo=UTC)


def _fresh(name: str):
    sys.modules.pop(name, None)
    return importlib.import_module(name)


# --------------------------------------------------------------------------
# The learning loop
# --------------------------------------------------------------------------

class TestLessonsThePromptCannotFix:
    def test_a_lesson_broken_five_times_is_beyond_the_prompt(self):
        W = _fresh("adopt_lessons_weekly")
        standing = [{"id": "a", "relapses": 17}, {"id": "b", "relapses": 4},
                    {"id": "c", "relapses": 5}, {"id": "d", "relapses": None}]
        assert [r["id"] for r in W.beyond_the_prompt(standing)] == ["a", "c"]

    def _run(self, monkeypatch, booked=None, **how):
        """One pass, with ``booked`` as what the bookings answer."""
        W = _fresh("adopt_lessons_weekly")
        writes, self.asked = [], []

        def bookings(table, query=""):
            self.asked.append((table, query))
            if isinstance(booked, Exception):
                raise booked
            return [{"scheduled_at": booked}] if booked else []

        monkeypatch.setattr(W, "sb_select", bookings)
        self.writes = writes
        standing = [{"id": "L17", "lesson": "one", "relapses": 17},
                    {"id": "854dfc33-4c44-4e40-ac46-623494b3aa88", "lesson": "two",
                     "relapses": 0}]
        waiting = [{"id": "P1", "lesson": "new", "show": "age_of_ai"}]
        monkeypatch.setattr(W, "week_rooms", lambda *a, **k: [{"id": "r"}])
        monkeypatch.setattr(W, "active", lambda *a, **k: standing)
        monkeypatch.setattr(W, "recent_metrics", lambda *a, **k: [])
        monkeypatch.setattr(W, "proposals", lambda *a, **k: waiting)
        monkeypatch.setattr(W, "triage", lambda items, st: {
            "drop": [], "merge": [], "candidates": list(items)})
        monkeypatch.setattr(W, "choose", lambda c, rooms: list(c))
        monkeypatch.setattr(W, "retire_by_metric", lambda *a, **k: [])
        monkeypatch.setattr(W, "adopt_lessons", lambda *a, **k: writes.append(("adopt", a[2])) or a[2])
        monkeypatch.setattr(W, "retire_lessons", lambda ids, why="": writes.append(("retire", list(ids))))
        monkeypatch.setattr(W, "sb_update", lambda t, q, patch: writes.append(("update", q, patch)))
        monkeypatch.setattr(W, "tell_patrick", lambda *a, **k: writes.append(("mail",)))
        monkeypatch.setattr(W, "notify_operator", lambda *a, **k: None)
        return W, W.run("age_of_ai", now=self.MONDAY, **how), writes

    #: When GitHub really starts the Monday pass: hours after 14:51.
    MONDAY = dt.datetime(2026, 12, 28, 20, 11, tzinfo=UTC)

    def test_nothing_changes_her_prompt_while_a_guest_is_booked(self, monkeypatch):
        """Dec 28 2026: the hold was a typed date for a booking that then
        moved, and the next pass would have changed the rehearsed prompt a
        week before that guest."""
        _W, report, writes = self._run(monkeypatch, booked="2027-01-04T16:45:00+00:00")
        assert report["frozen"] is True and report["held_for"] == "2027-01-04T16:45:00Z"
        assert report["adopted"] == [] and report["beyond_prompt"] == []
        assert report["superseded"] == 0
        assert not [w for w in writes if w[0] == "update"]
        assert all(w[1] == [] for w in writes if w[0] in ("adopt", "retire"))

    def test_the_hold_is_read_from_every_shows_bookings(self, monkeypatch):
        W, _report, _writes = self._run(monkeypatch)
        (table, query), = self.asked
        assert table == "interviews" and "status=in.(briefed,scheduled)" in query
        assert "show=" not in query          # the network's lessons are in every show's prompt
        assert "scheduled_at=gte.2026-12-28T17:11:00Z" in query       # a guest three hours late
        assert "scheduled_at=lte.2027-01-07T20:11:00Z" in query and "+" not in query
        # longer than the week to the next pass, so no room falls between two
        assert W.HOLD_BEFORE_A_ROOM > W.WEEK + dt.timedelta(days=2)

    def test_bookings_that_cannot_be_read_stop_the_pass(self, monkeypatch):
        with pytest.raises(RuntimeError):
            self._run(monkeypatch, booked=RuntimeError("503"))
        assert self.writes == []

    def test_a_person_can_decide_anyway(self, monkeypatch):
        _W, report, _writes = self._run(monkeypatch, booked="2027-01-04T16:45:00+00:00", despite_booking=True)
        assert report["frozen"] is False and report["adopted"] == ["new"] and self.asked == []

    def test_what_a_held_week_left_waiting_is_found_again(self, monkeypatch):
        W = _fresh("adopt_lessons_weekly")
        seen = []
        monkeypatch.setattr(W, "sb_select", lambda table, q="": seen.append(q) or [])
        W.proposals("age_of_ai")
        assert "status=eq.proposed" in seen[0] and "created_at=gte" not in seen[0]

    def test_a_pass_with_nobody_booked_prunes_and_adopts(self, monkeypatch):
        W, report, writes = self._run(monkeypatch)
        assert report["frozen"] is False and report["held_for"] is None
        assert report["adopted"] == ["new"]
        assert [b["relapses"] for b in report["beyond_prompt"]] == [17]
        assert report["superseded"] == 1
        beyond = [w for w in writes if w[0] == "update" and "L17" in w[1]]
        assert beyond and beyond[0][2]["status"] == W.BEYOND_PROMPT
        assert ("retire", ["854dfc33-4c44-4e40-ac46-623494b3aa88"]) in writes
        assert ("mail",) in writes

    def test_a_quiet_week_sends_no_mail(self, monkeypatch):
        W = _fresh("adopt_lessons_weekly")
        sent = []
        import common
        monkeypatch.setattr(common, "send_email", lambda *a, **k: sent.append(a))
        W.tell_patrick("age_of_ai", {"adopted": [], "retired": [], "beyond_prompt": []})
        assert sent == []

    def test_the_workflow_can_send_that_mail(self):
        wf = (ROOT / ".github/workflows/nerra_voices_weekly_lessons.yml").read_text()
        assert "RESEND_API_KEY" in wf


# --------------------------------------------------------------------------
# Questions and the thesis
# --------------------------------------------------------------------------

class TestQuestionsForAListener:
    def test_the_booked_room_keeps_the_old_question_set(self):
        G = _fresh("generate_briefs")
        assert G.question_set_v2({"scheduled_at": "2026-12-21T17:00:00+00:00"}) is False
        assert G.question_set_v2({"scheduled_at": "2026-12-22T00:00:00Z"}) is True
        assert G.question_set_v2({"scheduled_at": "2027-02-18T18:00:00"}) is True
        assert G.question_set_v2({}) is False
        assert G.QUESTION_SET_V2_FROM > BOOKED_ROOM

    def test_an_off_block_is_empty_and_an_on_block_is_the_file(self):
        G = _fresh("generate_briefs")
        assert G._block("question_balance.txt", False) == ""
        assert G._block("question_balance.txt", True) == (
            PROMPTS / "question_balance.txt").read_text(encoding="utf-8")

    def test_the_prompts_carry_the_tokens(self):
        assert "{{question_balance}}" in (PROMPTS / "question_generation.txt").read_text()
        assert "{{thesis_for_listeners}}" in (PROMPTS / "episode_thesis.txt").read_text()

    def test_the_new_guidance_describes_and_never_quotes(self):
        """De-seed by shape: no specimen line for the model to copy."""
        for name in ("question_balance.txt", "thesis_for_listeners.txt",
                     "listener_title.txt"):
            text = (PROMPTS / name).read_text(encoding="utf-8")
            assert not re.search(r"[\"“][^\"”\n]{12,}[\"”]", text), name
            assert "e.g." not in text and "for example" not in text.lower(), name

    def test_heavy_words_are_compounds_and_long_words(self):
        G = _fresh("generate_briefs")
        assert G.heavy_words("What did the board say that night?") == []
        heavy = G.heavy_words("How does agent-to-agent interoperability change it?")
        assert "agent-to-agent" in heavy and "interoperability" in heavy

    def test_the_plain_word_check_is_off_unless_asked(self):
        G = _fresh("generate_briefs")
        q = "How does agent-to-agent interoperability change procurement?"
        fault = "too many long or compound words to hear once"
        assert fault not in G.spoken_question_faults(q)
        assert fault in G.spoken_question_faults(q, plain_words=True)
        assert fault not in G.spoken_question_faults(
            "What did you stop doing after that?", plain_words=True)


# --------------------------------------------------------------------------
# Titles
# --------------------------------------------------------------------------

class TestListenerTitles:
    def test_candidates_are_cleaned(self):
        P = _fresh("publish_episode")
        pkg = {"social_copy": json.dumps({"titles": [
            '"Why the pilot never became the product."',
            "Ada Lovelace on engines",          # names the guest
            "Too short",                        # not a thought
            "A list: of things",                # a colon
            "It trails off…",
            42, None,
        ]})}
        assert P.listener_titles(pkg, "Ada Lovelace") == [
            "Why the pilot never became the product"]
        assert P.listener_titles({}, "Ada Lovelace") == []
        assert P.listener_titles({"social_copy": "not json"}, "Ada") == []

    def test_a_listener_title_wins_when_it_fits_whole(self):
        P = _fresh("publish_episode")
        thesis = ("A founder and chief executive with twenty years in enterprise "
                  "software explains how her company approaches governance.")
        title = P.interview_episode_title(
            7, "Ada Lovelace", thesis,
            listener=["Why the pilot never became the product"])
        assert title == "Ep7: Ada Lovelace — Why the pilot never became the product"

    def test_one_that_does_not_fit_is_never_clipped(self):
        P = _fresh("publish_episode")
        long_one = "why " + "the very long reason " * 12
        thesis = "Small teams ship faster. The rest follows."
        with_it = P.interview_episode_title(7, "Ada Lovelace", thesis, listener=[long_one])
        without = P.interview_episode_title(7, "Ada Lovelace", thesis)
        assert with_it == without

    def test_the_social_pass_asks_for_titles_and_the_schema_takes_them(self):
        assert '"titles"' in (PROMPTS / "editorial_passes" / "06_social_copy.txt").read_text()
        src = (VOICES / "validators" / "schema_validators.py").read_text()
        assert "titles" in src

    def test_no_title_is_cut_outside_the_titles_module(self):
        src = (VOICES / "publish_episode.py").read_text()
        body = src[src.index("def listener_titles"):src.index("def ensure_listener_titles")]
        assert not re.search(r"\[:\s*\d+\s*\]", body)


# --------------------------------------------------------------------------
# The guest
# --------------------------------------------------------------------------

class TestThePromisedDate:
    def test_the_digest_and_the_thank_you_promise_the_same_days(self):
        D = _fresh("pipelines.producer.digest")
        T = _fresh("guest_thanks")
        assert D.EDIT_PROMISED_DAYS == T.EDIT_REACHES_YOU_DAYS

    def test_only_a_thanked_guest_past_the_date_is_listed(self, monkeypatch):
        D = _fresh("pipelines.producer.digest")
        seen = []
        rows = [
            {"id": "late", "created_at": "2026-11-30T18:00:00Z",
             "interviews": {"show": "age_of_ai", "guest_applications": {"name": "Late Guest"}}},
            {"id": "fresh", "created_at": "2026-12-15T18:00:00Z",
             "interviews": {"show": "age_of_ai", "guest_applications": {"name": "New Guest"}}},
            {"id": "bad", "created_at": None, "interviews": None},
        ]
        monkeypatch.setattr(D, "sb_select", lambda t, q="": seen.append(q) or rows)
        out = D.overdue_edits(dt.datetime(2026, 12, 18, 18, 0, tzinfo=UTC))
        assert [o["name"] for o in out] == ["Late Guest"]
        assert out[0]["days_over"] == 11
        assert out[0]["url"].endswith("/late")
        assert "thanks_sent_at=not.is.null" in seen[0] and "status=eq.in_review" in seen[0]

    def test_a_failed_read_never_costs_the_digest(self, monkeypatch):
        D = _fresh("pipelines.producer.digest")

        def boom(*a, **k):
            raise RuntimeError("503")

        monkeypatch.setattr(D, "sb_select", boom)
        assert D.overdue_edits() == []

    def test_the_template_has_the_section(self):
        tpl = (ROOT / "templates/email/producer_daily_digest.j2").read_text()
        assert "overdue" in tpl and "days_over" in tpl


class TestTheRatingAsTheRoomEnds:
    def test_the_studio_asks_only_from_the_day_after_the_booked_room(self):
        page = (ROOT / "age-of-ai-studio.html").read_text()
        assert "RATING_FROM = Date.UTC(2026, 11, 22)" in page
        assert 'id="rateBox"' in page and '"/studio-rating"' in page
        fn = page[page.index("function offerRating"):][:400]
        assert "Date.now() < RATING_FROM" in fn and "!everConnected" in fn
        assert "isHost" in fn

    def test_the_rating_becomes_the_packages_survey_answer(self, monkeypatch):
        P = _fresh("post_interview")
        log = {"guest_rating": {"rating": 4, "note": "  felt heard ", "at": "2026-12-22T18:00:00Z"}}
        monkeypatch.setattr(P, "sb_select", lambda t, q="": [{"grok_session_log": log}])
        assert P.guest_rating_columns("run") == {
            "survey_rating": 4, "survey_answered_at": "2026-12-22T18:00:00Z",
            "survey_change": "felt heard"}

    def test_no_rating_adds_no_columns(self, monkeypatch):
        P = _fresh("post_interview")
        for log in ({}, {"guest_rating": {"rating": 9}}, {"guest_rating": {"rating": "x"}}, None):
            monkeypatch.setattr(P, "sb_select", lambda t, q="", log=log: [{"grok_session_log": log}])
            assert P.guest_rating_columns("run") == {}
        monkeypatch.setattr(P, "sb_select", lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
        assert P.guest_rating_columns("run") == {}

    def test_the_email_survey_skips_a_guest_who_answered(self):
        src = (VOICES / "guest_survey.py").read_text()
        assert "survey_answered_at=is.null" in src


class TestRebookingApprovedGuests:
    NOW = dt.datetime(2026, 12, 18, tzinfo=UTC)

    def test_only_old_unchased_approvals_with_an_address_are_due(self):
        R = _fresh("rebook_approved")
        apps = [
            {"id": 1, "email": "a", "created_at": "2026-10-01T00:00:00Z", "chase_count": 0},
            {"id": 2, "email": "b", "created_at": "2026-12-10T00:00:00Z"},      # too new
            {"id": 3, "email": "c", "created_at": "2026-09-01T00:00:00Z", "chase_count": 1},
            {"id": 4, "email": "", "created_at": "2026-09-01T00:00:00Z"},
            {"id": 5, "email": "e", "created_at": "2026-11-01T00:00:00Z", "chase_count": None},
            {"id": 6, "email": "f", "created_at": "2026-09-01T00:00:00Z",
             "chased_at": "2026-09-20T00:00:00Z"},
        ]
        assert [a["id"] for a in R.due(apps, self.NOW)] == [5, 1]

    def _wire(self, monkeypatch, R, interviews=()):
        sent, updates = [], []
        apps = [{"id": "A1", "name": "Ada Guest", "email": "ada", "show": "age_of_ai",
                 "source": "form", "created_at": "2026-10-01T00:00:00Z", "chase_count": 0}]

        def select(table, q=""):
            if table == "interviews":
                return list(interviews)
            if "status=eq.approved" in q:
                return apps
            return [{"id": "A1"}]

        monkeypatch.setattr(R, "sb_select", select)
        monkeypatch.setattr(R, "sb_update", lambda t, q, p: updates.append((q, p)))
        monkeypatch.setattr(R, "send_email", lambda *a, **k: sent.append((a, k)))
        monkeypatch.setattr(R, "note", lambda app: ("subject", "<p>body</p>"))
        return sent, updates

    def test_the_default_writes_to_nobody(self, monkeypatch):
        R = _fresh("rebook_approved")
        sent, updates = self._wire(monkeypatch, R)
        report = R.run(now=self.NOW)
        assert [d["application_id"] for d in report["due"]] == ["A1"]
        assert sent == [] and updates == [] and report["sent"] == 0

    def test_a_send_is_stamped_so_it_happens_once(self, monkeypatch):
        R = _fresh("rebook_approved")
        sent, updates = self._wire(monkeypatch, R)
        report = R.run(send=True, now=self.NOW)
        assert report["sent"] == 1 and len(sent) == 1
        assert sent[0][1].get("cc_operator") is True
        assert updates[0][1]["chase_count"] == 1
        assert updates[0][1]["chased_at"].endswith("Z")

    def test_a_guest_with_an_interview_is_never_written_to(self, monkeypatch):
        R = _fresh("rebook_approved")
        sent, _ = self._wire(monkeypatch, R, interviews=[{"id": "iv"}])
        report = R.run(send=True, now=self.NOW)
        assert report["due"] == [] and sent == []

    def test_the_workflow_is_manual_and_dry_by_default(self):
        wf = (ROOT / ".github/workflows/nerra_voices_rebook.yml").read_text()
        assert "schedule:" not in wf and "workflow_dispatch:" in wf
        assert re.search(r"send:\n(?:\s+.*\n)*?\s+default: false", wf)
        assert "runs-on: ubuntu-26.04" in wf


# --------------------------------------------------------------------------
# The edit and the screen
# --------------------------------------------------------------------------

class TestEchoOpeners:
    TRANSCRIPT = "\n".join([
        "[00:10] Mira: What changed for you after the pilot?",
        "[00:15] Ada Guest: We stopped measuring demos and started measuring renewals, "
        "and renewals were terrible for a year.",
        "[00:30] Mira: Renewals were terrible for a year.",
        "[00:33] Mira: What did you cut first?",
        "[00:40] Ada Guest: The roadmap.",
        "[00:45] Mira: The roadmap.",
    ])

    def test_it_finds_the_handed_back_line_and_keeps_the_question(self):
        A = _fresh("auto_edit")
        found = A.echoed_openers(self.TRANSCRIPT)
        assert len(found) == 1
        row = found[0]
        assert row["from_sec"] == 30.0 and row["to_sec"] < 33.0
        assert row["kind"] == "echo_open" and row["host_trim"] is True

    def test_her_only_line_is_never_cut(self):
        """The last line at 00:45 echoes the guest, but it is all she said."""
        A = _fresh("auto_edit")
        assert all(r["from_sec"] != 45.0 for r in A.echoed_openers(self.TRANSCRIPT))

    def test_a_reaction_that_adds_something_stays(self):
        A = _fresh("auto_edit")
        t = "\n".join([
            "[00:15] Ada Guest: We stopped measuring demos and started measuring renewals.",
            "[00:30] Mira: That is the opposite of what most founders tell me.",
            "[00:33] Mira: What did you cut first?",
        ])
        assert A.echoed_openers(t) == []

    def test_it_ships_off(self, monkeypatch):
        A = _fresh("auto_edit")
        monkeypatch.delenv("VOICES_TRIM_ECHO_OPENERS", raising=False)
        assert A.trim_echo_openers_on() is False
        monkeypatch.setenv("VOICES_TRIM_ECHO_OPENERS", "1")
        assert A.trim_echo_openers_on() is True

    def test_garbage_never_raises(self):
        A = _fresh("auto_edit")
        assert A.echoed_openers("") == []
        assert A.echoed_openers(None) == []


class TestTheScreenSeesTheRecentMix:
    def test_the_mix_is_roles_never_names(self, monkeypatch):
        S = _fresh("screen_applications")
        rows = [{"guest_applications": {"name": "Ada Guest", "title": "Founder",
                                        "organization": "Engines Ltd"}},
                {"guest_applications": {"title": "Professor", "organization": None}},
                {"guest_applications": None}]
        monkeypatch.setattr(S, "sb_select", lambda t, q="": rows)
        mix = S.recent_guest_mix("age_of_ai")
        assert "- Founder, Engines Ltd" in mix and "- Professor" in mix
        assert "Ada" not in mix

    def test_a_failed_read_is_said_plainly(self, monkeypatch):
        S = _fresh("screen_applications")
        monkeypatch.setattr(S, "sb_select", lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
        assert S.recent_guest_mix("age_of_ai") == "(not available)"

    def test_the_prompt_takes_it(self):
        assert "{{recent_guest_mix}}" in (PROMPTS / "screen_application.txt").read_text()
