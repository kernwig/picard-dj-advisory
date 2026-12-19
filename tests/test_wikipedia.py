"""wikipedia.py and the analyzer's Wikipedia step, with a fake web service. No live requests."""

import importlib
import json
import os
import sys
import time
import types
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtWidgets

_plugin_test_package = types.ModuleType("_plugin_test")
_plugin_test_package.__path__ = [str(Path(__file__).resolve().parents[1])]
sys.modules.setdefault("_plugin_test", _plugin_test_package)
wikipedia = importlib.import_module("_plugin_test.wikipedia")
analyzer_module = importlib.import_module("_plugin_test.analyzer")
settings = importlib.import_module("_plugin_test.settings")
cache_module = importlib.import_module("_plugin_test.core.cache")
language = importlib.import_module("_plugin_test.core.language")
wikicharts = importlib.import_module("_plugin_test.core.wikicharts")
themes_core = importlib.import_module("_plugin_test.core.themes")

APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
FIXTURES = Path(__file__).parent / "fixtures" / "wikipedia"
HIGH_ROAD_ID = 78366989


def _fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _search(*pages):
    return {"query": {"pages": [dict(page, index=i + 1) for i, page in enumerate(pages)]}}


def _page_response(title, pageid, text):
    return {"query": {"pages": [{"pageid": pageid, "title": title, "revisions": [{"slots": {"main": {"content": text}}}]}]}}


class FakeReply:
    def __init__(self, status):
        self.status = status

    def attribute(self, _attribute):
        return self.status

    def rawHeader(self, _name):
        return b""

    def errorString(self):
        return f"HTTP {self.status}"


class FakeWebService:
    """Answers GETs from `pages` (by request), and POSTs from `claude` replies in order."""

    def __init__(self, search=None, pages=None, claude=()):
        self.search = search
        self.pages = pages
        self.claude = list(claude)
        self.gets = []
        self.posts = []

    def get_url(self, url, unencoded_queryargs, headers, parse_response_type, handler):
        self.gets.append((url, headers))
        query = parse_qs(urlparse(url).query)
        reply = self.search if query.get("generator") == ["search"] else self.pages
        if isinstance(reply, int):
            handler(None, FakeReply(reply), "network error")
        else:
            handler(json.dumps(reply).encode(), None, None)

    def post_url(self, url, data, headers, request_mimetype, handler):
        self.posts.append((url, json.loads(data), headers))
        reply = self.claude.pop(0)
        if isinstance(reply, int):
            handler(b"{}", FakeReply(reply), "error")
        else:
            document = {"stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(reply)}]}
            handler(document, None, None)


def _api(web, key=""):
    logger = SimpleNamespace(debug=lambda *a: None, info=lambda *a: None, warning=lambda *a: None,
                             error=lambda *a: None, exception=lambda *a: None)
    config = {
        settings.TITLE_INSTRUMENTAL: True,
        settings.ANTHROPIC_API_KEY: key,
        settings.CLAUDE_MODEL: "",
        settings.WIKIPEDIA_LOOKUP: True,
    }
    return SimpleNamespace(web_service=web, logger=logger, plugin_config=config, manifest=SimpleNamespace(version="1.0"),
                           tagger=SimpleNamespace(window=None))


def _lookup(web, artist, title, key="", year=None):
    results = []
    claude = wikipedia.ClaudeAccess(key, "claude-haiku-5-5") if key else None
    wikipedia.lookup(_api(web, key), wikipedia.TrackQuery(artist, title, year, "Country"),
                     lambda result, error: results.append((result, error)), None, claude)
    APP.processEvents()
    assert len(results) == 1
    return results[0]


HIGH_ROAD_SEARCH = _search(
    {"pageid": 1, "title": "High Road", "description": "Disambiguation page"},
    {"pageid": HIGH_ROAD_ID, "title": "High Road (Zach Bryan song)", "description": "2024 single by Zach Bryan"},
)
MISTY_SEARCH = _search(
    {"pageid": 100, "title": "Misty (song)", "description": "1954 instrumental with lyrics added in 1959"},
    {"pageid": 101, "title": "Play Misty for Me", "description": "1971 film"},
    {"pageid": 102, "title": "Misty (Kate Bush song)", "description": "2011 song by Kate Bush"},
)
PROSE_PAGE = _page_response("Song (song)", 5, "'''Song''' peaked at No. 14 on the ''Billboard'' Hot 100 in 1975.\n")
PROSE_SEARCH = _search({"pageid": 5, "title": "Song (song)", "description": "song"})
CLAUDE_ANSWER = {
    "version_artist": "A Band",
    "matches_track": True,
    "genres": ["Country"],
    "weekly": [{"chart": "Billboard Hot 100", "peak": 14, "year": 1975}],
    "year_end": [],
}


# --- wikipedia._Lookup ---------------------------------------------------------


def test_described_article_is_fetched_alone_and_parsed():
    web = FakeWebService(HIGH_ROAD_SEARCH, _fixture("high_road.json"))
    result, error = _lookup(web, "Zach Bryan", "High Road", key="key")
    assert error == "" and result.article == "High Road (Zach Bryan song)"
    assert [(e.chart, e.peak) for e in result.weekly] == [("Country", 6), ("Rock", 6), ("Hot", 29)]
    assert web.posts == []  # a readable page never goes to Claude
    search, page = [parse_qs(urlparse(url).query) for url, _ in web.gets]
    assert search["gsrsearch"] == ['"High Road" Zach Bryan song'] and search["maxlag"] == ["5"]
    assert page["pageids"] == [str(HIGH_ROAD_ID)] and page["formatversion"] == ["2"]
    assert all(headers["User-Agent"].startswith("DJ-Advisory/1.0") for _, headers in web.gets)


def test_title_matches_are_fetched_together_and_the_artists_version_is_used():
    web = FakeWebService(MISTY_SEARCH, _fixture("misty.json"))
    result, error = _lookup(web, "Ray Stevens", "Misty")
    assert error == "" and result.artist == "Ray Stevens" and result.tag_genres == ["Country"]
    assert len(web.gets) == 2
    assert parse_qs(urlparse(web.gets[1][0]).query)["pageids"] == ["100|102"]


def test_no_version_by_the_artist_without_a_key_is_no_article():
    web = FakeWebService(MISTY_SEARCH, _fixture("misty.json"))
    assert _lookup(web, "Sarah Vaughan", "Misty") == (None, "")
    assert web.posts == []


def test_no_title_match_makes_one_request():
    web = FakeWebService(_search({"pageid": 1, "title": "Other Song", "description": "song by A Band"}), {})
    assert _lookup(web, "A Band", "Song") == (None, "")
    assert len(web.gets) == 1


@pytest.mark.parametrize(
    "search, pages, message",
    [
        (503, None, "Wikipedia returned HTTP 503"),
        ({"error": {"code": "readapidenied", "info": "No read access"}}, None, "Wikipedia error readapidenied"),
        (HIGH_ROAD_SEARCH, 404, "Wikipedia returned HTTP 404"),
    ],
)
def test_wikipedia_errors_are_reported_not_answered(search, pages, message):
    result, error = _lookup(FakeWebService(search, pages), "Zach Bryan", "High Road")
    assert result is None and error.startswith(message)


MAXLAG = {"error": {"code": "maxlag", "info": "Waiting for a database server"}}


def _lookup_waiting(web, artist, title):
    results = []
    wikipedia.lookup(_api(web), wikipedia.TrackQuery(artist, title), lambda result, error: results.append((result, error)))
    deadline = time.monotonic() + 5
    while not results and time.monotonic() < deadline:
        APP.processEvents()
        time.sleep(0.01)
    assert len(results) == 1
    return results[0]


def test_maxlag_is_waited_out_and_retried(monkeypatch):
    monkeypatch.setattr(wikipedia, "MAXLAG_WAIT_S", 0)

    class Lagging(FakeWebService):
        def get_url(self, url, **kw):
            if len(self.gets) == 0:
                self.gets.append((url, kw["headers"]))
                kw["handler"](json.dumps(MAXLAG).encode(), None, None)
            else:
                super().get_url(url, **kw)

    web = Lagging(HIGH_ROAD_SEARCH, _fixture("high_road.json"))
    result, error = _lookup_waiting(web, "Zach Bryan", "High Road")
    assert error == "" and result.article == "High Road (Zach Bryan song)"
    assert len(web.gets) == 3  # the search twice, then the page


def test_lasting_maxlag_is_an_error(monkeypatch):
    monkeypatch.setattr(wikipedia, "MAXLAG_WAIT_S", 0)
    web = FakeWebService(MAXLAG, None)
    result, error = _lookup_waiting(web, "Zach Bryan", "High Road")
    assert result is None and error.startswith("Wikipedia error maxlag")
    assert len(web.gets) == 1 + wikipedia.MAXLAG_RETRIES


class Flaky(FakeWebService):
    """The first `failures` GETs fail with `status` (0: no reply, as for a timeout)."""

    def __init__(self, *args, failures=1, status=0, **kw):
        super().__init__(*args, **kw)
        self.failures = failures
        self.status = status

    def get_url(self, url, **kw):
        if self.failures:
            self.failures -= 1
            self.gets.append((url, kw["headers"]))
            kw["handler"](b"", FakeReply(self.status), "NetworkError.TimeoutError")
        else:
            super().get_url(url, **kw)


@pytest.mark.parametrize("status", [0, 502])
def test_a_timeout_or_server_error_is_retried(monkeypatch, status):
    monkeypatch.setattr(wikipedia.network, "NETWORK_RETRY_WAIT_S", 0)
    web = Flaky(HIGH_ROAD_SEARCH, _fixture("high_road.json"), failures=2, status=status)
    result, error = _lookup_waiting(web, "Zach Bryan", "High Road")
    assert error == "" and result.article == "High Road (Zach Bryan song)"
    assert len(web.gets) == 4  # the search three times, then the page


def test_lasting_timeouts_are_an_error(monkeypatch):
    monkeypatch.setattr(wikipedia.network, "NETWORK_RETRY_WAIT_S", 0)
    web = Flaky(HIGH_ROAD_SEARCH, None, failures=99)
    result, error = _lookup_waiting(web, "Zach Bryan", "High Road")
    assert result is None and error == "NetworkError.TimeoutError"
    assert len(web.gets) == 1 + wikipedia.network.NETWORK_RETRIES


def test_rejected_requests_are_not_retried(monkeypatch):
    monkeypatch.setattr(wikipedia.network, "NETWORK_RETRY_WAIT_S", 0)
    web = Flaky(HIGH_ROAD_SEARCH, None, failures=99, status=403)
    result, error = _lookup_waiting(web, "Zach Bryan", "High Road")
    assert result is None and error == "Wikipedia returned HTTP 403" and len(web.gets) == 1


def test_claude_reads_a_page_the_parser_cannot():
    web = FakeWebService(PROSE_SEARCH, PROSE_PAGE, [CLAUDE_ANSWER])
    result, error = _lookup(web, "A Band", "Song", key="key", year=1975)
    assert error == ""
    assert [(e.chart, e.peak, e.year, e.claude) for e in result.weekly] == [("Hot", 14, 1975, True)]
    assert result.tag_genres == []  # no infobox matched, so the genre tag is left alone
    url, body, headers = web.posts[0]
    assert url == "https://api.anthropic.com/v1/messages" and headers["x-api-key"] == "key"
    assert body["model"] == "claude-haiku-5-5"
    assert "peaked at No. 14" in body["messages"][0]["content"]


def test_claude_saying_another_recording_is_no_article():
    web = FakeWebService(PROSE_SEARCH, PROSE_PAGE, [dict(CLAUDE_ANSWER, matches_track=False)])
    assert _lookup(web, "A Band", "Song", key="key") == (None, "")


def test_claude_error_keeps_the_parsers_result_for_a_retry():
    web = FakeWebService(MISTY_SEARCH, _fixture("misty.json"), [500, 500])
    result, error = _lookup(web, "Sarah Vaughan", "Misty", key="key")
    assert result.retry and result.article == "Misty (song)" and result.weekly == []
    assert error.startswith("Claude returned HTTP 500")
    assert len(web.posts) == 2  # retried once, as for theme checks


# --- The analyzer's Wikipedia step ----------------------------------------------------


class Metadata(defaultdict):
    """Enough of Picard's Metadata: multi-value tags are lists, read joined with '; '."""

    def __init__(self, **values):
        super().__init__(str, values)
        self.length = 200_000

    def __getitem__(self, name):
        value = super().__getitem__(name)
        return "; ".join(value) if isinstance(value, list) else value

    def getall(self, name):
        value = super().__getitem__(name)
        return list(value) if isinstance(value, list) else ([value] if value else [])


class FakeFile:
    def __init__(self, artist, title, genre=""):
        self.metadata = Metadata(artist=artist, title=title)
        if genre:
            self.metadata["genre"] = [genre]
        self.state = None
        self.parent_item = None
        self.updates = 0

    def update(self):
        self.updates += 1


def _analyzer(monkeypatch, tmp_path, web, key=""):
    monkeypatch.delenv(settings.API_KEY_ENV, raising=False)
    monkeypatch.setattr(analyzer_module.paths, "chart_db_path", lambda: tmp_path / "missing.db")
    analyzer = analyzer_module.Analyzer(_api(web, key))
    analyzer._cache = cache_module.Cache(str(tmp_path / "cache.db"))
    analyzer._detector = language.Detector([], [])
    analyzer._junk = []
    return analyzer


def _analyze(analyzer, file):
    tid = analyzer.track_id(file)
    if analyzer.cache.get_lyrics(tid) is None:
        analyzer.cache.set_lyrics(tid, "found", "la la la", "user")
    analyzer.queue.submit([file])
    analyzer._pump()
    APP.processEvents()
    return tid


def test_analyzer_looks_up_caches_and_writes_comment_and_genres(monkeypatch, tmp_path):
    web = FakeWebService(HIGH_ROAD_SEARCH, _fixture("high_road.json"))
    analyzer = _analyzer(monkeypatch, tmp_path, web)
    file = FakeFile("Zach Bryan", "High Road", genre="Americana")
    tid = _analyze(analyzer, file)
    assert file.metadata["comment"] == "6-?? 2024#6Country 2025YE#59Country"
    assert file.metadata.getall("genre") == ["Americana", "Country"]
    assert analyzer.cache.get_wiki(tid).article == "High Road (Zach Bryan song)"
    assert len(web.gets) == 2 and file.updates == 1

    # A cached track makes no requests, and a re-match that reset the genres gets them back.
    file.metadata["genre"] = ["Americana"]
    assert not analyzer._needs_lookup(file)
    _analyze(analyzer, file)
    assert len(web.gets) == 2
    assert file.metadata.getall("genre") == ["Americana", "Country"]
    _analyze(analyzer, file)
    assert file.metadata.getall("genre") == ["Americana", "Country"] and file.updates == 2  # nothing changed


def test_analyzer_caches_no_article_and_leaves_genres_alone(monkeypatch, tmp_path):
    web = FakeWebService(_search(), {})
    analyzer = _analyzer(monkeypatch, tmp_path, web)
    file = FakeFile("Nobody", "Unknown Song", genre="Rock")
    tid = _analyze(analyzer, file)
    cached = analyzer.cache.get_wiki(tid)
    assert cached is not None and cached.payload is None
    assert file.metadata["comment"] == "?-??"  # no charts imported and nothing on Wikipedia
    assert file.metadata.getall("genre") == ["Rock"]
    assert not analyzer._needs_lookup(file)


def test_analyzer_network_error_caches_nothing_and_completes(monkeypatch, tmp_path):
    web = FakeWebService(503, None)
    analyzer = _analyzer(monkeypatch, tmp_path, web)
    file = FakeFile("Zach Bryan", "High Road")
    tid = _analyze(analyzer, file)
    assert analyzer.cache.get_wiki(tid) is None
    assert file.metadata["comment"] == "?-??"
    assert analyzer._needs_lookup(file)  # tried again next time


def test_analyzer_genre_tag_without_chart_tables(monkeypatch, tmp_path):
    text = "{{Infobox song|artist=[[A Band]]|genre={{hlist|[[Country music|Country]]|[[country pop]]}}}}\nA song.\n"
    web = FakeWebService(_search({"pageid": 5, "title": "Song (song)", "description": "song by A Band"}),
                         _page_response("Song (song)", 5, text))
    analyzer = _analyzer(monkeypatch, tmp_path, web)
    file = FakeFile("A Band", "Song", genre="country")
    _analyze(analyzer, file)
    assert file.metadata.getall("genre") == ["country", "country pop"]


def test_analyzer_claude_failure_is_retried_on_the_next_analyze(monkeypatch, tmp_path):
    web = FakeWebService(MISTY_SEARCH, _fixture("misty.json"), [500, 500])
    analyzer = _analyzer(monkeypatch, tmp_path, web, key="key")
    analyzer.cache.set_themes(analyzer.track_id(FakeFile("Sarah Vaughan", "Misty")), {}, "model")
    file = FakeFile("Sarah Vaughan", "Misty")
    tid = _analyze(analyzer, file)
    assert analyzer.cache.get_wiki(tid).payload["retry"] is True
    assert analyzer._needs_lookup(file)


def test_analyzer_rejected_key_stops_claude_for_the_session(monkeypatch, tmp_path):
    web = FakeWebService(MISTY_SEARCH, _fixture("misty.json"), [401])
    analyzer = _analyzer(monkeypatch, tmp_path, web, key="bad")
    file = FakeFile("Sarah Vaughan", "Misty")
    analyzer.cache.set_themes(analyzer.track_id(file), {}, "model")
    _analyze(analyzer, file)
    assert analyzer._rejected_key == "bad"
    assert analyzer._claude_access(-1) is None


def test_apply_genres_writes_the_file_and_its_track(monkeypatch):
    track = SimpleNamespace(metadata=Metadata())
    track.metadata["genre"] = ["Pop"]
    monkeypatch.setattr(analyzer_module, "Track", SimpleNamespace)
    file = FakeFile("A", "B", genre="Pop")
    file.parent_item = track
    assert analyzer_module.apply_genres(file, ["Country", "pop"])
    assert file.metadata.getall("genre") == track.metadata.getall("genre") == ["Pop", "Country"]
    assert not analyzer_module.apply_genres(file, ["Country"])
    assert not analyzer_module.apply_genres(file, [])
