"""Drift guards for scripts/retitle_youtube_videos.py.

Before the July 18 2026 title-bundle work, a Short's title was the raw
opening text of its clip: "it's July 1st, 2026. Let's dive into today's
Tesla news. Tesla plans to add 1000 #Shorts". Measured across every
tracked upload, 11% of Shorts published before that date carry a
fragment title against 1% after — the pipeline was fixed forward and
the back catalogue was left broken, still live and still indexed.

The two things that must not regress:

* ``videos.update`` REPLACES the part it is given. A snippet carrying
  only a title would blank the description, tags and category of a live
  video, so the writer reads the current snippet first and changes one
  field. Losing that read-modify-write would silently strip metadata
  from every video the job touches.
* The replacement title cannot come from the Short's own stored hook —
  for exactly these videos the hook IS the fragment. It comes from the
  episode's digest headlines, one per Short, so sibling clips do not all
  land on the same title.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.retitle_youtube_videos import (  # noqa: E402
    TITLE_FIX_DATE,
    looks_like_fragment,
    plan,
)


class TestFragmentDetection:
    def test_real_broken_titles_are_caught(self):
        for title in (
            "it's July 1st, 2026. Let's dive into today's Tesla news. "
            "Tesla plans to add 1000 #Shorts",
            "seeking $417 million | Tesla Shorts Time #Shorts",
            "to $53,107. The year-over-year drop of 2.1% is the smallest #Shorts",
            "And a quick market note, SPCX is at $131.11, up 3.2%. #Shorts",
            "larger, higher thrust engine. And a quick market note, #Shorts",
        ):
            assert looks_like_fragment(title), title

    def test_real_good_titles_are_left_alone(self):
        for title in (
            "Tesla Hires 1000 at German Gigafactory",
            "Tesla Japan Stockpile Points to Stronger Q3",
            "Tesla shares climb to $411.84 after a $32 gain | Tesla Shorts Time #Shorts",
            "Пуск Starship отменён после четырёх отказов Raptor #Shorts",
            "NASA Reveals First Lunar Outpost Details",
        ):
            assert not looks_like_fragment(title), title

    def test_empty_is_not_a_fragment(self):
        assert not looks_like_fragment("")
        assert not looks_like_fragment("   ")


class TestPlan:
    def test_only_pre_fix_videos_by_default(self):
        """Post-July-18 uploads already get an LLM title — touching them
        would undo the good work, not repair anything."""
        for proposal in plan(None, include_all=False):
            assert str(proposal.get("published") or "") < TITLE_FIX_DATE

    def test_every_proposal_improves_on_the_original(self):
        for p in plan(None, include_all=False):
            new = p.get("new_title")
            if not new:
                continue
            assert new.strip() != p["title"].strip()
            assert not looks_like_fragment(new), new

    def test_shorts_keep_their_suffix(self):
        for p in plan(None, include_all=False):
            if p.get("kind") == "short" and p.get("new_title"):
                assert p["new_title"].endswith("#Shorts")

    def test_sibling_shorts_do_not_collide(self):
        """Several Shorts come from one episode; giving them all the same
        headline would trade one problem for another."""
        by_ep = {}
        for p in plan(None, include_all=False):
            if not p.get("new_title"):
                continue
            key = (p.get("show_slug"), p.get("episode"))
            by_ep.setdefault(key, []).append(p["new_title"])
        for key, titles in by_ep.items():
            assert len(titles) == len(set(titles)), f"duplicate titles for {key}"

    def test_dry_run_is_the_default(self):
        src = (REPO_ROOT / "scripts" / "retitle_youtube_videos.py").read_text(
            encoding="utf-8")
        assert '"--apply", action="store_true"' in src
        assert "Dry run — pass --apply to write these titles." in src


class TestUpdaterPreservesMetadata:
    def test_reads_before_it_writes(self):
        """The failure this guards is silent and total: a title-only
        snippet blanks the description and tags of a live video."""
        src = (REPO_ROOT / "engine" / "youtube.py").read_text(encoding="utf-8")
        body = src[src.index("def update_video_title"):]
        body = body[:body.index("\ndef ")]
        list_at = body.index("videos().list(")
        update_at = body.index("videos().update(")
        assert list_at < update_at, "must read the snippet before updating it"
        assert 'snippet["title"] = new_title' in body
        assert "categoryId" in body, "update requires categoryId"

    def test_skips_a_write_when_the_title_already_matches(self):
        src = (REPO_ROOT / "engine" / "youtube.py").read_text(encoding="utf-8")
        body = src[src.index("def update_video_title"):]
        body = body[:body.index("\ndef ")]
        assert "already correct — do not spend a write" in body

    def test_never_raises(self):
        src = (REPO_ROOT / "engine" / "youtube.py").read_text(encoding="utf-8")
        body = src[src.index("def update_video_title"):]
        body = body[:body.index("\ndef ")]
        assert "except HttpError" in body
        assert "except Exception" in body


class TestChannelScoping:
    """A video can only be updated with the credentials of the channel
    that owns it. Once the workflow exposed a channel input, reading the
    EN index while holding the RU token would have sent every EN video
    id to the wrong channel — a run of guaranteed failures that looks
    like a broken script rather than a wrong argument."""

    def test_each_channel_reads_its_own_index(self):
        from scripts.retitle_youtube_videos import _iter_records

        en = _iter_records(None, "en")
        assert en, "EN index should not be empty in this repo"
        assert all("youtube_videos.json" in r["_index_path"] for r in en)
        assert all(".ru.json" not in r["_index_path"] for r in en)

        fr = _iter_records(None, "fr")
        for rec in fr:
            assert rec["_index_path"].endswith("youtube_videos.fr.json")
            assert rec.get("channel") == "fr"

    def test_default_channel_is_en(self):
        from scripts.retitle_youtube_videos import _iter_records

        assert _iter_records(None) == _iter_records(None, "en")


class TestWorkflowWiring:
    WF = REPO_ROOT / ".github" / "workflows" / "retitle-youtube-videos.yml"

    def test_workflow_exists_and_is_dispatch_only(self):
        import yaml

        data = yaml.safe_load(self.WF.read_text(encoding="utf-8"))
        triggers = data.get("on") or data.get(True)
        assert list(triggers) == ["workflow_dispatch"], (
            "retitling live videos must never fire on a schedule or push"
        )

    def test_apply_defaults_to_false(self):
        import yaml

        data = yaml.safe_load(self.WF.read_text(encoding="utf-8"))
        triggers = data.get("on") or data.get(True)
        assert triggers["workflow_dispatch"]["inputs"]["apply"]["default"] is False

    def test_inputs_reach_the_script_through_env(self):
        """Interpolating an input straight into a run: block is a shell
        injection; they go through env like the caption-scope workflow."""
        raw = self.WF.read_text(encoding="utf-8")
        assert "APPLY_INPUT: ${{ inputs.apply }}" in raw
        assert "SHOW_INPUT: ${{ inputs.show }}" in raw
        assert "${{ inputs.show }} --" not in raw

    def test_credentials_come_from_secrets(self):
        raw = self.WF.read_text(encoding="utf-8")
        for name in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET",
                     "YOUTUBE_REFRESH_TOKEN_EN"):
            assert f"{name}: ${{{{ secrets.{name} }}}}" in raw, name

    def test_runs_do_not_overlap(self):
        import yaml

        data = yaml.safe_load(self.WF.read_text(encoding="utf-8"))
        assert data["concurrency"]["cancel-in-progress"] is False


class TestTitlesByHand:
    """Dec 28 2026: two Russian Shorts went out under another story's title and
    nothing but Studio could put one title right."""

    @staticmethod
    def _index(monkeypatch):
        from scripts import retitle_youtube_videos as tool

        rows = [{"video_id": "ru-short", "kind": "short", "title": "Чужой заголовок"},
                {"video_id": "-ru_long", "kind": "long", "title": "Старый"}]
        monkeypatch.setattr(tool, "_iter_records",
                            lambda show, channel="en": rows if channel == "ru" else [])
        return tool

    def test_only_the_named_videos_of_that_channel(self, monkeypatch):
        tool = self._index(monkeypatch)
        got = tool.by_hand("ru-short=Пыль на Луне: 5 = 5\n\n -ru_long = Новый \nother=Нет\n", "ru")
        assert [(p["video_id"], p["new_title"]) for p in got] == [
            ("ru-short", "Пыль на Луне: 5 = 5 #Shorts"), ("-ru_long", "Новый"), ("other", None)]
        assert tool.by_hand("ru-short=Пыль на Луне", "en")[0]["new_title"] is None

    def test_a_title_too_long_is_refused_and_never_cut(self, monkeypatch):
        tool = self._index(monkeypatch)
        got = tool.by_hand("-ru_long=" + "я" * 101, "ru")
        assert got[0]["new_title"] is None and "101" in got[0]["reason"]

    def test_the_run_changes_nothing_else(self, monkeypatch, capsys):
        tool = self._index(monkeypatch)
        monkeypatch.setattr(tool, "plan", lambda *a: 1 / 0)
        assert tool.main(["--channel", "ru", "--titles", "ru-short=Пыль на Луне"]) == 0
        out = capsys.readouterr().out
        assert "Пыль на Луне #Shorts" in out and "Dry run" in out

    def test_the_workflow_hands_them_over_quoted(self):
        text = (REPO_ROOT / ".github/workflows/retitle-youtube-videos.yml").read_text()
        assert '--titles "${TITLES_INPUT}"' in text
