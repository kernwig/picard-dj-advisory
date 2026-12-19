import pytest

import sqlite3

import core.cache as cache_module
from core.cache import MAX_AGE_SECONDS, Cache, Lyrics


@pytest.fixture
def cache(tmp_path):
    c = Cache(str(tmp_path / "cache.db"))
    yield c
    c.close()


def test_same_track_found_by_fallback_key(cache):
    a = cache.track_id("The Bangles", "Walk Like an Egyptian", 203.4)
    b = cache.track_id("Bangles", "Walk Like An Egyptian", 204.9)  # within 2 s
    assert a == b


def test_durations_straddling_a_rounding_boundary_match(cache):
    a = cache.track_id("A", "Song", 180.4)
    b = cache.track_id("A", "Song", 181.6)
    assert a == b


def test_different_duration_is_a_different_track(cache):
    a = cache.track_id("A", "Song", 180)
    b = cache.track_id("A", "Song", 240)  # e.g. an extended version
    assert a != b


def test_matching_keeps_fallback_entries(cache):
    unmatched = cache.track_id("A", "Song", 180)
    cache.set_lyrics(unmatched, "found", "words", "user")
    cache.set_override(unmatched, "language", "-")
    cache.set_wiki(unmatched, "Song (song)", {"genres": ["Country"]})
    matched = cache.track_id("A", "Song", 181, recording_id="mbid-1")
    assert matched == unmatched
    assert cache.get_lyrics(matched) == Lyrics("found", "words", "user")
    assert cache.get_overrides(matched) == {"language": "-"}
    assert cache.get_wiki(matched).article == "Song (song)"
    # Later lookups by recording ID alone find it.
    assert cache.track_id("Other spelling", "Other title", None, recording_id="mbid-1") == matched


def test_existing_recording_id_entry_wins_over_fallback(cache):
    existing = cache.track_id("Other artist", "Other song", None, recording_id="mbid-1")
    cache.set_lyrics(existing, "found", "recording lyrics", "user")
    cache.set_override(existing, "language", "P")

    fallback = cache.track_id("A", "Song", 180)
    cache.set_lyrics(fallback, "found", "fallback lyrics", "user")
    cache.set_override(fallback, "language", "-")

    matched = cache.track_id("A", "Song", 180, recording_id="mbid-1")
    assert matched == existing
    assert cache.get_lyrics(matched) == Lyrics("found", "recording lyrics", "user")
    assert cache.get_overrides(matched) == {"language": "P"}
    assert cache.get_lyrics(fallback) == Lyrics("found", "fallback lyrics", "user")


def test_recording_ids_keep_different_recordings_apart(cache):
    a = cache.track_id("A", "Song", 180, recording_id="mbid-1")
    b = cache.track_id("A", "Song", 180, recording_id="mbid-2")
    assert a != b


def test_lyrics_themes_overrides_round_trip(cache):
    t = cache.track_id("A", "Song", 180)
    assert cache.get_lyrics(t) is None
    cache.set_lyrics(t, "none", "", "lrclib")
    assert cache.get_lyrics(t) == Lyrics("none", "", "lrclib")
    cache.clear_lyrics(t)
    assert cache.get_lyrics(t) is None

    assert cache.get_themes(t) is None
    cache.set_themes(t, {"alcohol": "passing"}, "model-x")
    assert cache.get_themes(t) == {"alcohol": "passing"}

    cache.set_override(t, "excluded_charts", [1, 2])
    cache.set_override(t, "instrumental", True)
    assert cache.get_overrides(t) == {"excluded_charts": [1, 2], "instrumental": True}
    cache.clear_overrides(t)
    assert cache.get_overrides(t) == {}


def test_cache_persists(tmp_path):
    path = str(tmp_path / "cache.db")
    c = Cache(path)
    t = c.track_id("A", "Song", 180)
    c.set_lyrics(t, "found", "words", "lrclib")
    c.close()
    c = Cache(path)
    assert c.get_lyrics(c.track_id("A", "Song", 180)).text == "words"
    c.close()


def test_wiki_cache_round_trip_not_found_and_clear(cache):
    track = cache.track_id("A", "Song", 180)
    cache.set_wiki(track, "Song (song)", {"genres": ["Country"]})
    assert cache.get_wiki(track).payload == {"genres": ["Country"]}
    cache.set_wiki(track, "", None)
    assert cache.get_wiki(track).payload is None
    cache.clear_wiki(track)
    assert cache.get_wiki(track) is None


def test_everything_older_than_the_max_age_is_pruned_on_open(tmp_path):
    path = str(tmp_path / "cache.db")
    c = Cache(path)
    old = c.track_id("A", "Old", 180)
    fresh = c.track_id("A", "Fresh", 180)
    for track in (old, fresh):
        c.set_lyrics(track, "found", "words", "user")
        c.set_themes(track, {"alcohol": "passing"}, "model")
        c.set_wiki(track, "Song (song)", None)
        c.set_override(track, "language", "-")
    for table, column in (("lyrics", "updated"), ("themes", "updated"), ("wiki", "fetched_at"), ("overrides", "updated")):
        c.conn.execute(f"UPDATE {table} SET {column} = 1000 WHERE track_id = ?", (old,))
    c.conn.commit()
    c.close()

    c = Cache(path, now=1000 + MAX_AGE_SECONDS - 1)  # not yet
    assert c.get_lyrics(old) is not None
    c.close()

    c = Cache(path, now=1000 + MAX_AGE_SECONDS + 1)
    assert c.get_lyrics(old) is None and c.get_themes(old) is None
    assert c.get_wiki(old) is None and c.get_overrides(old) == {}
    assert c.conn.execute("SELECT COUNT(*) FROM tracks WHERE id = ?", (old,)).fetchone()[0] == 0
    assert c.get_lyrics(fresh) == Lyrics("found", "words", "user")
    assert c.get_overrides(fresh) == {"language": "-"}
    c.close()


def test_a_cache_of_another_schema_version_is_cleared(tmp_path):
    path = str(tmp_path / "cache.db")
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE tracks (id INTEGER PRIMARY KEY, recording_id TEXT UNIQUE, artist_key TEXT NOT NULL,"
        " title_key TEXT NOT NULL, duration INTEGER);"
        "CREATE TABLE overrides (track_id INTEGER NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL,"
        " PRIMARY KEY (track_id, name));"
        "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
        "CREATE TABLE old_table (x);"
        "INSERT INTO tracks VALUES (1, NULL, 'a', 'song', 180);"
        "INSERT INTO overrides VALUES (1, 'language', '\"-\"');"
        "INSERT INTO meta VALUES ('schema_version', '2');"
    )
    conn.commit()
    conn.close()

    c = Cache(path)
    assert c.get_overrides(1) == {}
    assert c.conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 0
    assert c.conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0] == str(cache_module.SCHEMA_VERSION)
    assert c.conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'old_table'").fetchone()[0] == 0
    track = c.track_id("A", "Song", 180)
    c.set_override(track, "language", "-")
    c.close()

    c = Cache(path)  # same version: kept
    assert c.get_overrides(track) == {"language": "-"}
    c.close()


def test_a_cache_without_a_version_is_cleared(tmp_path):
    path = str(tmp_path / "cache.db")
    conn = sqlite3.connect(path)
    conn.executescript("CREATE TABLE tracks (id INTEGER PRIMARY KEY); INSERT INTO tracks VALUES (7);")
    conn.commit()
    conn.close()
    c = Cache(path)
    assert c.conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 0
    c.close()


def test_close_from_another_thread(tmp_path):
    # Picard's plugin Reload disables the plugin, closing the cache, on a worker thread.
    import threading

    c = Cache(str(tmp_path / "cache.db"))
    c.track_id("A", "Song", 180)
    errors = []

    def close():
        try:
            c.close()
        except Exception as e:  # pragma: no cover - the failure being guarded against
            errors.append(e)

    t = threading.Thread(target=close)
    t.start()
    t.join()
    assert errors == []


def test_timings(cache):
    assert cache.average_timing(default=5.0) == 5.0
    for s in (2.0, 4.0):
        cache.record_timing(s)
    assert cache.average_timing(default=5.0) == 3.0
    for _ in range(10):
        cache.record_timing(10.0, keep=3)
    assert cache.average_timing(default=5.0) == 10.0


def test_clear_one_override(tmp_path):
    from core.cache import Cache

    cache = Cache(str(tmp_path / "c.db"))
    t = cache.track_id("A", "T", 200)
    cache.set_override(t, "language", "-")
    cache.set_override(t, "drugs", "none")
    cache.clear_override(t, "language")
    assert cache.get_overrides(t) == {"drugs": "none"}
