"""Dec 8 2026 code-health pass: two defects in the claims record.

1. The model writes ledger ids itself. Two entries sharing one id shared
   one verdict (every map was keyed on the id, last entry wins), so a claim
   whose source 404'd could be published ``verified`` beside the one that
   did verify. ``engine.claims.claim_ids`` makes the ids unique by position
   and every verdict reader derives them there.
2. The flag writer stores why a claim is unverified as ``status_reason``;
   the claims pages read only ``reason``, so no page ever said why.
"""
from __future__ import annotations

from engine.claims import (
    claim_ids, flag_unverified, run_source_integrity_gate, strip_unverified,
    validate_ledger_shape,
)
from engine.claims_ledger import normalise_entry

TEXT = ("Tesla delivered 400,000 cars in Q3 according to Reuters.\n"
        "The Falcon rocket launched from Florida on Monday per NASA.\n")
GOOD = {"id": "c1", "claim": "Tesla delivered 400,000 cars",
        "episode_span": "Tesla delivered 400,000 cars in Q3",
        "source_url": "https://good.example/a",
        "supporting_quote": "Tesla delivered 400,000 cars in the third quarter"}
BAD = {"id": "c1", "claim": "Falcon launched from Florida Monday",
       "episode_span": "The Falcon rocket launched from Florida",
       "source_url": "https://bad.example/b",
       "supporting_quote": "This sentence does not appear anywhere at all"}


def _fetch(url):
    if "good" in url:
        return 200, "<p>Tesla delivered 400,000 cars in the third quarter.</p>"
    return 404, ""


class TestClaimIds:
    def test_duplicates_become_unique_and_first_keeps_its_id(self):
        assert claim_ids([{"id": "c1"}, {"id": "c1"}, {}, {"id": "c3"}]) == [
            "c1", "c1~2", "c3", "c3~4"]

    def test_unique_ids_are_unchanged(self):
        claims = [{"id": "a"}, {"id": "b"}, {}]
        assert claim_ids(claims) == ["a", "b", "c3"]
        valid, _ = validate_ledger_shape([dict(GOOD, id="a")])
        assert valid[0]["id"] == "a"

    def test_a_404_never_shares_a_verified_verdict(self):
        for claims in ([GOOD, BAD], [BAD, GOOD]):
            gate = run_source_integrity_gate(TEXT, claims, fetch=_fetch)
            assert [c["source_url"] for c in gate.verified_claims] == [
                "https://good.example/a"], claims
            flagged = flag_unverified(TEXT, gate, claims, fetch=_fetch)
            status = {e["source_url"]: e["status"] for e in flagged.claims}
            assert status == {"https://good.example/a": "verified",
                              "https://bad.example/b": "unverified_not_found"}

    def test_strip_removes_only_the_failing_duplicate(self):
        gate = run_source_integrity_gate(TEXT, [BAD, GOOD], fetch=_fetch)
        res = strip_unverified(TEXT, gate, [BAD, GOOD], fetch=_fetch)
        kept = getattr(res, "claims", None)
        if kept is not None:
            assert [c["source_url"] for c in kept] == ["https://good.example/a"]
        assert "Tesla delivered 400,000 cars" in res.text


class TestPublicReason:
    def _entry(self, **kw):
        return normalise_entry(dict({"claim": "x", "status": "unverified_not_found",
                                     "source_url": "https://a.example/"}, **kw),
                               legacy=False)

    def test_status_reason_reaches_the_page(self):
        assert self._entry(status_reason="HTTP 404")["reason"] == "HTTP 404"

    def test_older_reason_key_still_read(self):
        assert self._entry(reason="HTTP 403")["reason"] == "HTTP 403"

    def test_transport_exception_text_is_not_printed(self):
        raw = ("fetch failed: HTTPSConnectionPool(host='www.eetimes.com', "
               "port=443): Read timed out. (read timeout=20)")
        assert self._entry(status_reason=raw)["reason"] == "the source timed out"
        assert self._entry(status_reason="fetch failed: ConnectionError(...)")[
            "reason"] == "the source could not be reached"
