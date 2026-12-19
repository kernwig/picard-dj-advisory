import importlib
import sys
import types
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6 import QtWidgets

_plugin_test_package = types.ModuleType("_plugin_test")
_plugin_test_package.__path__ = [str(Path(__file__).resolve().parents[1])]
sys.modules.setdefault("_plugin_test", _plugin_test_package)
analyzer_module = importlib.import_module("_plugin_test.analyzer")
settings = importlib.import_module("_plugin_test.settings")
Lyrics = importlib.import_module("_plugin_test.core.cache").Lyrics
Wiki = importlib.import_module("_plugin_test.core.cache").Wiki
NOT_FOUND = Wiki("", None, 0.0)


class Metadata(defaultdict):
    def __init__(self, **values):
        super().__init__(str, values)
        self.length = 0


class FakeFile:
    def __init__(self, title):
        self.metadata = Metadata(artist="Artist", title=title)
        self.state = None


class FakeCache:
    def __init__(self, lyrics=None, themes=None, wiki=NOT_FOUND):
        self.lyrics = lyrics
        self.themes = themes
        self.wiki = wiki

    def track_id(self, artist, title, duration, recording_id):
        return title

    def get_lyrics(self, _track_id):
        return self.lyrics

    def get_overrides(self, _track_id):
        return {}

    def get_themes(self, _track_id):
        return self.themes

    def get_wiki(self, _track_id):
        return self.wiki

    def average_timing(self, default):
        return default


class FakeWindow:
    def __init__(self, _total, _parent):
        self.cancel_requested = SimpleNamespace(connect=lambda _callback: None)
        self.review_requested = SimpleNamespace(connect=lambda callback: setattr(self, "review", callback))
        self.destroyed = SimpleNamespace(connect=lambda _callback: None)
        self.shown = False
        self.finished = None
        self.estimates = []

    def setAttribute(self, *_args):
        pass

    def update_progress(self, *_args):
        self.estimates.append(_args[1])

    def set_current(self, *_args):
        pass

    def show(self):
        self.shown = True

    def raise_(self):
        pass

    def isVisible(self):
        return self.shown

    def finish(self, text, can_review=False):
        self.finished = text
        self.can_review = can_review


@pytest.mark.parametrize(
    "title, lyrics, themes, api_key, refetch, expected",
    [
        ("Song", None, None, "", False, True),
        ("Song", Lyrics("found", "words", "user"), None, "key", False, True),
        ("Song", Lyrics("found", "words", "user"), {}, "key", False, False),
        ("Song", Lyrics("found", "words", "user"), None, "", False, False),
        ("Song (Instrumental)", None, None, "key", False, False),
        ("Song", Lyrics("found", "words", "user"), {}, "key", True, True),
    ],
)
def test_needs_lookup_counts_only_tracks_requiring_network_work(
    monkeypatch, title, lyrics, themes, api_key, refetch, expected
):
    monkeypatch.delenv(settings.API_KEY_ENV, raising=False)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    api = SimpleNamespace(
        plugin_config={settings.TITLE_INSTRUMENTAL: True, settings.ANTHROPIC_API_KEY: api_key}
    )
    analyzer = analyzer_module.Analyzer(api)
    analyzer._cache = FakeCache(lyrics, themes)
    file = SimpleNamespace(metadata=Metadata(artist="Artist", title=title), state=None)
    if refetch:
        analyzer._refetch.add(id(file))

    assert analyzer._needs_lookup(file) is expected
    app.processEvents()


@pytest.mark.parametrize(
    "metadata, api_key, expected",
    [
        ({"artist": "Artist", "title": "Song", "lyrics": "embedded words"}, "", False),
        ({"artist": "", "title": "", "lyrics": ""}, "", False),
        ({"artist": "Artist", "title": "Song", "lyrics": "embedded words"}, "key", True),
    ],
)
def test_needs_lookup_counts_only_actual_network_work(monkeypatch, metadata, api_key, expected):
    monkeypatch.delenv(settings.API_KEY_ENV, raising=False)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    api = SimpleNamespace(
        plugin_config={settings.TITLE_INSTRUMENTAL: True, settings.ANTHROPIC_API_KEY: api_key}
    )
    analyzer = analyzer_module.Analyzer(api)
    analyzer._cache = FakeCache()
    file = SimpleNamespace(metadata=Metadata(**metadata), state=None)

    assert analyzer._needs_lookup(file) is expected
    app.processEvents()


@pytest.mark.parametrize("enabled, expected", [(True, True), (False, False)])
def test_missing_wikipedia_entry_counts_as_network_work(monkeypatch, enabled, expected):
    monkeypatch.delenv(settings.API_KEY_ENV, raising=False)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    api = SimpleNamespace(
        plugin_config={
            settings.TITLE_INSTRUMENTAL: True,
            settings.ANTHROPIC_API_KEY: "",
            settings.WIKIPEDIA_LOOKUP: enabled,
        }
    )
    analyzer = analyzer_module.Analyzer(api)
    analyzer._cache = FakeCache(Lyrics("found", "words", "user"), {}, wiki=None)
    file = SimpleNamespace(metadata=Metadata(artist="Artist", title="Song"), state=None)

    assert analyzer._needs_lookup(file) is expected
    app.processEvents()


def _pump_run_with_cache(monkeypatch, lyrics, themes):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(analyzer_module, "AnalysisWindow", FakeWindow)
    api = SimpleNamespace(
        tagger=SimpleNamespace(window=None),
        plugin_config={settings.TITLE_INSTRUMENTAL: True, settings.ANTHROPIC_API_KEY: ""},
    )
    analyzer = analyzer_module.Analyzer(api)
    analyzer._cache = FakeCache(lyrics, themes)
    files = [FakeFile(f"Song {index}") for index in range(2)]
    analyzer.queue.submit(files)
    monkeypatch.setattr(analyzer, "_process", lambda _file, _started: None)
    analyzer._pump()
    return app, analyzer


def test_fully_cached_run_does_not_open_progress_window(monkeypatch):
    lyrics = Lyrics("found", "words", "user")
    _app, analyzer = _pump_run_with_cache(monkeypatch, lyrics, {})

    assert analyzer._run_windows == {}


def test_run_with_uncached_tracks_opens_progress_window_immediately(monkeypatch):
    _app, analyzer = _pump_run_with_cache(monkeypatch, None, None)

    window = next(iter(analyzer._run_windows.values()))
    assert window.shown


def test_waiting_automatic_run_schedules_pump_at_ready_time():
    api = SimpleNamespace(tagger=SimpleNamespace(window=None))
    analyzer = analyzer_module.Analyzer(api)
    analyzer.queue = analyzer_module.JobQueue(clock=lambda: 100.0)
    analyzer.queue.submit([FakeFile("Song")], automatic=True)
    scheduled = []
    analyzer._schedule = scheduled.append

    analyzer._pump()

    assert scheduled == [2000]


def test_run_estimate_uses_measured_network_and_local_averages():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    api = SimpleNamespace(plugin_config={})
    analyzer = analyzer_module.Analyzer(api)
    analyzer._cache = FakeCache()
    files = [FakeFile(f"Song {index}") for index in range(4)]
    run = analyzer_module.Run(1, False, items=files)
    progress = analyzer_module._RunProgress(
        run,
        analyzer_module.RunStats(total=len(files)),
        True,
        network={id(files[0]), id(files[1])},
        network_timings=[2.0, 4.0],
        local_timings=[0.2, 0.4],
    )
    window = FakeWindow(len(files), None)
    analyzer._run_windows[run.id] = window

    analyzer._update_run_window(progress)

    assert window.estimates[-1] == pytest.approx(6.6)
    app.processEvents()



def test_finished_run_offers_review_of_its_analyzed_tracks(monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    api = SimpleNamespace(tagger=SimpleNamespace(window=None), plugin_config={})
    analyzer = analyzer_module.Analyzer(api)
    files = [FakeFile(f"Song {index}") for index in range(3)]
    run = analyzer_module.Run(1, False, items=files, done=[files[2], files[0]], cancelled=True)
    progress = analyzer_module._RunProgress(run, analyzer_module.RunStats(total=3), False)
    window = FakeWindow(3, None)
    analyzer._run_windows[run.id] = window
    analyzer._run_progress[run.id] = progress

    analyzer._finish_run(progress)
    assert window.can_review is True

    opened = []

    class FakeReview:
        def __init__(self, analyzer_, files_, parent):
            opened.append((analyzer_, files_, parent))

        def exec(self):
            pass

    review_module = importlib.import_module("_plugin_test.ui.review_dialog")
    monkeypatch.setattr(review_module, "ReviewDialog", FakeReview)
    analyzer._review_run(run)
    assert opened == []  # waits for the progress window to close
    app.processEvents()
    assert opened == [(analyzer, [files[0], files[2]], None)]


def test_run_with_nothing_analyzed_offers_no_review():
    api = SimpleNamespace(tagger=SimpleNamespace(window=None), plugin_config={})
    analyzer = analyzer_module.Analyzer(api)
    run = analyzer_module.Run(1, False, items=[FakeFile("Song")], cancelled=True)
    progress = analyzer_module._RunProgress(run, analyzer_module.RunStats(total=1), False)
    window = FakeWindow(1, None)
    analyzer._run_windows[run.id] = window
    analyzer._finish_run(progress)
    assert window.can_review is False
