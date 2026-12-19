import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core.wikitext import api_query_url, pages_from_response, plain, sections, tables, templates

FIXTURES = Path(__file__).parent / "fixtures" / "wikipedia"


def test_api_query_url_adds_format_options_and_encodes_params():
    parsed = urlparse(api_query_url({"action": "query", "titles": "Song title"}))
    assert parsed.netloc == "en.wikipedia.org"
    assert parse_qs(parsed.query) == {
        "action": ["query"],
        "titles": ["Song title"],
        "format": ["json"],
        "formatversion": ["2"],
        "maxlag": ["5"],
    }


def test_pages_from_response_reads_slot_content_and_redirects():
    response = {
        "query": {
            "redirects": [{"from": "Old title", "to": "Song"}],
            "pages": [{
                "title": "Song",
                "revisions": [{"slots": {"main": {"content": "wikitext"}}}],
            }],
        }
    }
    assert pages_from_response(response) == {"Song": "wikitext", "Old title": "wikitext"}


def test_pages_from_response_reads_saved_real_page_responses():
    for path in (FIXTURES / "high_road.json", FIXTURES / "she_drives_me_crazy.json"):
        pages = pages_from_response(path.read_text(encoding="utf-8"))
        assert pages and all(content for content in pages.values())


def test_sections_stop_at_sibling_or_parent_heading():
    found = sections("""==Charts==
before
===Weekly charts===
weekly
====Notes====
note
===Year-end charts===
year-end
==References==
refs
""")
    assert [(item.title, item.text.strip()) for item in found] == [
        ("Charts", "before\n===Weekly charts===\nweekly\n====Notes====\nnote\n===Year-end charts===\nyear-end"),
        ("Weekly charts", "weekly\n====Notes====\nnote"),
        ("Notes", "note"),
        ("Year-end charts", "year-end"),
        ("References", "refs"),
    ]


def test_templates_keep_nested_arguments_balanced():
    source = "{{Infobox song|genre=[[Country music|Country]]|artist={{hlist|A|B}}|name=Song}}"
    infobox = templates(source, "infobox song")[0]
    assert infobox.named["genre"] == "[[Country music|Country]]"
    assert infobox.named["artist"] == "{{hlist|A|B}}"
    assert infobox.named["name"] == "Song"
    assert templates(source, "hlist")[0].positional == ("A", "B")


def test_tables_parse_headers_templates_and_attribute_cells():
    source = """{| class="wikitable"
! scope="col" | Chart (2024)
! scope="col" | Peak
|-
{{single chart|Billboardhot100|29|artist=Zach Bryan}}
|-
! scope="row" | US Hot Country Songs (''Billboard'')
| 6
|}
"""
    assert tables(source) == [[
        ["Chart (2024)", "Peak"],
        ["{{single chart|Billboardhot100|29|artist=Zach Bryan}}"],
        ["US Hot Country Songs (''Billboard'')", "6"],
    ]]


def test_plain_strips_links_refs_comments_and_formatting():
    assert plain("US [[Billboard Hot 100|''Billboard'' Hot 100]]<ref>citation</ref><!--x-->") == "US Billboard Hot 100"


def test_year_end_list_responses_contain_both_saved_pages():
    response = json.loads((FIXTURES / "year_end_2024_1975.json").read_text(encoding="utf-8"))
    pages = pages_from_response(response)
    assert set(pages) == {
        "Billboard_Year-End_Hot_100_singles_of_1975",
        "Billboard_Year-End_Hot_100_singles_of_2024",
        "Billboard Year-End Hot 100 singles of 1975",
        "Billboard Year-End Hot 100 singles of 2024",
    }
    assert all(pages.values())