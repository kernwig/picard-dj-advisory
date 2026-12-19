"""Lyrics lookups on LRCLIB through Picard's web service.

1. GET /api/get with artist, title, album, and duration (needs the duration
   within about 2 seconds).
2. If that finds nothing, GET /api/search by artist and title, and pick the
   closest result (core/lrclib.py).

Picard spaces out requests to the same host and retries 429 and 503 replies
itself. A timeout, a dropped connection or a passing server error comes back
as a failure, which the plugin retries (core/network.py). Picard drops a
request without calling back when the user stops all requests, so every
lookup also has its own deadline.
"""

from __future__ import annotations

from typing import Any, Callable

from PyQt6 import QtCore
from PyQt6.QtNetwork import QNetworkRequest

from .core import lrclib, network
from .core.analysis import TrackInfo

HOMEPAGE = "https://github.com/kernwig/picard-dj-advisory"
DEADLINE_MS = 120_000

# callback(outcome, error): outcome is None when the lookup failed, and error says why.
Callback = Callable[["lrclib.Outcome | None", str], None]


def user_agent(api) -> str:
    version = None
    try:
        version = api.manifest.version
    except Exception:
        pass
    return f"DJ-Advisory/{version or 'dev'} (Picard plugin; {HOMEPAGE})"


def _status_code(reply) -> int:
    code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) if reply is not None else None
    return int(code) if code else 0


class _Lookup(QtCore.QObject):
    """One track's lookup: /api/get, then /api/search, with a deadline."""

    def __init__(self, api, info: TrackInfo, callback: Callback, parent=None):
        super().__init__(parent)
        self.api = api
        self.info = info
        self.callback = callback
        self.done = False
        self.last_request: tuple[str, dict[str, str], Any] | None = None
        self.network_retries = 0
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self._finish(None, "no reply from LRCLIB"))

    def start(self) -> None:
        self.timer.start(DEADLINE_MS)
        params = lrclib.get_params(self.info.artist, self.info.title, self.info.album, self.info.duration)
        if params:
            self.api.logger.debug("DJ Advisory: LRCLIB /api/get %s - %s", self.info.artist, self.info.title)
            self._request(lrclib.GET_PATH, params, self._on_get)
        else:
            self.api.logger.debug("DJ Advisory: LRCLIB /api/search %s - %s (no duration)", self.info.artist, self.info.title)
            self._search()

    def _request(self, path: str, params: dict[str, str], handler) -> None:
        self.last_request = (path, params, handler)
        self.api.web_service.get_url(
            url=f"https://{lrclib.HOST}{path}",
            unencoded_queryargs=params,
            headers={"User-Agent": user_agent(self.api)},
            handler=handler,
        )

    def _search(self) -> None:
        params = lrclib.search_params(self.info.artist, self.info.title)
        if not params:
            self._finish(lrclib.NOT_FOUND, "")
            return
        self._request(lrclib.SEARCH_PATH, params, self._on_search)

    def _on_get(self, document: Any, reply, error) -> None:
        if self.done:
            return
        if error is None and isinstance(document, dict):
            result = lrclib.outcome(document)
            if result != lrclib.NOT_FOUND:
                self.api.logger.debug("DJ Advisory: LRCLIB /api/get -> %s", result.status)
                self._finish(result, "")
                return
            self.api.logger.debug("DJ Advisory: LRCLIB /api/get returned 404, trying search")
            self._search()
            return
        code = _status_code(reply)
        if code in (400, 404):
            self.api.logger.debug("DJ Advisory: LRCLIB /api/get -> %d, trying search", code)
            self._search()
            return
        self._fail(reply, code)

    def _on_search(self, document: Any, reply, error) -> None:
        if self.done:
            return
        if error is None and isinstance(document, list):
            record = lrclib.best_search_result(document, self.info.artist, self.info.title, self.info.duration)
            result = lrclib.outcome(record) if record else lrclib.NOT_FOUND
            self.api.logger.debug("DJ Advisory: LRCLIB /api/search -> %d results, picked %s",
                                  len(document), result.status)
            self._finish(result, "")
            return
        code = _status_code(reply)
        if code in (400, 404):
            self.api.logger.debug("DJ Advisory: LRCLIB /api/search -> %d (no match)", code)
            self._finish(lrclib.NOT_FOUND, "")
            return
        self._fail(reply, code)

    def _fail(self, reply, code: int) -> None:
        """Retry a passing failure (core/network.py), or give up."""
        problem = self._describe(reply, code)
        if network.is_transient(code) and self.network_retries < network.NETWORK_RETRIES and self.last_request:
            self.network_retries += 1
            wait = network.retry_wait_s(self.network_retries)
            self.api.logger.debug(
                "DJ Advisory: LRCLIB %s; trying again in %d s (%s - %s)",
                problem, wait, self.info.artist, self.info.title,
            )
            self.timer.start(DEADLINE_MS + wait * 1000)
            QtCore.QTimer.singleShot(wait * 1000, self._resend)
            return
        self._finish(None, problem)

    def _resend(self) -> None:
        if not self.done and self.last_request is not None:
            self._request(*self.last_request)

    @staticmethod
    def _describe(reply, code: int) -> str:
        if code:
            return f"LRCLIB returned HTTP {code}"
        text = reply.errorString() if reply is not None else ""
        return text or "network error"

    def _finish(self, result, error: str) -> None:
        if self.done:
            return
        self.done = True
        self.timer.stop()
        try:
            self.callback(result, error)
        finally:
            self.deleteLater()


def fetch(api, info: TrackInfo, callback: Callback, parent=None) -> None:
    """Look up lyrics for a track. Calls back on Picard's main thread."""
    _Lookup(api, info, callback, parent).start()
