"""Find cursing and profanity in lyrics using two editable word lists."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

PROFANITY = "P"
CURSING = "C"
CLEAN = "-"


def parse_word_list(lines: Iterable[str]) -> list[str]:
    """Read a word list: one word or phrase per line, '#' starts a comment."""
    words: list[str] = []
    for line in lines:
        word = line.split("#", 1)[0].strip().lower()
        if word and word not in words:
            words.append(word)
    return words


def _pattern(words: Iterable[str]) -> re.Pattern[str] | None:
    # Longest first, so "motherfucker" wins over "fucker" at the same position.
    ordered = sorted(set(words), key=len, reverse=True)
    if not ordered:
        return None
    alternation = "|".join(re.escape(w) for w in ordered)
    return re.compile(r"\b(?:" + alternation + r")\b", re.IGNORECASE)


@dataclass
class LanguageResult:
    """Words found, lowercased, in order of first appearance."""

    profanity: list[str] = field(default_factory=list)
    cursing: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def level(self) -> str:
        if self.profanity:
            return PROFANITY
        if self.cursing:
            return CURSING
        return CLEAN


class Detector:
    """Detect words from both lists. A word on both lists counts as profanity."""

    def __init__(self, cursing: Iterable[str], profanity: Iterable[str]):
        self._profanity = set(w.lower() for w in profanity)
        self._cursing = set(w.lower() for w in cursing) - self._profanity
        self._re = _pattern(self._profanity | self._cursing)

    def detect(self, lyrics: str) -> LanguageResult:
        result = LanguageResult()
        if not self._re or not lyrics:
            return result
        for match in self._re.finditer(lyrics):
            word = match.group(0).lower()
            result.counts[word] = result.counts.get(word, 0) + 1
            target = result.profanity if word in self._profanity else result.cursing
            if word not in target:
                target.append(word)
        return result

    def spans(self, lyrics: str) -> list[tuple[int, int, str]]:
        """Where each word was found, for highlighting: (start, end, PROFANITY or CURSING)."""
        if not self._re or not lyrics:
            return []
        return [
            (m.start(), m.end(), PROFANITY if m.group(0).lower() in self._profanity else CURSING)
            for m in self._re.finditer(lyrics)
        ]


def mask(word: str) -> str:
    """First letter, uppercased, then two asterisks: 'hell' -> 'H**'."""
    return word[0].upper() + "**"


def masked_words(profanity: Iterable[str], cursing: Iterable[str]) -> list[str]:
    """Masked entries for the comment: profanity first, then cursing.

    Words with the same first letter merge into one entry. A letter already
    listed for profanity is not repeated for cursing.
    """
    entries: list[str] = []
    for word in list(profanity) + list(cursing):
        entry = mask(word)
        if entry not in entries:
            entries.append(entry)
    return entries
