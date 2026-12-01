"""Dec 1 2026: what the rehearsals of the day's main found.

* The video stage bound the narrative-memory tracker to ``tracker`` and so
  replaced the run's cost tracker on every memory show: the story-shot
  briefs and the fact-card labels logged "LLM usage accounting failed ...
  'services'" and their model calls were recorded nowhere.
* The video rehearsal handed ``_run_video_stage`` a summaries file that
  did not exist, so its video-podcast step failed in every rehearsal.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_youtube_stage_never_rebinds_the_cost_tracker():
    import run_show
    src = inspect.getsource(run_show._publish_youtube)
    assert not re.search(r"^\s+tracker\s*=(?!=)\s*(?!tracker\b)\S", src, re.M), \
        "the cost tracker is a parameter; bind the memory tracker to another name"


def test_the_video_rehearsal_gives_the_stage_a_real_summaries_copy():
    src = (ROOT / "scripts" / "rehearse_video.py").read_text(encoding="utf-8")
    assert "shutil.copyfile(real_summaries, scratch_summaries)" in src
    assert "summaries_json=scratch_summaries" in src
