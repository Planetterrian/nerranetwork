"""Dec 21 2026: the three content defects that kept Data checks red from
Dec 15 (issue #1942). Each is a matcher that misread a real episode; the
fixes are pinned here on the episodes' own words, so the guards do not read
committed output.

1. The opening-map test read a narrative show's first story paragraph as a
   map (FPD Ep192, UC Ep203, Ep207): its cue words sat inside a later
   sentence. UC Ep203's hook Short had 17.3 s spliced out as "the map".
2. Nerra Daily's one-ask matcher missed "If you want another show, So try
   ..." (Models & Agents Ep264), so the segment fell to the disclosure-only
   trim and the plug aired inside the edition.
3. The betting-line test read "three money lines" of an arms package
   (Omni View World Ep088) as a sportsbook term.
"""

from engine.daily_edition import _one_ask_patterns
from engine.short_furniture import is_map_line
from engine.utils import is_betting_line_sentence


class TestNarrativeOpeningIsNotAMap:
    # The paragraph after the identity line, as UC Ep207 and FPD Ep192 aired it.
    UC_EP207 = (
        "In November nineteen sixty-three a station wagon reached a federal "
        "research lab in eastern Arkansas with boxes labeled Live Fish from "
        "Malaysia. The United States Department of the Interior's Fish Farming "
        "Experimental Laboratory unloaded juvenile grass carp, hoping the fish "
        "would be a living alternative to the chemical herbicides then flowing "
        "into rivers and ponds."
    )
    UC_EP203 = (
        "In nineteen fifty-two a farmer in Akan village scattered corn during "
        "a snowstorm after cranes appeared on his land, and the birds began to "
        "accept the feed. Local people and later government agencies expanded "
        "that practice across eastern Hokkaido."
    )

    def test_story_paragraphs_are_not_maps(self):
        assert not is_map_line(self.UC_EP207, opening=True)
        assert not is_map_line(self.UC_EP203, opening=True)

    def test_two_sentence_maps_still_are(self):
        # MAG 7 Ep071, Vancouver Ep057, Omni View: the second sentence opens
        # with a sequencing word, or the first sentence carries the cue.
        assert is_map_line(
            "Mercedes puts Meta's glasses into the cabin, parents ask a Texas "
            "court to pull Gemini from schools, and Huang answers on chips "
            "diverted to China. Then the ranking that failed the dish.",
            opening=True)
        assert is_map_line(
            "After the park vote, the new council's first motions, and a Surrey "
            "police dog trained to find hidden electronics. Later, the case on "
            "both sides of a tenant-rights fight.",
            opening=True)
        assert is_map_line(
            "After that, coalition talks in Israel, Pakistani troops heading to "
            "Saudi Arabia, and a Swiss vote on who may pass weapons on. The "
            "case on both sides of a plan closes the show.",
            opening=True)

    def test_one_sentence_maps_unchanged(self):
        assert is_map_line(
            "After that, federal money for a B.C. gas project, a delayed police "
            "handover in Surrey, then Friday night at Rogers Arena.",
            opening=True)


class TestOneAskSurvivesAFillerWord:
    def _hits(self, text):
        return any(p.search(text) for p in _one_ask_patterns())

    def test_whisper_filler_between_show_and_try(self):
        # Whisper's words for Models & Agents Ep264, normalised as the
        # matcher's word stream is (lower case, no punctuation).
        assert self._hits("if you want another show so try first principles daily")

    def test_the_plain_ask_still_matches(self):
        assert self._hits("if you want another show try spacex daily")

    def test_a_body_sentence_does_not(self):
        assert not self._hits("if you want another show of force try the navy")


class TestMoneyLinesInABudget:
    def test_a_budget_sentence_is_kept(self):
        assert not is_betting_line_sentence(
            "Those three money lines — $2.8 billion, $3.2 billion and $1 billion "
            "— add to $7 billion.")

    def test_a_money_line_bet_is_still_caught(self):
        assert is_betting_line_sentence("The money line has Tampa Bay at -397.")
        assert is_betting_line_sentence("The money line favourite is Tampa Bay.")
        assert is_betting_line_sentence("Take the Canucks on the moneyline.")
        assert is_betting_line_sentence("Moneylines moved overnight.")

    def test_the_term_vocabulary_still_reads_other_bets(self):
        for s in ("The puck line has Tampa Bay -1.5.", "Three best bets for tonight."):
            assert is_betting_line_sentence(s), s
