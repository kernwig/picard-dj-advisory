import pytest

from core.cache import Cache, Lyrics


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
    matched = cache.track_id("A", "Song", 181, recording_id="mbid-1")
    assert matched == unmatched
    assert cache.get_lyrics(matched) == Lyrics("found", "words", "user")
    assert cache.get_overrides(matched) == {"language": "-"}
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
