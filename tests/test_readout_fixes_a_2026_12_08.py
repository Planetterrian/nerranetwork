"""Readout fixes, Dec 8 2026 (letter a).

1. ``claims-coverage-grounded-2026-10-05``: the item-coverage counter (and
   the coverage floor that reads it) never saw an Omni View main story. A
   ``### N) Title`` heading IS the story there; its body is bold-labelled
   paragraphs with the source only in a closing "Read more (sources)" link
   list, so every paragraph read as unsourced and the link list was skipped
   as "not a story". The metric measured the Also Today run alone.

2. ``claims-flag-policy-2026-10-01``: the nightly re-check repeated the
   gate's own request, which a bot-blocking publisher had already refused,
   so a 403 could never come back verified. It now asks once more with the
   run's own page-fetch request on a refusal; the quote check is unchanged.
   A 402 (paywall) is unreachable, never "not found".
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import claims as cl  # noqa: E402
from scripts import reverify_claims as rv  # noqa: E402

OMNI_VIEW_SHAPE = (
    "# Omni View\n"
    "> **A hook line.**\n\n"
    "## Today's lead story (1)\n"
    "### 1) Parliament expands the lower house and redraws the map\n"
    "**What happened (neutral):** The parliament approved a package of "
    "election laws that expands seats in the lower house by half, a wire "
    "service reports. The government says the current seats are too few.\n\n"
    "**Context & perspectives:** Critics point to earlier boundary changes "
    "that cut minority representation in two regions.\n\n"
    "**Read more (sources):**\n"
    "- [Wire](https://wire.example/parliament) — the seat expansion\n\n"
    "## Major world stories (1)\n"
    "### 1) Winter floods swamp thousands of tents along the coast\n"
    "**What happened (neutral):** A winter storm flooded more than twenty "
    "thousand tents along the coast, the local emergency committee said on "
    "Thursday.\n\n"
    "**Read more (sources):**\n"
    "- [Wire](https://wire.example/floods) — the flood damage\n\n"
    "### Also Today\n"
    "**Embassy damaged by a drone strike near the capital: Broadcaster**\n"
    "The foreign minister summoned the ambassador after a drone damaged the "
    "embassy and hurt no one. Source: [b.example](https://b.example/embassy)\n"
)


class TestHeadingItemsAreCounted:
    def test_each_heading_story_is_one_sourced_item(self):
        firsts = [f for f, _b in cl._digest_items_with_source(OMNI_VIEW_SHAPE)]
        assert len(firsts) == 3
        assert firsts[0].startswith("The parliament approved")
        assert firsts[1].startswith("A winter storm flooded")
        assert firsts[2].startswith("The foreign minister")

    def test_uncovered_heading_item_carries_its_title_and_own_url(self):
        out = cl._uncovered_items_with_source(OMNI_VIEW_SHAPE, [])
        first, title, url = out[0]
        assert title == "Parliament expands the lower house and redraws the map"
        assert url == "https://wire.example/parliament"
        assert out[1][2] == "https://wire.example/floods"

    def test_a_claim_anchored_in_the_story_covers_it(self):
        claim = {"episode_span": "The parliament approved a package of election "
                                 "laws that expands seats in the lower house by half",
                 "claim": "The parliament approved a package of election laws."}
        total, covered, _ = cl.item_source_coverage(OMNI_VIEW_SHAPE, [claim])
        assert (total, covered) == (3, 1)

    def test_a_link_list_alone_is_still_not_a_story(self):
        text = ("### Further reading\n"
                "**Read more (sources):**\n"
                "- [Wire](https://wire.example/a) — background\n")
        assert cl._digest_items_with_source(text) == []


class TestReverifyAsksAgainOnARefusal:
    class _Resp:
        def __init__(self, status, text):
            self.status_code = status
            self.text = text
            self.headers = {"content-type": "text/html"}

    def _patch(self, monkeypatch, calls):
        import requests

        def fake_get(url, timeout=None, headers=None, allow_redirects=True):
            ua = (headers or {}).get("User-Agent", "")
            calls.append(ua)
            if "NerraSourceCheck" in ua:
                return self._Resp(403, "")
            return self._Resp(200, "<p>The pad will add forty percent "
                                   "capacity, the company said today.</p>")
        monkeypatch.setattr(requests, "get", fake_get)

    def test_a_403_is_asked_again_with_the_page_fetch_request(self, monkeypatch):
        calls: list = []
        self._patch(monkeypatch, calls)
        fetch = rv.make_paced_fetch(pacing_seconds=0)
        status, body = fetch("https://blocked.example/pad")
        assert status == 200 and "forty percent" in body
        assert len(calls) == 2 and "NerraSourceCheck" in calls[0]

    def test_the_quote_check_is_unchanged(self, monkeypatch):
        calls: list = []
        self._patch(monkeypatch, calls)
        payload = {"gate": {}, "claims": [
            {"id": "c1", "status": cl.CLAIM_STATUS_UNREACHABLE,
             "claim": "The pad adds forty percent capacity.",
             "source_url": "https://blocked.example/pad",
             "supporting_quote": "will add forty percent capacity, the company said"},
            {"id": "c2", "status": cl.CLAIM_STATUS_UNREACHABLE,
             "claim": "The pad opens in March.",
             "source_url": "https://blocked.example/pad2",
             "supporting_quote": "the pad opens to traffic in March next year"},
        ]}
        new, stats = cl.reverify_ledger_payload(
            payload, fetch=rv.make_paced_fetch(pacing_seconds=0), today="2026-12-08")
        by_id = {e["id"]: e for e in new["claims"]}
        assert by_id["c1"]["status"] == cl.CLAIM_STATUS_VERIFIED_LATER
        assert by_id["c2"]["status"] == cl.CLAIM_STATUS_UNREACHABLE
        assert stats["verified_later"] == 1

    def test_a_served_page_is_not_fetched_twice(self, monkeypatch):
        import requests
        calls: list = []

        def ok(url, timeout=None, headers=None, allow_redirects=True):
            calls.append(url)
            return self._Resp(200, "<p>text</p>")
        monkeypatch.setattr(requests, "get", ok)
        rv.make_paced_fetch(pacing_seconds=0)("https://ok.example/a")
        assert len(calls) == 1


def test_a_paywall_is_unreachable_never_not_found():
    assert cl._is_unreachable(402)
    assert not cl._is_unreachable(404)
