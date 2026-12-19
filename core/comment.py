"""Build and parse the advisory comment.

Format (see docs/plan.md, "Comment Format"):

    <code> <details>[ / <existing comment>]

The code is always 4 characters. The details are single words separated by
spaces. The existing comment, if any, follows " / ".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from .language import CLEAN, CURSING, PROFANITY, masked_words

SEPARATOR = " / "
CODE_RE = re.compile(r"^[1-9?-][-CP?][-aAdD?][-mMsSvVhHcCgG?](?: |$)")

# Chart short names in tie-break order: the Hot 100 first.
CHART_ORDER = ("Hot", "Country", "R&B/Hip-Hop", "Latin", "Pop", "Rock", "Dance/Electronic")
# How a chart is written in the comment, where it differs from its short name.
# The short name itself (stored in charts.db, the cache and overrides) is unchanged.
COMMENT_NAMES = {"R&B/Hip-Hop": "R&B"}

NONE, PASSING, PERVASIVE = "none", "passing", "pervasive"
SUBSTANCE_LEVELS = (NONE, PASSING, PERVASIVE)
IMPLIED, EXPLICIT = "implied", "explicit"
THEME_LEVELS = (NONE, IMPLIED, EXPLICIT)

# Mature themes in precedence order, with the name shown in the review dialog.
THEMES = (
    ("sex", "Sex"),
    ("violence", "Violence"),
    ("self_harm", "Self-harm"),
    ("crime", "Crime"),
    ("gambling", "Gambling"),
)
THEME_KEYS = tuple(key for key, _ in THEMES)
# Code letter (explicit) for each theme. Sex, violence, and self-harm together make M.
THEME_LETTERS = {"sex": "S", "violence": "V", "self_harm": "H", "crime": "C", "gambling": "G"}
M_GROUP = ("sex", "violence", "self_harm")

# Lyrics outcomes.
LYRICS_FOUND = "found"
LYRICS_NONE = "none"  # looked up, none exist
LYRICS_INSTRUMENTAL = "instrumental"
LYRICS_FAILED = "failed"  # lookup errored
LYRICS_PENDING = "pending"  # not looked up yet


@dataclass(frozen=True)
class WeeklyPeak:
    chart: str  # short name, e.g. "Hot"
    peak: int
    year: int  # year the peak was first reached


@dataclass(frozen=True)
class YearEndRank:
    chart: str
    year: int
    rank: int


@dataclass
class Findings:
    """Final values for one track, after overrides have been applied.

    None means "unknown": the step hasn't run, was skipped, or failed.
    """

    # Billboard. None means no chart data is imported.
    weekly: list[WeeklyPeak] | None = None
    year_end: list[YearEndRank] = field(default_factory=list)

    lyrics: str = LYRICS_PENDING

    # Language: PROFANITY, CURSING, or CLEAN, plus the words found.
    language: str | None = None
    profanity_words: list[str] = field(default_factory=list)
    cursing_words: list[str] = field(default_factory=list)

    # Substances: NONE, PASSING, or PERVASIVE. None if not classified.
    drugs: str | None = None
    alcohol: str | None = None

    # Mature themes present: THEME_KEYS key -> IMPLIED or EXPLICIT. None if not classified.
    themes: dict[str, str] | None = None

    # True when a step errored after its retries.
    failed: bool = False


def _chart_rank(chart: str) -> int:
    return CHART_ORDER.index(chart) if chart in CHART_ORDER else len(CHART_ORDER)


def _code_billboard(f: Findings) -> str:
    if f.weekly is None:
        return "?"
    peaks = [w.peak for w in f.weekly]
    best = min(peaks) if peaks else None
    return str(best) if best is not None and best <= 9 else "-"


def _instrumental(f: Findings) -> bool:
    return f.lyrics == LYRICS_INSTRUMENTAL


def _code_language(f: Findings) -> str:
    if _instrumental(f):
        return CLEAN
    return f.language if f.language in (PROFANITY, CURSING, CLEAN) else "?"


def _code_substances(f: Findings) -> str:
    if _instrumental(f):
        return "-"
    if f.drugs is None or f.alcohol is None:
        return "?"
    if f.drugs != NONE and f.alcohol != NONE:
        return "D"
    if f.drugs == PERVASIVE:
        return "D"
    if f.drugs == PASSING:
        return "d"
    if f.alcohol == PERVASIVE:
        return "A"
    if f.alcohol == PASSING:
        return "a"
    return "-"


def _code_themes(f: Findings) -> str:
    if _instrumental(f):
        return "-"
    if f.themes is None:
        return "?"
    levels = {k: v for k, v in f.themes.items() if v in (IMPLIED, EXPLICIT)}
    group = [k for k in M_GROUP if k in levels]
    if len(group) >= 2:
        return "M" if any(levels[k] == EXPLICIT for k in group) else "m"
    for key in THEME_KEYS:
        if key in levels:
            letter = THEME_LETTERS[key]
            return letter if levels[key] == EXPLICIT else letter.lower()
    return "-"


def build_code(f: Findings) -> str:
    return _code_billboard(f) + _code_language(f) + _code_substances(f) + _code_themes(f)


def comment_chart_name(chart: str) -> str:
    """The chart's word in the comment: R&B/Hip-Hop is written R&B (decision 9)."""
    return COMMENT_NAMES.get(chart, chart)


def _billboard_details(f: Findings) -> list[str]:
    """At most one weekly and one year-end word: the best placement of each kind.

    Ties go to chart order (Hot first), then the earlier year. Every entry is
    still listed in the review dialog.
    """
    words: list[str] = []
    if f.weekly:
        w = min(f.weekly, key=lambda w: (w.peak, _chart_rank(w.chart), w.year))
        words.append(f"{w.year}#{w.peak}{comment_chart_name(w.chart)}")
    if f.year_end:
        y = min(f.year_end, key=lambda y: (y.rank, _chart_rank(y.chart), y.year))
        words.append(f"{y.year}YE#{y.rank}{comment_chart_name(y.chart)}")
    return words


def _language_details(f: Findings) -> list[str]:
    if _instrumental(f):
        return ["Instrumental"]
    words: list[str] = []
    if f.language in (PROFANITY, CURSING):
        words += masked_words(f.profanity_words, f.cursing_words)
    if f.lyrics == LYRICS_NONE:
        words.append("NoLyrics")
    return words


def _substance_word(name: str, level: str | None) -> list[str]:
    if level == PERVASIVE:
        return [name.upper()]
    if level == PASSING:
        return [name.lower()]
    return []


def _theme_details(f: Findings) -> list[str]:
    if _instrumental(f) or not f.themes:
        return []
    words = []
    for key in THEME_KEYS:
        word = key.replace("_", "-")
        if f.themes.get(key) == EXPLICIT:
            words.append(word.upper())
        elif f.themes.get(key) == IMPLIED:
            words.append(word)
    return words


def build_details(f: Findings) -> list[str]:
    words = _billboard_details(f) + _language_details(f)
    if not _instrumental(f):
        words += _substance_word("drugs", f.drugs) + _substance_word("alcohol", f.alcohol)
    words += _theme_details(f)
    if f.failed:
        words.append("Unchecked")
    return words


def build_comment(f: Findings, note: str = "") -> str:
    """The full comment: code, details, then the existing comment after ' / '."""
    text = build_code(f)
    details = build_details(f)
    if details:
        text += " " + " ".join(details)
    note = note.strip()
    if note:
        text += SEPARATOR + note
    return text


def is_generated(comment: str) -> bool:
    """True if the comment starts with an advisory code."""
    return bool(CODE_RE.match(comment or ""))


def compile_junk_patterns(lines: Iterable[str]) -> list[re.Pattern[str]]:
    """One regular expression per line; blank lines and '#' comment lines are skipped."""
    patterns = []
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#"):
            patterns.append(re.compile(line, re.IGNORECASE))
    return patterns


def existing_note(comment: str, junk: Iterable[re.Pattern[str]] = ()) -> tuple[str, str]:
    """Split the current comment into (note to keep, junk dropped).

    - A generated comment keeps only the text after the first ' / '.
    - Any other comment is kept whole, unless all of it matches a junk pattern.
    """
    comment = (comment or "").strip()
    if is_generated(comment):
        _, sep, note = comment.partition(SEPARATOR)
        return (note.strip() if sep else ""), ""
    if comment and any(p.fullmatch(comment) for p in junk):
        return "", comment
    return comment, ""
