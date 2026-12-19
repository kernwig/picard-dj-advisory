"""Combine cached lookups, chart matches, and overrides into one track's findings.

This is the part of Analyze that runs after the web lookups. It has no Picard
or Qt imports, so the review dialog and the analysis queue share it and it is
unit-tested on its own.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from .cache import Lyrics
from .chartdb import ChartMatches, WeeklyMatch, YearEndMatch
from .comment import (
    LYRICS_FAILED,
    LYRICS_FOUND,
    LYRICS_INSTRUMENTAL,
    LYRICS_NONE,
    LYRICS_PENDING,
    NONE,
    SUBSTANCE_LEVELS,
    THEME_KEYS,
    THEME_LEVELS,
    Findings,
    build_code,
    build_comment,
    existing_note,
)
from .language import CLEAN, CURSING, PROFANITY, Detector, LanguageResult

# Track status, as shown in the review dialog.
NOT_ANALYZED = "Not analyzed"
COMPLETE = "Complete"
NO_THEMES = "Complete, no themes"
INCOMPLETE = "Incomplete"

# Override names in the cache.
OV_INSTRUMENTAL = "instrumental"  # bool
OV_LANGUAGE = "language"  # PROFANITY, CURSING, or CLEAN
OV_DRUGS = "drugs"  # a substance level
OV_ALCOHOL = "alcohol"
OV_THEME_PREFIX = "theme_"  # + a THEME_KEYS key, e.g. "theme_sex": a theme level
OV_EXCLUDED = "billboard_excluded"  # list of chart entry keys

# Where an instrumental decision came from.
SRC_MANUAL = "set by you"
SRC_MUSICBRAINZ = "MusicBrainz"
SRC_LRCLIB = "LRCLIB"
SRC_TITLE = "title"

LANGUAGE_NO_LYRICS = "zxx"  # ISO 639-2 "no linguistic content", set by Picard

_TITLE_INSTRUMENTAL = re.compile(r"\binstrumental\b", re.IGNORECASE)
# Comment tags with an empty description in a language other than English:
# "comment:xxx", "comment:deu". Tags with a description look like "comment::desc"
# or "comment:eng:desc" and are left alone.
_OTHER_LANGUAGE_COMMENT = re.compile(r"^comment:[^:]{3}$")


@dataclass
class TrackInfo:
    """What the analysis needs from a file's tags."""

    artist: str = ""
    title: str = ""
    album: str = ""
    duration: float | None = None  # seconds
    recording_id: str = ""
    language: str = ""  # Picard's language tag
    embedded_lyrics: str = ""
    comment: str = ""  # current comment in Picard's memory
    year: int | None = None
    genres: str = ""


def theme_override(key: str) -> str:
    """The override name for one mature theme."""
    return OV_THEME_PREFIX + key


def weekly_key(m: WeeklyMatch) -> str:
    return f"w:{m.chart}"


def year_end_key(m: YearEndMatch) -> str:
    return f"y:{m.chart}:{m.year}"


def other_language_comment_tags(tag_names: Iterable[str]) -> list[str]:
    """Picard tag names of comments with no description in a language other than English."""
    return [name for name in tag_names if _OTHER_LANGUAGE_COMMENT.match(name)]


def current_comment(tags: Mapping[str, str]) -> str:
    """The comment to treat as existing: the English one, else another empty-description one."""
    comment = tags.get("comment", "")
    if comment.strip():
        return comment
    for name in other_language_comment_tags(tags):
        if tags[name].strip():
            return tags[name]
    return ""


def title_is_instrumental(title: str) -> bool:
    return bool(_TITLE_INSTRUMENTAL.search(title or ""))


def automatic_instrumental(info: TrackInfo, lyrics: Lyrics | None, use_title: bool) -> str | None:
    """The source that says the track is instrumental, or None. Ignores the manual override."""
    if info.language.strip().lower() == LANGUAGE_NO_LYRICS:
        return SRC_MUSICBRAINZ
    if lyrics is not None and lyrics.status == LYRICS_INSTRUMENTAL:
        return SRC_LRCLIB
    if use_title and title_is_instrumental(info.title):
        return SRC_TITLE
    return None


def known_instrumental(info: TrackInfo, overrides: Mapping[str, Any], use_title: bool) -> bool:
    """True when the track is instrumental without any lookup, so LRCLIB can be skipped."""
    manual = overrides.get(OV_INSTRUMENTAL)
    if manual is not None:
        return bool(manual)
    return automatic_instrumental(info, None, use_title) is not None


@dataclass
class Evaluation:
    """Everything the comment and the review dialog need for one track."""

    findings: Findings
    comment: str
    code: str
    status: str
    note: str
    dropped_junk: str
    # Automatic values, before overrides, for the review dialog's "Auto:" labels.
    auto_instrumental: str | None  # source, or None
    instrumental: bool
    auto_language: str | None
    language_result: LanguageResult = field(default_factory=LanguageResult)
    auto_drugs: str | None = None
    auto_alcohol: str | None = None
    auto_themes: dict[str, str] | None = None  # theme -> implied/explicit
    quotes: dict[str, list[str]] = field(default_factory=dict)  # Claude's lyric quotes, by category
    weekly: list[WeeklyMatch] = field(default_factory=list)
    year_end: list[YearEndMatch] = field(default_factory=list)
    excluded: set[str] = field(default_factory=set)
    from_original: bool = False
    charts_imported: bool = False
    problem: str = ""  # why the track is incomplete


def _themes_from_classifier(
    result: Mapping[str, Any] | None,
) -> tuple[str | None, str | None, dict[str, str] | None]:
    """Map a cached Claude result to (drugs, alcohol, themes).

    Themes is None unless every theme has a valid level (old true/false results don't).
    """
    if not result:
        return None, None, None
    drugs = result.get("drugs") if result.get("drugs") in SUBSTANCE_LEVELS else None
    alcohol = result.get("alcohol") if result.get("alcohol") in SUBSTANCE_LEVELS else None
    themes: dict[str, str] | None = {}
    for key in THEME_KEYS:
        level = result.get("sexual" if key == "sex" else key)
        if level not in THEME_LEVELS:
            themes = None
            break
        if level != NONE:
            themes[key] = level
    return drugs, alcohol, themes


def _quotes_from_classifier(result: Mapping[str, Any]) -> dict[str, list[str]]:
    """Read current quote lists or the legacy single-string evidence cache."""
    source = result.get("quotes")
    if not isinstance(source, Mapping):
        source = result.get("evidence")
    if not isinstance(source, Mapping):
        return {}
    quotes: dict[str, list[str]] = {}
    for category, values in source.items():
        candidates = values if isinstance(values, list) else [values] if isinstance(values, str) else []
        cleaned = [quote for value in candidates if value is not None and (quote := str(value).strip())][:3]
        if cleaned:
            quotes[str(category)] = cleaned
    return quotes


def evaluate(
    info: TrackInfo,
    *,
    lyrics: Lyrics | None,
    overrides: Mapping[str, Any],
    charts: ChartMatches | None,
    detector: Detector,
    use_title_rule: bool = True,
    themes: Mapping[str, Any] | None = None,
    lookup_error: str = "",
    themes_error: str = "",
    junk: Iterable[re.Pattern[str]] = (),
    note: str | None = None,
) -> Evaluation:
    """Build the findings and the comment for one track.

    lyrics: the cached lyrics, or None if not looked up yet.
    charts: chart matches, or None when no chart data is imported.
    themes: the cached Claude result, or None.
    lookup_error: why the lyrics lookup failed in this session, if it did.
    themes_error: why the Claude classification failed in this session, if it did.
    note: the existing comment to keep; None takes it from info.comment.
    """
    if note is None:
        note, dropped = existing_note(info.comment, junk)
    else:
        dropped = ""

    f = Findings()

    # Billboard, minus the matches the user excluded.
    excluded = set(overrides.get(OV_EXCLUDED) or [])
    weekly: list[WeeklyMatch] = []
    year_end: list[YearEndMatch] = []
    from_original = False
    if charts is not None:
        weekly, year_end, from_original = charts.weekly, charts.year_end, charts.from_original
        f.weekly = [m.as_peak() for m in weekly if weekly_key(m) not in excluded]
        f.year_end = [m.as_rank() for m in year_end if year_end_key(m) not in excluded]

    # Instrumental: the manual setting wins over every automatic source.
    auto_instrumental = automatic_instrumental(info, lyrics, use_title_rule)
    manual = overrides.get(OV_INSTRUMENTAL)
    instrumental = bool(manual) if manual is not None else auto_instrumental is not None

    # Lyrics outcome.
    problem = ""
    if instrumental:
        f.lyrics = LYRICS_INSTRUMENTAL
    elif lyrics is not None and lyrics.status == LYRICS_FOUND:
        f.lyrics = LYRICS_FOUND
    elif lyrics is not None and lyrics.status in (LYRICS_NONE, LYRICS_INSTRUMENTAL):
        # LRCLIB said instrumental but the user unchecked it: no usable lyrics.
        f.lyrics = LYRICS_NONE
    elif lookup_error:
        f.lyrics = LYRICS_FAILED
        f.failed = True
        problem = f"lyrics lookup failed ({lookup_error})"
    else:
        f.lyrics = LYRICS_PENDING

    # Language.
    language_result = LanguageResult()
    auto_language = None
    if f.lyrics == LYRICS_FOUND and lyrics is not None:
        language_result = detector.detect(lyrics.text)
        auto_language = language_result.level
        f.profanity_words = language_result.profanity
        f.cursing_words = language_result.cursing
    f.language = auto_language
    if overrides.get(OV_LANGUAGE) in (PROFANITY, CURSING, CLEAN):
        f.language = overrides[OV_LANGUAGE]

    # Substances and mature themes: from Claude when classified, then overrides.
    auto_drugs = auto_alcohol = None
    auto_themes = None
    quotes: dict[str, list[str]] = {}
    if f.lyrics == LYRICS_FOUND:
        auto_drugs, auto_alcohol, auto_themes = _themes_from_classifier(themes)
        if themes:
            quotes = _quotes_from_classifier(themes)
        if themes is None and themes_error:
            f.failed = True
            problem = f"theme check failed ({themes_error})"
    f.drugs, f.alcohol = auto_drugs, auto_alcohol
    f.themes = dict(auto_themes) if auto_themes is not None else None
    if overrides.get(OV_DRUGS) in SUBSTANCE_LEVELS:
        f.drugs = overrides[OV_DRUGS]
    if overrides.get(OV_ALCOHOL) in SUBSTANCE_LEVELS:
        f.alcohol = overrides[OV_ALCOHOL]
    theme_overrides = {k: overrides.get(theme_override(k)) for k in THEME_KEYS}
    theme_overrides = {k: v for k, v in theme_overrides.items() if v in THEME_LEVELS}
    if theme_overrides:
        # Unclassified themes count as none once any theme is set by hand.
        f.themes = dict(f.themes or {})
        for key, level in theme_overrides.items():
            if level == NONE:
                f.themes.pop(key, None)
            else:
                f.themes[key] = level

    # Status.
    if f.failed:
        status = INCOMPLETE
    elif f.lyrics == LYRICS_PENDING:
        status = NOT_ANALYZED
    elif f.lyrics == LYRICS_FOUND and themes is None:
        status = NO_THEMES
    else:
        status = COMPLETE

    return Evaluation(
        findings=f,
        comment=build_comment(f, note),
        code=build_code(f),
        status=status,
        note=note,
        dropped_junk=dropped,
        auto_instrumental=auto_instrumental,
        instrumental=instrumental,
        auto_language=auto_language,
        language_result=language_result,
        auto_drugs=auto_drugs,
        auto_alcohol=auto_alcohol,
        auto_themes=auto_themes,
        quotes=quotes,
        weekly=list(weekly),
        year_end=list(year_end),
        excluded=excluded,
        from_original=from_original,
        charts_imported=charts is not None,
        problem=problem,
    )
