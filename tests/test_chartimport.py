from datetime import date
import sqlite3
from threading import Event
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from core.chartdb import get_meta, match
from core.chartimport import (
    GENRE_FILES,
    YEAR_END_TITLE,
    ImportCancelled,
    build_database,
    genre_url,
    year_end_batches,
    year_end_query_url,
    year_end_years,
)
from core.comment import CHART_ORDER, WeeklyPeak
from core.wikitext import pages_from_response


HOT100 = """chart_week,current_week,title,performer,last_week,peak_pos,wks_on_chart,wks_at_no1
1960-01-02,1,Test Song,Test Artist,NA,1,1,NA
"""

GENRE = """,ranking,artist,title,last_week_rank,peak_position,weeks_on_chart,chart_date
1960-01-02_1,2,Test Artist,Test Song,0,2,1,1960-01-02
"""

INCOMPLETE_YEAR_END = """{| class="wikitable"
! No.
! Title
! Artist(s)
|-
| 1 || "Year End Song" || Year End Artist
|}
"""
FULL_YEAR_END = """{| class="wikitable"
|-
! No. !! Title !! Artist(s)
""" + "\n".join(f"|-\n| {rank} || Song {rank} || Artist" for rank in range(1, 101)) + "\n|}"


def test_build_database_creates_matchable_database_and_metadata(tmp_path):
    path = tmp_path / "charts.db"
    result = build_database(
        path,
        HOT100,
        {"Country": GENRE},
        {},
        date(1961, 1, 1),
    )

    conn = sqlite3.connect(path)
    try:
        assert match(conn, "Test Artist", "Test Song").weekly[0].as_peak() == WeeklyPeak("Hot", 1, 1960)
        assert get_meta(conn, "imported") == result.imported
        assert get_meta(conn, "summary") == result.summary
        assert get_meta(conn, "schema_version") is not None
    finally:
        conn.close()
    assert result.weekly_count == 1
    assert result.genre_counts == {"Country": 1}
    assert result.year_end_count == 0


def test_build_database_imports_valid_year_end_wikitext(tmp_path):
    result = build_database(
        tmp_path / "charts.db",
        HOT100,
        {},
        {1959: FULL_YEAR_END},
        date(1960, 1, 1),
    )
    assert result.year_end_count == 100
    assert result.bad_years == ()
    conn = sqlite3.connect(tmp_path / "charts.db")
    try:
        assert match(conn, "Artist", "Song 1").year_end[0].rank == 1
    finally:
        conn.close()


def test_incomplete_year_end_is_skipped_and_reported(tmp_path):
    result = build_database(
        tmp_path / "charts.db",
        HOT100,
        {},
        {1959: INCOMPLETE_YEAR_END},
        date(1961, 1, 1),
    )

    assert result.bad_years == (1959, 1960)
    assert "missing: 1959, 1960" in result.summary
    conn = sqlite3.connect(tmp_path / "charts.db")
    try:
        assert conn.execute("SELECT COUNT(*) FROM year_end").fetchone()[0] == 0
    finally:
        conn.close()


def test_replacement_is_atomic_and_removes_temporary_file(tmp_path):
    path = tmp_path / "charts.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE old_data (value TEXT)")
    conn.execute("INSERT INTO old_data VALUES ('old')")
    conn.commit()
    conn.close()

    result = build_database(path, HOT100, {}, {}, date(1961, 1, 1))

    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM weekly").fetchone()[0] == 1
        assert get_meta(conn, "imported") == result.imported
    finally:
        conn.close()
    assert not (tmp_path / "charts.db.tmp").exists()


def test_cancelled_build_keeps_existing_database(tmp_path):
    path = tmp_path / "charts.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE old_data (value TEXT)")
    conn.execute("INSERT INTO old_data VALUES ('old')")
    conn.commit()
    conn.close()
    cancelled = Event()
    cancelled.set()

    with pytest.raises(ImportCancelled):
        build_database(path, HOT100, {}, {}, date(1961, 1, 1), cancel_event=cancelled)

    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT value FROM old_data").fetchone()[0] == "old"
    finally:
        conn.close()
    assert not (tmp_path / "charts.db.tmp").exists()


def test_year_end_years_include_current_year_only_in_december():
    assert year_end_years(date(2026, 11, 30)) == list(range(1959, 2026))
    assert year_end_years(date(2026, 12, 1)) == list(range(1959, 2027))


def test_year_end_batches_use_at_most_fifty_titles():
    assert year_end_batches(range(1959, 2026)) == [list(range(1959, 2009)), list(range(2009, 2026))]


def test_year_end_query_url_requests_pages_wikitext():
    query = parse_qs(urlparse(year_end_query_url([1959, 1960])).query)
    assert query["action"] == ["query"]
    assert query["titles"] == [f"{YEAR_END_TITLE.format(1959)}|{YEAR_END_TITLE.format(1960)}"]
    assert query["prop"] == ["revisions"]
    assert query["rvprop"] == ["content"]
    assert query["rvslots"] == ["main"]
    assert query["redirects"] == ["1"]
    assert query["formatversion"] == ["2"]
    assert query["maxlag"] == ["5"]


def test_year_end_api_fixture_splits_year_pages():
    fixture = Path(__file__).parent / "fixtures" / "wikipedia" / "year_end_2024_1975.json"
    pages = pages_from_response(fixture.read_text(encoding="utf-8"))
    assert pages[YEAR_END_TITLE.format(1975)] == pages["Billboard Year-End Hot 100 singles of 1975"]
    assert pages[YEAR_END_TITLE.format(2024)] == pages["Billboard Year-End Hot 100 singles of 2024"]


def test_genre_urls_cover_all_non_hot_charts_in_chart_order():
    assert list(GENRE_FILES) == list(CHART_ORDER[1:])
    assert set(GENRE_FILES.values()) == {
        "All_Country_Songs_from_2011-04-09_to_2018-12-31.csv",
        "All_Hip_Hop_Songs_from_1958-10-20_to_2018-12-31.csv",
        "All_Latin_Songs_from_1986-09-20_to_2018-12-31.csv",
        "All_Pop_Songs_from_1992-10-03_to_2018-12-31.csv",
        "All_Rock_Songs_from_2009-06-20_to_2018-12-31.csv",
        "All_Dance_Electronic_Songs_from_2013-01-26_to_2018-12-31.csv",
    }
    assert len({genre_url(chart) for chart in GENRE_FILES}) == 6
    assert all("/ChartScraper_data/" in genre_url(chart) for chart in GENRE_FILES)
    assert YEAR_END_TITLE.format(1987) == "Billboard_Year-End_Hot_100_singles_of_1987"