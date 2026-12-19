from core.progress import (
    DEFAULT_TRACK_SECONDS,
    RunStats,
    confirmation_text,
    estimate_remaining,
    estimate_seconds,
    format_duration,
    summary_text,
)


def test_run_stats_count_results_and_keep_incomplete_reasons():
    stats = RunStats(total=4)
    stats.record("Complete", False, "Artist · Song")
    stats.record("Complete", True, "Artist · Missing")
    stats.record("Incomplete", False, "Artist · Failed", "lyrics lookup failed (timeout)")
    stats.record("Complete", False, "Artist · Cached", themes_skipped=True)

    assert stats.processed == 4
    assert (stats.complete, stats.no_lyrics) == (2, 1)
    assert [(issue.label, issue.problem) for issue in stats.incomplete] == [
        ("Artist · Failed", "lyrics lookup failed (timeout)")
    ]
    assert "Themes were skipped (no API key)." in summary_text(stats, cancelled=False, has_key=False)
    assert summary_text(stats, cancelled=False, has_key=False).count("no API key") == 1
    assert "Artist · Failed: lyrics lookup failed (timeout)" in summary_text(stats, False, True)


def test_removed_track_advances_progress_without_a_result():
    stats = RunStats(total=1)
    stats.record_removed()
    assert stats.processed == 1
    assert stats.complete == stats.no_lyrics == len(stats.incomplete) == 0


def test_duration_estimate_and_formatting():
    assert estimate_seconds(3, 5.0) == 15.0
    assert estimate_seconds(-1, 5.0) == 0
    assert estimate_seconds(2, -1) == 0
    assert format_duration(59) == "less than a minute"
    assert format_duration(60) == "about 1 minute"
    assert format_duration(951) == "about 16 minutes"


def test_remaining_estimate_uses_separate_measured_averages():
    assert estimate_remaining(2, 4, [2.0, 4.0], [0.2, 0.4], 3.5) == 7.2


def test_remaining_estimate_defaults_to_network_time_and_zero_local_time():
    assert estimate_remaining(2, 3, [], [], DEFAULT_TRACK_SECONDS) == 7.0
    assert estimate_remaining(0, 5, [], [], DEFAULT_TRACK_SECONDS) == 0.0


def test_confirmation_text_with_and_without_key():
    with_key = confirmation_text(400, 280, True, 5.0)
    assert "Analyze 400 tracks?" in with_key
    assert "120 are already analyzed" in with_key
    assert "lyric lookups and Claude calls" in with_key
    assert "about 23 minutes" in with_key

    without_key = confirmation_text(2, 2, False, 5.0)
    assert "lyric lookups" in without_key
    assert "Claude calls" not in without_key
    assert "Themes will be skipped (no API key)." in without_key


def test_confirmation_text_mentions_wikipedia_lookups_when_on():
    assert "need lyric and Wikipedia lookups and Claude calls." in confirmation_text(30, 30, True, 5.0, True)
    assert "need lyric and Wikipedia lookups." in confirmation_text(30, 30, False, 5.0, True)


def test_confirmation_for_all_cached_tracks():
    text = confirmation_text(23, 0, True, 5.0)
    assert "All tracks are already analyzed" in text
    assert "need lyric lookups" not in text
    assert "This takes" not in text


def test_summary_includes_cancel_and_incomplete_list():
    stats = RunStats(total=3)
    stats.record("Complete", False, "A · One")
    stats.record("Incomplete", False, "B · Two", "Claude timed out")
    text = summary_text(stats, cancelled=True, has_key=True)
    assert "Analysis cancelled." in text
    assert "Complete 1   No lyrics 0   Incomplete 1" in text
    assert "B · Two: Claude timed out" in text