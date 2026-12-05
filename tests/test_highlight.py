from core.highlight import SUBSTANCE, THEME, find_quote, paint
from core.language import CURSING, PROFANITY


def test_find_quote_ignores_case_punctuation_apostrophes_and_line_breaks():
    text = "Rollin’ with the crew!\nRollin' with the crew."

    assert find_quote(text, "rollin with the crew") == [(0, 21), (23, 44)]


def test_find_quote_returns_repeated_matches_and_requires_whole_tokens():
    text = "high, high-five; highway"

    assert find_quote(text, "HIGH") == [(0, 4), (6, 10)]
    assert find_quote(text, "high way") == []


def test_find_quote_ignores_empty_and_punctuation_only_quotes():
    assert find_quote("some lyrics", "") == []
    assert find_quote("some lyrics", "...") == []


def test_paint_resolves_overlaps_by_priority():
    spans = [
        (0, 4, SUBSTANCE),
        (2, 6, THEME),
        (2, 4, CURSING),
        (3, 5, PROFANITY),
    ]

    assert paint("abcdef", spans) == [
        (0, 2, SUBSTANCE),
        (2, 3, CURSING),
        (3, 5, PROFANITY),
        (5, 6, THEME),
    ]


def test_paint_ignores_invalid_spans():
    assert paint("lyrics", [(-1, 2, SUBSTANCE), (3, 3, THEME), (0, 2, "unknown")]) == []