"""Download Billboard datasets through Picard and build its local chart database."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from threading import Event
from typing import Callable

from PyQt6 import QtCore
from PyQt6.QtNetwork import QNetworkRequest

from . import paths
from .core.chartimport import (
    GENRE_FILES,
    HOT100_URL,
    YEAR_END_TITLE,
    ImportCancelled,
    build_database,
    genre_url,
    replace_database,
    temporary_path,
    year_end_batches,
    year_end_query_url,
    year_end_years,
)
from .core.wikitext import pages_from_response
from .lyrics import user_agent

CSV_DEADLINE_MS = 10 * 60 * 1000
YEAR_END_DEADLINE_MS = 90 * 1000


def _status_code(reply) -> int:
    if reply is None:
        return 0
    code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    return int(code) if code else 0


def _error_text(reply, code: int, error) -> str:
    if code and not 200 <= code < 300:
        return f"HTTP {code}"
    text = str(error) if error else ""
    if text:
        return text
    text = reply.errorString() if reply is not None else ""
    return text or "network error"


def _decode_document(document) -> str:
    if isinstance(document, str):
        return document
    if isinstance(document, (bytes, bytearray, memoryview, QtCore.QByteArray)):
        return bytes(document).decode("utf-8", errors="replace")
    raise ValueError("The server returned an unexpected response format.")


class _BuildSignals(QtCore.QObject):
    completed = QtCore.pyqtSignal(object, object)


class _BuildWorker(QtCore.QRunnable):
    def __init__(self, path: Path, hot100: str, genres: dict[str, str], year_end_wikitext: dict[int, str], today: date,
                 cancelled: Event):
        super().__init__()
        self.path = path
        self.hot100 = hot100
        self.genres = genres
        self.year_end_wikitext = year_end_wikitext
        self.today = today
        self.cancelled = cancelled
        self.signals = _BuildSignals()

    def run(self) -> None:
        try:
            result = build_database(
                self.path,
                self.hot100,
                self.genres,
                self.year_end_wikitext,
                self.today,
                replace=False,
                cancel_event=self.cancelled,
            )
            self.signals.completed.emit(result, None)
        except ImportCancelled as error:
            self.signals.completed.emit(None, str(error))
        except Exception as error:
            self.signals.completed.emit(None, error)


class Importer(QtCore.QObject):
    """One sequential download and off-main-thread database build."""

    progress = QtCore.pyqtSignal(str, int, int)
    finished = QtCore.pyqtSignal(bool, str)

    def __init__(self, api, path: Path, before_replace: Callable[[], None], parent=None):
        super().__init__(parent)
        self.api = api
        self.path = Path(path)
        self.before_replace = before_replace
        self.today = date.today()
        self.years = year_end_years(self.today)
        self.year_batches = year_end_batches(self.years)
        self.total = 1 + len(GENRE_FILES) + len(self.year_batches)
        self.step = 0
        self.hot100 = ""
        self.genres: dict[str, str] = {}
        self.year_wikitext: dict[int, str] = {}
        self.genre_index = 0
        self.year_index = 0
        self.current_kind: tuple[str, object] | None = None
        self.request_token = 0
        self.done = False
        self.cancelled = Event()
        self.worker: _BuildWorker | None = None

        self.deadline = QtCore.QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self._on_timeout)

    def start(self) -> None:
        self._get("hot100", HOT100_URL, CSV_DEADLINE_MS)

    def cancel(self) -> None:
        if self.done or self.cancelled.is_set():
            return
        self.cancelled.set()
        self.request_token += 1
        self.deadline.stop()
        self.current_kind = None
        if self.worker is None:
            temporary_path(self.path).unlink(missing_ok=True)
            self._finish(False, "Billboard import cancelled; existing chart data was kept.")

    def _emit_progress(self, text: str) -> None:
        self.progress.emit(text, self.step, self.total)

    def _get(self, kind: str, url: str, deadline_ms: int, detail: object = None) -> None:
        if self.cancelled.is_set() or self.done:
            return
        self.step += 1
        self.current_kind = (kind, detail)
        self.request_token += 1
        token = self.request_token
        if kind == "hot100":
            label = "Downloading weekly Hot 100 data"
        elif kind == "genre":
            label = f"Downloading weekly {detail} chart"
        else:
            batch = detail
            label = f"Downloading year-end charts {batch[0]}–{batch[-1]} ({self.year_index}/{len(self.year_batches)})"
        self._emit_progress(label)
        self.deadline.start(deadline_ms)
        try:
            self.api.web_service.get_url(
                url=url,
                unencoded_queryargs={},
                headers={"User-Agent": user_agent(self.api)},
                parse_response_type=None,
                handler=lambda document, reply, error, request_token=token: self._on_reply(
                    request_token, document, reply, error
                ),
            )
        except Exception as error:
            self.deadline.stop()
            self._download_failed(_error_text(None, 0, error))

    def _on_reply(self, token: int, document, reply, error) -> None:
        if self.done or self.cancelled.is_set() or token != self.request_token or self.current_kind is None:
            return
        self.deadline.stop()
        kind, detail = self.current_kind
        self.current_kind = None
        self.request_token += 1
        code = _status_code(reply)
        failed = error is not None or (code and not 200 <= code < 300) or document is None
        if failed:
            message = _error_text(reply, code, error)
            if kind == "year_end":
                for year in detail:
                    self.api.logger.warning("DJ Advisory: year-end chart %s was skipped: %s", year, message)
                self._download_next_year()
            else:
                self._download_failed(message)
            return
        try:
            text = _decode_document(document)
            if not text.strip():
                raise ValueError("The server returned an empty response.")
        except (TypeError, ValueError) as error:
            if kind == "year_end":
                for year in detail:
                    self.api.logger.warning("DJ Advisory: year-end chart %s was skipped: %s", year, error)
                self._download_next_year()
            else:
                self._download_failed(str(error))
            return

        if kind == "hot100":
            self.hot100 = text
            self._download_genre(0)
        elif kind == "genre":
            self.genres[str(detail)] = text
            self.genre_index += 1
            self._download_genre(self.genre_index)
        else:
            try:
                pages = pages_from_response(text)
            except (TypeError, ValueError) as error:
                for year in detail:
                    self.api.logger.warning("DJ Advisory: year-end chart %s was skipped: %s", year, error)
                self._download_next_year()
                return
            for year in detail:
                title = YEAR_END_TITLE.format(year)
                page = pages.get(title)
                if page is None:
                    page = pages.get(title.replace("_", " "))
                if page is None:
                    self.api.logger.warning("DJ Advisory: year-end chart %s was missing from the API response", year)
                else:
                    self.year_wikitext[year] = page
            self._download_next_year()

    def _on_timeout(self) -> None:
        if self.done or self.cancelled.is_set() or self.current_kind is None:
            return
        kind, detail = self.current_kind
        self.current_kind = None
        self.request_token += 1
        if kind == "year_end":
            for year in detail:
                self.api.logger.warning("DJ Advisory: year-end chart %s timed out and was skipped", year)
            self._download_next_year()
        else:
            self._download_failed("No reply before the download deadline.")

    def _download_failed(self, reason: str) -> None:
        if self.done or self.cancelled.is_set():
            return
        self.deadline.stop()
        self.current_kind = None
        self._finish(False, f"Billboard import failed: {reason}. Existing chart data was not changed.")

    def _download_genre(self, index: int) -> None:
        charts = list(GENRE_FILES)
        if index >= len(charts):
            self.year_index = 0
            self._download_next_year()
            return
        chart = charts[index]
        self._get("genre", genre_url(chart), CSV_DEADLINE_MS, chart)

    def _download_next_year(self) -> None:
        if self.done or self.cancelled.is_set():
            return
        self.current_kind = None
        if self.year_index >= len(self.year_batches):
            self._build()
            return
        years = self.year_batches[self.year_index]
        self.year_index += 1
        self._get("year_end", year_end_query_url(years), YEAR_END_DEADLINE_MS, years)

    def _build(self) -> None:
        if self.done or self.cancelled.is_set():
            return
        self._emit_progress("Building the chart database…")
        self.worker = _BuildWorker(self.path, self.hot100, self.genres, self.year_wikitext, self.today, self.cancelled)
        self.worker.signals.completed.connect(self._on_build_done)
        QtCore.QThreadPool.globalInstance().start(self.worker)

    def _on_build_done(self, result, error) -> None:
        self.worker = None
        temp = temporary_path(self.path)
        if self.cancelled.is_set():
            temp.unlink(missing_ok=True)
            self._finish(False, "Billboard import cancelled; existing chart data was kept.")
            return
        if error is not None:
            temp.unlink(missing_ok=True)
            self._finish(False, f"Billboard database could not be built: {error}. Existing chart data was not changed.")
            return
        try:
            self.before_replace()
            replace_database(self.path)
        except Exception as error:
            temp.unlink(missing_ok=True)
            self._finish(False, f"Could not install Billboard data: {error}. Existing chart data was not changed.")
            return
        self._finish(True, f"Billboard data imported on {result.imported}.\n{result.summary}")

    def _finish(self, ok: bool, message: str) -> None:
        if self.done:
            return
        self.done = True
        self.deadline.stop()
        self.current_kind = None
        self.finished.emit(ok, message)


_active: tuple[Importer, object] | None = None


def start_import(api, parent=None, before_replace: Callable[[], None] | None = None):
    """Show a single non-modal import window and start or re-show its import."""
    global _active
    if _active is not None and not _active[0].done:
        window = _active[1]
        window.show()
        window.raise_()
        window.activateWindow()
        return window

    from .ui.progress_window import ProgressWindow

    path = paths.chart_db_path()
    window = ProgressWindow(parent)
    importer = Importer(api, path, before_replace or (lambda: None), window)
    window._importer = importer
    importer.progress.connect(window.update_progress)
    importer.finished.connect(window.finish_import)
    window.cancel_requested.connect(importer.cancel)
    _active = (importer, window)

    def clear_active(_ok: bool, _message: str) -> None:
        global _active
        if _active is not None and _active[0] is importer:
            _active = None

    importer.finished.connect(clear_active)
    window.show()
    QtCore.QTimer.singleShot(0, importer.start)
    return window