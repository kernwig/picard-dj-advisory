import pytest
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"

from core.comment import (
    LYRICS_FAILED,
    LYRICS_FOUND,
    LYRICS_INSTRUMENTAL,
    LYRICS_NONE,
    EXPLICIT,
    IMPLIED,
    NONE,
    PASSING,
    PERVASIVE,
    Findings,
    WeeklyPeak,
    YearEndRank,
    build_code,
    build_comment,
    build_details,
    compile_junk_patterns,
    existing_note,
    is_generated,
)
from core.language import CLEAN, CURSING, PROFANITY


def clean(**kw):
    """A fully analyzed clean track with no chart history, adjusted by kw."""
    base = dict(
        weekly=[],
        lyrics=LYRICS_FOUND,
        language=CLEAN,
        drugs=NONE,
        alcohol=NONE,
        themes={},
    )
    base.update(kw)
    return Findings(**base)


# --- The examples in docs/plan.md, reproduced exactly --------------------------


def test_plan_examples():
    examples = [
        (
            clean(
                weekly=[WeeklyPeak("Hot", 3, 1987)],
                year_end=[YearEndRank("Hot", 1987, 24)],
                language=CURSING,
                cursing_words=["hell"],
            ),
            "",
            "3C-- 1987#3Hot 1987YE#24Hot H**",
        ),
        (
            clean(
                language=PROFANITY,
                profanity_words=["fuck", "shit"],
                cursing_words=["damn"],
                drugs=PASSING,
                alcohol=PERVASIVE,
                themes={"sex": EXPLICIT, "violence": IMPLIED},
            ),
            "",
            "-PDM F** S** D** drugs ALCOHOL SEX violence",
        ),
        (
            clean(weekly=[WeeklyPeak("Country", 7, 1994)], alcohol=PASSING),
            "Warmup opener",
            "7-a- 1994#7Country alcohol / Warmup opener",
        ),
        (
            clean(
                weekly=[WeeklyPeak("Hot", 14, 1999), WeeklyPeak("R&B/Hip-Hop", 2, 1999)],
                year_end=[YearEndRank("R&B/Hip-Hop", 1999, 11)],
            ),
            "",
            "2--- 1999#2R&B 1999YE#11R&B",
        ),
        (
            Findings(
                weekly=[WeeklyPeak("Hot", 1, 1965)],
                year_end=[YearEndRank("Hot", 1965, 5)],
                lyrics=LYRICS_NONE,
            ),
            "",
            "1??? 1965#1Hot 1965YE#5Hot NoLyrics",
        ),
        (
            # No API key: themes skipped, not a failure.
            Findings(weekly=[], lyrics=LYRICS_FOUND, language=CURSING, cursing_words=["hell"]),
            "",
            "-C?? H**",
        ),
        (
            # Lyrics lookup failed.
            Findings(weekly=[WeeklyPeak("Country", 2, 1999)], lyrics=LYRICS_FAILED, failed=True),
            "",
            "2??? 1999#2Country Unchecked",
        ),
        (
            Findings(weekly=[WeeklyPeak("Hot", 5, 1969)], lyrics=LYRICS_INSTRUMENTAL),
            "",
            "5--- 1969#5Hot Instrumental",
        ),
        (clean(drugs=PERVASIVE, themes={"self_harm": IMPLIED}), "", "--Dh DRUGS self-harm"),
        (clean(themes={"crime": EXPLICIT}), "", "---C CRIME"),
        (clean(), "", "----"),
        (clean(), "Warmup opener / ends cold", "---- / Warmup opener / ends cold"),
    ]
    for findings, note, expected in examples:
        assert build_comment(findings, note) == expected


# --- Code positions ----------------------------------------------------------


@pytest.mark.parametrize(
    "weekly, expected",
    [(None, "?"), ([], "-"), ([WeeklyPeak("Hot", 10, 1990)], "-"), ([WeeklyPeak("Hot", 9, 1990)], "9")],
)
def test_billboard_digit(weekly, expected):
    assert build_code(clean(weekly=weekly))[0] == expected


def test_billboard_digit_uses_best_chart():
    f = clean(weekly=[WeeklyPeak("Hot", 40, 1990), WeeklyPeak("Country", 1, 1990)])
    assert build_code(f)[0] == "1"


def test_year_end_does_not_affect_digit():
    f = clean(weekly=[WeeklyPeak("Hot", 12, 1990)], year_end=[YearEndRank("Hot", 1990, 1)])
    assert build_code(f)[0] == "-"


@pytest.mark.parametrize(
    "drugs, alcohol, expected",
    [
        (NONE, NONE, "-"),
        (NONE, PASSING, "a"),
        (NONE, PERVASIVE, "A"),
        (PASSING, NONE, "d"),
        (PERVASIVE, NONE, "D"),
        (PASSING, PASSING, "D"),
        (PASSING, PERVASIVE, "D"),
        (PERVASIVE, PASSING, "D"),
        (None, None, "?"),
    ],
)
def test_substance_code(drugs, alcohol, expected):
    assert build_code(clean(drugs=drugs, alcohol=alcohol))[2] == expected


@pytest.mark.parametrize(
    "themes, expected",
    [
        ({}, "-"),
        (None, "?"),
        ({"violence": IMPLIED, "self_harm": EXPLICIT}, "M"),
        ({"sex": IMPLIED, "self_harm": IMPLIED}, "m"),
        ({"sex": IMPLIED, "violence": IMPLIED, "crime": EXPLICIT}, "m"),
        ({"sex": EXPLICIT, "violence": IMPLIED}, "M"),
        ({"sex": IMPLIED, "violence": IMPLIED, "self_harm": IMPLIED}, "m"),
        ({"violence": EXPLICIT}, "V"),
        ({"sex": IMPLIED, "gambling": EXPLICIT}, "s"),
        ({"self_harm": IMPLIED, "crime": EXPLICIT}, "h"),
        ({"crime": EXPLICIT, "gambling": IMPLIED}, "C"),
        ({"crime": IMPLIED}, "c"),
        ({"gambling": IMPLIED}, "g"),
        ({"gambling": EXPLICIT}, "G"),
        ({"crime": NONE}, "-"),
    ],
)
def test_theme_code(themes, expected):
    assert build_code(clean(themes=themes))[3] == expected


def test_instrumental_theme_code():
    f = Findings(weekly=[], lyrics=LYRICS_INSTRUMENTAL, themes={"sex": EXPLICIT})
    assert build_code(f) == "----"


def test_all_themes_listed_in_precedence_order():
    f = clean(
        themes={"gambling": IMPLIED, "crime": EXPLICIT, "self_harm": IMPLIED, "violence": EXPLICIT, "sex": IMPLIED}
    )
    assert build_comment(f) == "---M sex VIOLENCE self-harm CRIME gambling"


@pytest.mark.parametrize("comment", ["3C-m x", "1P-H", "--Ds", "---G GAMBLING", "---v violence"])
def test_theme_letters_parse_as_generated(comment):
    assert is_generated(comment)


def test_clean_override_lists_no_words():
    f = clean(language=CLEAN, profanity_words=["fuck"], cursing_words=["hell"])
    assert build_comment(f) == "----"


def test_no_lyrics_with_language_set_by_hand():
    f = Findings(weekly=[], lyrics=LYRICS_NONE, language=CLEAN)
    assert build_comment(f) == "--?? NoLyrics"


def test_details_never_contain_separator():
    f = clean(weekly=[WeeklyPeak("R&B/Hip-Hop", 1, 2001)], language=PROFANITY, profanity_words=["shit"])
    assert " / " not in build_comment(f)


def test_generated_comments_parse_as_generated():
    f = clean(weekly=[WeeklyPeak("Hot", 1, 1965)], lyrics=LYRICS_NONE)
    assert is_generated(build_comment(f))


# --- Existing comment --------------------------------------------------------


JUNK = compile_junk_patterns((DATA / "junk_comments.txt").read_text(encoding="utf-8").splitlines())


@pytest.mark.parametrize(
    "comment, note",
    [
        ("", ""),
        ("Warmup opener", "Warmup opener"),
        ("Intro / outro edit", "Intro / outro edit"),  # first run keeps slashes
        ("3C-- 1987#3Hot H**", ""),
        ("3C-- 1987#3Hot H** / Warmup opener", "Warmup opener"),
        ("---- / Warmup opener / ends cold", "Warmup opener / ends cold"),
        ("----", ""),
        ("  7-a- 1994#7Country alcohol /   Warmup   ", "Warmup"),
    ],
)
def test_existing_note(comment, note):
    assert existing_note(comment, JUNK) == (note, "")


@pytest.mark.parametrize(
    "comment",
    [
        "Amazon.com Song ID: 222397284",
        "http://www.example.com/music",
        "www.example.com",
        "Ripped by EAC",
        "Encoded with LAME 3.100",
        "Exact Audio Copy V1.6",
        "LAME 3.99r",
        "00000A2C 00000A2C 00003F6E 00003F6E",
    ],
)
def test_junk_comments_dropped(comment):
    assert existing_note(comment, JUNK) == ("", comment)


@pytest.mark.parametrize(
    "comment",
    ["Bought at www.example.com", "Great opener", "Created with love", "LAME joke"],
)
def test_comments_with_other_text_kept(comment):
    assert existing_note(comment, JUNK) == (comment, "")


def test_round_trip_keeps_note_through_reruns():
    first = build_comment(clean(alcohol=PASSING), existing_note("Warmup / opener", JUNK)[0])
    assert first == "--a- alcohol / Warmup / opener"
    second = build_comment(clean(alcohol=PERVASIVE), existing_note(first, JUNK)[0])
    assert second == "--A- ALCOHOL / Warmup / opener"


# --- Billboard words: one weekly and one year-end (decisions 9 and 11) ---------


def test_rnb_chart_is_written_rnb_in_the_comment():
    f = clean(weekly=[WeeklyPeak("R&B/Hip-Hop", 2, 1999)], year_end=[YearEndRank("R&B/Hip-Hop", 1999, 11)])
    assert build_details(f) == ["1999#2R&B", "1999YE#11R&B"]


def test_only_the_best_weekly_and_year_end_words_are_written():
    f = clean(
        weekly=[WeeklyPeak("Hot", 29, 2024), WeeklyPeak("Country", 6, 2024), WeeklyPeak("Rock", 8, 2024)],
        year_end=[YearEndRank("Hot", 2024, 70), YearEndRank("Country", 2025, 59), YearEndRank("Country", 2024, 61)],
    )
    assert build_details(f) == ["2024#6Country", "2025YE#59Country"]
    assert build_code(f)[0] == "6"


def test_ties_use_chart_order_then_earlier_year():
    weekly = [WeeklyPeak("Rock", 3, 1990), WeeklyPeak("Country", 3, 1991), WeeklyPeak("Country", 3, 1989)]
    year_end = [YearEndRank("Pop", 1990, 10), YearEndRank("Hot", 1992, 10), YearEndRank("Hot", 1991, 10)]
    assert build_details(clean(weekly=weekly, year_end=year_end)) == ["1989#3Country", "1991YE#10Hot"]


def test_year_end_word_without_weekly_word():
    assert build_details(clean(weekly=[], year_end=[YearEndRank("Hot", 1975, 91)])) == ["1975YE#91Hot"]
