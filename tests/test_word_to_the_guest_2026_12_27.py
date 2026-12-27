"""Dec 27 2026: the mail that brings a guest their episode owes them two facts.

Mira's thank-you note names the day it will arrive (``guest_thanks``), and the
Worker's gate-1 page starts the next mail with an apology once that day is
past. Two files count the same days, so they are read together here; the rest
of the behaviour is in
``workers/voices/test/word_to_the_guest_2026_12_27.test.ts``.
"""

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "pipelines" / "voices"))

import guest_thanks  # noqa: E402

WORKER = (REPO / "workers" / "voices" / "src" / "index.ts").read_text(encoding="utf-8")


def test_the_worker_counts_from_the_day_the_thank_you_names():
    stated = re.search(r"^export const EDIT_REACHES_YOU_DAYS = (\d+);$", WORKER, re.M)
    assert stated, "the Worker no longer says how many days Mira promised"
    assert int(stated.group(1)) == guest_thanks.EDIT_REACHES_YOU_DAYS
