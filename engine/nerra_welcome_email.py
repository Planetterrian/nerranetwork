"""The Nerra Daily welcome email (Nov 6 2026).

Until now a new subscriber heard nothing until the next 7:00 AM Eastern
edition, which for a footer signup at 8 AM was a day of silence and then an
email they might not recognise. Buttondown had no welcome email on this
account (operator check, Nov 6 2026).

This module only COMPOSES the email: subject, preheader and a body in the
same branding wrapper as Nerra Daily, every site link through
:func:`engine.funnel.newsletter_link` (show ``nerra_daily``, episode 0,
variant ``welcome``). Where it is sent from is the operator's decision
(a Buttondown automation on subscriber confirmation, or the account Worker).
Since Dec 1 2026 :func:`write_worker_module` renders it into
``workers/gallery/src/welcome-email.generated.ts`` for the gallery Worker,
which sends it once to a brand-new subscriber only while its
``WELCOME_EMAIL`` variable is ``on`` (off until Patrick deploys and turns
it on; ``tests/test_welcome_email_worker_2026_12_01.py`` fails when the
committed module drifts from this composer). Deterministic; no model call; no template condition,
so the copy reads the same in Buttondown's automation editor and in the
archive.

The voice is Patrick's: "Hi There," for a reader whose name we do not
have, plain prose, no em dashes, signed "Sincerely," / "Patrick".
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import List

from engine.nerra_daily_email import EMAIL_SLUG, SITE

#: The campaign variant every welcome-email link carries.
WELCOME_VARIANT = "welcome"

WELCOME_SUBJECT = "Welcome to Nerra Daily"
WELCOME_PREHEADER = ("Your first edition arrives at 7 AM Eastern. "
                     "Here is how to make it yours.")

_P = ('<p style="margin:0 0 14px;font-size:16px;line-height:1.6;'
      'color:#1f2937;">')
_LINK = "color:#2563eb;text-decoration:underline;"
_STEP = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
         'border="0" class="card" style="background:#f8fafc;border-radius:10px;'
         'margin:0 0 12px;"><tr><td class="card" style="padding:14px 16px;'
         'border:1px solid #eef0f3;border-left:4px solid #6B47FF;border-radius:10px;">')


@dataclass
class Welcome:
    subject: str
    preheader: str
    body: str
    links: List[str]


def _esc(text: str) -> str:
    return html.escape(text or "", quote=True)


def _link(path: str) -> str:
    from engine.funnel import newsletter_link
    return newsletter_link(f"{SITE}/{path}", EMAIL_SLUG, 0, variant=WELCOME_VARIANT)


def _a(href: str, text: str, *, bold: bool = False) -> str:
    weight = "font-weight:600;" if bold else ""
    return f'<a href="{_esc(href)}" style="{_LINK}{weight}">{_esc(text)}</a>'


def _step(title: str, text_html: str) -> str:
    return (_STEP + '<p style="margin:0 0 4px;font-size:16px;font-weight:700;'
            f'color:#0f172a;">{_esc(title)}</p>'
            '<p style="margin:0;font-size:15px;line-height:1.55;color:#334155;">'
            f"{text_html}</p></td></tr></table>")


def compose_welcome() -> Welcome:
    """The welcome email, ready for Buttondown (one raw-HTML block per line,
    like :func:`engine.nerra_daily_email.compose`)."""
    from engine.brand import NETWORK_TAGLINE
    from engine.newsletter_template import wrap_with_branding

    choose = _link("account.html#customize")
    sunday = _link("account.html#email")
    listen = _link("nerra-daily.html")
    claims = _link("claims.html")
    disclosure = _link("ai-disclosure.html")
    personal = _link("join.html")
    edition = _link("account.html")

    lines = [
        _P + "Hi There,</p>",
        _P + "Thank you for subscribing to Nerra Daily. Every morning at 7 AM Eastern "
        "you will get one email with the shows you follow: the lead story from each, "
        "a sentence or two on it, and a link to listen, read or watch. "
        f"{_esc(NETWORK_TAGLINE)}</p>",
        _P + "Three things are worth a minute today.</p>",
        _step("1. Choose your shows",
              "Pick the shows you want and the email carries those first. Sign in on "
              + _a(choose, "My Nerra") + " with this email address; there is no password."),
        _step("2. Choose how often",
              "Every morning, or one Sunday edition with the week in review. You can "
              "switch on " + _a(sunday, "My Nerra") + " at any time."),
        _step("3. Keep it out of Promotions",
              "Add this address to your contacts, or move this email to your main inbox, "
              "so tomorrow's edition lands where you will see it."),
        _P + "If you would rather listen, " + _a(listen, "Nerra Daily is also a podcast", bold=True)
        + ": the whole morning across the network in one episode, in any podcast app.</p>",
        _P + "A word on how this is made. The shows are written and voiced with AI, every "
        "story links to its source, and every claim is checked against that source in "
        "the open: " + _a(claims, "the claims record") + " shows what was verified and what "
        "was not, and " + _a(disclosure, "the AI disclosure") + " explains the rest.</p>",
        _P + "There is an episode of your own too. Every Sunday Mira, our AI host, makes a "
        "short one from the shows you choose. It is free, and you can add it to your podcast "
        "app from " + _a(edition, "My Nerra") + ". " + _a(personal, "Nerra Personal")
        + " makes one every morning. No need to decide now.</p>",
        _P + "Reply to this email and tell me what you would like more of. I read every reply.</p>",
        _P + "Sincerely,</p>",
        _P + "Patrick</p>",
    ]
    body = "\n".join(lines)
    from engine.nerra_daily_email import masthead_html
    # Dec 1 2026: the same navy masthead as the morning edition, so the
    # first email looks like the ones that follow it.
    masthead = masthead_html(None, kicker="Welcome",
                             subline="One email each morning at 7 AM Eastern, "
                                     "with the shows you choose")
    wrapped = wrap_with_branding(
        EMAIL_SLUG,
        body,
        preheader=WELCOME_PREHEADER,
        show_reply_share=False,
        hero="custom",
        masthead_html=masthead,
    )
    links = [choose, sunday, listen, claims, disclosure, personal, edition]
    return Welcome(subject=WELCOME_SUBJECT, preheader=WELCOME_PREHEADER,
                   body=wrapped, links=links)


#: Where the gallery Worker reads the welcome email from (generated, committed).
WORKER_MODULE = "workers/gallery/src/welcome-email.generated.ts"

#: The last paragraph of the Worker's copy: the welcome goes out through
#: Resend, not Buttondown, so it carries no Buttondown footer; this line is
#: the reader's way out until the first edition (which has one) arrives.
WORKER_FOOTER = ("Did not sign up, or changed your mind? You can change or stop "
                 "the email on My Nerra, and every edition has an unsubscribe link.")


def plain_text(body_html: str) -> str:
    """A plain-text alternative of *body_html*'s paragraphs: tags dropped,
    each link written as ``text (url)``, the style block and the
    preheader left out. Deterministic."""
    import re
    text = re.sub(r"<(style|title)\b.*?</\1>", "", body_html, flags=re.S | re.I)
    # The preheader is a hidden block: the inbox shows it, a reader does not.
    text = re.sub(r'<(div|span)\b[^>]*display:\s*none[^>]*>.*?</\1>', "", text,
                  flags=re.S | re.I)
    text = re.sub(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>',
                  lambda m: f"{re.sub(r'<[^>]+>', '', m.group(2))} ({html.unescape(m.group(1))})",
                  text, flags=re.S)
    text = re.sub(r"</(p|tr|td|h[1-6]|div)>", "\n\n", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    lines = [ln.strip() for ln in text.splitlines()]
    out: List[str] = []
    for ln in lines:
        if not ln and (not out or not out[-1]):
            continue
        out.append(ln)
    return "\n".join(out).strip() + "\n"


def worker_email() -> Welcome:
    """The welcome as the Worker sends it: a whole HTML document (Resend
    sends what it is given, with no wrapper) and the manage-or-stop line."""
    w = compose_welcome()
    manage = _link("account.html#email")
    footer = ('<p style="margin:18px 0 0;font-size:13px;line-height:1.5;color:#64748b;'
              'font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;">'
              + _esc(WORKER_FOOTER).replace("My Nerra", _a(manage, "My Nerra")) + "</p>")
    doc = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
           '<meta name="viewport" content="width=device-width,initial-scale=1">'
           f"<title>{_esc(w.subject)}</title></head>"
           '<body style="margin:0;padding:12px;background:#ffffff;">'
           + w.body + footer + "</body></html>")
    return Welcome(subject=w.subject, preheader=w.preheader, body=doc,
                   links=w.links + [manage])


def worker_module_source() -> str:
    """The TypeScript module the gallery Worker imports. JSON string
    literals are valid TypeScript, so the content is escaped by
    :func:`json.dumps` and never by hand."""
    import json
    w = worker_email()
    return (
        "// GENERATED by engine/nerra_welcome_email.py (write_worker_module).\n"
        "// Do not edit by hand: change the composer and run\n"
        "//   python -m engine.nerra_welcome_email --worker\n"
        "// tests/test_welcome_email_worker_2026_12_01.py fails on drift.\n\n"
        f"export const WELCOME_SUBJECT = {json.dumps(w.subject)};\n\n"
        f"export const WELCOME_HTML = {json.dumps(w.body)};\n\n"
        f"export const WELCOME_TEXT = {json.dumps(plain_text(w.body))};\n"
    )


def write_worker_module(root=None) -> str:
    from pathlib import Path
    base = Path(root) if root else Path(__file__).resolve().parent.parent
    out = base / WORKER_MODULE
    out.write_text(worker_module_source(), encoding="utf-8")
    return str(out)


def main(argv=None) -> int:
    """``python -m engine.nerra_welcome_email OUT.html`` writes the email for
    review (and for pasting into a Buttondown automation)."""
    import argparse
    from pathlib import Path

    ap = argparse.ArgumentParser(description="Write the Nerra Daily welcome email")
    ap.add_argument("out", nargs="?", help="output .html path")
    ap.add_argument("--worker", action="store_true",
                    help=f"regenerate {WORKER_MODULE} for the gallery Worker")
    args = ap.parse_args(argv)
    if args.worker:
        print(f"wrote {write_worker_module()}")
        if not args.out:
            return 0
    if not args.out:
        ap.error("an output path or --worker is required")
    w = compose_welcome()
    Path(args.out).write_text(w.body, encoding="utf-8")
    print(f"subject: {w.subject}\npreheader: {w.preheader}\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
