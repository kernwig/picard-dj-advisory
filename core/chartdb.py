"""Billboard chart database: parse the source data, build SQLite, match tracks.

Sources and their formats are documented in docs/research/billboard-data.md.
Downloading is done elsewhere (through Picard); this module only parses text
and works with a SQLite file.
"""

from __future__ import annotations

import csv
import difflib
import io
import re
import sqlite3
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Iterable, Iterator

from .comment import CHART_ORDER, WeeklyPeak, YearEndRank
from .normalize import artist_keys, normalize_title, original_title

SCHEMA_VERSION = "1"

# Chart short names and their full Billboard names.
CHARTS = {
    "Hot": "Billboard Hot 100",
    "Country": "Hot Country Songs",
    "R&B/Hip-Hop": "Hot R&B/Hip-Hop Songs",
    "Latin": "Hot Latin Songs",
    "Pop": "Pop Airplay",
    "Rock": "Hot Rock & Alternative Songs",
    "Dance/Electronic": "Hot Dance/Electronic Songs",
}

# Fuzzy matching thresholds (difflib ratio, 0-1). Kept conservative.
TITLE_THRESHOLD = 0.90
ARTIST_THRESHOLD = 0.88


@dataclass(frozen=True)
class ChartRow:
    """One song on one weekly chart."""

    date: str  # YYYY-MM-DD, the chart's issue date
    position: int
    title: str
    artist: str


@dataclass(frozen=True)
class YearEndRow:
    rank: int
    title: str
    artist: str


# --- Parsers -----------------------------------------------------------------


def parse_utdata_hot100(text: str) -> Iterator[ChartRow]:
    """utdata/rwd-billboard-data hot-100-current.csv."""
    for r in csv.DictReader(io.StringIO(text)):
        yield ChartRow(r["chart_week"], int(r["current_week"]), r["title"], r["performer"])


def parse_chartscraper(text: str) -> Iterator[ChartRow]:
    """pdp2600/chartscraper genre chart CSV files."""
    for r in csv.DictReader(io.StringIO(text)):
        yield ChartRow(r["chart_date"], int(r["ranking"]), r["title"], r["artist"])


class _WikiTables(HTMLParser):
    """Collect the cell text of every 'wikitable' table."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._depth = 0
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._skip = 0  # inside <sup> footnote markers

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            if "wikitable" in (dict(attrs).get("class") or "") and not self._depth:
                self.tables.append([])
                self._depth = 1
            elif self._depth:
                self._depth += 1
        elif self._depth == 1 and tag == "tr":
            self._row = []
        elif self._depth == 1 and tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "sup" and self._cell is not None:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag == "table" and self._depth:
            self._depth -= 1
        elif tag == "sup" and self._skip:
            self._skip -= 1
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.tables[-1].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None and not self._skip:
            self._cell.append(data)


def _split_titles(cell: str) -> list[str]:
    """'"A" / "B"' -> ['A', 'B']; '"A"' -> ['A']."""
    parts = re.split(r'"\s*/\s*"', cell.strip())
    return [p.strip().strip('"\u201c\u201d').strip() for p in parts if p.strip('" ')]


def parse_wikipedia_year_end(html: str) -> list[YearEndRow]:
    """A rendered 'Billboard Year-End Hot 100 singles of YYYY' page.

    Handles rows with only [rank, title] (the artist cell spans rows above),
    ties (two rows with the same rank), and double A-sides in one cell.
    """
    parser = _WikiTables()
    parser.feed(html)
    if not parser.tables:
        return []
    table = max(parser.tables, key=len)
    rows: list[YearEndRow] = []
    artist = ""
    for cells in table:
        if not cells or not re.fullmatch(r"\d+", cells[0]):
            continue  # header or footer row
        rank = int(cells[0])
        if len(cells) >= 3:
            title_cell, artist = cells[1], cells[2]
        elif len(cells) == 2:
            title_cell = cells[1]  # artist carries over from the row above
        else:
            continue
        for title in _split_titles(title_cell):
            rows.append(YearEndRow(rank, title, artist))
    return rows


def check_year_end(rows: list[YearEndRow]) -> bool:
    """True if a parsed year-end chart looks complete: ranks 1-100 all present."""
    return {r.rank for r in rows} == set(range(1, 101))


# --- Building ----------------------------------------------------------------


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE weekly (
            id INTEGER PRIMARY KEY,
            chart TEXT NOT NULL,
            title TEXT NOT NULL,
            artist TEXT NOT NULL,
            peak INTEGER NOT NULL,
            peak_date TEXT NOT NULL,
            weeks INTEGER NOT NULL
        );
        CREATE TABLE year_end (
            id INTEGER PRIMARY KEY,
            chart TEXT NOT NULL,
            year INTEGER NOT NULL,
            rank INTEGER NOT NULL,
            title TEXT NOT NULL,
            artist TEXT NOT NULL
        );
        -- One row per (entry, artist key). kind is 'w' (weekly) or 'y' (year-end).
        CREATE TABLE keys (
            kind TEXT NOT NULL,
            ref INTEGER NOT NULL,
            title_key TEXT NOT NULL,
            artist_key TEXT NOT NULL
        );
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """
    )


def create_indexes(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE INDEX keys_title_artist ON keys (title_key, artist_key);
        CREATE INDEX keys_artist ON keys (artist_key);
        """
    )


def _add_keys(conn: sqlite3.Connection, kind: str, ref: int, title: str, artist: str) -> None:
    title_key = normalize_title(title)
    if not title_key:
        return
    conn.executemany(
        "INSERT INTO keys (kind, ref, title_key, artist_key) VALUES (?, ?, ?, ?)",
        [(kind, ref, title_key, a) for a in artist_keys(artist)],
    )


def add_weekly_chart(conn: sqlite3.Connection, chart: str, rows: Iterable[ChartRow]) -> int:
    """Aggregate a chart's weekly rows into one entry per song. Returns entries added.

    For each song: the best position, the first issue date it was reached,
    and the number of weeks on the chart.
    """
    songs: dict[tuple[str, str], list] = {}
    for row in rows:
        key = (row.title, row.artist)
        s = songs.get(key)
        if s is None:
            songs[key] = [row.position, row.date, {row.date}]
            continue
        s[2].add(row.date)
        if row.position < s[0] or (row.position == s[0] and row.date < s[1]):
            s[0], s[1] = row.position, row.date
    for (title, artist), (peak, peak_date, weeks) in songs.items():
        cur = conn.execute(
            "INSERT INTO weekly (chart, title, artist, peak, peak_date, weeks) VALUES (?, ?, ?, ?, ?, ?)",
            (chart, title, artist, peak, peak_date, len(weeks)),
        )
        _add_keys(conn, "w", cur.lastrowid, title, artist)
    return len(songs)


def add_year_end_chart(conn: sqlite3.Connection, chart: str, year: int, rows: Iterable[YearEndRow]) -> int:
    count = 0
    for row in rows:
        cur = conn.execute(
            "INSERT INTO year_end (chart, year, rank, title, artist) VALUES (?, ?, ?, ?, ?)",
            (chart, year, row.rank, row.title, row.artist),
        )
        _add_keys(conn, "y", cur.lastrowid, row.title, row.artist)
        count += 1
    return count


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


# --- Matching ----------------------------------------------------------------


@dataclass(frozen=True)
class WeeklyMatch:
    id: int
    chart: str
    title: str
    artist: str
    peak: int
    peak_date: str
    weeks: int

    def as_peak(self) -> WeeklyPeak:
        return WeeklyPeak(self.chart, self.peak, int(self.peak_date[:4]))


@dataclass(frozen=True)
class YearEndMatch:
    id: int
    chart: str
    year: int
    rank: int
    title: str
    artist: str

    def as_rank(self) -> YearEndRank:
        return YearEndRank(self.chart, self.year, self.rank)


@dataclass
class ChartMatches:
    weekly: list[WeeklyMatch]
    year_end: list[YearEndMatch]
    # True when the track is a remix with no chart history of its own, and
    # these are the original song's entries.
    from_original: bool = False


def _numbers(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\d+", text))


def _similar_titles(a: str, b: str) -> bool:
    """Fuzzy title match. Titles that both contain numbers must have the same
    numbers, so "beat box 2" never matches "beat box 3"."""
    na, nb = _numbers(a), _numbers(b)
    if na and nb and na != nb:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= TITLE_THRESHOLD


def _find_refs(conn: sqlite3.Connection, title_key: str, artists: list[str]) -> set[tuple[str, int]]:
    marks = ",".join("?" * len(artists))
    exact = conn.execute(
        f"SELECT kind, ref FROM keys WHERE title_key = ? AND artist_key IN ({marks})",
        [title_key, *artists],
    ).fetchall()
    if exact:
        return set(exact)

    found: set[tuple[str, int]] = set()
    # Same artist, slightly different title.
    for kind, ref, cand in conn.execute(
        f"SELECT kind, ref, title_key FROM keys WHERE artist_key IN ({marks})", artists
    ):
        if _similar_titles(title_key, cand):
            found.add((kind, ref))
    if found:
        return found
    # Same title, slightly different artist.
    for kind, ref, cand in conn.execute(
        "SELECT kind, ref, artist_key FROM keys WHERE title_key = ?", (title_key,)
    ):
        if any(difflib.SequenceMatcher(None, a, cand).ratio() >= ARTIST_THRESHOLD for a in artists):
            found.add((kind, ref))
    return found


def match(conn: sqlite3.Connection, artist: str, title: str) -> ChartMatches:
    """Chart entries for a track: the best weekly entry per chart, and every year-end rank.

    A remix is matched as itself first. If the remix has no chart history,
    the original song's history is used.
    """
    title_key = normalize_title(title)
    artists = artist_keys(artist)
    if not title_key or not artists:
        return ChartMatches([], [])
    refs = _find_refs(conn, title_key, artists)
    from_original = False
    if not refs:
        original = original_title(title)
        if original and original != title_key:
            refs = _find_refs(conn, original, artists)
            from_original = bool(refs)
    weekly_ids = [ref for kind, ref in refs if kind == "w"]
    year_end_ids = [ref for kind, ref in refs if kind == "y"]

    best: dict[str, WeeklyMatch] = {}
    if weekly_ids:
        marks = ",".join("?" * len(weekly_ids))
        for row in conn.execute(
            f"SELECT id, chart, title, artist, peak, peak_date, weeks FROM weekly WHERE id IN ({marks})",
            weekly_ids,
        ):
            m = WeeklyMatch(*row)
            current = best.get(m.chart)
            if current is None or (m.peak, m.peak_date) < (current.peak, current.peak_date):
                best[m.chart] = m

    year_end: dict[tuple[str, int], YearEndMatch] = {}
    if year_end_ids:
        marks = ",".join("?" * len(year_end_ids))
        for row in conn.execute(
            f"SELECT id, chart, year, rank, title, artist FROM year_end WHERE id IN ({marks})",
            year_end_ids,
        ):
            m = YearEndMatch(*row)
            current = year_end.get((m.chart, m.year))
            if current is None or m.rank < current.rank:
                year_end[(m.chart, m.year)] = m

    def chart_rank(chart: str) -> int:
        return CHART_ORDER.index(chart) if chart in CHART_ORDER else len(CHART_ORDER)

    weekly = sorted(best.values(), key=lambda m: (m.peak, chart_rank(m.chart)))
    ye = sorted(year_end.values(), key=lambda m: (m.year, chart_rank(m.chart)))
    return ChartMatches(weekly, ye, from_original)
