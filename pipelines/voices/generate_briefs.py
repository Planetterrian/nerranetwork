#!/usr/bin/env python3
"""Daily prep-brief generator (nerra_voices_prep_briefs.yml, 9am PT).

For every interview scheduled in the (now+12h, now+36h) window that has no
brief yet: research the guest (Grok with web search), draft 6-8 likely
questions and the episode thesis, write the ``interview_briefs`` row, email
the brief to the guest, and mark the interview ``briefed``.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from common import (  # noqa: E402  (sys.path bootstrapped in common)
    OPERATOR_EMAIL, carry_the_show_block, episode_memory_block, guest_agenda_block,
    guest_notes_block, llm, load_prompt,
    logger, notify_operator,
    parse_json_lenient, render_email, sb_insert, sb_select, sb_update,
    send_email, show_for, guest_audio_html, studio_steps_html,
)
from address import first_name, pronoun_rule  # noqa: E402
from interview_shape import (  # noqa: E402  (after common: it bootstraps sys.path)
    planned_minutes, question_count, shape_block,
)


def _window() -> tuple[str, str]:
    now = dt.datetime.now(dt.timezone.utc)
    # Z suffix, not +00:00 — raw "+" in a PostgREST query string decodes
    # as a space and 400s (same bug as fire_interviews._iso).
    return ((now + dt.timedelta(hours=12)).isoformat().replace("+00:00", "Z"),
            (now + dt.timedelta(hours=36)).isoformat().replace("+00:00", "Z"))


def _application(interview: dict) -> dict:
    rows = sb_select("guest_applications",
                     f"id=eq.{interview['application_id']}")
    if not rows:
        raise RuntimeError(f"interview {interview['id']}: application missing")
    return rows[0]


def prior_record(app: dict) -> str:
    """What this guest said the last time they were on.

    Sept 15 2026. Every guest so far has asked to come back in six months or
    a year, and a return interview is only worth doing if it opens with what
    they actually said — especially anything they put a date on. Empty for a
    first-time guest, which is nearly everyone, and then the brief reads
    exactly as it did before.
    """
    email = (app.get("email") or "").strip().lower()
    if not email:
        return ""
    try:
        rows = sb_select("episode_records",
                         f"guest_email=eq.{email}&order=recorded_on.desc&limit=3")
    except Exception:  # noqa: BLE001 — a brief never waits on the archive
        logger.exception("episode records unavailable (non-fatal)")
        return ""
    if not rows:
        return ""
    out = ["THEY HAVE BEEN ON THIS SHOW BEFORE. Open on what they said then, "
           "and hold them to anything they put a date on — warmly."]
    for row in rows:
        out.append(f"\n{row.get('recorded_on')}: {row.get('summary') or ''}")
        for pred in (row.get("predictions") or [])[:5]:
            due = pred.get("due_on")
            out.append(f"  PREDICTED{' by ' + due if due else ''}: "
                       f"{pred.get('prediction')}"
                       + (f' — their words: "{pred["quote"]}"' if pred.get("quote") else ""))
        for ask in (row.get("follow_ups") or [])[:5]:
            out.append(f"  TO ASK THIS TIME: {ask}")
        for miss in (row.get("unanswered") or [])[:3]:
            out.append(f"  NEVER ANSWERED: {miss}")
    return "\n".join(out)


# Oct 22 2026, Stan Lewis. His application was made from a Cal.com booking:
# a name, a personal Gmail address, a phone number, nothing else. The research
# pass searched "Stan Lewis" for an AI show and found Stanislas "Stan" Polu,
# the ex-OpenAI founder of Dust. The brief, the thesis, the question list
# emailed to him, the subject line in his reminder and Mira's first question
# were all about Polu. Stan is a veteran who mediates for executives; he spent
# the first minutes answering a question meant for someone else.
#
# Two guards. An application with nothing to tell the guest apart from anyone
# else of that name is not researched at all: the guest is asked, by email,
# who they are, and Mira opens by asking. And research whose text never
# names the guest's surname is about someone else and is thrown away.
FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "hotmail.com", "outlook.com",
             "live.com", "msn.com", "icloud.com", "me.com", "mac.com", "aol.com",
             "proton.me", "protonmail.com", "gmx.com", "ymail.com"}
_NAME_SUFFIX = {"jr", "sr", "ii", "iii", "iv", "phd", "md", "mba", "dr", "esq"}

IDENTITY_UNKNOWN = (
    "IDENTITY NOT CONFIRMED. Nothing in the application tells this guest apart "
    "from anyone else with the same name, so nothing was researched: anything "
    "found would as likely be about someone else. Mira has asked them by email "
    "who they are and what they want to talk about; anything they sent back is "
    "in the guest's notes. Open by asking them, warmly, what they do and what "
    "they came to talk about, and build the hour from their answers. Never "
    "attribute to them work, a company or a career they have not told you "
    "about.")


def _filled(value) -> bool:
    if isinstance(value, dict):
        return any(_filled(v) for v in value.values())
    if isinstance(value, (list, tuple, set)):
        return any(_filled(v) for v in value)
    return bool(str(value or "").strip())


def own_domain(app: dict) -> str:
    """The guest's own email domain, when it is not a free mail service."""
    domain = str(app.get("email") or "").rsplit("@", 1)[-1].strip().lower()
    return "" if (not domain or domain in FREE_MAIL or "@" not in str(app.get("email") or "")) else domain


def identity_anchors(app: dict) -> list:
    """What tells this guest apart from anyone else with the same name."""
    anchors = []
    for key in ("organization", "title", "bio", "topics", "links", "pitch_summary",
                "guest_agenda", "guest_notes"):
        if _filled(app.get(key)):
            anchors.append(key)
    if own_domain(app):
        anchors.append("email_domain")
    return anchors


def surname(name: str) -> str:
    parts = [p.strip(".,").lower() for p in str(name or "").split()]
    parts = [p for p in parts if p and p not in _NAME_SUFFIX]
    return parts[-1] if len(parts) >= 2 else ""


def research_names_guest(research: str, name: str) -> bool:
    """Does the research mention the guest's surname at all? Research about
    "Stan Lewis" that never says "Lewis" is about somebody else."""
    last = surname(name)
    if len(last) < 3:
        return True          # nothing reliable to check against
    return last in str(research or "").lower()


# Oct 23 2026. Stan Lewis had in fact told us who he was: he pitched by
# email on Sept 21 from slewis@nwardjourney.com (a pitch, three topics, his
# landing page and a talk on YouTube), and booked on Sept 29 from
# nwardjourney@gmail.com, which matched nothing, so the booking made a bare
# application and the research ran on that. Before calling a guest unknown,
# look for the same name elsewhere in the applications: one other row with
# something to go on lends it to this one.
_IDENTITY_FIELDS = ("organization", "title", "bio", "topics", "links", "pitch_summary")


def borrow_identity(app: dict) -> dict:
    """``app`` with the identity fields of the one other application under
    the same name that has them, or ``app`` unchanged."""
    name = " ".join(str(app.get("name") or "").split())
    if len(name.split()) < 2:
        return app
    from urllib.parse import quote
    try:
        rows = sb_select("guest_applications",
                         f"name=ilike.{quote(name)}&id=neq.{app.get('id')}"
                         "&select=id,email,organization,title,bio,topics,links,pitch_summary")
    except Exception:  # noqa: BLE001 — the guard below still asks the guest
        logger.exception("could not look for %s under another address", name)
        return app
    useful = [r for r in rows or [] if identity_anchors(r)]
    if len(useful) != 1:
        return app
    other = useful[0]
    merged = dict(app)
    for key in _IDENTITY_FIELDS:
        if not _filled(merged.get(key)) and _filled(other.get(key)):
            merged[key] = other[key]
    if not own_domain(merged) and own_domain(other):
        merged["organization"] = merged.get("organization") or f"(their email domain is {own_domain(other)})"
    logger.info("brief for %s: using what application %s told us (%s)",
                name, other["id"], ", ".join(identity_anchors(other)))
    return merged


def _identity_unknown_brief(interview: dict, app: dict, why: str) -> dict:
    name = str(app.get("name") or "the guest").strip()
    logger.warning("brief for %s: identity not confirmed (%s); not researched", name, why)
    try:
        show = show_for(interview, app)
        send_email(
            OPERATOR_EMAIL,
            f"{show.short_label}: who is {name}? I have asked them",
            f"<p>Hi Patrick,</p><p>{name}'s interview is booked for "
            f"{when_text(interview.get('scheduled_at', ''))}, and I can't tell who they are: "
            f"{why}. Research on a bare name finds whoever is most famous under it, so I "
            f"have not researched them. I have asked them by email for a few lines and a "
            f"link, and in the room I will open by asking. If you know who they are, add "
            f"a line or a link to their application and the next brief run will use it.</p>"
            f"<p>Mira</p>")
    except Exception:  # noqa: BLE001 — the guest email still goes
        logger.exception("identity alert to Patrick failed (non-fatal)")
    return sb_insert("interview_briefs", {
        "interview_id": interview["id"],
        "bio_research": IDENTITY_UNKNOWN,
        "past_work_summary": IDENTITY_UNKNOWN,
        "likely_questions": [
            {"question": "What do you do, in your own words, and how did you come to it?"},
            {"question": "What did you want to make sure we talk about today?"},
            {"question": "Where is AI showing up in your work right now, if it is?"},
        ],
        "episode_thesis_draft": f"A conversation with {name} about the work they have "
                                f"chosen, in their own words.",
    })


# ---------------------------------------------------------------------------
# Questions written for the ear (Nov 12 2026)
# ---------------------------------------------------------------------------
#
# Rania Esmael's room: the prepared questions ran 19 to 33 words in one
# sentence, the room handed each to Mira "in these words", and a guest
# working in her second language asked to hear the question again about
# eight times. The week's other briefs ran to 42. A question is said once to
# someone who cannot re-read it, so its length is checked in code: the prompt
# states the shape, and a question that misses it gets one rewrite, kept only
# when the rewrite passes.

#: Dec 18 2026 review: the question set and the thesis change shape for
#: interviews from this instant on. Half the prepared questions asked how the
#: guest's product works and one in thirty-five asked for a particular case;
#: the theses were career summaries that became clipped episode titles. A
#: booked room (Dillon Mohr, Dec 21 17:00 UTC) keeps the brief that was
#: rehearsed for it, so the new blocks are empty before the date.
QUESTION_SET_V2_FROM = dt.datetime(2026, 12, 22, tzinfo=dt.timezone.utc)


def question_set_v2(interview: dict) -> bool:
    """Is this interview scheduled on or after ``QUESTION_SET_V2_FROM``?"""
    try:
        when = dt.datetime.fromisoformat(
            str(interview.get("scheduled_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return when >= QUESTION_SET_V2_FROM


#: Dec 26 2026 (docs/reviews/mira_interview_review_2026_12_26.md): the
#: question set written for a listener who has never heard of the guest
#: (prompts/question_set.txt). In the last interview the first subject on the
#: guest's own list had none of the seven questions, no question asked how
#: they knew what they said, and the second reader's opening question was
#: never seen by the set's writer. ON since the question bench
#: (question_bench.py) read both sets for 22 past guests, blind: a producer
#: preferred this one 21 to 1 and a first-time listener 15 to 7. A brief
#: already written keeps its questions; False goes back to version 2.
QUESTION_SET_V3_LIVE = True
#: The model that writes version 3; "" is the network's default. Nobody is
#: waiting while an hour is prepared, and this one keeps to the brief: 0.8
#: invented premises a set against 2.1, 0.7 unclear questions against 3.5.
QUESTION_SET_V3_MODEL = "grok-4.7"


def question_set_version(interview: dict) -> int:
    """Which question set this interview gets: 3, 2 (Dec 22 2026) or 1."""
    return 3 if QUESTION_SET_V3_LIVE else (2 if question_set_v2(interview) else 1)


def second_reader_block(app: dict) -> str:
    """What the producer's second reader found when they applied
    (screen_applications.py), for the question set. "" when never screened."""
    screen = app.get("screen") if isinstance(app.get("screen"), dict) else {}
    found = [" ".join(str(s).split()) for s in screen.get("specifics") or [] if str(s).strip()][:4]
    first = " ".join(str(screen.get("ask_first") or "").split())
    if not found and not first:
        return ""
    lines = ["What our second reader could confirm about them:"] if found else []
    lines += [f"- {f}" for f in found]
    if first:
        lines.append(f"The question the second reader would open with: {first}")
    return "\n".join(lines) + "\n"


def _block(name: str, on: bool) -> str:
    if not on:
        return ""
    return (Path(__file__).resolve().parent / "prompts" / name).read_text(encoding="utf-8")


#: A question with this many hard-to-hear words (a hyphenated compound, or a
#: word of ``HEAVY_WORD_LETTERS`` letters or more) is rewritten in plain
#: words: handed plan questions carried the research brief's phrasing into
#: the room, and a guest asked to hear one again.
HEAVY_WORD_LETTERS = 11
HEAVY_WORDS_MAX = 1
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")


def heavy_words(text: str) -> list:
    """The words in *text* a listener has to work for, in order."""
    out = []
    for w in _WORD.findall(str(text or "")):
        core = w.strip("-'")
        if "-" in core or len(core) >= HEAVY_WORD_LETTERS:
            out.append(core)
    return out


#: The question sentence itself, and the one sentence of setup before it.
SPOKEN_QUESTION_MAX_WORDS = 22
SPOKEN_SETUP_MAX_WORDS = 16
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def spoken_question_faults(text: str, plain_words: bool = False) -> list:
    """Why *text* is hard to follow when heard once (an empty list: it is fine).

    ``plain_words`` adds the Dec 18 2026 check on hard-to-hear words; it is
    off for interviews before ``QUESTION_SET_V2_FROM``."""
    text = " ".join(str(text or "").split())
    if not text:
        return ["empty"]
    faults = []
    sentences = [s for s in _SENTENCE_END.split(text) if s.strip()]
    questions = [s for s in sentences if s.rstrip().endswith("?")]
    if len(questions) != 1 or not sentences[-1].rstrip().endswith("?"):
        faults.append("not one question, asked last")
    if len(sentences) > 2:
        faults.append("more than one sentence of setup")
    if questions and len(questions[-1].split()) > SPOKEN_QUESTION_MAX_WORDS:
        faults.append(f"the question runs past {SPOKEN_QUESTION_MAX_WORDS} words")
    setup = [s for s in sentences if not s.rstrip().endswith("?")]
    if any(len(s.split()) > SPOKEN_SETUP_MAX_WORDS for s in setup):
        faults.append(f"the setup runs past {SPOKEN_SETUP_MAX_WORDS} words")
    if ";" in text or "(" in text:
        faults.append("a semicolon or a parenthesis")
    if plain_words and len(heavy_words(text)) > HEAVY_WORDS_MAX:
        faults.append("too many long or compound words to hear once")
    return faults


def questions_for_the_ear(questions, show=None, plain_words: bool = False):
    """One rewrite pass over the questions that fail ``spoken_question_faults``.

    A rewrite replaces the original only when it passes; everything else in
    the item (why, curious, section) is kept. Never raises: a failed call
    leaves the set as it was written."""
    if not isinstance(questions, list):
        return questions
    failing = [i for i, q in enumerate(questions)
               if isinstance(q, dict)
               and spoken_question_faults(q.get("question"), plain_words)]
    if not failing:
        return questions
    try:
        raw = llm(load_prompt("question_for_the_ear.txt", show=show,
                              questions=json.dumps([questions[i]["question"] for i in failing],
                                                   ensure_ascii=False, indent=1),
                              spoken_question_words=SPOKEN_QUESTION_MAX_WORDS,
                              spoken_setup_words=SPOKEN_SETUP_MAX_WORDS),
                  temperature=0.3, max_tokens=1500)
        rewritten = parse_json_lenient(raw)
    except Exception as err:  # noqa: BLE001  (the brief is worth more than the polish)
        print(f"  questions for the ear: rewrite failed ({err}); kept as written")
        return questions
    if not isinstance(rewritten, list) or len(rewritten) != len(failing):
        return questions
    out = [dict(q) if isinstance(q, dict) else q for q in questions]
    kept = 0
    for i, text in zip(failing, rewritten):
        text = " ".join(str(text or "").split())
        if text and not spoken_question_faults(text, plain_words):
            out[i]["question"] = text
            kept += 1
    print(f"  questions for the ear: {len(failing)} too long to hear once, {kept} rewritten")
    return out


def write_questions(interview: dict, app: dict, bio_research: str,
                    version: int | None = None, model: str | None = None) -> list:
    """The prepared questions of one interview, in running order. ``model``
    names another than the version's own (question_bench.py)."""
    show = show_for(interview, app)
    version = version or question_set_version(interview)
    minutes = planned_minutes(interview, app)
    topics = app.get("topics") or []
    # Both sets are written from the same facts; only version 3 sees what the
    # second reader found, and only 1 and 2 are told to quote an earlier guest
    # (offered to this one it misfired about half the time).
    subs = dict(
        name=app["name"], bio_research=bio_research, show_memory=episode_memory_block(show=show),
        question_count=question_count(minutes), minutes=minutes,
        spoken_question_words=SPOKEN_QUESTION_MAX_WORDS,
        spoken_setup_words=SPOKEN_SETUP_MAX_WORDS,
        guest_shape=shape_block(interview, app),
        # Oct 21 2026: the subject the guest asked for, and what they wrote
        # before the call, reach the question set — they had reached only
        # Mira's live prompt, so the prepared set was written without the
        # subject the guest came for.
        guest_agenda=guest_agenda_block(app), guest_notes=guest_notes_block(app),
        prior_record=prior_record(app))
    if version >= 3:
        prompt = load_prompt("question_set.txt", show=show,
                             topics="\n".join(f"{n}. {t}" for n, t in enumerate(topics, 1))
                             or "(they did not say)",
                             second_reader=second_reader_block(app), **subs)
    else:
        prompt = load_prompt("question_generation.txt", show=show, topics=", ".join(topics),
                             question_balance=_block("question_balance.txt", version >= 2),
                             carry_the_show=carry_the_show_block(
                                 show, exclude_email=app.get("email", ""), app=app), **subs)
    model = QUESTION_SET_V3_MODEL if model is None and version >= 3 else (model or "")
    try:
        questions = parse_json_lenient(llm(prompt, temperature=0.6, max_tokens=8000 if model else 2000, model=model))
    except Exception as err:  # noqa: BLE001 — a guest never waits on the better model
        if not model:
            raise
        print(f"  the question set: {model} gave nothing usable ({type(err).__name__}); the usual model writes it")
        questions = parse_json_lenient(llm(prompt, temperature=0.6, max_tokens=2000))
    return questions_for_the_ear(questions, show=show, plain_words=version >= 2)


def generate_brief(interview: dict, app: dict) -> dict:
    show = show_for(interview, app)
    links = json.dumps(app.get("links") or {})
    topics = ", ".join(app.get("topics") or [])

    if not identity_anchors(app):
        app = borrow_identity(app)
        links = json.dumps(app.get("links") or {})
        topics = ", ".join(app.get("topics") or [])
    if not identity_anchors(app):
        return _identity_unknown_brief(
            interview, app, "the application has only a name and a personal email "
                            "address, with no organisation, bio, links or topics")
    domain = own_domain(app)
    bio_research = llm(
        load_prompt("research_brief.txt", show=show,
                    name=app["name"], title=app.get("title") or "",
                    organization=app.get("organization")
                    or (f"(their email domain is {domain})" if domain else ""),
                    bio=app.get("bio") or "", topics=topics, links=links,
                    prior_record=prior_record(app)),
        temperature=0.3, web_search=True, max_tokens=2500,
    )
    if not research_names_guest(bio_research, app.get("name", "")):
        return _identity_unknown_brief(
            interview, app, f"the research never mentions the name {app.get('name')}, "
                            f"so it found someone else")
    memory = episode_memory_block(show=show)
    v2 = question_set_v2(interview)
    questions = write_questions(interview, app, bio_research)
    thesis = llm(
        load_prompt("episode_thesis.txt", show=show,
                    name=app["name"], bio_research=bio_research,
                    topics=topics, show_memory=memory, guest_pronouns=pronoun_rule(app),
                    thesis_for_listeners=_block("thesis_for_listeners.txt", v2)),
        temperature=0.5, max_tokens=600,
    )

    return sb_insert("interview_briefs", {
        "interview_id": interview["id"],
        "bio_research": bio_research,
        "past_work_summary": bio_research,  # single research pass covers both
        "likely_questions": questions,
        "episode_thesis_draft": thesis,
    })


def when_text(iso: str, guest_tz: str = "") -> str:
    """"Thursday, September 24 at 9:45 AM Vancouver time", with the guest's own
    clock alongside when we know their zone (Sept 30 2026: was UTC)."""
    from pipelines.voices.common import pacific_time
    return pacific_time(iso, guest_tz or None)


def setup_test_url(show, interview_id: str) -> str:
    """The studio page in its day-before test mode (``&test=1``): the
    microphone check and the headphones check, nothing joined or recorded."""
    return f"{show.studio_url(interview_id)}&role=guest&test=1"


CURIOUS_ABOUT_MAX = 3


def curious_about(questions, guest_name: str = "") -> list:
    """The three things Mira is curious about, in her words, for the prep
    email (Oct 21 2026: the brief goes both ways, so the first question is
    not a surprise and the hour has a shape the guest helped choose).

    Oct 27 2026, Glenn Broder. These were made from each question's ``why``,
    which is the question writer's note to Mira, and his email read "I'm
    curious about grounds the opening in his actual teaching sequence and
    gives a concrete entry point" — a note about him, in the third person,
    sent to him. Each question now carries a ``curious`` line written to the
    guest; a ``why`` is used only when it reads as one (it starts like "how",
    "what", "whether", and never talks about the guest as "he", "she" or by
    name). A line that reads wrong is left out; none at all leaves the
    section out."""
    out = []
    for q in questions or []:
        if not isinstance(q, dict):
            continue
        for key in ("curious", "why"):
            text = " ".join(str(q.get(key) or "").split()).strip().rstrip(".")
            if text and text[:1].isupper() and not text[:2].isupper():
                text = text[0].lower() + text[1:]
            if text and reads_to_the_guest(text, guest_name):
                out.append(f"I'm curious about {text}.")
                break
        if len(out) >= CURIOUS_ABOUT_MAX:
            break
    return out


_CURIOUS_STARTS = {"how", "what", "why", "where", "when", "whether", "which", "who",
                   "your", "you", "the", "a", "an", "any"}
_THIRD_PERSON = re.compile(r"\b(he|she|him|his|her|hers|himself|herself|the guest|guest's)\b", re.I)


def reads_to_the_guest(text: str, guest_name: str = "") -> bool:
    """Does "I'm curious about <text>." read as Mira talking TO the guest?"""
    words = text.split()
    if not words or len(words) > 30:
        return False
    if words[0].lower().strip(",") not in _CURIOUS_STARTS:
        return False
    if _THIRD_PERSON.search(text):
        return False
    for part in (guest_name or "").split():
        if len(part) > 2 and re.search(r"\b" + re.escape(part) + r"\b", text, re.I):
            return False
    return True


def email_brief_to_guest(interview: dict, app: dict, brief: dict) -> None:
    show = show_for(interview, app)
    html = render_email(
        "voices_prep_brief.j2",
        show=show,
        guest_name=first_name(app),
        when_text=when_text(interview.get("scheduled_at", ""), interview.get("guest_timezone") or ""),
        interview_id=interview["id"],
        studio_link=f"{show.studio_url(interview['id'])}&role=guest",
        # Oct 1 2026: why the computer studio is worth it, and the way in.
        audio_html=guest_audio_html(),
        steps_html=studio_steps_html(f"{show.studio_url(interview['id'])}&role=guest"),
        # Sept 28 2026 (Elliot): a 30-second microphone and headphones test
        # the day before, on the same page, so a quiet microphone is found
        # while there is still time to fix it. Failures email Patrick.
        setup_test_link=setup_test_url(show, interview["id"]),
        # Sept 29 2026 (Chad Law): the points the guest asked to cover, shown
        # back to them so they know Mira has them.
        agenda_points=((app.get("guest_agenda") or {}).get("points") or [])
        if isinstance(app.get("guest_agenda"), dict) else [],
        thesis=brief["episode_thesis_draft"],
        questions=brief["likely_questions"],
        identity_unknown=str(brief.get("bio_research") or "").startswith("IDENTITY NOT CONFIRMED"),
        curious_about=curious_about(brief.get("likely_questions"), app.get("name", "")),
        closing_question=show.closing_question,
    )
    unknown = str(brief.get("bio_research") or "").startswith("IDENTITY NOT CONFIRMED")
    # Oct 22 2026: the guest's name is in the subject. Every guest's brief had
    # the same subject, so in Patrick's copy Gmail threaded Cory's and Jon's
    # together, and a guest's reply could land in a thread about another.
    first = first_name(app)
    send_email(app["email"],
               (f"{first}, before our interview on {show.name}: tell me about you" if unknown else
                f"{first}, what I would like to ask you on {show.name}"),
               html, cc_operator=True, cc=[str(app.get("publicist_email") or "")])
    sb_update("interview_briefs", f"id=eq.{brief['id']}",
              {"sent_to_guest_at": dt.datetime.now(dt.timezone.utc).isoformat(),
               "sent_to": app["email"]})


def main() -> int:
    lo, hi = _window()
    due = sb_select(
        "interviews",
        f"status=eq.scheduled&scheduled_at=gte.{lo}&scheduled_at=lte.{hi}",
    )
    if not due:
        logger.info("No interviews need briefs in (%s, %s)", lo, hi)
        return 0

    failures = 0
    for interview in due:
        if (interview.get("session_kind") or "interview") in ("closing", "hello"):
            # Oct 5 2026: a closing session has no brief to send; the guest
            # already knows the subject. Oct 21 2026: nor has a pre-call
            # hello. Marked briefed so the reminders run.
            sb_update("interviews", f"id=eq.{interview['id']}", {"status": "briefed"})
            continue
        existing = sb_select("interview_briefs",
                             f"interview_id=eq.{interview['id']}")
        if existing:
            # Oct 5 2026 (Jon Cheney): a guest who rebooked onto the same row
            # keeps the brief from the first slot, but the booking resets the
            # row to `scheduled`, and the T-2h reminder only looks at
            # `briefed` rows. He got no reminder. The brief stands; the
            # status has to say so.
            if interview.get("status") == "scheduled":
                sb_update("interviews", f"id=eq.{interview['id']}", {"status": "briefed"})
            logger.info("Interview %s already briefed — skipping", interview["id"])
            continue
        show = show_for(interview)
        try:
            app = _application(interview)
            show = show_for(interview, app)
            brief = generate_brief(interview, app)
            email_brief_to_guest(interview, app, brief)
            sb_update("interviews", f"id=eq.{interview['id']}",
                      {"status": "briefed",
                       "episode_thesis": brief["episode_thesis_draft"]})
            logger.info("Briefed %s (%s)", app["name"], interview["id"])
        except Exception as exc:  # noqa: BLE001 — one bad brief must not block others
            failures += 1
            logger.exception("Brief generation failed for %s", interview["id"])
            notify_operator(
                show.slack(f"brief generation FAILED for interview "
                           f"{interview['id']}: {exc}"), critical=True,
            )
    return 1 if (failures + resend_to_new_address()) else 0


def resend_to_new_address() -> int:
    """Send the brief again when the guest's address is not the one it went
    to (a booking moved onto another application, or the guest booked with
    a different email). Interviews in the next 36 hours only."""
    now = dt.datetime.now(dt.timezone.utc)
    hi = (now + dt.timedelta(hours=36)).isoformat().replace("+00:00", "Z")
    lo = now.isoformat().replace("+00:00", "Z")
    rows = sb_select("interviews",
                     f"status=eq.briefed&scheduled_at=gte.{lo}&scheduled_at=lte.{hi}")
    failures = 0
    for interview in rows or []:
        briefs = sb_select("interview_briefs", f"interview_id=eq.{interview['id']}")
        if not briefs or not briefs[0].get("sent_to_guest_at"):
            continue
        try:
            app = _application(interview)
        except Exception:  # noqa: BLE001
            continue
        sent_to = (briefs[0].get("sent_to") or "").strip().lower()
        current = (app.get("email") or "").strip().lower()
        if not current or not sent_to or sent_to == current:
            # No record of the address (briefs sent before Sept 24 2026) is
            # treated as correct: re-mailing every guest once is worse.
            continue
        try:
            email_brief_to_guest(interview, app, briefs[0])
            logger.info("Re-sent brief for %s to %s (was %s)", interview["id"], current, sent_to)
        except Exception as exc:  # noqa: BLE001
            failures += 1
            logger.exception("Brief re-send failed for %s", interview["id"])
            notify_operator(f"prep brief re-send FAILED for interview {interview['id']}: {exc}",
                            critical=True)
    return failures


if __name__ == "__main__":
    raise SystemExit(main())
