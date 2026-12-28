"""An account without the daily email (Dec 28 2026).

A free account made in the iPhone app also signed the listener up for Nerra
Daily, with one button for both. The app now asks about the email on its own
switch, off until it is turned on, and My Nerra has "Never". The account IS
the address on the Buttondown list, so an account without the email stays on
that list with ``nerra-daily-off``:

* the day's send leaves the tag out, Sundays too;
* ``subscriber_count`` (every page's "newsletter subscribers") leaves those
  accounts out, ``account_count`` keeps them, and nothing is guessed on a
  night whose tags were not read;
* the Worker and the email agree on the tag's name.

The Worker's half (who gets the tag, who loses it, the app's sign-in request)
is ``workers/gallery/test/app_sign_up_2026_12_28.test.ts``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scripts.build_member_metrics as M  # noqa: E402
import scripts.fetch_buttondown_stats as F  # noqa: E402
from engine import funnel  # noqa: E402
from engine import nerra_daily_email as nde  # noqa: E402


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _left_out(sunday: bool, ids: dict) -> list:
    tree = nde.audience_filter(ids, en_tags=["SpaceX Daily"], ru_tags=[], sunday=sunday)
    assert all(f["operator"] == "not_contains" for f in tree["filters"])
    assert tree["predicate"] == "and"
    return [f["value"] for f in tree["filters"]]


class TestTheSend:
    IDS = {nde.MEMBER_TAG: "m", "SpaceX Daily": "s", nde.WEEKLY_ONLY_TAG: "w",
           nde.DAILY_OFF_TAG: "off"}

    def test_no_email_means_no_email_on_sunday_either(self):
        assert _left_out(True, self.IDS) == ["off"]
        assert _left_out(False, self.IDS) == ["off", "w"]

    def test_a_tag_buttondown_has_never_seen_is_no_filter(self):
        ids = {k: v for k, v in self.IDS.items() if k != nde.DAILY_OFF_TAG}
        assert _left_out(True, ids) == []

    def test_the_sender_looks_the_tag_up(self):
        src = _read("scripts/send_nerra_daily_email.py")
        lookup = src.split("nl.resolve_tag_ids(", 1)[1].split("api_key)", 1)[0]
        for tag in ("MEMBER_TAG", "GALLERY_TAG", "WEEKLY_ONLY_TAG", "DAILY_OFF_TAG"):
            assert f"nde.{tag}" in lookup, (
                f"{tag} is not looked up, so the audience filter would leave it out")


class TestTheCounts:
    def test_readers_and_accounts(self):
        read = F.readers_and_accounts(12, {"nerra-member": 9, nde.DAILY_OFF_TAG: 4})
        assert read == {"subscriber_count": 8, "account_count": 12, "email_off_count": 4}

    def test_nobody_left_it_off_is_a_measured_zero(self):
        assert F.readers_and_accounts(12, {"nerra-member": 9}) == {
            "subscriber_count": 12, "account_count": 12, "email_off_count": 0}

    @pytest.mark.parametrize("unread", [None, {}])
    def test_an_unread_night_says_so_and_never_guesses(self, unread):
        assert F.readers_and_accounts(12, unread) == {
            "subscriber_count": 12, "account_count": 12, "email_off_count": None}

    def test_the_stats_file_carries_both(self, tmp_path, monkeypatch):
        monkeypatch.setenv("BUTTONDOWN_API_KEY", "key")
        monkeypatch.setattr(F, "fetch_subscriber_count", lambda key: 12)
        monkeypatch.setattr(F, "fetch_tag_counts",
                            lambda key: {"nerra-member": 9, nde.DAILY_OFF_TAG: 4})
        monkeypatch.setattr(F, "count_first_touch", lambda key: None)
        monkeypatch.setattr(F, "fetch_recent_emails", lambda key: None)
        out = tmp_path / "buttondown_stats.json"
        assert F.main(["--out", str(out)]) == 0
        stats = json.loads(out.read_text(encoding="utf-8"))
        assert (stats["subscriber_count"], stats["account_count"]) == (8, 12)
        row = json.loads((tmp_path / F.HISTORY_NAME).read_text(encoding="utf-8"))["rows"][-1]
        assert row["subscriber_count"] == 8
        assert row["tag_counts"][nde.DAILY_OFF_TAG] == 4

    def test_a_free_account_without_the_email_is_still_a_free_account(self, tmp_path, monkeypatch):
        (tmp_path / "api").mkdir()
        (tmp_path / "api" / "buttondown_stats.json").write_text(
            json.dumps({"subscriber_count": 8, "account_count": 12}), encoding="utf-8")
        monkeypatch.setattr(M, "REPO_ROOT", tmp_path)
        free = M.derive_free_accounts(2)
        assert free["free_accounts"] == 10
        assert free["newsletter_subscribers"] == 8


class TestOneNameForEachTag:
    def test_the_worker_and_the_email_agree(self):
        assert f'DAILY_OFF_TAG = "{nde.DAILY_OFF_TAG}"' in _read("workers/gallery/src/email.ts")

    def test_a_signup_in_the_app_has_a_source_of_its_own(self):
        """Set by the Worker from the app's request header, so it is no
        ``utm_source`` and the site's map of those does not carry it."""
        tag = funnel.source_tag(funnel.SOURCE_APP)
        assert f'"{tag}"' in _read("workers/gallery/src/handlers.ts")
        assert funnel.source_from_tag(tag) == funnel.SOURCE_APP
        assert funnel.SOURCE_APP not in funnel.SOURCES


class TestMyNerra:
    def test_never_is_one_of_the_choices(self):
        html = _read("templates/account_page.html.j2")
        for choice in ("daily", "weekly", "off"):
            assert f'name="nn-email-freq" id="nn-email-{choice}" value="{choice}"' in html
        assert "e.subscribed ? e.frequency : 'off'" in html
