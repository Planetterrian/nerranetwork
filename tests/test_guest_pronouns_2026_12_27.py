"""Nobody guesses a guest's pronouns from a first name (Dec 27 2026).

No prompt said which pronoun a guest uses, so the writers took one from the
name: one guest's notes, newsletter and the post drafted for the guest's own
profile all had it wrong, and the guest's own page said so. The application is
read for it, and where it does not say, the copy uses the name or "they".
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
V = ROOT / "pipelines" / "voices"
sys.path.insert(0, str(V))

import address  # noqa: E402
import claims_to_check as ck  # noqa: E402
import common  # noqa: E402

NOBODY_SAID = {"name": "Rowan Example", "title": "Baker", "bio": "Rowan Example bakes bread on a ferry."}
TAPE = "[00:10] Mira: How did it start?\n[00:14] Rowan: On a ferry, with one oven.\n" * 40


class TestWhatTheApplicationSays:
    @pytest.mark.parametrize("app, says", [
        ({"bio": "Rowan Example bakes bread. She runs two ferries."}, "she"),
        ({"bio": "Rowan Example bakes bread. His first oven sank."}, "he"),
        ({"title": "Baker (they/them)", "bio": "She said, he said."}, "they"),
        ({"name": "Rowan Example (She/Her)", "bio": "I bake bread and my brother says he hates it."}, "she"),
        ({"bio": "", "pitch_summary": "He bakes bread on a ferry."}, "he"),
        # Our private note settles it; a publicist's signature in it does not.
        ({"notes": "Booked with another address.\nPronouns: she/her", "bio": "I bake bread."}, "she"),
        ({"notes": "Pitched by Pat Host (he/him), who also books the ferry.", "bio": ""}, ""),
        # In their own voice, a he is the brother.
        ({"bio": "I bake bread. My brother says he hates it."}, ""),
        # Two people in it, or only somebody else's bread: nobody has told us.
        ({"bio": "She bakes and he sells."}, ""),
        ({"bio": "Rowan Example learned from an uncle and his ovens."}, ""),
        ({"bio": "They bake bread."}, ""),
        ({"name": "Rowan Example"}, ""), ({"bio": None}, ""), (None, ""),
    ])
    def test_it_is_read_and_never_worked_out(self, app, says):
        assert address.pronouns(app) == says

    def test_the_line_a_writer_gets(self):
        told = address.pronoun_rule(NOBODY_SAID)
        assert 'Write "Rowan" or "they", never "he" or "she"' in told and "a name does not settle it" in told
        known = address.pronoun_rule({"name": "Dr. Rowan Example", "bio": "She bakes."})
        assert known.startswith('Pronouns: Dr. Example\'s own application says "she".')

    @pytest.mark.parametrize("text, did", [
        ("Rowan bakes on a ferry. He started with one oven.", True),
        ("A baker and her ferry", True),
        ("Rowan bakes on a ferry. They started with one oven.", False),
        ('Rowan puts it plainly: "She taught me everything."', False),
        ("Mira asks what she missed. Rowan answers.", False),
        ("Pat Host built this network. He hears every episode before you do. Rowan bakes.", False),
        ("Pat Host built this network. Rowan bakes, and he sails.", True),
        ({"titles": ["The ferry", "Why he sails at night"]}, True),
        ([], False), ("", False),
    ])
    def test_a_guess_is_seen_in_what_the_show_wrote(self, text, did):
        assert address.guessed(text, NOBODY_SAID, "Pat Host") is did

    def test_nothing_is_a_guess_once_they_have_told_us(self):
        assert not address.guessed("He sails.", {"name": "Rowan Example", "bio": "He bakes."})


class TestEveryWriterIsTold:
    def test_every_prompt_that_writes_about_the_guest_has_the_line_once(self):
        import post_interview as pi
        for name, field in pi.EDITORIAL_PASSES:
            text = (V / "prompts" / "editorial_passes" / name).read_text(encoding="utf-8")
            assert text.count("{{guest_pronouns}}") == (1 if field in pi.ABOUT_THE_GUEST else 0), name
        for name in ("auto_edit.txt", "listener_title.txt", "mira_narration.txt", "episode_thesis.txt",
                     "true_to_the_talk.txt"):
            assert (V / "prompts" / name).read_text(encoding="utf-8").count("{{guest_pronouns}}") == 1, name

    def test_no_prompt_shows_a_he_or_a_she_to_copy(self):
        """The edit prompt's own example of an attribution was "in his words"."""
        text = (V / "prompts" / "auto_edit.txt").read_text(encoding="utf-8")
        assert "in his words" not in text and "as she" not in text

    def test_the_one_who_files_a_pitch_does_not_guess_either(self):
        """The bio of a guest who was pitched by email is written from that email."""
        text = (ROOT / "pipelines" / "producer" / "prompts" / "classify_pitch.txt").read_text(encoding="utf-8")
        assert "call the guest he or she only where the email does" in text


@pytest.fixture()
def passes(monkeypatch):
    """The eight passes with a stand-in model and the real prompts."""
    import post_interview as pi
    sent = []
    replies = {
        "Clean this interview transcript": [TAPE],
        "Segment this interview": [json.dumps([{"start": "00:10", "title": "One oven on a ferry"}])],
        "Write the episode notes": ["Rowan bakes on a ferry. " * 30],
        "Pick the strongest short-clip": [json.dumps([{"start": 10, "end": 40, "title": "One oven", "why": "vivid"}])],
        "Write launch social copy": [json.dumps({"twitter": "A ferry. {episode_url}", "linkedin": "Listen: {episode_url}",
                                                 "instagram": "A ferry.", "titles": ["What does one oven feed?"],
                                                 "hook_quote": "On a ferry, with one oven.",
                                                 "hook": "Rowan Example started baking on a ferry, with one oven."})],
        "Write cross-show callouts": ["{}"],
        "episode newsletter": ["Rowan and the ferry\n\n" + "The first loaves went to the crew. " * 40],
    }

    def llm(prompt, **_kw):
        assert "{{" not in prompt
        key = next((k for k in replies if k in prompt[:400]), "")
        sent.append((key, prompt))
        left = replies.get(key, ["[]"])
        got = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(got, Exception):
            raise got
        return got
    monkeypatch.setattr(pi, "llm", llm)
    monkeypatch.setattr(pi, "notify_operator", lambda *a, **k: None)
    monkeypatch.setattr(ck, "find", lambda *_a: [])

    def run(app=NOBODY_SAID, **over):
        replies.update(over)
        return pi.run_editorial_passes(TAPE, {"id": "i-1", "show": "nerra_voices"}, dict(app)), sent
    return run


NOTES = "Write the episode notes"


class TestAskedOnceMore:
    HE = "Rowan bakes on a ferry. He started with one oven. " * 15
    THEY = "Rowan bakes on a ferry. They started with one oven. " * 15

    def _notes_calls(self, sent):
        return [p for key, p in sent if key == NOTES]

    def test_the_line_reaches_the_model(self, passes):
        _package, sent = passes()
        told = [key for key, prompt in sent if address.pronoun_rule(NOBODY_SAID) in prompt]
        assert len(told) == 6, told

    def test_a_guess_is_written_again(self, passes):
        package, sent = passes(**{NOTES: [self.HE, self.THEY]})
        assert package["episode_notes"] == self.THEY
        first, second = self._notes_calls(sent)
        assert "STRICT RETRY" not in first and address.GUESSED in second

    def test_somebody_elses_he_costs_one_call_and_never_the_notes(self, passes):
        package, sent = passes(**{NOTES: [self.HE]})
        assert package["episode_notes"] == self.HE and len(self._notes_calls(sent)) == 2

    def test_a_second_try_that_is_no_use_leaves_the_first(self, passes):
        package, _sent = passes(**{NOTES: [self.HE, ""]})
        assert package["episode_notes"] == self.HE

    def test_a_guest_who_told_us_is_written_about_once(self, passes):
        package, sent = passes({**NOBODY_SAID, "bio": "He bakes bread on a ferry."}, **{NOTES: [self.HE]})
        assert package["episode_notes"] == self.HE and len(self._notes_calls(sent)) == 1


CLOSE = ("My thanks to Rowan. The Nerra Network is at nerranetwork.com, and anyone with a story can apply to be a guest. "
         "I'm Mira. Until next time — the next voice could be yours.")


HERE = "This is Nerra Voices, and I'm Mira, an AI."


class TestWhatMiraSaysOutLoud:
    HE = json.dumps({"intro": f"That's Rowan, who bakes on a ferry. He has one oven. {HERE}", "outro": CLOSE})
    THEY = json.dumps({"intro": f"That's Rowan, who bakes on a ferry, with one oven. {HERE}", "outro": CLOSE})

    def _plan(self, monkeypatch, replies, app=NOBODY_SAID, run=None):
        import auto_edit as ae
        sent = []

        def llm(prompt, **_kw):
            sent.append(prompt)
            got = replies[min(len(sent), len(replies)) - 1]
            if isinstance(got, BaseException):
                raise got
            return got
        monkeypatch.setattr(ck, "kept", lambda _id: [])
        monkeypatch.setattr(ae, "llm", llm)
        got = ae.plan({"run": run or {}, "app": dict(app), "package": {"transcript_raw": TAPE},
                       "interview": {"id": "i-1", "show": "nerra_voices", "duration_min": 60,
                                     "episode_thesis": "How a bakery outlasts its harbour."}})
        assert all("{{" not in p for p in sent)
        return got, sent

    def test_the_introduction_is_written_again(self, monkeypatch):
        got, sent = self._plan(monkeypatch, [self.HE, self.THEY])
        assert "He has" not in got["intro"] and len(sent) == 2
        assert address.pronoun_rule(NOBODY_SAID) in sent[0] and address.GUESSED in sent[1]

    @pytest.mark.parametrize("second", ["not json at all", "{}", TimeoutError("slow")])
    def test_and_an_edit_is_never_lost_to_it(self, monkeypatch, second):
        got, sent = self._plan(monkeypatch, [self.HE, second])
        assert "one oven" in got["intro"] and len(sent) == (3 if second == "{}" else 2)

    def test_the_co_hosts_he_is_not_the_guests(self, monkeypatch):
        fine = json.dumps({"intro": f"That's Rowan, who bakes on a ferry. {HERE} Patrick Novak built this network, and he "
                                    "hears every episode first.", "outro": CLOSE})
        _got, sent = self._plan(monkeypatch, [fine])
        assert len(sent) == 1

    @pytest.mark.parametrize("run, told", [
        ({"duration_sec": 380}, False),
        ({"duration_sec": 380, "grok_session_log": {"closing_round_complete": True}}, True),
        ({"duration_sec": 2700}, True), ({}, True)])
    def test_a_guest_who_left_early_is_not_introduced_by_the_plan(self, monkeypatch, run, told):
        """Both rooms that ended inside seven minutes were introduced with
        subjects that had been planned and never reached."""
        _got, sent = self._plan(monkeypatch, [self.THEY], run=run)
        assert ("outlasts its harbour" in sent[0]) is told

    def test_the_editor_is_told_what_the_plan_is(self):
        text = " ".join((V / "prompts" / "auto_edit.txt").read_text(encoding="utf-8").split())
        assert "planned to be about, written before the room opened" in text
        assert "Every subject you name has to be in the transcript" in text


class TestTitles:
    def test_a_title_written_at_publish_is_told_too(self, monkeypatch):
        import publish_episode as pe
        told = {}
        monkeypatch.setattr(ck, "kept", lambda _id: [])
        monkeypatch.setattr(common, "load_prompt", lambda name, show=None, **kw: told.update(kw) or "prompt")
        monkeypatch.setattr(common, "llm", lambda *_a, **_k: json.dumps(["What does one oven feed?"]))
        pkg = {"interview_id": "i-1", "edit_transcript": TAPE}
        assert pe.ensure_listener_titles(pkg, "Rowan Example") == ["What does one oven feed?"]
        assert told["guest_pronouns"] == address.pronoun_rule({"name": "Rowan Example"})
        pe.ensure_listener_titles(pkg, "Rowan Example", app={"name": "Rowan Example", "bio": "He bakes."})
        assert 'says "he"' in told["guest_pronouns"]

    @pytest.mark.parametrize("name", ["generate_briefs.py", "produce_episode.py"])
    def test_the_two_older_writers_pass_it(self, name):
        assert "guest_pronouns=pronoun_rule(app)" in (V / name).read_text(encoding="utf-8")
