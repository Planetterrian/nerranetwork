"""Dec 1 2026 second script pass: what each prompt change pins.

Rehearsed before/after on the same news day (Actions "Run show", rehearse);
register `second-pass-scripts-2026-12-01`.
"""

from pathlib import Path

PROMPTS = Path(__file__).resolve().parent.parent / "shows" / "prompts"


def _read(name: str) -> str:
    return (PROMPTS / name).read_text()


def test_mit_names_an_account_only_where_it_changes_the_arithmetic():
    text = _read("modern_investing_podcast.txt")
    assert "reference TFSA/RRSP implications" not in text
    assert "only where the account changes the arithmetic" in text
    assert "An item without an Action line ends on its last fact." in text


def test_mit_digest_quick_hits_action_is_optional_only():
    text = _read("modern_investing_digest.txt")
    assert "EVERY item MUST include a concrete portfolio action" not in text


def test_uc_script_speaks_the_cold_open_before_the_backstory():
    text = _read("unintended_consequences_podcast.txt")
    assert "[The Cold Open's turn" in text
    assert text.index("[The Cold Open's turn") < text.index("[The Good Intention]\nEstablish")


def test_uc_brief_quotes_no_frame():
    assert "This was designed to [X]" not in _read("unintended_consequences_episode.txt")


def test_top_world_both_sides_is_never_a_ten_story():
    text = _read("omni_view_world_digest.txt")
    assert "The question is never one an item in The Ten already told" in text
