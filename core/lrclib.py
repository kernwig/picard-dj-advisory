"""LRCLIB request parameters and response handling, without any network code.

The plugin's lyrics.py sends the requests through Picard's web service.
API reference: https://lrclib.net/docs.txt
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Any, Iterable

from .comment import LYRICS_FOUND, LYRICS_INSTRUMENTAL, LYRICS_NONE
from .normalize import artist_keys, normalize_title

HOST = "lrclib.net"
GET_PATH = "/api/get"
SEARCH_PATH = "/api/search"

# /api/search results must be this close to the track to be used.
TITLE_THRESHOLD = 0.90
ARTIST_THRESHOLD = 0.88
SEARCH_DURATION_TOLERANCE = 10  # seconds

_LRC_TAG = re.compile(r"^\s*(?:\[\d+:\d+(?:[.:]\d+)?\]\s*)+")  # line timestamps
_LRC_ID_TAG = re.compile(r"^\s*\[(?:ar|ti|al|au|by|re|ve|length|offset|#)\s*:[^\]]*\]\s*$", re.IGNORECASE)


def _clean(text: str) -> str:
    lines = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if _LRC_ID_TAG.match(line):
            continue
        lines.append(_LRC_TAG.sub("", line).rstrip())
    return "\n".join(lines).strip()


@dataclass(frozen=True)
class Outcome:
    status: str  # LYRICS_FOUND, LYRICS_NONE, or LYRICS_INSTRUMENTAL
    text: str = ""


NOT_FOUND = Outcome(LYRICS_NONE)


def get_params(artist: str, title: str, album: str, duration: float | None) -> dict[str, str] | None:
    """Query for /api/get, or None if the track can't be looked up that way.

    /api/get only matches when the duration is within about 2 seconds, so it
    is skipped when the duration is unknown.
    """
    if not artist.strip() or not title.strip() or not duration:
        return None
    seconds = round(duration)
    if not 1 <= seconds <= 3600:
        return None
    params = {"artist_name": artist, "track_name": title, "duration": str(seconds)}
    if album.strip():
        params["album_name"] = album
    return params


def search_params(artist: str, title: str) -> dict[str, str] | None:
    if not artist.strip() or not title.strip():
        return None
    return {"artist_name": artist, "track_name": title}


def plain_text(record: dict[str, Any]) -> str:
    """The record's plain lyrics, or its synced lyrics with the timestamps removed.

    LRC header tags such as "[offset:0]" are dropped from both.
    """
    plain = _clean(record.get("plainLyrics") or "")
    if plain:
        return plain
    return _clean(record.get("syncedLyrics") or "")


def outcome(record: dict[str, Any]) -> Outcome:
    """Interpret one LRCLIB lyrics record."""
    if record.get("instrumental"):
        return Outcome(LYRICS_INSTRUMENTAL)
    text = plain_text(record)
    return Outcome(LYRICS_FOUND, text) if text else NOT_FOUND


def _similar(a: str, b: str, threshold: float) -> bool:
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= threshold


def _title_matches(want: str, got: str) -> bool:
    a, b = normalize_title(want), normalize_title(got)
    if not a or not b:
        return False
    # Titles that both contain numbers must have the same numbers.
    na, nb = re.findall(r"\d+", a), re.findall(r"\d+", b)
    if na and nb and na != nb:
        return False
    return _similar(a, b, TITLE_THRESHOLD)


def _artist_matches(want: str, got: str) -> bool:
    wanted, found = artist_keys(want), artist_keys(got)
    return any(_similar(w, f, ARTIST_THRESHOLD) for w in wanted for f in found)


def best_search_result(
    results: Iterable[dict[str, Any]], artist: str, title: str, duration: float | None
) -> dict[str, Any] | None:
    """The search result that best fits the track, or None if none is close enough.

    A result must match the title and artist. When both durations are known,
    they must be within SEARCH_DURATION_TOLERANCE seconds; the closest wins.
    Results with lyrics win over empty ones.
    """
    best: tuple[tuple[float, int], dict[str, Any]] | None = None
    for record in results:
        if not isinstance(record, dict):
            continue
        if not _title_matches(title, str(record.get("trackName") or record.get("name") or "")):
            continue
        if not _artist_matches(artist, str(record.get("artistName") or "")):
            continue
        diff = 0.0
        other = record.get("duration")
        if duration and isinstance(other, (int, float)) and other:
            diff = abs(float(other) - duration)
            if diff > SEARCH_DURATION_TOLERANCE:
                continue
        useful = 0 if (record.get("instrumental") or plain_text(record)) else 1
        key = (useful, diff)
        if best is None or key < best[0]:
            best = (key, record)
    return best[1] if best else None
