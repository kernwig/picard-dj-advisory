from core import analysis as an
from core.cache import Lyrics
from core.chartdb import ChartMatches, WeeklyMatch, YearEndMatch
from core.comment import compile_junk_patterns
from core.language import Detector

DETECTOR = Detector(cursing=["hell", "damn"], profanity=["fuck"])
FOUND = Lyrics("found", "What the hell, damn it, hell yes", "lrclib")
NONE_FOUND = Lyrics("none", "", "lrclib")
CHARTS = ChartMatches(
    weekly=[
        WeeklyMatch(1, "Hot", "Song", "Band", 3, "1987-05-02", 18),
        WeeklyMatch(2, "R&B/Hip-Hop", "Song", "Band", 9, "1987-06-01", 11),
    ],
    year_end=[YearEndMatch(3, "Hot", 1987, 24, "Song", "Band")],
)


def run(info=None, **kw):
    kw.setdefault("lyrics", FOUND)
    kw.setdefault("overrides", {})
    kw.setdefault("charts", CHARTS)
    return an.evaluate(info or an.TrackInfo(artist="Band", title="Song"), detector=DETECTOR, **kw)


def test_found_lyrics_without_themes():
    ev = run(info=an.TrackInfo(artist="Band", title="Song", comment="Warmup opener"))
    assert ev.comment == "3C?? 1987#3Hot 1987YE#24Hot H** D** / Warmup opener"
    assert ev.status == an.NO_THEMES
    assert ev.auto_language == "C"
    assert ev.language_result.counts == {"hell": 2, "damn": 1}


def test_no_chart_data_and_no_lyrics():
    ev = run(lyrics=NONE_FOUND, charts=None)
    assert ev.comment == "???? NoLyrics"
    assert ev.status == an.COMPLETE
    assert not ev.charts_imported


def test_not_analyzed_and_failed():
    ev = run(lyrics=None)
    assert ev.status == an.NOT_ANALYZED
    failed = run(lyrics=None, lookup_error="network error")
    assert failed.status == an.INCOMPLETE
    assert failed.comment.endswith(" Unchecked")
    assert "network error" in failed.problem


def test_instrumental_sources_and_manual_override():
    zxx = run(info=an.TrackInfo(artist="Band", title="Song", language="zxx"), lyrics=None)
    assert zxx.code == "3---" and zxx.auto_instrumental == an.SRC_MUSICBRAINZ
    assert "Instrumental" in zxx.comment and zxx.status == an.COMPLETE

    title = run(info=an.TrackInfo(artist="Band", title="Song (Instrumental)"), lyrics=None, charts=None)
    assert title.auto_instrumental == an.SRC_TITLE and title.instrumental
    off = run(info=an.TrackInfo(artist="Band", title="Song (Instrumental)"), lyrics=None, use_title_rule=False)
    assert not off.instrumental

    lrclib = run(lyrics=Lyrics("instrumental", "", "lrclib"))
    assert lrclib.auto_instrumental == an.SRC_LRCLIB and lrclib.instrumental

    manual_off = run(lyrics=Lyrics("instrumental", "", "lrclib"), overrides={an.OV_INSTRUMENTAL: False})
    assert not manual_off.instrumental and "NoLyrics" in manual_off.comment

    manual_on = run(overrides={an.OV_INSTRUMENTAL: True})
    assert manual_on.code == "3---"


def test_known_instrumental_skips_lookup():
    info = an.TrackInfo(title="Theme (Instrumental)")
    assert an.known_instrumental(info, {}, True)
    assert not an.known_instrumental(info, {}, False)
    assert not an.known_instrumental(info, {an.OV_INSTRUMENTAL: False}, True)
    assert an.known_instrumental(an.TrackInfo(title="x"), {an.OV_INSTRUMENTAL: True}, True)


def test_overrides():
    ev = run(
        overrides={
            an.OV_LANGUAGE: "-",
            an.OV_DRUGS: "none",
            an.OV_ALCOHOL: "passing",
            an.theme_override("violence"): "explicit",
            an.theme_override("crime"): "bogus",
            an.OV_EXCLUDED: ["w:Hot", "y:Hot:1987"],
        }
    )
    assert ev.comment == "9-aV 1987#9R&B alcohol VIOLENCE"
    assert ev.auto_language == "C"  # the automatic value is still reported


def test_classifier_result_mapping():
    themes = {
        "drugs": "passing",
        "alcohol": "none",
        "sexual": "implied",
        "violence": "none",
        "self_harm": "none",
        "crime": "explicit",
        "gambling": "none",
    }
    ev = run(themes=themes)
    assert ev.code == "3Cds"
    assert ev.status == an.COMPLETE
    assert ev.comment.endswith("drugs sex CRIME")

    over = run(themes=themes, overrides={an.theme_override("sex"): "none", an.theme_override("gambling"): "implied"})
    assert over.code == "3CdC" and over.comment.endswith("drugs CRIME gambling")
    assert over.auto_themes == {"sex": "implied", "crime": "explicit"}


def test_legacy_boolean_themes_are_unclassified():
    ev = run(themes={"drugs": "none", "alcohol": "none", "sexual": True, "violence": False})
    assert ev.code[3] == "?"


def test_note_and_junk():
    junk = compile_junk_patterns([r"Amazon\.com Song ID:?\s*\d+"])
    ev = run(info=an.TrackInfo(comment="Amazon.com Song ID: 123"), junk=junk, charts=None, lyrics=NONE_FOUND)
    assert ev.dropped_junk == "Amazon.com Song ID: 123" and ev.note == ""
    rerun = run(info=an.TrackInfo(comment="3C-- old details / keep / me"), charts=None, lyrics=NONE_FOUND)
    assert rerun.comment == "???? NoLyrics / keep / me"
    edited = run(info=an.TrackInfo(comment="ignored"), note="typed", charts=None, lyrics=NONE_FOUND)
    assert edited.comment == "???? NoLyrics / typed"


def test_comment_tags():
    tags = {"comment": "", "comment:xxx": "Ripped by WMP", "comment::iTunNORM": "000", "comment:eng:desc": "x"}
    assert an.other_language_comment_tags(tags) == ["comment:xxx"]
    assert an.current_comment(tags) == "Ripped by WMP"
    assert an.current_comment({"comment": "mine", "comment:deu": "other"}) == "mine"
    assert an.current_comment({}) == ""


def test_rnb_override_key_keeps_its_full_chart_name():
    ev = run(overrides={an.OV_EXCLUDED: ["w:R&B/Hip-Hop", "w:Hot"]})
    assert ev.comment.startswith("-C?? 1987YE#24Hot ")
    assert "R&B" not in ev.comment
    assert [m.chart for m in ev.weekly] == ["Hot", "R&B/Hip-Hop"]  # still listed in the review dialog


def test_unchecking_the_best_placement_shows_the_next_best():
    charts = ChartMatches(
        weekly=[
            WeeklyMatch(1, "Hot", "Song", "Band", 3, "1987-05-02", 18),
            WeeklyMatch(2, "R&B/Hip-Hop", "Song", "Band", 9, "1987-06-01", 11),
        ],
        year_end=[YearEndMatch(3, "Hot", 1987, 24, "Song", "Band"), YearEndMatch(4, "Hot", 1988, 60, "Song", "Band")],
    )
    assert "1987#3Hot 1987YE#24Hot" in run(charts=charts).comment
    ev = run(charts=charts, overrides={an.OV_EXCLUDED: ["w:Hot", "y:Hot:1987"]})
    assert ev.comment.startswith("9C?? 1987#9R&B 1988YE#60Hot ")
