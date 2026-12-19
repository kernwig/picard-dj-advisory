import json
from pathlib import Path

import pytest

from core.chartdb import ChartMatches, WeeklyMatch, YearEndMatch
from core.comment import Findings, build_code, build_details
from core.wikitext import pages_from_response
from core import wikicharts as wc
from core.wikicharts import (
    Candidate,
    WikiCharts,
    WikiWeekly,
    WikiYearEnd,
    _short_chart,
    check_claude_answer,
    choose_article,
    claude_answer,
    claude_excerpt,
    claude_request_body,
    fetch_candidates,
    from_json,
    genre_charts,
    merge,
    parse_article,
    pick_article,
    to_json,
    union_genres,
    versions,
)

FIXTURES = Path(__file__).parent / "fixtures" / "wikipedia"


def _page(filename, title):
    return pages_from_response((FIXTURES / filename).read_text(encoding="utf-8"))[title]


def _parse(filename, title, artist):
    return parse_article(_page(filename, title), artist, title)


def _comment_words(merged):
    findings = Findings(
        weekly=[entry.as_peak() for entry in merged.weekly],
        year_end=[entry.as_rank() for entry in merged.year_end],
    )
    return build_details(findings), build_code(findings)[0]


def _chart_rows(wiki):
    return (
        [(entry.chart, entry.peak, entry.year) for entry in wiki.weekly],
        [(entry.chart, entry.year, entry.rank) for entry in wiki.year_end],
    )


# --- Finding the article ---------------------------------------------------------


def test_pick_article_requires_matching_title_and_artist():
    candidates = [
        {"pageid": 1, "title": "High Road (song)", "description": "2024 song by another artist"},
        {"pageid": 2, "title": "High Road (Zach Bryan song)", "description": "2024 song by Zach Bryan"},
    ]
    found = pick_article(candidates, "Zach Bryan", "High Road")
    assert found == Candidate(2, "High Road (Zach Bryan song)", "2024 song by Zach Bryan", candidates[1])
    assert found.described
    assert pick_article(candidates[:1], "Zach Bryan", "High Road") is None
    assert pick_article(candidates[1:], "Zach Bryan", "Low Road") is None


def test_pick_article_accepts_short_title_suffix_and_infobox_artist():
    found = pick_article(
        [{"pageid": 17, "title": "Song Title (song)", "artist": "The Artist"}],
        "The Artist",
        "Song Title",
    )
    assert found and found.pageid == 17


def test_fetch_candidates_takes_a_described_page_alone():
    candidates = [
        {"pageid": 1, "title": "High Road", "description": "1990 song"},
        {"pageid": 2, "title": "High Road (Zach Bryan song)", "description": "2024 single by Zach Bryan"},
    ]
    found = fetch_candidates(candidates, "Zach Bryan", "High Road")
    assert [(c.pageid, c.described) for c in found] == [(2, True)]


def test_fetch_candidates_accepts_recording_titles_but_keeps_version_markers():
    candidates = [
        {"pageid": 1, "title": "I Will Always Love You", "description": "1974 single by Dolly Parton"},
        {"pageid": 9, "title": "I Will Always Love You (Whitney Houston recording)", "description": "1992 single by Whitney Houston"},
    ]
    assert [c.pageid for c in fetch_candidates(candidates, "Whitney Houston", "I Will Always Love You")] == [9]
    taylor = [{"pageid": 3, "title": "All Too Well (Taylor's Version)", "description": "2021 song by Taylor Swift"}]
    assert [c.pageid for c in fetch_candidates(taylor, "Taylor Swift", "All Too Well (Taylor's Version)")] == [3]
    assert fetch_candidates(taylor, "Taylor Swift", "All Too Well") == []


def test_fetch_candidates_takes_up_to_three_title_matches_when_no_description_names_the_artist():
    candidates = [
        {"pageid": 1, "title": "Misty (song)", "description": "1954 instrumental with lyrics added in 1959"},
        {"pageid": 2, "title": "Misty Mountain Hop", "description": "1971 song by Led Zeppelin"},
        {"pageid": 3, "title": "Misty (Kate Bush song)", "description": "2011 song by Kate Bush"},
        {"pageid": 4, "title": "Misty", "description": "Disambiguation page"},
        {"pageid": 5, "title": "Misty (film)", "description": "1961 film"},
    ]
    found = fetch_candidates(candidates, "Ray Stevens", "Misty")
    assert [(c.pageid, c.described) for c in found] == [(1, False), (3, False), (4, False)]


def test_choose_article_prefers_a_page_with_the_artists_version():
    misty = _page("misty.json", "Misty (song)")
    other = "{{Infobox song|artist=Kate Bush}}\n==Charts==\n"
    pages = [(Candidate(3, "Misty (Kate Bush song)"), other), (Candidate(1, "Misty (song)"), misty)]
    candidate, _text, parsed = choose_article(pages, "Ray Stevens")
    assert candidate.pageid == 1 and parsed.charts.artist == "Ray Stevens"


def test_choose_article_returns_the_first_page_needing_claude_or_none():
    misty = _page("misty.json", "Misty (song)")
    candidate, _text, parsed = choose_article([(Candidate(1, "Misty (song)"), misty)], "Sarah Vaughan")
    assert candidate.pageid == 1 and parsed.charts is None and parsed.fallback == wc.FALLBACK_NO_VERSION
    assert choose_article([(Candidate(1, "Misty (song)"), None)], "Sarah Vaughan") is None


# --- Chart names -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "chart"),
    [
        ("US Billboard Hot 100", "Hot"),
        ("US [[Billboard Hot 100|''Billboard'' Hot 100]]", "Hot"),
        ("US Hot Country Singles & Tracks (Billboard)", "Country"),
        ("US ''Billboard'' Hot Country Singles", "Country"),
        ("US Hot Black Singles (Billboard)", "R&B/Hip-Hop"),
        ("US Hot Latin Tracks (Billboard)", "Latin"),
        ("US Mainstream Top 40 (Billboard)", "Pop"),
        ("US ''Billboard'' [[Easy Listening]]<ref>Whitburn</ref>", "Pop"),
        ("US Modern Rock Tracks (Billboard)", "Rock"),
        ("US Dance Club Play (Billboard)", "Dance/Electronic"),
        ("US 12-inch Singles Sales (Billboard)", None),
        ("US Cash Box Top 100", None),
        ("US [[Hot Latin Songs]]", "Latin"),
        ("US Hot Country Singles (Cash Box)", None),
        ("Canada Billboard Hot 100", None),
    ],
)
def test_hand_written_chart_label_mapping(label, chart):
    assert _short_chart(label) == chart


@pytest.mark.parametrize(
    "name, chart",
    [
        ("Billboardhot100", "Hot"),
        ("US Billboard Hot Country Singles", "Country"),
        ("US Hot Latin Songs", "Latin"),
        ("Hot Latin Songs", "Latin"),
        ("Billboard Hot 100", "Hot"),
        ("Hot Country Songs chart", "Country"),
        ("US Hot Country Singles (Cash Box)", None),
        ("Cash Box Top 100", None),
        ("UK Singles", None),
    ],
)
def test_claude_chart_names_follow_the_table_rule(name, chart):
    assert wc._claude_chart(name) == chart


def test_claude_prompt_allows_us_rows_without_the_word_billboard():
    assert "US Hot Latin Songs" in wc.CLAUDE_SYSTEM and "another publisher" in wc.CLAUDE_SYSTEM


@pytest.mark.parametrize(
    ("chart_id", "chart"),
    [
        ("Billboardhot100", "Hot"),
        ("Billboardcountryairplay", "Country"),
        ("Billboardrhythmic", "R&B/Hip-Hop"),
        ("Billboardadultcontemporary", "Pop"),
        ("Billboardalternativesongs", "Rock"),
        ("Billboardhotalternativesongs", "Rock"),
        ("Billboarddanceclubplay", "Dance/Electronic"),
        ("Billboardglobal200", None),
        ("Billboardcanadianhot100", None),
        ("Billboardalternative", None),  # not a real ID
    ],
)
def test_single_chart_ids_follow_wikipedias_module(chart_id, chart):
    assert _short_chart(chart_id, is_template=True) == chart


def test_genre_map_covers_all_six_genre_charts():
    assert genre_charts(["Country", "hip-hop", "reggaeton", "alternative rock", "house", "pop"]) == {
        "Country", "R&B/Hip-Hop", "Latin", "Pop", "Rock", "Dance/Electronic",
    }
    assert genre_charts([]) == set()


# --- Real articles ---------------------------------------------------------------


def test_high_road_real_article_gives_the_expected_comment():
    parsed = _parse("high_road.json", "High Road (Zach Bryan song)", "Zach Bryan")
    wiki = parsed.charts
    assert parsed.fallback == "" and parsed.unknown == ["Billboardglobal200"]
    assert wiki.genres == wiki.tag_genres == ["Country"]
    assert _chart_rows(wiki) == (
        [("Country", 6, 2024), ("Rock", 6, 2024), ("Hot", 29, 2024)],
        [("Rock", 2025, 20), ("Country", 2025, 59)],
    )
    merged = merge(None, wiki, [])
    assert [entry.chart for entry in merged.weekly] == ["Country", "Hot"]  # Rock dropped for genre Country
    assert [entry.chart for entry in merged.year_end] == ["Country"]
    assert _comment_words(merged) == (["2024#6Country", "2025YE#59Country"], "6")


def test_she_drives_me_crazy_hand_written_rows():
    parsed = _parse("she_drives_me_crazy.json", "She Drives Me Crazy", "Fine Young Cannibals")
    wiki = parsed.charts
    assert parsed.fallback == ""
    assert wiki.genres == ["Dance-rock", "funk", "soul", "pop"]
    weekly, year_end = _chart_rows(wiki)
    # Cash Box, Dance Music Report and the Canadian rows are skipped.
    assert weekly == [("Hot", 1, 1989), ("Dance/Electronic", 1, 1989), ("Rock", 5, 1989), ("R&B/Hip-Hop", 54, 1989)]
    assert ("Hot", 1989, 18) in year_end
    # Kept or dropped according to the genres.
    soul_only = WikiCharts(wiki.article, ["Soul"], wiki.artist, wiki.weekly, wiki.year_end)
    assert [entry.chart for entry in merge(None, soul_only, []).weekly] == ["Hot", "R&B/Hip-Hop"]
    assert [entry.chart for entry in merge(None, wiki, []).weekly] == ["Hot", "Dance/Electronic", "Rock", "R&B/Hip-Hop"]


def test_misty_has_two_versions():
    found = versions(_page("misty.json", "Misty (song)"))
    assert [(v.artist, v.genres) for v in found] == [("Johnny Mathis", []), ("Ray Stevens", ["Country"])]


def test_misty_johnny_mathis_version():
    parsed = _parse("misty.json", "Misty (song)", "Johnny Mathis")
    wiki = parsed.charts
    assert parsed.fallback == ""
    assert [(e.chart, e.peak, e.year, e.approximate) for e in wiki.weekly] == [
        ("R&B/Hip-Hop", 10, 1959, True), ("Hot", 12, 1959, True),
    ]
    assert wiki.year_end == []  # none of Ray Stevens' rows
    merged = merge(None, wiki, [])
    assert len(merged.weekly) == 2  # no genre, so nothing dropped; both stay in the review dialog
    assert _comment_words(merged) == (["1959#10R&B"], "-")


def test_misty_ray_stevens_version():
    parsed = _parse("misty.json", "Misty (song)", "Ray Stevens")
    wiki = parsed.charts
    assert parsed.fallback == ""
    assert _chart_rows(wiki) == (
        [("Country", 3, 1975), ("Pop", 8, 1975), ("Hot", 14, 1975)],  # Easy Listening is Pop
        [("Hot", 1975, 91)],
    )
    merged = merge(None, wiki, [])
    assert [entry.chart for entry in merged.weekly] == ["Country", "Hot"]  # Pop dropped for genre Country
    assert _comment_words(merged) == (["1975#3Country", "1975YE#91Hot"], "3")


def test_misty_another_artist_asks_for_claude():
    parsed = _parse("misty.json", "Misty (song)", "Sarah Vaughan")
    assert parsed.charts is None and parsed.fallback == wc.FALLBACK_NO_VERSION


# --- Parser rules -----------------------------------------------------------------

WEEKLY_TABLE = """{| class="wikitable"
! Chart (%s)
! Peak<br />position
|-
%s
|}
"""


def _article(rows, year="1990", infobox="{{Infobox song|artist=[[A Band]]|genre=[[Pop music|Pop]]}}", heading="===Weekly charts==="):
    return f"{infobox}\nLead.\n==Charts==\n{heading}\n" + WEEKLY_TABLE % (year, rows)


def test_parser_marks_multi_year_weekly_headers_approximate():
    wiki = parse_article(_article("! US Billboard Hot 100\n| 5", "1988–1989"), "A Band", "Song").charts
    assert wiki.weekly == [WikiWeekly("Hot", 5, 1988, 0, True, "US Billboard Hot 100", year_to=1989)]


@pytest.mark.parametrize(
    "text, span",
    [("Chart (1975)", (1975, 0)), ("Chart (1981–1983)", (1981, 1983)), ("Chart (1959–60)", (1959, 1960)),
     ("Chart (1999–00)", (1999, 2000)), ("Chart (2019-2020)", (2019, 2020)), ("Chart", (None, 0))],
)
def test_year_from_text_gives_the_range(text, span):
    assert wc._year_from_text(text) == span


def _ranged(chart="Pop", year=1982, year_to=1983, label="US Billboard Adult Contemporary"):
    return WikiWeekly(chart, 5, year, 0, True, label, year_to=year_to)


def test_range_year_comes_from_the_local_hot_100_peak():
    local = ChartMatches([WeeklyMatch(1, "Hot", "Africa", "Toto", 1, "1983-02-05", 22)], [])
    merged = wc.merge(local, WikiCharts("Africa (song)", weekly=[_ranged()]), [])
    pop = next(m for m in merged.weekly if m.chart == "Pop")
    assert (pop.peak_date, pop.approximate, pop.year_from, pop.year_to) == ("1983-01-01", True, 1982, 1983)


def test_range_year_falls_back_to_year_end_hot_100_then_the_first_year():
    wiki = WikiCharts("Down Under (song)", weekly=[_ranged("Hot", 1981, 1983, "Billboardhot100")],
                      year_end=[WikiYearEnd("Hot", 1983, 4)])
    assert wc.merge(None, wiki, []).weekly[0].peak_date == "1983-01-01"
    local_ye = ChartMatches([], [YearEndMatch(1, "Hot", 1982, 30, "Song", "A Band")])
    merged = wc.merge(local_ye, WikiCharts("Song", weekly=[_ranged()]), [])
    assert merged.weekly[0].peak_date == "1982-01-01"  # the local year-end list comes before the article's
    alone = wc.merge(None, WikiCharts("Song", weekly=[_ranged()]), [])
    assert alone.weekly[0].peak_date == "1982-01-01"


def test_a_hint_outside_the_range_is_ignored():
    local = ChartMatches([WeeklyMatch(1, "Hot", "Song", "A Band", 40, "1990-03-03", 5)], [])
    merged = wc.merge(local, WikiCharts("Song", weekly=[_ranged()]), [])
    assert next(m for m in merged.weekly if m.chart == "Pop").peak_date == "1982-01-01"


def test_single_year_entries_keep_their_year():
    local = ChartMatches([WeeklyMatch(1, "Hot", "Song", "A Band", 40, "1990-03-03", 5)], [])
    wiki = WikiCharts("Song", weekly=[WikiWeekly("Country", 3, 1989, label="US Hot Country Songs (Billboard)")])
    merged = wc.merge(local, wiki, [])
    country = next(m for m in merged.weekly if m.chart == "Country")
    assert (country.peak_date, country.year_from, country.year_to) == ("1989-01-01", 0, 0)


@pytest.mark.parametrize(
    "label, name",
    [("Billboardadultcontemporary", "Adult Contemporary"),
     ("US ''Billboard'' Hot Country Singles", "Hot Country Singles"),
     ("US Hot Latin Songs (Billboard)", "Hot Latin Songs"),
     ("US [[Billboard Hot 100|''Billboard'' Hot 100]]", "Billboard Hot 100"),
     ("US Billboard Adult Contemporary", "Adult Contemporary")],
)
def test_chart_label_name(label, name):
    assert wc.chart_label_name(label) == name


def test_any_chart_heading_is_read_and_weekly_is_the_default():
    wiki = parse_article(_article("! US Billboard Hot 100\n| 5", heading="===Chart performance==="), "A Band").charts
    assert _chart_rows(wiki) == ([("Hot", 5, 1990)], [])


def test_year_end_table_is_found_by_its_header():
    text = "{{Infobox song|artist=A Band}}\n==Charts==\n{| class=\"wikitable\"\n! Chart (1990)\n! Position\n|-\n! US Billboard Hot 100\n| 40\n|}\n"
    assert _chart_rows(parse_article(text, "A Band").charts) == ([], [("Hot", 1990, 40)])


def test_year_end_single_chart_template_and_a_year_column():
    text = """{{Infobox song|artist=A Band}}
==Charts==
===Year-end charts===
{| class="wikitable"
! Year !! Chart !! Position
|-
| 1990 || US Billboard Hot 100 || 40
|-
| 1991 || US Billboard Hot 100 || 77
|}
{| class="wikitable"
! Chart (2024) !! Position
|-
{{Year-end single chart|Billboard Hot Latin Songs|12|year=2024}}
|}
"""
    assert _chart_rows(parse_article(text, "A Band").charts) == (
        [], [("Hot", 1990, 40), ("Hot", 1991, 77), ("Latin", 2024, 12)],
    )


def test_decade_end_and_certification_sections_are_skipped():
    text = "{{Infobox song|artist=A Band}}\n==Charts==\n===Decade-end charts===\n" + WEEKLY_TABLE % (
        "1990s", "! US Billboard Hot 100\n| 50") + "==Certifications==\n" + WEEKLY_TABLE % ("1990", "! US Billboard Hot 100\n| 1")
    parsed = parse_article(text, "A Band")
    assert _chart_rows(parsed.charts) == ([], []) and parsed.fallback == ""


def test_singlechart_spelling_and_former_chart_names():
    rows = ("{{singlechart|Billboardcountrysongs|1|artist=A Band}}\n|-\n! US [[Hot Country Songs|Country Songs]] (''Billboard'')\n| 2"
            "\n|-\n! US Hot Dance Music/Club Play (Billboard)\n| 4\n|-\n! US Album Rock Tracks (Billboard)\n| 9")
    wiki = parse_article(_article(rows, "1990–1995"), "A Band").charts
    assert [(e.chart, e.peak, e.year, e.approximate) for e in wiki.weekly] == [
        ("Country", 1, 1990, True), ("Dance/Electronic", 4, 1990, True), ("Rock", 9, 1990, True),
    ]


def test_template_row_naming_another_artist_is_skipped():
    rows = "{{single chart|Billboardhot100|5|artist=Other Singer}}\n|-\n{{single chart|Billboardcountrysongs|2|artist=A Band}}"
    wiki = parse_article(_article(rows), "A Band").charts
    assert _chart_rows(wiki) == ([("Country", 2, 1990)], [])


def test_unknown_us_billboard_charts_are_ignored_and_reported():
    rows = "{{single chart|Billboardbubbling100|3}}\n|-\n! US Billboard Bubbling Under Hot 100\n| 4"
    parsed = parse_article(_article(rows), "A Band")
    assert parsed.fallback == "" and _chart_rows(parsed.charts) == ([], [])
    assert parsed.unknown == ["Billboardbubbling100", "US Billboard Bubbling Under Hot 100"]


def test_unreadable_billboard_rows_ask_for_claude_but_dashes_do_not():
    dash = parse_article(_article("! US Billboard Hot 100\n| —"), "A Band")
    assert dash.fallback == "" and dash.charts.weekly == []
    unreadable = parse_article(_article("! US Billboard Hot 100\n| see text"), "A Band")
    assert unreadable.fallback == wc.FALLBACK_UNREADABLE
    no_year = parse_article(_article("! US Billboard Hot 100\n| 5", year="1990s"), "A Band")
    assert no_year.fallback == wc.FALLBACK_UNREADABLE


def test_prose_only_placements_ask_for_claude():
    text = "{{Infobox song|artist=A Band}}\nIt peaked at No. 14 on the ''Billboard'' Hot 100.\n==Reception==\nGood.\n"
    parsed = parse_article(text, "A Band")
    assert parsed.fallback == wc.FALLBACK_PROSE and parsed.charts.artist == "A Band"
    with_table = parse_article(_article("! US Billboard Hot 100\n| 14") + "It peaked at No. 14 on the Billboard Hot 100.", "A Band")
    assert with_table.fallback == ""


def test_several_versions_by_the_same_artist_are_not_guessed():
    text = "{{Infobox song|artist=A Band}}\n==Re-release==\n{{Infobox single|artist=A Band}}\n"
    assert parse_article(text, "A Band").fallback == wc.FALLBACK_SEVERAL
    assert parse_article(text, "A Band", title="Song").fallback == wc.FALLBACK_SEVERAL


# Laid out like "Shake It Off": the original in the lead, a re-recording under its own heading.
REMADE = (
    "{{Infobox song|name=Song|artist=[[A Band]]|genre=Pop}}\nLead.\n==Charts==\n===Weekly charts===\n"
    + WEEKLY_TABLE % ("1990", "! US Billboard Hot 100\n| 5")
    + "==Remix==\n{{Infobox song|name=Song|artist=[[A Band]] featuring [[B Singer]]|genre=Dance}}\nText.\n"
    + "== \"Song (A Band's Version)\" ==\n{{Infobox song|name=Song (A Band's Version)|artist=[[A Band]]|genre=Rock}}\n"
    + "=== Charts ===\n" + WEEKLY_TABLE % ("2023", "! US Billboard Hot 100\n| 28")
)


@pytest.mark.parametrize(
    "title, peak, genres",
    [
        ("Song", (5, 1990), ["Pop"]),
        ("Song (feat. B Singer)", (5, 1990), ["Pop"]),
        ("Song (2009 Remaster)", (5, 1990), ["Pop"]),
        ("Song (A Band's Version)", (28, 2023), ["Rock"]),
        ("Song - Remix", None, ["Dance"]),
    ],
)
def test_title_picks_the_original_or_the_named_version(title, peak, genres):
    parsed = parse_article(REMADE, "A Band", title=title)
    assert parsed.fallback == ""
    assert [(w.peak, w.year) for w in parsed.charts.weekly] == ([peak] if peak else [])
    assert parsed.charts.tag_genres == genres


def test_title_naming_a_version_the_page_lacks_is_not_guessed():
    assert parse_article(REMADE, "A Band", title="Song (Live)").fallback == wc.FALLBACK_SEVERAL


def test_marker_words_in_the_song_name_are_not_markers():
    text = (
        "{{Infobox song|name=Live Forever|artist=A Band}}\n==Live Forever (remix)==\n"
        "{{Infobox song|name=Live Forever|artist=A Band}}\n"
    )
    parsed = parse_article(text, "A Band", title="Live Forever")
    assert parsed.fallback == "" and parsed.charts.artist == "A Band"
    assert parse_article(text, "A Band", title="Live Forever (Remix)").fallback == ""


def test_original_version_heading_is_the_original():
    text = (
        "Lead.\n==Original version==\n{{Infobox song|artist=A Band|genre=Pop}}\n"
        "==Remixed version==\n{{Infobox song|artist=A Band|genre=Dance}}\n"
    )
    assert parse_article(text, "A Band", title="Song").charts.tag_genres == ["Pop"]


@pytest.mark.parametrize(
    "title, name",
    [
        ("Shake It Off (Taylor's Version)", "Shake It Off"),
        ("Despacito - Remix", "Despacito"),
        ("Song (feat. B Singer) [Live]", "Song"),
        ("(I Can't Get No) Satisfaction", "(I Can't Get No) Satisfaction"),
        ("Song", "Song"),
    ],
)
def test_song_name(title, name):
    assert wc.song_name(title) == name


def test_a_version_title_matches_the_songs_page():
    page = Candidate(1, "Shake It Off", "2014 single by Taylor Swift")
    assert wc.pick_article([page], "Taylor Swift", "Shake It Off (Taylor's Version)") == page


def test_choose_article_passes_the_title():
    candidate, _text, parsed = choose_article([(Candidate(1, "Song"), REMADE)], "A Band", "Song")
    assert parsed.charts.weekly[0].peak == 5


def test_lead_version_skips_another_artists_cover_section():
    text = _article("! US Billboard Hot 100\n| 5") + "==Cover versions==\n===Other Singer version charts===\n" + WEEKLY_TABLE % (
        "2001", "! US Hot Country Songs (Billboard)\n| 1")
    assert _chart_rows(parse_article(text, "A Band").charts) == ([("Hot", 5, 1990)], [])


def test_described_page_with_one_infobox_and_no_artist_field():
    text = _article("! US Billboard Hot 100\n| 5", infobox="{{Infobox song|name=Song}}")
    assert parse_article(text, "A Band").charts is None
    assert parse_article(text, "A Band", described=True).charts.weekly[0].peak == 5


def test_infobox_list_genres():
    text = "{{Infobox song|artist={{hlist|A Band|B Singer}}|genre={{flatlist|\n* [[Country music|Country]]<ref>x</ref>\n* [[country pop]]\n}}}}"
    found = versions(text)[0]
    assert found.artist == "A Band, B Singer" and found.genres == ["Country", "country pop"]
    assert versions("{{Infobox song|genre=[[Pop music|Pop]], [[rock music|rock]]<br />[[funk]]}}")[0].genres == [
        "Pop", "rock", "funk",
    ]


# --- Claude fallback ---------------------------------------------------------------


def test_claude_excerpt_holds_infoboxes_chart_sections_and_billboard_sentences():
    excerpt = claude_excerpt(_page("misty.json", "Misty (song)"))
    assert "[Infobox in section: Ray Stevens version]" in excerpt and "artist: Johnny Mathis" in excerpt
    assert "[Chart section: Ray Stevens version > Charts > Year-end charts]" in excerpt
    assert "Bubbling Under" in excerpt  # a prose sentence that mentions Billboard
    assert "<ref" not in excerpt and "Erroll Garner was inspired" not in excerpt


def test_claude_request_body_uses_structured_output():
    body = claude_request_body("claude-haiku-5-5", "Ray Stevens", "Misty", 1975, "Country", "excerpt")
    assert body["model"] == "claude-haiku-5-5"
    assert body["output_config"]["format"]["schema"]["required"] == [
        "version_artist", "matches_track", "genres", "weekly", "year_end",
    ]
    assert "Track artist: Ray Stevens" in body["messages"][0]["content"]
    assert "Album year: 1975" in body["messages"][0]["content"]


def test_claude_answer_reads_the_json_or_fails():
    document = {"stop_reason": "end_turn", "content": [{"type": "text", "text": '{"matches_track": false}'}]}
    assert claude_answer(document) == {"matches_track": False}
    for bad in ({"stop_reason": "refusal", "content": []}, {"content": [{"type": "text", "text": "no"}]}, None):
        with pytest.raises(wc.ClaudeAnswerError):
            claude_answer(bad)


EXCERPT = """[Chart section: Ray Stevens version > Charts]
! Chart (1975) !! Peak
! US Billboard Hot Country Singles | 3
! US Billboard Hot 100 | 14
! US Billboard Hot 100 year-end | 91
Sarah Vaughan reached No. 6 on the Bubbling Under chart."""


def _answer(**changes):
    answer = {
        "version_artist": "Ray Stevens",
        "matches_track": True,
        "genres": ["Country"],
        "weekly": [
            {"chart": "US Billboard Hot Country Singles", "peak": 3, "year": 1975},
            {"chart": "Billboardhot100", "peak": 14, "year": 1975},
            {"chart": "US Billboard Hot 100", "peak": 15, "year": 1975},  # 15 isn't in the excerpt
            {"chart": "Bubbling Under Hot 100", "peak": 6, "year": 1975},  # not a mapped chart
        ],
        "year_end": [
            {"chart": "US Billboard Hot 100", "rank": 91, "year": 1975},
            {"chart": "US Billboard Hot 100", "rank": 91, "year": 1976},  # 1976 isn't in the excerpt
        ],
    }
    answer.update(changes)
    return answer


def test_claude_answer_is_mapped_and_checked_against_the_excerpt():
    wiki = check_claude_answer(_answer(), EXCERPT, "Ray Stevens", "Misty (song)")
    assert wiki.article == "Misty (song)" and wiki.artist == "Ray Stevens" and wiki.genres == ["Country"]
    assert wiki.tag_genres == []  # a version picked by Claude never changes the genre tag
    assert _chart_rows(wiki) == ([("Country", 3, 1975), ("Hot", 14, 1975)], [("Hot", 1975, 91)])
    assert all(entry.claude for entry in wiki.weekly + wiki.year_end)
    merged = merge(None, wiki, [])
    assert all(entry.claude and entry.source == "wiki" for entry in merged.weekly)


@pytest.mark.parametrize(
    "answer",
    [_answer(matches_track=False), _answer(version_artist="Sarah Vaughan"), _answer(version_artist="")],
)
def test_claude_answer_for_another_recording_is_no_article(answer):
    assert check_claude_answer(answer, EXCERPT, "Ray Stevens", "Misty (song)") is None


def test_parsed_entries_win_over_claudes_and_survive_a_rejected_answer():
    parsed = WikiCharts("Song", ["Country"], "Ray Stevens", [WikiWeekly("Hot", 20, 1975)], [], ["Country"])
    wiki = check_claude_answer(_answer(), EXCERPT, "Ray Stevens", "Song", parsed)
    assert [(e.chart, e.peak, e.claude) for e in wiki.weekly] == [("Country", 3, True), ("Hot", 20, False)]
    assert wiki.tag_genres == ["Country"]
    assert check_claude_answer(_answer(matches_track=False), EXCERPT, "Ray Stevens", "Song", parsed) is parsed


# --- Genre tag (decision 12) ----------------------------------------------------------


@pytest.mark.parametrize(
    ("existing", "wiki", "expected"),
    [
        (["Rock", "pop"], ["Pop", "Country pop"], ["Rock", "pop", "Country pop"]),
        ([], ["Country"], ["Country"]),
        (["Country"], [], ["Country"]),
        ([" Country "], ["country", "Country pop"], ["Country", "Country pop"]),
        (["Rock", "", "rock"], ["Pop"], ["Rock", "Pop"]),
        (["Unavailable"], ["Country"], ["Country"]),
        (["Rock", "unavailable"], ["UNAVAILABLE", "Pop"], ["Rock", "Pop"]),
    ],
)
def test_union_genres(existing, wiki, expected):
    assert union_genres(existing, wiki) == expected
    assert union_genres(union_genres(existing, wiki), wiki) == expected  # running it again adds nothing


# --- Merge -----------------------------------------------------------------------


def test_merge_preserves_local_data_fills_gaps_and_drops_other_genres():
    local = ChartMatches(
        weekly=[
            WeeklyMatch(1, "Hot", "Song", "Artist", 3, "2020-01-01", 2),
            WeeklyMatch(2, "Country", "Song", "Artist", 8, "2020-02-01", 3),
            WeeklyMatch(3, "Rock", "Song", "Artist", 2, "2020-03-01", 4),
        ],
        year_end=[YearEndMatch(4, "Country", 2020, 20, "Song", "Artist")],
    )
    wiki = WikiCharts(
        article="Song",
        genres=["Country"],
        artist="Artist",
        weekly=[WikiWeekly("Hot", 1, 2020), WikiWeekly("Country", 2, 2020), WikiWeekly("Latin", 1, 2020)],
        year_end=[WikiYearEnd("Country", 2020, 1), WikiYearEnd("Country", 2021, 4)],
    )
    merged = merge(local, wiki, [])
    assert [(entry.chart, entry.peak, entry.source) for entry in merged.weekly] == [
        ("Hot", 3, "db"), ("Country", 8, "db"),
    ]
    assert [(entry.chart, entry.year, entry.rank, entry.source) for entry in merged.year_end] == [
        ("Country", 2020, 20, "db"), ("Country", 2021, 4, "wiki"),
    ]


def test_matched_track_gains_post_2018_genre_peak_but_not_a_hot_100_entry():
    local = ChartMatches(weekly=[WeeklyMatch(1, "Country", "Song", "Artist", 12, "2017-01-01", 9)], year_end=[])
    wiki = WikiCharts("Song", ["Country"], "Artist", [WikiWeekly("Hot", 40, 2017)], [WikiYearEnd("Country", 2020, 30)])
    merged = merge(local, wiki, [])
    assert [(e.chart, e.source) for e in merged.weekly] == [("Country", "db")]
    assert [(e.chart, e.year, e.source) for e in merged.year_end] == [("Country", 2020, "wiki")]
    assert [e.chart for e in merge(ChartMatches([], []), wiki, []).weekly] == ["Hot"]


@pytest.mark.parametrize(
    ("chart", "genre", "other"),
    [
        ("Country", "Country", "Rock"),
        ("R&B/Hip-Hop", "Hip hop", "Country"),
        ("Latin", "Reggaeton", "Rock"),
        ("Pop", "Synth-pop", "Country"),
        ("Rock", "Grunge", "Latin"),
        ("Dance/Electronic", "House", "Country"),
    ],
)
def test_genre_filter_for_each_genre_chart(chart, genre, other):
    wiki = WikiCharts("Song", [genre], "A", [WikiWeekly(chart, 5, 2020), WikiWeekly(other, 3, 2020), WikiWeekly("Hot", 9, 2020)])
    assert [e.chart for e in merge(None, wiki, []).weekly] == [chart, "Hot"]
    assert {e.chart for e in merge(None, WikiCharts("Song", [], "A", wiki.weekly), []).weekly} == {chart, other, "Hot"}
    assert {e.chart for e in merge(None, WikiCharts("Song", [], "A", wiki.weekly), [f"{genre}; {other}"]).weekly} == {
        chart, other, "Hot",
    }


def test_equal_peak_order_keeps_hot_first():
    local = ChartMatches(
        weekly=[
            WeeklyMatch(1, "Rock", "Song", "Artist", 5, "2020-01-01", 2),
            WeeklyMatch(2, "Country", "Song", "Artist", 5, "2020-01-01", 2),
            WeeklyMatch(3, "Hot", "Song", "Artist", 5, "2020-01-01", 2),
        ],
        year_end=[],
    )
    merged = merge(local, None, ["country"])
    assert [entry.chart for entry in merged.weekly] == ["Hot", "Country"]


def test_wiki_data_json_round_trip_and_older_payloads():
    wiki = WikiCharts(
        "Song", ["Country"], "Artist", [WikiWeekly("Country", 2, 2024, 0, True, "x", True)],
        [WikiYearEnd("Country", 2025, 59)], ["Country"], True,
    )
    assert from_json(json.dumps(to_json(wiki))) == wiki
    old = {"article": "Song", "genres": ["Pop"], "artist": "A", "weekly": [{"chart": "Hot", "peak": 3, "year": 1990}],
           "year_end": [], "future_field": 1}
    assert from_json(old) == WikiCharts("Song", ["Pop"], "A", [WikiWeekly("Hot", 3, 1990)], [], [], False)
