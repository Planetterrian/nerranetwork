"""Dec 8 2026: the deep dive keeps the story it re-tells; the body item goes.

Guards ``engine/deep_dive_claim.py`` and its wiring. Replayed on the
committed Tesla digests and scripts (Ep620-688): the claim removes the body
item on the episodes where the essay is found in the script and the item's
telling is a short run before it, and declines (never a partial edit)
everywhere else. The fixtures are self-contained so the guard never reads
committed output that rolls off.
"""
from __future__ import annotations

from pathlib import Path

from engine.config import load_config
from engine.deep_dive_claim import MAX_SCRIPT_LINES, claim_deep_dive_item

ROOT = Path(__file__).resolve().parent.parent

ESSAY = (
    "South Korea's imported-car market shows how regulatory alignment and "
    "software expectations can shift buyer behavior faster than hardware alone "
    "would predict. Tesla captured 32.3 percent of all imported registrations "
    "through November with 111,019 vehicles, more than doubling its prior-year "
    "pace, while the Model Y alone reached 90,499 units.\n\n"
    "BMW and Mercedes-Benz, long the leaders in Korea's import segment, "
    "recorded 69,899 and 54,002 registrations over the same period, and "
    "consumers now view Teslas as a new means of transportation that drives "
    "itself in Korea's import market.\n\n"
    "Tesla's ability to sell 90,499 Model Ys without local self-driving "
    "approval means future software revenue in Korea's import market can be "
    "layered onto vehicles already in customer hands."
)

DIGEST = f"""# Tesla Shorts Time

> **Tesla added 117 Cybercabs to its Texas automated fleet.**

### Top 12 News Items

1. **Tesla adds 117 Cybercabs to Texas automated vehicle fleet** — Teslarati
   Tesla registered 117 more Cybercabs with the Texas DMV, lifting the fleet to 1,958 vehicles across Austin. Source: [teslarati.com](https://www.teslarati.com/a)

2. **Tesla becomes first imported brand to top 100,000 registrations in Korea in a year** — Korea JoongAng Daily
   Tesla recorded 111,019 new registrations in Korea from January through November. The Model Y alone reached 90,499 registrations. Tesla holds 32.3 percent of all imported car registrations this year. Source: [koreajoongangdaily.com](https://www.koreajoongangdaily.com/b)

3. **Tesla Leads Hong Kong EV Sales in November Despite Tax Changes** — TSLAming
   Tesla registered 325 electric private cars in Hong Kong in November while total EV registrations in the city fell after the tax change. Source: [x.com](https://x.com/c)

### Tesla First Principles
{ESSAY}
---
Sign-off: send your thoughts to the show on X.
"""

SCRIPT = "\n\n".join([
    "Tesla added one hundred seventeen Cybercabs to its Texas automated fleet.",
    "This is Tesla Shorts Time, episode six hundred eighty-four.",
    "South Korea's import race and Hong Kong sales follow, then First Principles.",
    "The added Texas Cybercabs were registered with the Texas DMV, lifting the fleet to 1,958 vehicles across Austin, Teslarati notes.",
    "Tesla recorded 111,019 new registrations in Korea from January through November, the Korea JoongAng Daily shows, the first imported brand to top that mark.",
    "The Model Y alone reached 90,499 registrations, and Tesla holds 32.3 percent of all imported car registrations this year.",
    "Tesla registered 325 electric private cars in Hong Kong in November while total EV registrations in the city fell after the tax change.",
    "South Korea's imported-car market shows how regulatory alignment and software expectations can shift buyer behavior faster than hardware alone would predict.",
    "BMW and Mercedes-Benz, long the leaders in Korea's import segment, recorded 69,899 and 54,002 registrations over the same period.",
    "Consumers now view Teslas as a new means of transportation that drives itself in Korea's import market.",
    "Tesla's ability to sell 90,499 Model Ys without local self-driving approval means future software revenue can be layered onto vehicles already in customer hands.",
    "That's your Tesla news for today.",
])


class TestTheEssayKeepsItsStory:
    def test_body_item_and_its_script_lines_go(self):
        r = claim_deep_dive_item(DIGEST, SCRIPT)
        assert r.reason == "", r.reason
        assert "first imported brand" not in r.text.split("### Tesla First Principles")[0]
        # Renumbered: Hong Kong is item 2 now; the lead stays item 1.
        assert "2. **Tesla Leads Hong Kong" in r.text
        assert "1. **Tesla adds 117 Cybercabs" in r.text
        assert r.script_lines_removed == 2
        assert "111,019 new registrations in Korea" not in r.script
        # The Hong Kong line is item 3's, never the Korea item's.
        assert "325 electric private cars" in r.script
        # The essay's telling and the opening lines stay.
        assert "BMW and Mercedes-Benz" in r.script
        assert r.script.startswith("Tesla added one hundred seventeen")
        assert ESSAY.split(".")[0] in r.text

    def test_no_script_still_claims_in_the_digest(self):
        # A non-combined run writes the script from the digest afterwards.
        r = claim_deep_dive_item(DIGEST, None)
        assert r.reason == "" and r.script is None
        assert "first imported brand" not in r.text.split("### Tesla First")[0]


class TestItDeclinesRatherThanHalfEdits:
    def test_distinct_essay_is_untouched(self):
        digest = DIGEST.replace(ESSAY, "Battery chemistry sets the floor on cell cost. " * 6)
        r = claim_deep_dive_item(digest, SCRIPT)
        assert r.reason == "distinct" and r.text == digest and r.script == SCRIPT

    def test_lead_item_is_never_removed(self):
        digest = DIGEST.replace(
            "1. **Tesla adds 117 Cybercabs to Texas automated vehicle fleet** — Teslarati\n"
            "   Tesla registered 117 more Cybercabs with the Texas DMV, lifting the fleet to 1,958 vehicles across Austin. Source: [teslarati.com](https://www.teslarati.com/a)\n\n2.",
            "1.")
        digest = digest.replace("3. **Tesla Leads", "2. **Tesla Leads")
        digest = digest.replace("> **Tesla added 117 Cybercabs to its Texas automated fleet.**",
                                "> **Hong Kong EV sales fell after the tax change.**")
        r = claim_deep_dive_item(digest, SCRIPT)
        assert r.reason == "lead_item" and r.text == digest

    def test_hook_item_is_never_removed(self):
        digest = DIGEST.replace(
            "> **Tesla added 117 Cybercabs to its Texas automated fleet.**",
            "> **Tesla tops 100,000 Korea registrations as first imported brand.**")
        r = claim_deep_dive_item(digest, SCRIPT)
        assert r.reason == "hook_item" and r.text == digest

    def test_item_missing_from_script_changes_nothing(self):
        script = "\n\n".join(ln for ln in SCRIPT.split("\n\n")
                             if "111,019" not in ln and "Model Y alone" not in ln)
        r = claim_deep_dive_item(DIGEST, script)
        assert r.reason == "item_not_in_script"
        assert r.text == DIGEST and r.script == script

    def test_essay_missing_from_script_changes_nothing(self):
        script = "\n\n".join(SCRIPT.split("\n\n")[:7] + ["That's your Tesla news for today."])
        r = claim_deep_dive_item(DIGEST, script)
        assert r.reason == "essay_not_in_script" and r.text == DIGEST

    def test_map_sentence_is_never_removed(self):
        # Ep656: the map named the claimed item and sat on raw line 4 (the
        # opening lines are separated by blank lines).
        script = SCRIPT.replace(
            "South Korea's import race and Hong Kong sales follow, then First Principles.",
            "Tesla recorded 111,019 new registrations in Korea and Hong Kong sales follow, then First Principles.")
        r = claim_deep_dive_item(DIGEST, script)
        assert "Hong Kong sales follow" in r.script

    def test_cap_on_script_lines(self):
        assert MAX_SCRIPT_LINES == 4


class TestWiring:
    def test_off_where_the_essay_is_written_last(self):
        """Dec 28 2026: engine/essay_writer.py writes Tesla's essay on what no
        item tells. This step stands behind it until that has been read
        (register essay-writer-2026-12-28); the two never run together."""
        for slug in ("tesla", "spacex"):
            cfg = load_config(ROOT / "shows" / f"{slug}.yaml")
            assert cfg.essay_writer and not cfg.deep_dive_claims_item, slug

    def test_run_show_calls_it_after_the_retry_and_before_the_hook(self):
        src = (ROOT / "run_show.py").read_text()
        call = src.index("x_thread = _claim_deep_dive_item(x_thread, config, metrics)")
        assert src.index("digest_lints_blocking") < call
        assert call < src.index("# Extract the daily hook (headline) from the digest")
        assert 'getattr(config, "deep_dive_claims_item", False)' in src
