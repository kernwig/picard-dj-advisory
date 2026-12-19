import sqlite3
from pathlib import Path

import pytest

from core.chartdb import (
    ChartRow,
    YearEndRow,
    add_weekly_chart,
    add_year_end_chart,
    check_year_end,
    create_indexes,
    create_schema,
    get_meta,
    match,
    parse_chartscraper,
    parse_utdata_hot100,
    parse_year_end_wikitext,
    set_meta,
)
from core.comment import WeeklyPeak, YearEndRank
from core.wikitext import pages_from_response

UTDATA = """chart_week,current_week,title,performer,last_week,peak_pos,wks_on_chart,wks_at_no1
1987-01-03,12,Walk Like An Egyptian,Bangles,15,12,8,NA
1987-01-10,5,Walk Like An Egyptian,Bangles,12,5,9,NA
1987-12-26,1,Walk Like An Egyptian,Bangles,5,1,10,NA
1988-01-02,1,Walk Like An Egyptian,Bangles,1,1,11,NA
1995-08-05,1,Gangsta's Paradise,Coolio Featuring L.V.,NA,1,1,NA
1970-03-07,1,Bridge Over Troubled Water,Simon & Garfunkel,NA,1,1,NA
2021-01-02,9,Stay,The Kid LAROI & Justin Bieber,NA,9,1,NA
"""

CHARTSCRAPER = """,ranking,artist,title,last_week_rank,peak_position,weeks_on_chart,chart_date
1995-08-05_1,3,Shania Twain,Any Man Of Mine,0,3,1,1995-08-05
1995-08-12_1,1,Shania Twain,Any Man Of Mine,3,1,2,1995-08-12
"""

YEAR_END_WIKITEXT = """{| class="wikitable"
! No.
! Title
! Artist(s)
|-
| 1 || "Candle in the Wind 1997" / "Something About the Way You Look Tonight" || Elton John
|-
| 2 || "Another Elton Song"
|-
| 3 || "Walk Like an Egyptian" || The Bangles
|-
| 3 || "Tied Song" || Someone
|}
"""


@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:")
    create_schema(conn)
    add_weekly_chart(conn, "Hot", parse_utdata_hot100(UTDATA))
    add_weekly_chart(conn, "Country", parse_chartscraper(CHARTSCRAPER))
    add_year_end_chart(conn, "Hot", 1987, [YearEndRow(1, "Walk Like an Egyptian", "The Bangles")])
    add_year_end_chart(conn, "Hot", 1988, [YearEndRow(40, "Walk Like an Egyptian", "Bangles")])
    create_indexes(conn)
    return conn


def test_parse_year_end_wikitext():
    rows = parse_year_end_wikitext(YEAR_END_WIKITEXT)
    assert rows == [
        YearEndRow(1, "Candle in the Wind 1997", "Elton John"),
        YearEndRow(1, "Something About the Way You Look Tonight", "Elton John"),
        YearEndRow(2, "Another Elton Song", "Elton John"),
        YearEndRow(3, "Walk Like an Egyptian", "The Bangles"),
        YearEndRow(3, "Tied Song", "Someone"),
    ]


def test_parse_real_year_end_api_fixture():
    path = Path(__file__).parent / "fixtures" / "wikipedia" / "year_end_2024_1975.json"
    pages = pages_from_response(path.read_text(encoding="utf-8"))
    for title in ("Billboard Year-End Hot 100 singles of 1975", "Billboard Year-End Hot 100 singles of 2024"):
        rows = parse_year_end_wikitext(pages[title])
        assert check_year_end(rows)


def test_check_year_end():
    full = [YearEndRow(r, f"T{r}", "A") for r in range(1, 101)]
    assert check_year_end(full)
    assert not check_year_end(full[:-1])
    assert check_year_end(full + [YearEndRow(100, "Tie", "B")])


def test_weekly_aggregation(db):
    row = db.execute(
        "SELECT peak, peak_date, weeks FROM weekly WHERE title = 'Walk Like An Egyptian'"
    ).fetchone()
    # Best position 1, first reached on the 1987-12-26 issue, 4 weeks on chart.
    assert row == (1, "1987-12-26", 4)


def test_exact_match_with_different_spelling(db):
    m = match(db, "The Bangles", "Walk Like an Egyptian")
    assert [w.as_peak() for w in m.weekly] == [WeeklyPeak("Hot", 1, 1987)]
    assert [y.as_rank() for y in m.year_end] == [YearEndRank("Hot", 1987, 1), YearEndRank("Hot", 1988, 40)]


def test_match_ignores_featured_artist_and_remaster(db):
    m = match(db, "Coolio feat. L.V.", "Gangsta's Paradise (Remastered)")
    assert [w.as_peak() for w in m.weekly] == [WeeklyPeak("Hot", 1, 1995)]


def test_match_primary_artist_of_collaboration(db):
    assert match(db, "The Kid LAROI", "Stay").weekly[0].peak == 9


def test_whole_credit_for_duo(db):
    assert match(db, "Simon and Garfunkel", "Bridge Over Troubled Water").weekly[0].peak == 1


def test_fuzzy_title(db):
    m = match(db, "Bangles", "Walk Like a Egyptian")
    assert m.weekly and m.weekly[0].peak == 1


def test_fuzzy_artist(db):
    m = match(db, "Shania Twian", "Any Man of Mine")
    assert [w.as_peak() for w in m.weekly] == [WeeklyPeak("Country", 1, 1995)]


def test_fuzzy_title_numbers_must_agree():
    conn = sqlite3.connect(":memory:")
    create_schema(conn)
    add_weekly_chart(conn, "Hot", [ChartRow("2020-01-04", 50, "Beat Box 3", "SpotemGottem")])
    create_indexes(conn)
    assert match(conn, "SpotemGottem", "Beat Box 2").weekly == []
    assert match(conn, "SpotemGottem", "Beat Box  3").weekly[0].peak == 50


def test_different_version_does_not_match(db):
    assert match(db, "Bangles", "Walk Like an Egyptian (Live)").weekly == []


def test_uncharted_remix_gets_original_history(db):
    m = match(db, "The Bangles", "Walk Like an Egyptian (Extended Dance Mix)")
    assert m.from_original
    assert [w.as_peak() for w in m.weekly] == [WeeklyPeak("Hot", 1, 1987)]


def test_charted_remix_uses_its_own_history():
    conn = sqlite3.connect(":memory:")
    create_schema(conn)
    add_weekly_chart(
        conn,
        "Hot",
        [
            ChartRow("1996-08-03", 1, "Macarena (Bayside Boys Mix)", "Los Del Rio"),
            ChartRow("1995-09-02", 80, "Macarena", "Los Del Rio"),
        ],
    )
    create_indexes(conn)
    m = match(conn, "Los Del Rio", "Macarena (Bayside Boys Mix)")
    assert not m.from_original
    assert [w.as_peak() for w in m.weekly] == [WeeklyPeak("Hot", 1, 1996)]


def test_no_match(db):
    m = match(db, "Nobody", "Nothing")
    assert m.weekly == [] and m.year_end == []


def test_meta(db):
    set_meta(db, "imported", "2026-11-24")
    assert get_meta(db, "imported") == "2026-11-24"
    assert get_meta(db, "missing") is None
