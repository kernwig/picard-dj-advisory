"""Build the local Billboard database from downloaded source text.

This module has no Picard or Qt dependencies. The plugin handles downloads;
this module validates, aggregates, and atomically installs the resulting data.
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from threading import Event
from typing import Iterable

from . import chartdb
from .comment import CHART_ORDER
from .wikitext import api_query_url

HOT100_URL = "https://raw.githubusercontent.com/utdata/rwd-billboard-data/main/data-out/hot-100-current.csv"
CHARTSCRAPER_BASE_URL = "https://raw.githubusercontent.com/pdp2600/chartscraper/master/ChartScraper_data/"
YEAR_END_TITLE = "Billboard_Year-End_Hot_100_singles_of_{}"

# Keep this order aligned with CHART_ORDER. Filenames were verified against
# pdp2600/chartscraper's ChartScraper_data directory.
GENRE_FILES = {
    "Country": "All_Country_Songs_from_2011-04-09_to_2018-12-31.csv",
    "R&B/Hip-Hop": "All_Hip_Hop_Songs_from_1958-10-20_to_2018-12-31.csv",
    "Latin": "All_Latin_Songs_from_1986-09-20_to_2018-12-31.csv",
    "Pop": "All_Pop_Songs_from_1992-10-03_to_2018-12-31.csv",
    "Rock": "All_Rock_Songs_from_2009-06-20_to_2018-12-31.csv",
    "Dance/Electronic": "All_Dance_Electronic_Songs_from_2013-01-26_to_2018-12-31.csv",
}


@dataclass(frozen=True)
class ImportResult:
    imported: str
    weekly_count: int
    genre_counts: dict[str, int]
    year_end_count: int
    bad_years: tuple[int, ...]
    summary: str


class ImportCancelled(Exception):
    """Raised when an import is cancelled before the new database is installed."""


def year_end_years(today: date) -> list[int]:
    """Return the available year-end years, including this year in December."""
    last_year = today.year if today.month == 12 else today.year - 1
    return list(range(1959, max(1959, last_year + 1)))


def year_end_batches(years: Iterable[int], batch_size: int = 50) -> list[list[int]]:
    years = list(years)
    return [years[index : index + batch_size] for index in range(0, len(years), batch_size)]


def year_end_query_url(years: Iterable[int]) -> str:
    titles = "|".join(YEAR_END_TITLE.format(year) for year in years)
    return api_query_url({
        "action": "query",
        "titles": titles,
        "prop": "revisions",
        "rvprop": "content",
        "rvslots": "main",
        "redirects": 1,
    })


def genre_url(chart: str) -> str:
    return CHARTSCRAPER_BASE_URL + GENRE_FILES[chart]


def temporary_path(path: str | Path) -> Path:
    path = Path(path)
    return path.with_name(path.name + ".tmp")


def replace_database(path: str | Path) -> None:
    """Atomically install the completed temporary database at ``path``."""
    path = Path(path)
    os.replace(temporary_path(path), path)


def _summary(
    hot_rows: list[chartdb.ChartRow],
    genre_counts: dict[str, int],
    genre_years: list[int],
    year_end_counts: dict[int, int],
    bad_years: list[int],
) -> str:
    if hot_rows:
        hot_start = min(int(row.date[:4]) for row in hot_rows)
        hot_end = max(int(row.date[:4]) for row in hot_rows)
        hot_coverage = f"Hot {hot_start}-{hot_end}"
    else:
        hot_coverage = "Hot unavailable"

    genre_total = sum(count > 0 for count in genre_counts.values())
    if genre_total and genre_years:
        weekly = f"Weekly: {hot_coverage}, {genre_total} genre charts to {max(genre_years)}"
    else:
        weekly = f"Weekly: {hot_coverage}, no genre data"

    imported_years = sorted(year for year, count in year_end_counts.items() if count)
    if imported_years:
        year_end = f"Year-end: Hot {imported_years[0]}-{imported_years[-1]}"
    else:
        year_end = "Year-end: Hot none"
    if bad_years:
        year_end += " (missing: " + ", ".join(str(year) for year in bad_years) + ")"
    return weekly + "\n" + year_end


def build_database(
    path: str | Path,
    hot100_text: str,
    genre_texts: dict[str, str],
    year_end_wikitext: dict[int, str],
    today: date,
    *,
    replace: bool = True,
    cancel_event: Event | None = None,
) -> ImportResult:
    """Build a temporary chart database and optionally replace ``path``.

    ``replace=False`` leaves the completed database at ``path + '.tmp'`` so
    callers can close any open connections on their own thread before swapping
    it into place. A cancelled build never replaces the existing database.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = temporary_path(path)
    if temp_path.exists():
        temp_path.unlink()

    hot_rows = list(chartdb.parse_utdata_hot100(hot100_text))
    if not hot_rows:
        raise ValueError("The Hot 100 CSV contained no chart rows.")

    genre_rows: dict[str, list[chartdb.ChartRow]] = {}
    for chart in CHART_ORDER[1:]:
        text = genre_texts.get(chart)
        if text is None:
            continue
        rows = list(chartdb.parse_chartscraper(text))
        if not rows:
            raise ValueError(f"The {chart} CSV contained no chart rows.")
        genre_rows[chart] = rows

    requested_years = year_end_years(today)
    parsed_years: dict[int, list[chartdb.YearEndRow]] = {}
    bad_years = []
    for year in requested_years:
        text = year_end_wikitext.get(year)
        rows = chartdb.parse_year_end_wikitext(text) if text is not None else []
        if not chartdb.check_year_end(rows):
            bad_years.append(year)
            continue
        parsed_years[year] = rows

    imported = today.isoformat()
    genre_counts: dict[str, int] = {}
    year_end_counts: dict[int, int] = {}
    genre_dates = [row.date for rows in genre_rows.values() for row in rows]

    conn = sqlite3.connect(temp_path)
    try:
        chartdb.create_schema(conn)
        weekly_count = chartdb.add_weekly_chart(conn, "Hot", hot_rows)
        for chart in CHART_ORDER[1:]:
            if chart in genre_rows:
                genre_counts[chart] = chartdb.add_weekly_chart(conn, chart, genre_rows[chart])
        year_end_count = 0
        for year in requested_years:
            if year in parsed_years:
                count = chartdb.add_year_end_chart(conn, "Hot", year, parsed_years[year])
                year_end_counts[year] = count
                year_end_count += count
        chartdb.create_indexes(conn)
        summary = _summary(
            hot_rows,
            genre_counts,
            [int(value[:4]) for value in genre_dates],
            year_end_counts,
            bad_years,
        )
        chartdb.set_meta(conn, "imported", imported)
        chartdb.set_meta(conn, "summary", summary)
        chartdb.set_meta(conn, "schema_version", chartdb.SCHEMA_VERSION)
        conn.commit()
    except Exception:
        conn.close()
        if temp_path.exists():
            temp_path.unlink()
        raise
    else:
        conn.close()

    if cancel_event is not None and cancel_event.is_set():
        temp_path.unlink(missing_ok=True)
        raise ImportCancelled("Billboard data import cancelled.")
    if replace:
        try:
            replace_database(path)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    return ImportResult(
        imported=imported,
        weekly_count=weekly_count,
        genre_counts=genre_counts,
        year_end_count=year_end_count,
        bad_years=tuple(bad_years),
        summary=summary,
    )