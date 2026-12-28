"""The welcome email reaches the gallery Worker as a generated module
(Dec 1 2026), and the Worker sends it only when switched on.

The Worker cannot import Python, so ``engine.nerra_welcome_email`` writes
``workers/gallery/src/welcome-email.generated.ts``. A copy that drifts from
the composer would send old words, so this fails until the module is
regenerated (``python -m engine.nerra_welcome_email --worker``).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import engine.nerra_welcome_email as W  # noqa: E402

MODULE = ROOT / W.WORKER_MODULE
HANDLERS = (ROOT / "workers" / "gallery" / "src" / "handlers.ts").read_text(encoding="utf-8")


def test_the_committed_module_matches_the_composer():
    assert MODULE.read_text(encoding="utf-8") == W.worker_module_source()


def test_the_worker_copy_is_a_whole_document_with_a_way_out():
    w = W.worker_email()
    assert w.body.startswith("<!doctype html>")
    assert 'name="viewport"' in w.body
    assert "account.html" in w.body and "change or stop" in w.body
    assert all("utm_source=newsletter" in link for link in w.links)


def test_the_plain_text_has_no_markup_or_preheader():
    text = W.plain_text(W.worker_email().body)
    assert "<" not in text and "{" not in text
    assert W.WELCOME_PREHEADER not in text
    assert text.startswith("Welcome\n")
    assert "Sincerely,\n\nPatrick" in text


def test_the_voice_rules_hold():
    text = W.plain_text(W.worker_email().body)
    assert "Hi There," in text
    assert "—" not in text.split("Hi There,", 1)[1].split("Sincerely,", 1)[0]


def test_the_worker_sends_only_when_switched_on_and_only_once():
    assert 'trim() !== "on") return "off"' in HANDLERS
    assert "if (!kv) return \"no_kv\"" in HANDLERS
    # The once-only key is claimed before the send.
    body = HANDLERS[HANDLERS.index("export async function sendWelcomeEmail"):]
    assert body.index("kv.put(key") < body.index("deps.resend.sendEmail")
    # Only a brand-new subscriber, and never one who left the daily email off (Dec 28 2026).
    sub = HANDLERS[HANDLERS.index("export async function handleSubscribe"):]
    assert re.search(
        r"if \(result\.alreadySubscribed !== true && !rules\?\.onCreate\) \{\s*const welcome", sub)


def test_nothing_turns_it_on_in_the_repo():
    toml = (ROOT / "workers" / "gallery" / "wrangler.toml").read_text(encoding="utf-8")
    assert "WELCOME_EMAIL" not in toml
