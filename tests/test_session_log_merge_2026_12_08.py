"""Dec 8 2026: the Voices Worker never writes a stale grok_session_log back.

The interview-complete and leg-event webhooks read the whole log, awaited
other work, and PATCHed `{...log, their_keys}` back, erasing a take that
/voices/upload-done appended meanwhile (voices_append_take). They now merge
only their own keys inside the database (voices_merge_session_log).
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKER = (ROOT / "workers" / "voices" / "src" / "index.ts").read_text(encoding="utf-8")
MIGRATION = (ROOT / "supabase" / "migrations" / "20261208_voices_merge_session_log.sql").read_text(encoding="utf-8")


def test_only_the_two_fallbacks_write_the_whole_log():
    writes = re.findall(r"grok_session_log: \{", WORKER)
    assert len(writes) == 2, writes  # mergeSessionLog's and appendTake's fallbacks


def test_the_merge_is_in_the_database_and_never_touches_takes():
    assert "coalesce(r.grok_session_log, '{}'::jsonb) || p_patch" in MIGRATION
    assert "use voices_append_take for takes" in MIGRATION
    assert "grant execute on function public.voices_merge_session_log(uuid, jsonb) to service_role" in MIGRATION
    assert "from anon, authenticated" in MIGRATION


def test_the_worker_calls_the_rpc():
    assert '"rpc/voices_merge_session_log"' in WORKER
