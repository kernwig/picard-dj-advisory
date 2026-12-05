"""Find Claude quote matches in lyrics and resolve overlapping highlight spans."""

from __future__ import annotations

from collections import defaultdict

from .language import CURSING, PROFANITY

SUBSTANCE = "substance"
THEME = "theme"

_PRIORITY = {PROFANITY: 0, CURSING: 1, SUBSTANCE: 2, THEME: 3}


def _tokens(text: str) -> list[tuple[str, int, int]]:
    tokens: list[tuple[str, int, int]] = []
    start = None
    chars: list[str] = []
    for index, char in enumerate(text):
        if char.isalnum():
            if start is None:
                start = index
            chars.append(char.lower())
        elif start is not None:
            tokens.append(("".join(chars), start, index))
            start = None
            chars = []
    if start is not None:
        tokens.append(("".join(chars), start, len(text)))
    return tokens


def find_quote(text: str, quote: str) -> list[tuple[int, int]]:
    """Return all lyric spans matching the quote, ignoring case and punctuation."""
    lyric_tokens = _tokens(text)
    quote_tokens = [token for token, _start, _end in _tokens(quote)]
    if not quote_tokens or len(quote_tokens) > len(lyric_tokens):
        return []
    matches = []
    width = len(quote_tokens)
    for index in range(len(lyric_tokens) - width + 1):
        candidate = lyric_tokens[index:index + width]
        if [token for token, _start, _end in candidate] == quote_tokens:
            matches.append((candidate[0][1], candidate[-1][2]))
    return matches


def paint(text: str, spans: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """Resolve highlight overlaps to sorted, non-overlapping spans by category priority."""
    events: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for start, end, kind in spans:
        if kind not in _PRIORITY or start < 0 or end > len(text) or start >= end:
            continue
        events[start][kind] += 1
        events[end][kind] -= 1
    positions = sorted(events)
    active: dict[str, int] = defaultdict(int)
    painted: list[tuple[int, int, str]] = []
    for index, position in enumerate(positions[:-1]):
        for kind, change in events[position].items():
            active[kind] += change
            if active[kind] <= 0:
                active.pop(kind, None)
        next_position = positions[index + 1]
        if not active:
            continue
        kind = min(active, key=_PRIORITY.__getitem__)
        if painted and painted[-1][1] == position and painted[-1][2] == kind:
            previous_start, _previous_end, previous_kind = painted[-1]
            painted[-1] = (previous_start, next_position, previous_kind)
        else:
            painted.append((position, next_position, kind))
    return painted