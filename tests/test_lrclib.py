from core import lrclib
from core.comment import LYRICS_FOUND, LYRICS_INSTRUMENTAL, LYRICS_NONE


def test_get_params_need_duration_in_range():
    assert lrclib.get_params("A", "T", "Al", None) is None
    assert lrclib.get_params("A", "T", "Al", 4000) is None
    assert lrclib.get_params("", "T", "Al", 200) is None
    assert lrclib.get_params("A", "T", "Al", 200.6) == {
        "artist_name": "A",
        "track_name": "T",
        "duration": "201",
        "album_name": "Al",
    }
    assert "album_name" not in lrclib.get_params("A", "T", " ", 200)


def test_plain_text_falls_back_to_synced_without_timestamps():
    assert lrclib.plain_text({"plainLyrics": " Hello\n"}) == "Hello"
    synced = "[00:01.00] First line\n[00:02.50][00:10.00] Second\n[00:03.00] "
    assert lrclib.plain_text({"plainLyrics": None, "syncedLyrics": synced}) == "First line\nSecond"


def test_plain_text_drops_lrc_header_tags_but_keeps_section_labels():
    plain = "[offset:0]\r\n[ar: Bon Jovi]\r\n\r\n[Chorus]\r\nOnce upon a time"
    assert lrclib.plain_text({"plainLyrics": plain}) == "[Chorus]\nOnce upon a time"


def test_outcome():
    assert lrclib.outcome({"instrumental": True, "plainLyrics": None}).status == LYRICS_INSTRUMENTAL
    found = lrclib.outcome({"instrumental": False, "plainLyrics": "words"})
    assert found.status == LYRICS_FOUND and found.text == "words"
    assert lrclib.outcome({"instrumental": False, "plainLyrics": "", "syncedLyrics": None}).status == LYRICS_NONE


def _rec(title, artist, duration, lyrics="la la", instrumental=False):
    return {
        "trackName": title,
        "artistName": artist,
        "duration": duration,
        "plainLyrics": lyrics,
        "instrumental": instrumental,
    }


def test_best_search_result_picks_closest_duration():
    results = [
        _rec("Hey Ya!", "OutKast", 260),
        _rec("Hey Ya!", "OutKast", 236),
        _rec("Hey Ya", "Outkast", 237),
    ]
    assert lrclib.best_search_result(results, "OutKast", "Hey Ya!", 236.4)["duration"] == 236


def test_best_search_result_rejects_other_songs_and_versions():
    results = [
        _rec("Hey Ya! (Live)", "OutKast", 236),
        _rec("Hey Ya!", "Someone Else", 236),
        _rec("Hey Ya!", "OutKast", 300),
        _rec("Track 2", "OutKast", 236),
    ]
    assert lrclib.best_search_result(results, "OutKast", "Hey Ya!", 236) is None
    assert lrclib.best_search_result([_rec("Track 3", "OutKast", 236)], "OutKast", "Track 2", 236) is None


def test_best_search_result_prefers_records_with_lyrics():
    results = [_rec("Song", "Band", 200, lyrics=""), _rec("Song", "Band", 205)]
    assert lrclib.best_search_result(results, "Band", "Song", 200)["duration"] == 205


def test_best_search_result_featured_artist_and_unknown_duration():
    results = [_rec("Uptown Funk", "Mark Ronson", 270)]
    assert lrclib.best_search_result(results, "Mark Ronson feat. Bruno Mars", "Uptown Funk", None)
    assert lrclib.best_search_result(["junk", None], "A", "B", 1) is None
