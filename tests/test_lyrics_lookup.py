import importlib
import os
import sys
import time
import types
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtWidgets

from core.analysis import TrackInfo

_plugin_test_package = types.ModuleType("_plugin_test")
_plugin_test_package.__path__ = [str(Path(__file__).resolve().parents[1])]
sys.modules.setdefault("_plugin_test", _plugin_test_package)
lyrics = importlib.import_module("_plugin_test.lyrics")
APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

RECORD = {"plainLyrics": "words", "instrumental": False}


class FakeReply:
    def __init__(self, status):
        self.status = status

    def attribute(self, _attribute):
        return self.status

    def errorString(self):
        return "Operation timed out" if not self.status else f"HTTP {self.status}"


class FakeWebService:
    """Fails the first `failures` requests with `status`, then answers /api/get with RECORD."""

    def __init__(self, failures, status=0):
        self.failures = failures
        self.status = status
        self.requests = []

    def get_url(self, url, unencoded_queryargs, headers, handler):
        self.requests.append(url)
        if self.failures:
            self.failures -= 1
            handler(b"", FakeReply(self.status), "error")
        else:
            handler(RECORD, None, None)


def _fetch(web):
    results = []
    logger = SimpleNamespace(debug=lambda *a: None)
    api = SimpleNamespace(web_service=web, logger=logger, manifest=SimpleNamespace(version="1.0"))
    info = TrackInfo(artist="A Band", title="Song", album="Album", duration=200)
    lyrics.fetch(api, info, lambda result, error: results.append((result, error)))
    deadline = time.monotonic() + 5
    while not results and time.monotonic() < deadline:
        APP.processEvents()
        time.sleep(0.01)
    assert len(results) == 1
    return results[0]


@pytest.fixture(autouse=True)
def no_waits(monkeypatch):
    monkeypatch.setattr(lyrics.network, "NETWORK_RETRY_WAIT_S", 0)


def test_a_timeout_is_retried():
    web = FakeWebService(failures=2)
    result, error = _fetch(web)
    assert error == "" and result.status == "found" and len(web.requests) == 3


def test_lasting_timeouts_are_an_error():
    web = FakeWebService(failures=99)
    result, error = _fetch(web)
    assert result is None and error == "Operation timed out"
    assert len(web.requests) == 1 + lyrics.network.NETWORK_RETRIES


def test_a_rejected_request_is_not_retried():
    web = FakeWebService(failures=99, status=403)
    result, error = _fetch(web)
    assert result is None and error == "LRCLIB returned HTTP 403" and len(web.requests) == 1
