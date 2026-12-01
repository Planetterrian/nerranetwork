"""The Nerra Daily welcome series, emails two to five (Dec 1 2026).

:mod:`engine.nerra_welcome_email` composes the first email, the one a new
subscriber gets at once. Nothing followed it: a subscriber who never opened
a podcast app heard about Nerra Personal, the network's one paid product,
only from one line at the foot of each daily email. With two paying members
and a list about to grow (the Nerra Daily ask on every surface, Dec 1 2026),
the step from "reads the email" to "pays for Personal" had no path of its
own. These four emails are that path, in the order a listener needs it:

====  ==========================  =========================================
Day   Email                       Its one job
====  ==========================  =========================================
2     Start with one show         a first listen (a podcast habit comes
                                  before paying for a podcast product)
4     The whole morning in one    the Nerra Daily podcast, then the idea of
      episode                     one's own edition, with the sample
7     Your shows, your order      the offer: what Personal is, the price,
                                  the trial, cancelling, the sample
12    One question                a reply, and one last plain mention
====  ==========================  =========================================

Rules, the same as the first email's:

* **Compose only.** Nothing here sends. Where the series runs (a Buttondown
  automation on subscriber confirmation, one step per email, with the delays
  above) is the operator's decision; ``docs/nerra_welcome_series.md`` has
  the steps. No email goes to a subscriber from this module.
* **Every site link is measured**: :func:`engine.funnel.newsletter_link`,
  show ``nerra_daily``, episode 0, variant ``welcome_d<day>``, so a click
  and (through the checkout touch, Dec 1 2026) a membership are credited to
  the email that earned them, and ``parse_campaign_id`` reads them back.
* **A paying member is never pitched.** Every mention of Personal is inside
  ``tag_in(PAID_TAG) ... {% else %} ... {% endif %}``, the condition the daily
  email's Personal card uses; the archive copy (no subscriber) reads as the
  non-member version.
* **Patrick's voice**: "Hi There," (we do not have a name), plain prose, no
  em dashes, no exclamation marks, signed "Sincerely," / "Patrick".
* **Nothing promised that the product does not do.** The features named are
  the ones join.html lists; the price is
  :data:`engine.nerra_daily_email.PERSONAL_PRICE`; the trial line appears only
  when ``trial_days`` is set, like every other surface.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from typing import List, Sequence, Tuple

from engine.nerra_daily_email import (
    EMAIL_SLUG,
    ENDIF,
    PAID_TAG,
    PERSONAL_PRICE,
    SITE,
    tag_in,
)

#: The days after signup each email goes out (the first email is day 0).
SEQUENCE_DAYS: Tuple[int, ...] = (2, 4, 7, 12)

_P = ('<p style="margin:0 0 14px;font-size:16px;line-height:1.6;'
      'color:#1f2937;">')
_LINK = "color:#2563eb;text-decoration:underline;"
_CARD = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
         'border="0" class="card" style="background:#f8fafc;border-radius:10px;'
         'margin:0 0 12px;"><tr><td class="card" style="padding:14px 16px;'
         'border:1px solid #eef0f3;border-left:4px solid {color};border-radius:10px;">')
_BUTTON = ('<p style="margin:6px 0 18px;"><a href="{href}" style="display:inline-block;'
           'padding:12px 22px;border-radius:999px;background:#2563eb;color:#ffffff;'
           'font-weight:700;font-size:16px;text-decoration:none;">{text}</a></p>')

#: The shows the day-2 email offers as a first listen: the network's most
#: listened shows and one story show, each with its own page. Slug, page,
#: name, brand colour, one sentence on what it is.
STARTER_SHOWS: Tuple[Tuple[str, str, str, str, str], ...] = (
    ("spacex", "spacex.html", "SpaceX Daily", "#1A5CFF",
     "SpaceX as a public company: launches, Starlink, Starship and the market, every day."),
    ("tesla", "tesla.html", "Tesla Shorts Time", "#E31937",
     "Every Tesla story that matters, every day, each with its source."),
    ("models_agents", "models-agents.html", "Models & Agents", "#7C3AED",
     "What changed in AI models and agents today, and what it means in practice."),
    ("unintended_consequences", "unintended-consequences.html",
     "Unintended Consequences", "#B45309",
     "Good intentions, surprising results: one true story a day."),
)


@dataclass
class SequenceEmail:
    """One email of the series, ready for a Buttondown automation step."""

    day: int
    subject: str
    preheader: str
    body: str
    links: List[str] = field(default_factory=list)

    @property
    def variant(self) -> str:
        return variant_for(self.day)


def variant_for(day: int) -> str:
    """The campaign variant of every link in the day-*day* email."""
    return f"welcome_d{int(day)}"


def _esc(text: str) -> str:
    return html.escape(text or "", quote=True)


class _Links:
    """Builds the email's links and remembers them for the tests."""

    def __init__(self, day: int):
        self.day = day
        self.all: List[str] = []

    def __call__(self, path: str, *, placement: str = "body") -> str:
        from engine.funnel import newsletter_link
        url = newsletter_link(f"{SITE}/{path}", EMAIL_SLUG, 0,
                              variant=variant_for(self.day), placement=placement)
        self.all.append(url)
        return url


def _a(href: str, text: str, *, bold: bool = False) -> str:
    weight = "font-weight:600;" if bold else ""
    return f'<a href="{_esc(href)}" style="{_LINK}{weight}">{_esc(text)}</a>'


def _button(href: str, text: str) -> str:
    return _BUTTON.format(href=_esc(href), text=_esc(text))


def _card(color: str, title: str, text_html: str) -> str:
    return (_CARD.format(color=color) + '<p style="margin:0 0 4px;font-size:16px;'
            f'font-weight:700;color:#0f172a;">{title}</p>'
            '<p style="margin:0;font-size:15px;line-height:1.55;color:#334155;">'
            f"{text_html}</p></td></tr></table>")


def _member_or(member_html: str, other_html: str) -> str:
    """A paying member reads *member_html*; everyone else (and the archive)
    reads *other_html*. The daily email's Personal card uses the same tag."""
    return "<div>" + tag_in(PAID_TAG) + member_html + "{% else %}" + other_html + ENDIF + "</div>"


def _trial_sentence(trial_days: int) -> str:
    if trial_days > 0:
        return (f"The first {trial_days} days are free, then it is {PERSONAL_PRICE} "
                "a month, and you can cancel in one click.")
    return f"It is {PERSONAL_PRICE} a month, and you can cancel in one click."


def _sign_off() -> List[str]:
    return [_P + "Sincerely,</p>", _P + "Patrick</p>"]


def _wrap(day: int, body_lines: Sequence[str], preheader: str, pill: str) -> str:
    from engine.newsletter_template import wrap_with_branding
    return wrap_with_branding(
        EMAIL_SLUG,
        "\n".join(body_lines),
        preheader=preheader,
        show_reply_share=False,
        hero="compact",
        masthead_lead_html=('<p style="margin:6px 0 2px;font-size:13px;line-height:1.5;'
                            'color:#ffffff;">One email each morning at 7 AM Eastern, '
                            'with the shows you choose</p>'),
        pill_text=pill,
    )


# ---------------------------------------------------------------------------
# The four emails
# ---------------------------------------------------------------------------

def _day2() -> SequenceEmail:
    link = _Links(2)
    subject = "Start with one show"
    preheader = "Ten minutes, any podcast app, and you will know if Nerra is for you."
    cards = [
        _card(color, _a(link(page), name, bold=True), _esc(blurb))
        for _slug, page, name, color, blurb in STARTER_SHOWS
    ]
    lines = [
        _P + "Hi There,</p>",
        _P + "The email tells you what happened. The shows are where the network really "
        "lives, and most of them are about ten minutes long. If you try one this week, "
        "start with whichever of these is closest to what you already follow.</p>",
        *cards,
        _P + "Every show page plays the newest episode right there, and has the buttons "
        "for Apple Podcasts, Spotify and the rest if you would rather follow it in your "
        "app. If none of these four is yours, " + _a(link("explore.html"), "every show is here")
        + ".</p>",
        _P + "Tomorrow's email will carry whichever shows you pick on "
        + _a(link("account.html#customize"), "My Nerra") + ".</p>",
        *_sign_off(),
    ]
    return SequenceEmail(2, subject, preheader, _wrap(2, lines, preheader, "Welcome"),
                         link.all)


def _day4(trial_days: int) -> SequenceEmail:
    link = _Links(4)
    subject = "The whole morning in one episode"
    preheader = "Nerra Daily is also a podcast. And it can be made just for you."
    personal = link("join.html", placement="body")
    sample = link("join.html#sample", placement="body")
    pitch = (
        _P + "If you follow two or three of our shows and not the rest, there is a "
        "version of this made only for you. " + _a(personal, "Nerra Personal", bold=True)
        + " takes just your shows, puts them in your order, and adds a short brief "
        "for your city at the top, as one private episode in your podcast app each "
        "morning. Mira, our AI host, greets you by name. "
        + _a(sample, "Here is a five-minute sample") + " of one made for a listener in "
        "Vancouver.</p>"
    )
    member = (_P + "You already have your own edition, so this one is only for the "
              "days you want everything. Your lineup is on "
              + _a(link("account.html"), "My Nerra") + ".</p>")
    lines = [
        _P + "Hi There,</p>",
        _P + "A lot of people read this email and then never press play, which is fine. "
        "But if you have a commute, a walk or a coffee in the morning, "
        + _a(link("nerra-daily.html"), "the Nerra Daily podcast", bold=True)
        + " is the same morning as one episode: the English shows, one after another, "
        "with Mira, our AI host, handing over between them and chapters so you can skip "
        "what you do not want. It is free, in any podcast app.</p>",
        _member_or(member, pitch),
        *_sign_off(),
    ]
    return SequenceEmail(4, subject, preheader, _wrap(4, lines, preheader, "Welcome"),
                         link.all)


def _day7(trial_days: int) -> SequenceEmail:
    link = _Links(7)
    subject = "Your shows, your order, every morning"
    preheader = "What Nerra Personal is, what it costs, and how to stop if it is not for you."
    plans = link("join.html#plans", placement="cta")
    sample = link("join.html#sample")
    build = link("join.html#builder")
    pitch = "".join([
        _P + "A week ago you signed up for Nerra Daily. Today I want to tell you about the "
        "one thing the network sells, once, plainly, so you can decide.</p>",
        _P + "<strong>Nerra Personal</strong> is your own daily episode. You pick the shows "
        "and the order. Every morning, after the day's episodes publish, Mira joins them "
        "into one episode, greets you by name, and opens with your city: the weather, and "
        "a local story, an event and a transit note with the source named aloud. It arrives "
        "in Apple Podcasts, Overcast, Pocket Casts or any app that takes a private feed, "
        "with chapters for every show. You can give it a length, and it can leave out a "
        "story you already heard today.</p>",
        _P + "Nothing is summarised: you hear the full episodes. On a day with nothing "
        "verifiable for your city, Mira says so and moves on.</p>",
        _P + _esc(_trial_sentence(trial_days)) + " Your lineup stays saved if you stop.</p>",
        _button(plans, "See Nerra Personal"),
        _P + "Not sure yet? " + _a(sample, "Hear a five-minute sample") + ", or "
        + _a(build, "build your lineup") + " and see how long your morning would be "
        "before you decide anything.</p>",
        _P + "Because you get this email, you already have a free Nerra account. Sign in on "
        + _a(link("account.html#nn-membership"), "My Nerra") + " first and your plan "
        "joins the shows you already picked.</p>",
    ])
    member = (_P + "Thank you for being a Nerra Personal member. If there is a show you "
              "wish your edition carried, or something about it that does not work for "
              "you, reply to this email and tell me. Your lineup is on "
              + _a(link("account.html"), "My Nerra") + ".</p>")
    lines = [
        _P + "Hi There,</p>",
        _member_or(member, pitch),
        *_sign_off(),
    ]
    return SequenceEmail(7, subject, preheader, _wrap(7, lines, preheader, "Nerra Personal"),
                         link.all)


def _day12(trial_days: int) -> SequenceEmail:
    link = _Links(12)
    subject = "One question"
    preheader = "What would make Nerra worth a few minutes of your morning?"
    pitch = (_P + "And if you would like your shows as one episode of your own, "
             + _a(link("join.html#plans"), "Nerra Personal") + " is still there. "
             + _esc(_trial_sentence(trial_days)) + "</p>")
    support = (_P + "If you would rather simply help the network keep going, "
               + _a(link("support.html"), "you can chip in here") + ".</p>")
    lines = [
        _P + "Hi There,</p>",
        _P + "You have had Nerra Daily for about two weeks now. I would like to ask you "
        "one question, and I read every answer myself: what would make this more useful "
        "to you? A show we do not make, a story we missed, an email that is too long. "
        "Just reply to this email.</p>",
        _member_or("", pitch),
        support,
        _P + "This is the last of the welcome emails. From here it is just the morning "
        "edition, on the days and with the shows you choose on "
        + _a(link("account.html#email"), "My Nerra") + ".</p>",
        *_sign_off(),
    ]
    return SequenceEmail(12, subject, preheader, _wrap(12, lines, preheader, "Welcome"),
                         link.all)


def compose_sequence(*, trial_days: int = 0) -> List[SequenceEmail]:
    """Emails two to five of the welcome series, in send order."""
    return [_day2(), _day4(trial_days), _day7(trial_days), _day12(trial_days)]


def main(argv=None) -> int:
    """``python -m engine.nerra_welcome_sequence OUT_DIR [--trial-days N]``
    writes ``welcome_d<day>.html`` per email for review and for pasting into
    a Buttondown automation. Sends nothing."""
    import argparse
    import os
    from pathlib import Path

    ap = argparse.ArgumentParser(description="Write the Nerra Daily welcome series")
    ap.add_argument("out_dir", help="directory for the .html files")
    ap.add_argument("--trial-days", type=int,
                    default=int(os.environ.get("STRIPE_TRIAL_DAYS") or 0))
    args = ap.parse_args(argv)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for email in compose_sequence(trial_days=args.trial_days):
        path = out / f"{email.variant}.html"
        path.write_text(email.body, encoding="utf-8")
        print(f"day {email.day}: {email.subject!r} ({email.preheader}) -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
