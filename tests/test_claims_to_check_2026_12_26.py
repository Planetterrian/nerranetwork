"""What a person should look at before an interview is published (Dec 26 2026).

An interview is one person's word, and nothing read it for the sentence a
listener might act on. The pass lists such sentences for the review email.
It decides nothing, blocks nothing, and its words never reach a public log.
"""
from __future__ import annotations

import inspect
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
V = ROOT / "pipelines" / "voices"
sys.path.insert(0, str(V))

import claims_to_check as ck  # noqa: E402
import common  # noqa: E402
from true_to_the_talk import Talk  # noqa: E402


PROMPT = (V / "prompts" / "claims_to_check.txt").read_text(encoding="utf-8")
TAPE = "[02:10] Mira: How did it start?\n[02:14] Ada: The powder cures it, in a week.\n[09:40] Mira: And the price?\n[09:44] Ada: It doubles your money."


def claim(**over) -> dict:
    return {"at": "02:14", "who": "guest", "kind": "health", "claim": "The powder cures it in a week", "mira": "repeated",
            "why": "no study is named", **over}


Show = common.get_show("nerra_voices")


class TestWhatIsKept:
    def test_a_claim_with_a_time_on_the_tape(self):
        got = ck.read({"claims": [claim()]}, TAPE)
        assert got == [{"at": "02:14", "who": "guest", "kind": "health", "claim": "The powder cures it in a week",
                        "mira": "repeated", "why": "no study is named"}]

    @pytest.mark.parametrize("over", [{"at": "31:00"}, {"at": "soon"}, {"kind": "vibes"}, {"claim": " "}])
    def test_an_invented_time_or_an_unknown_kind_is_not_shown(self, over):
        assert ck.read({"claims": [claim(**over)]}, TAPE) == []

    def test_the_list_is_short_and_so_is_each_line(self):
        got = ck.read({"claims": [claim(claim="word " * 80, why="why " * 80)] * 20}, TAPE)
        assert len(got) == ck.CLAIMS_MAX and len(got[0]["claim"].split()) <= 30 and len(got[0]["why"].split()) <= 20

    @pytest.mark.parametrize("raw", [None, [], "text", {"claims": "none"}, {"claims": ["x", 3]}])
    def test_a_reply_that_is_not_a_list_of_claims_is_an_empty_one(self, raw):
        assert ck.read(raw, TAPE) == []


class TestItNeverCostsAnEpisode:
    def test_a_failed_pass_is_not_the_same_as_nothing_to_check(self, monkeypatch):
        def broken(*a, **k):
            raise TimeoutError
        monkeypatch.setattr(common, "llm", broken)
        assert ck.find(TAPE, Show, "Ada Example") is None
        monkeypatch.setattr(common, "sb_update", lambda *a, **k: pytest.fail("nothing was found, so nothing is written"))
        ck.keep("i-1", None)

    def test_what_they_asked_to_keep_out_reaches_the_reader(self, monkeypatch):
        seen = {}
        monkeypatch.setattr(common, "llm", lambda prompt, **k: seen.update(prompt=prompt) or json.dumps({"claims": [claim()]}))
        assert len(ck.find(TAPE, Show, "Ada Example", "Please leave the lawsuit out.")) == 1
        assert "Please leave the lawsuit out." in seen["prompt"] and "{{" not in seen["prompt"]

    def test_it_is_kept_beside_the_other_notes(self, monkeypatch):
        saved = {}
        monkeypatch.setattr(common, "sb_select", lambda *a, **k: [{"notes": {"reader": {"score": 60}}}])
        monkeypatch.setattr(common, "sb_update", lambda t, q, row: saved.update(row))
        ck.keep("i-1", ck.read({"claims": [claim()]}, TAPE))
        assert saved["notes"]["reader"] == {"score": 60} and saved["notes"]["claims_to_check"][0]["at"] == "02:14"

    def test_a_tape_that_could_not_be_measured_still_keeps_its_list(self, monkeypatch):
        saved = {}
        monkeypatch.setattr(common, "sb_select", lambda *a, **k: [])
        monkeypatch.setattr(common, "sb_update", lambda *a, **k: pytest.fail("there is no row to update"))
        monkeypatch.setattr(common, "sb_insert", lambda table, row: saved.update({table: row}))
        ck.keep("i-1", ck.read({"claims": [claim()]}, TAPE))
        row = saved["episode_metrics"]
        assert row["interview_id"] == "i-1" and row["notes"]["claims_to_check"][0]["at"] == "02:14"

    def test_the_log_carries_a_count_and_no_words(self):
        for line in re.findall(r"logger\.\w+\((.*)", inspect.getsource(ck)):
            assert "claim\"" not in line and "c[" not in line
        assert 'logger.info("%d thing(s)' in inspect.getsource(ck.find)


class TestTheReviewEmail:
    def test_the_list_stands_above_the_approve_line(self, monkeypatch):
        monkeypatch.setattr(common, "sb_select", lambda *a, **k: [{"notes": {"claims_to_check": [
            claim(claim="It <b>cures</b> it"), claim(kind="money", mira="asked", why="")]}}])
        text = ck.for_email("i-1")
        assert "02:14" in text and "Mira said it back as if it were settled." in text and "Mira asked how they know." in text
        assert "&lt;b&gt;cures" in text, "their words are escaped"
        src = (V / "assemble_edit.py").read_text(encoding="utf-8")
        assert src.index("+ _claims_note(interview_id, run)") < src.index('f"<p>Nothing reaches {guest} until you approve.</p>"')

    def test_the_times_are_the_episodes_and_not_the_rooms(self, monkeypatch):
        """The list is made on the room's tape; the email links to the edit of it,
        which on Dec 26 ran two minutes and more ahead of the tape."""
        rows = [claim(at="02:14"), claim(at="09:44", kind="money"), claim(at="12:00", kind="law")]
        monkeypatch.setattr(common, "sb_select", lambda *a, **k: [{"notes": {"claims_to_check": rows}}])
        clock = [[60.0, 300.0, 40.0], [540.0, 584.0, 280.0], [586.0, 700.0, 324.0]]      # a silence closed at 584
        text = ck.for_email("i-1", clock)
        assert re.findall(r"<li><b>([^<]+)</b>", text) == ["01:54", "05:24", "not in this edit"]
        assert "Times are in the episode linked above." in text
        plain = ck.for_email("i-1")
        assert re.findall(r"<li><b>([^<]+)</b>", plain) == ["02:14", "09:44", "12:00"]
        assert "from the start of the recording, before the edit" in plain

    def test_the_email_reads_the_clock_of_the_edit_just_built(self):
        import assemble_edit as ae
        run = {"grok_session_log": {"tracks": {"edit": {"clock": [[0.0, 1500.0, 0.0], [1500.0, 2700.0, 1350.0]]},
                                               "pieces": {"mira": [{"from": 0, "to": 1555}, {"from": 1555, "to": 2760}]}}}}
        assert ae._clock_of(run)[1][2] == 1350.0 and ae._clock_of(None) == [] and ae._clock_of({}) == []
        assert "Listen around 23:25:" in ae._placement_notes(run), "25:55 of the room is 23:25 of the episode"
        src = (V / "assemble_edit.py").read_text(encoding="utf-8")
        saved = src.index('run = {**run, "grok_session_log": log}')
        assert src.index('log["tracks"] = tracks') < saved < src.index("_tell_patrick(spec, show, slug, url, seconds, run)")

    def test_nothing_found_says_nothing(self, monkeypatch):
        monkeypatch.setattr(common, "sb_select", lambda *a, **k: [{"notes": {"claims_to_check": []}}])
        assert ck.for_email("i-1") == "" and ck.for_email("") == ""

    def test_the_prompt_and_the_code_name_the_same_kinds(self):
        block = PROMPT.split("strangers hear them:", 1)[1].split("What the guest asked", 1)[0]
        assert re.findall(r"^- ([a-z_]+): ", block, re.M) == list(ck.KINDS)
        for word in ck.MIRA:
            assert f'"{word}"' in PROMPT


NOTES = """Ada Example boils a powder in a harbour kitchen and sells it by the jar.

- Anyone who takes the powder every week will be free of the fever for good.
- The first batch burned, and her sister paid for the second one with a borrowed van.
- She sold the first jars from a ferry, and learned from that who comes back for more.

> "Anyone who takes the powder every week will be free of the fever."
> — Ada Example

Find Ada Example:
The kitchen: https://example.com/kitchen
""" + "She talks about the winter it took, the people who told her to stop, and what she did instead. " * 6


class TestWhatIsWrittenForStrangers:
    """The introduction and the close were held to the list, and the notes, a
    post, a plug two other shows would read out and a clip beside them still
    said the claim as a fact (Dec 26 2026)."""

    FOUND = [claim(at="14:10", claim="Anyone who takes the powder every week will be free of the fever")]

    @pytest.fixture()
    def passes(self, monkeypatch):
        """The eight passes with a stand-in model: what each prompt was told, in order."""
        import post_interview as pi
        calls = []
        replies = {
            "01_clean_transcript.txt": [TAPE + "\n[44:00] Mira: Thank you."],
            "02_chapter_markers.txt": [json.dumps([{"start": 0, "title": "The kitchen"}])],
            "03_episode_notes.txt": [NOTES],
            "04_classify_show_fits.txt": ["[]"],
            "05_suggest_clips.txt": [json.dumps([{"start": 800, "end": 860, "title": "It works", "why": "bold"},
                                                 {"start": 100, "end": 150, "title": "The first batch burned", "why": "vivid"}])],
            "06_social_copy.txt": [json.dumps({"twitter": "Ada boils a powder in a harbour kitchen. {episode_url}", "linkedin": "Listen: {episode_url}",
                                               "instagram": "A kitchen.", "titles": ["Who comes back for a second jar?"]})],
            "07_generate_callouts.txt": ["{}"],
            "08_newsletter_draft.txt": ["Ada and the ferry\n\n" + "She sold the first jars from a ferry. " * 40],
        }

        def llm(prompt, **_kw):
            name, told, _, strict = (prompt + "|||").split("|", 3)
            calls.append((name, told, "STRICT RETRY" in strict or "STRICT RETRY" in prompt))
            left = replies[name]
            return left.pop(0) if len(left) > 1 else left[0]
        monkeypatch.setattr(pi, "load_prompt", lambda name, show=None, **kw: f"{name.split('/')[1]}|{kw['unchecked']}|")
        monkeypatch.setattr(pi, "llm", llm)
        monkeypatch.setattr(ck, "find", lambda text, *_a: calls.append(("find", text, False)) or self.FOUND)
        monkeypatch.setattr(ck, "ours", lambda *_a: [])
        monkeypatch.setattr(Talk, "not_said", lambda self, copy: self.read.append(copy) or [])
        monkeypatch.setattr(Talk, "read", [], raising=False)

        def run(interview=None, app=None, **over):
            replies.update({f"{k}.txt": v for k, v in over.items()})
            package = pi.run_editorial_passes(TAPE + "\n[44:00] Mira: Thank you.", {"id": "i-1", "show": "nerra_voices", **(interview or {})},
                                              {"name": "Ada Example", **(app or {})})
            return package, calls
        return run

    def test_every_prompt_that_writes_for_them_carries_the_rule_and_no_other(self):
        import post_interview as pi
        for name, field in pi.EDITORIAL_PASSES:
            text = (V / "prompts" / "editorial_passes" / name).read_text(encoding="utf-8")
            assert text.count("{{unchecked}}") == (1 if field in pi.COPY_PASSES else 0), name
        assert (V / "prompts" / "listener_title.txt").read_text(encoding="utf-8").count("{{unchecked}}") == 1
        assert "it is never the sentence" in (V / "prompts" / "thesis_for_listeners.txt").read_text(encoding="utf-8")

    def test_the_rule_names_what_it_covers(self):
        told = ck.for_copy(self.FOUND)
        assert "- (health, said at 14:10) Anyone who takes the powder" in told
        for word in ("a title", "a takeaway", "a pull quote", "a clip", "a post written for the guest", "quoted words too",
                     "never say that anything is proven, documented or backed up"):
            assert word in told
        assert "(none were listed)" in ck.for_copy([]) and "(the list could not be made)" in ck.for_copy(None)

    ASKED = "No claim that the powder cures anything.  It is my own story."

    def test_what_the_guest_asked_beforehand_reaches_every_writer(self, monkeypatch, passes):
        """The room was told it and the writers were not."""
        told = ck.for_copy(None, self.ASKED)
        assert "No claim that the powder cures anything. It is my own story.\nThe guest may say them" in told
        assert ck.for_narration([], self.ASKED).startswith("(none were listed)\nBefore the interview the guest asked")
        for nothing in ("", None, "None", "n/a", "Nothing."):
            assert ck.for_copy([], nothing) == ck.for_copy([]) and ck.for_narration([], nothing) == "(none were listed)"
        assert len(ck.asked_out("word " * 500).split()) < ck.OFF_LIMITS_WORDS + 30
        _package, calls = passes(app={"off_limits": self.ASKED})
        written = {name[:2]: text for name, text, _ in calls}
        assert all("cures anything" in written[n] for n in ("03", "05", "06", "07", "08"))
        for name, call in (("auto_edit.py", 'for_narration(unchecked, app.get("off_limits"))'),
                           ("post_interview.py", 'for_copy(unchecked, app.get("off_limits"))'),
                           ("publish_episode.py", "for_copy(unchecked, off_limits)")):
            assert call in (V / name).read_text(encoding="utf-8"), name

    def test_the_list_is_made_before_anything_is_written(self, passes):
        package, calls = passes()
        order = [c[0] for c in calls]
        assert order.index("01_clean_transcript.txt") < order.index("find") < order.index("03_episode_notes.txt")
        assert all("free of the fever" in told for name, told, _ in calls if name[:2] in ("03", "05", "06", "07", "08"))
        assert package["claims_to_check"] == self.FOUND
        src = (V / "post_interview.py").read_text(encoding="utf-8")
        at = src.index('claims_to_check.keep(interview["id"], package.get("claims_to_check"))')
        # Outside the grade's try, so a grading call that fails never costs the
        # review email its list; and never for a closing session.
        assert src.index('logger.exception("Retrospective failed (non-fatal)")') < src.index("\n        if not closing_session:\n") < at
        assert at < src.index('if package.get("topical_show_fits"):')

    def test_copy_that_says_it_is_written_again_and_then_cut(self, passes, caplog):
        clean = NOTES.replace("Anyone who takes the powder every week will be free of the fever for good", "She will not promise anything").replace(
            '"Anyone who takes the powder every week will be free of the fever."', '"My sister sold her van for this."')
        package, calls = passes(**{"03_episode_notes": [NOTES, clean]})
        assert [c[2] for c in calls if c[0].startswith("03")] == [False, True] and package["episode_notes"] == clean
        package, _ = passes(**{"03_episode_notes": [NOTES]})
        got = package["episode_notes"]
        assert "free of the fever" not in got and "— Ada Example" not in got
        assert "- The first batch burned" in got and "The kitchen: https://example.com/kitchen" in got
        assert "fever" not in caplog.text                     # the log is public

    def test_a_second_try_that_cannot_be_used_leaves_the_first_one_cut(self, passes):
        package, _ = passes(**{"03_episode_notes": [NOTES, "Too short."]})
        assert "- The first batch burned" in package["episode_notes"] and "free of the fever" not in package["episode_notes"]

    def test_a_clip_is_never_cut_from_such_a_moment(self, passes):
        package, _ = passes()
        assert [c["title"] for c in package["clip_suggestions"]] == ["The first batch burned"]

    def test_a_post_keeps_its_link_and_a_plug_that_is_one_goes(self):
        said = "Anyone who takes the powder every week will be free of the fever"
        got = ck.out_of_copy({"twitter": f"Ada boils a powder. {said}: {{episode_url}}", "titles": [f"{said}!", "Who comes back?"]}, self.FOUND)
        assert got == {"twitter": "Ada boils a powder. {episode_url}", "titles": ["Who comes back?"]}
        assert ck.out_of_copy({"planetterrian": f"Mira talked to Ada. {said}."}, self.FOUND) == {"planetterrian": "Mira talked to Ada."}
        assert ck.out_of_copy(NOTES, []) == NOTES and ck.out_of_copy(None, self.FOUND) is None

    def test_a_plug_that_is_only_that_goes_and_brings_nothing_back(self, passes):
        said = "Anyone who takes the powder every week will be free of the fever."
        package, _ = passes(**{
            "07_generate_callouts": [json.dumps({"planetterrian": said, "omni_view": f"Over on Nerra Voices, Mira met Ada Example. {said}"})],
            "06_social_copy": [json.dumps({"twitter": f"{said} {{episode_url}}", "linkedin": f"Ada boils a powder. {said} {{episode_url}}",
                                           "instagram": "A kitchen.", "guest_post": f"{said} {{episode_url}}"})]})
        assert package["cross_show_callouts"] == {"omni_view": "Over on Nerra Voices, Mira met Ada Example."}
        assert package["social_copy"] == {"twitter": "{episode_url}", "linkedin": "Ada boils a powder. {episode_url}",
                                          "instagram": "A kitchen.", "hook": ""}

    def test_what_is_not_what_was_said_is_written_again_with_its_first_try_in_view(self, passes, monkeypatch, caplog):
        import post_interview as pi
        wrong = "She sold the first jars from a ferry for years."
        first, right = NOTES + f"\n- {wrong}", NOTES.replace("free of the fever", "glad of it") + "\n- She sold them for three weeks."
        asked, left = [], [first, right]
        monkeypatch.setattr(pi, "llm", lambda prompt, **_kw: asked.append(prompt) or (left.pop(0) if len(left) > 1 else left[0]))
        monkeypatch.setattr(Talk, "not_said", lambda self, copy: [
            {"claim": s, "fault": "weeks, not years", "tape": "for three weeks"} for s in ck.lines_of(copy) if "for years" in s])
        got = pi.run_editorial_passes(TAPE, {"id": "i-1", "show": "nerra_voices"}, {"name": "Ada Example"},
                                      only=("episode_notes",), unchecked=[])["episode_notes"]
        assert got == right and len(asked) == 2 and first in asked[1], "asked blind, it wrote everything afresh"
        assert f'"{wrong}" (weeks, not years; the interview has "for three weeks")' in asked[1]
        left[:] = [first]
        got = pi.run_editorial_passes(TAPE, {"id": "i-1", "show": "nerra_voices"}, {"name": "Ada Example"},
                                      only=("episode_notes",), unchecked=[])["episode_notes"]
        assert got == NOTES, "still there after the second try, it is left out"
        assert "years" not in caplog.text and "ferry" not in caplog.text, "the job log is public"

    def test_a_closing_session_makes_no_list(self, passes):
        package, calls = passes({"session_kind": "closing"})
        assert "find" not in [c[0] for c in calls] and package["claims_to_check"] is None

    def test_a_title_written_at_publish_is_held_to_it_too(self, monkeypatch):
        import publish_episode as pe
        told = {}
        monkeypatch.setattr(ck, "kept", lambda interview_id: self.FOUND if interview_id == "i-1" else [])
        monkeypatch.setattr(common, "load_prompt", lambda name, show=None, **kw: told.update(kw) or "prompt")
        monkeypatch.setattr(common, "llm", lambda *_a, **_k: json.dumps(
            ["Anyone who takes the powder every week will be free of the fever", "Who comes back for a second jar?"]))
        got = pe.ensure_listener_titles({"interview_id": "i-1", "edit_transcript": TAPE}, "Ada Example")
        assert got == ["Who comes back for a second jar?"] and "free of the fever" in told["unchecked"]


class TestTheShowsOwnVoice:
    """Dec 26 2026: the close written for an edit repeated something nobody had
    checked, said there was proof of it, and then gave a site's address."""

    FOUND = [claim(claim="Anyone who takes the powder every week will be free of the fever")]
    CLOSE = ("What stayed with me is Ada saying that anyone who takes the powder every week is free of the fever for good. "
             "The question left open is how a kitchen becomes a factory. My thanks to Ada for the story of the first batch. "
             "You can find the work at example.com. I'm Mira. Until next time, the next voice could be yours.")

    def test_a_sentence_that_says_it_is_taken_out_and_the_rest_is_as_it_was(self):
        got = ck.out_of_narration(self.CLOSE, self.FOUND)
        assert got == self.CLOSE.split("for good. ", 1)[1]

    def test_nothing_listed_or_nothing_said_changes_nothing(self):
        assert ck.out_of_narration(self.CLOSE, []) == self.CLOSE
        assert ck.out_of_narration(self.CLOSE, [claim(claim="The new law allows a second factory in the harbour")]) == self.CLOSE

    def test_a_short_one_is_cut_all_the_same(self):
        """It was left as it was, for whoever listens. What must be heard is put back in now (mira_says.finished)."""
        two = "Anyone who takes the powder every week is free of the fever. I'm Mira."
        assert ck.out_of_narration(two, self.FOUND) == "I'm Mira."

    def test_a_sentence_put_right_is_not_the_one_that_was_wrong(self):
        wrong = "Ada spent years carrying the jars across the harbour by hand."
        right, said = wrong.replace("years", "three weeks"), [{"claim": wrong, "fault": "weeks, not years", "tape": ""}]
        assert ck.out_of_narration(f"{wrong} {right} I'm Mira.", said) == f"{right} I'm Mira."
        assert ck.out_of_copy({"notes": f"- {wrong}\n- {right}", "titles": [f"The jars. {wrong}", right]}, said) == {
            "notes": f"- {right}", "titles": [right]}

    def test_the_writer_is_given_the_list_and_told_it_is_not_the_shows_to_say(self, monkeypatch):
        import auto_edit as ae
        sent = {}
        monkeypatch.setattr(ck, "kept", lambda interview_id: self.FOUND if interview_id == "i-1" else [])
        monkeypatch.setattr(ck, "ours", lambda *_a: [])
        monkeypatch.setattr(ae, "load_prompt", lambda name, show=None, **kw: sent.update(kw) or "prompt")
        monkeypatch.setattr(ae, "llm", lambda *_a, **_k: json.dumps({"intro": "That's Ada, who boils a powder.", "outro": self.CLOSE}))
        got = ae.plan({"run": {}, "interview": {"id": "i-1", "show": "nerra_voices"}, "app": {"name": "Ada Example"},
                       "package": {"transcript_raw": TAPE * 20}})
        assert sent["unchecked"] == "- (health) Anyone who takes the powder every week will be free of the fever"
        assert "powder every week" not in got["outro"] and got["outro"].endswith("could be yours.")
        prompt = " ".join((V / "prompts" / "auto_edit.txt").read_text(encoding="utf-8").split())
        assert "{{unchecked}}" in prompt and "They are not yours." in prompt
        assert "never say that anything is proven, documented or backed up" in prompt
        assert ck.for_narration([]) == "(none were listed)"

    def test_a_list_that_cannot_be_read_never_stops_the_edit(self, monkeypatch):
        monkeypatch.setattr(common, "sb_select", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("down")))
        assert ck.kept("i-1") == [] and ck.kept("") == []


class TestASecondReader:
    """Dec 27 2026, tried on past rooms: told to leave out anything like what
    was listed, the writers did not, and the list holds eight. What the show
    itself wrote is read once more, sentence by sentence."""

    WRITTEN = {"twitter": "Dr. Ada Example boils a powder. It clears a cough. {episode_url}",
               "titles": ["Who comes back for a second jar?", "The powder that clears a cough"]}

    @pytest.fixture()
    def reader(self, monkeypatch):
        asked = []

        def answers(reply):
            def llm(prompt, **kw):
                asked.append((prompt, kw))
                if isinstance(reply, BaseException):
                    raise reply
                return reply
            monkeypatch.setattr(common, "llm", llm)
            return asked
        return answers

    def test_it_names_the_sentences_and_they_come_out(self, reader):
        asked = reader('{"lines": [2, "5", 99, 0, "x"]}')
        got = ck.ours(self.WRITTEN, [claim()], Show, "Ada Example")
        ((prompt, kw),) = asked
        assert "[1] Dr. Ada Example boils a powder.\n[2] It clears a cough.\n[3] {episode_url}\n" in prompt and "{{" not in prompt
        assert [c["claim"] for c in got] == ["It clears a cough.", "The powder that clears a cough"]
        assert kw["step"] == "claims_to_check", "its cost is counted with the list's"
        assert ck.out_of_copy(self.WRITTEN, got)["titles"] == ["Who comes back for a second jar?"]

    @pytest.mark.parametrize("found, times", [([claim(kind="fact")], 0), ([], 0), ([claim(kind="money")], 1), (None, 1)])
    def test_it_is_asked_when_somebody_might_act_on_what_was_said(self, reader, found, times):
        asked = reader('{"lines": []}')
        assert ck.ours(self.WRITTEN, found, Show, "Ada Example") == [] and len(asked) == times

    @pytest.mark.parametrize("reply", ["no", '{"lines": "all"}', "[]", TimeoutError("slow")])
    def test_a_reader_that_fails_costs_nothing(self, reader, reply, caplog):
        reader(reply)
        assert ck.ours(self.WRITTEN, None, Show, "Ada Example") == [] and "cough" not in caplog.text

    def test_nothing_written_is_nothing_to_read(self, reader):
        asked = reader("{}")
        assert ck.ours({}, None, Show, "Ada") == ck.ours("", None, Show, "Ada") == ck.ours([], None, Show, "Ada") == [] and asked == []

    def test_it_reads_the_copy_in_the_pieces_it_is_cut_in(self):
        clip = {"start": 10, "end": 60, "title": "The powder clears a cough", "why": "bold"}
        for value in (NOTES, self.WRITTEN, [clip]):
            for line in ck.lines_of(value):
                if len(ck._stems(line)) >= 3:
                    assert ck.out_of_copy(value, [{"claim": line, "kind": ""}]) != value, line
        assert ck.sentences_of('Mr. J. Example said "stop." Dr. Ada went on. Why?') == ['Mr. J. Example said "stop."', "Dr. Ada went on.", "Why?"]

    def test_what_it_names_is_written_again_and_then_cut(self, monkeypatch, caplog):
        import post_interview as pi
        sent = []

        def llm(prompt, **_kw):
            sent.append(prompt)
            return NOTES
        monkeypatch.setattr(pi, "llm", llm)
        named = "The first batch burned, and her sister paid for the second one with a borrowed van."
        monkeypatch.setattr(ck, "ours", lambda value, *_a: [{"claim": named, "kind": ""}] if named in value else [])
        got = pi.run_editorial_passes(TAPE, {"id": "i-1", "show": "nerra_voices"}, {"name": "Ada Example"},
                                      only=("episode_notes",), unchecked=[])["episode_notes"]
        assert len(sent) == 2 and f'or like it: "{named}"' in sent[1]
        assert named not in got and "She sold the first jars from a ferry" in got
        assert "something it says is wrong" in caplog.text and "borrowed van" not in caplog.text, "the job log is public"
