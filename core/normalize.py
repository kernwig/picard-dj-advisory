"""Normalize artist and title strings so tags can be matched to chart data.

Both sides of a match (the track's tags and the chart entries) go through the
same functions, so the rules only need to be consistent, not perfect.
"""

from __future__ import annotations

import re
import unicodedata

# Suffixes that describe the same recording, so the chart history applies.
# Markers of a different version (live, acoustic, instrumental, remix,
# re-recordings such as "Taylor's Version") are deliberately kept.
_SAME_RECORDING = (
    r"(?:\d{4}\s+)?(?:digital(?:ly)?\s+)?remaster(?:ed)?(?:\s+\d{4})?(?:\s+version)?",
    r"radio\s+(?:edit|version|mix)",
    r"single\s+(?:edit|version)",
    r"album\s+version",
    r"original\s+(?:version|mix)",
    r"mono(?:\s+version)?",
    r"stereo(?:\s+version)?",
    r"edit",
)
_SAME_RECORDING_RE = "|".join(_SAME_RECORDING)

# "(feat. X)", "[ft X]", "(with X)" inside brackets.
_BRACKET_FEAT = re.compile(r"[(\[]\s*(?:feat\.?|ft\.?|featuring|with)\s[^)\]]*[)\]]", re.I)
# Trailing " feat. X" outside brackets.
_TRAILING_FEAT = re.compile(r"\s(?:feat\.?|ft\.?|featuring)\s.*$", re.I)
# Soundtrack notes such as (From "Boomerang") or (From the Motion Picture ...).
_FROM_NOTE = re.compile(r"[(\[]\s*from\s[^)\]]*[)\]]", re.I)
# Same-recording notes in brackets, or after " - " at the end of the title.
_BRACKET_SAME = re.compile(r"[(\[]\s*(?:" + _SAME_RECORDING_RE + r")\s*[)\]]", re.I)
_DASH_SAME = re.compile(r"\s+-\s+(?:" + _SAME_RECORDING_RE + r")\s*$", re.I)

_FEATURING = re.compile(r"\b(?:feat\.?|ft\.?|featuring)(?=\s)", re.I)
_MAIN_SPLIT = re.compile(r"\s(?:featuring|with)\s.*$")
_PRIMARY_SPLIT = re.compile(r"\s(?:and|x)\s|,\s|\s\+\s")

# Remix markers: "(Remix)", "(Calvin Harris Remix)", "[Club Mix]", " - Extended Mix".
_REMIX_WORD = r"\b(?:re-?mix(?:ed)?|rmx|mix|dub|extended)\b"
_BRACKET_REMIX = re.compile(r"[(\[][^)\]]*" + _REMIX_WORD + r"[^)\]]*[)\]]", re.I)
_DASH_REMIX = re.compile(r"\s+-\s+[^-]*" + _REMIX_WORD + r".*$", re.I)


def fold(text: str) -> str:
    """Lowercase, strip accents, and turn every run of non-alphanumerics into one space."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().replace("&", " and ")
    text = re.sub(r"['\u2019`]", "", text)  # "don't" -> "dont", not "don t"
    return re.sub(r"[^0-9a-z]+", " ", text).strip()


def normalize_title(title: str) -> str:
    """Return the matching key for a song title."""
    t = title
    t = _BRACKET_FEAT.sub(" ", t)
    t = _FROM_NOTE.sub(" ", t)
    t = _BRACKET_SAME.sub(" ", t)
    t = _DASH_SAME.sub(" ", t)
    t = _TRAILING_FEAT.sub(" ", t)
    return fold(t)


def original_title(title: str) -> str | None:
    """The matching key for the original song of a remix, or None if the title has no remix marker.

    Used only when the remix itself has no chart history, so a remix of a hit
    still gets the hit's history.
    """
    stripped = _DASH_REMIX.sub(" ", _BRACKET_REMIX.sub(" ", title))
    if stripped == title:
        return None
    return normalize_title(stripped) or None


def _strip_the(key: str) -> str:
    return key[4:] if key.startswith("the ") else key


def artist_keys(credit: str) -> list[str]:
    """Return matching keys for an artist credit, most specific first.

    1. The whole credit ("simon and garfunkel").
    2. The credit without featured or "with" artists ("mark ronson").
    3. The first artist of a collaboration ("macklemore").

    Whole credits are tried first because many "&" or "and" credits are a
    single act, such as Simon & Garfunkel.
    """
    whole = fold(_FEATURING.sub(" featuring ", credit))
    main = _MAIN_SPLIT.sub("", whole).strip()
    # No padding: a trailing " x" (as in "Lil Nas X") must not count as a separator.
    primary = _PRIMARY_SPLIT.split(main)[0].strip() if main else ""
    keys: list[str] = []
    for key in (whole, main, primary):
        key = _strip_the(key)
        if key and key not in keys:
            keys.append(key)
    return keys
