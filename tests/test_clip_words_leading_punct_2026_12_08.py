"""clip_words never returns a bare ellipsis when the text starts with punctuation."""
from engine.titles import ELLIPSIS, clip_words


def test_leading_dash_and_long_first_word_keeps_text():
    out = clip_words("— Supercalifragilisticexpialidocious and more", 12)
    assert out != ELLIPSIS
    assert len(out) <= 12
    assert out.startswith("— Super")


def test_leading_dots_keep_text():
    out = clip_words("...abcdefghijklmnop", 6)
    assert out != ELLIPSIS and len(out) <= 6


def test_ordinary_clip_unchanged():
    assert clip_words("a much longer sentence than fits here", 20) == "a much longer…"
