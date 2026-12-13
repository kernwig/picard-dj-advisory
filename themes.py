"""Claude theme classification through Picard's web service.

- HTTP 429 (rate limit) and 529 (overloaded): wait for the retry-after time, or
  back off doubling up to a minute, and try again, up to MAX_WAITS times.
- Other errors: retried once, then the lookup fails and the track is marked
  Unchecked.
- Picard drops a request without calling back when it times out, so each
  attempt has its own deadline.
The API key is sent only in the x-api-key header and never logged.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from PyQt6 import QtCore
from PyQt6.QtNetwork import QNetworkRequest

from .core import themes as core

DEADLINE_MS = 120_000
MAX_WAITS = 8
FIRST_BACKOFF_S = 2
MAX_BACKOFF_S = 60

# callback(result, error): result is None when classification failed, and error says why.
Callback = Callable[[dict | None, str], None]


def _status(reply) -> int:
    code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) if reply is not None else None
    return int(code) if code else 0


def _retry_after(reply) -> float | None:
    if reply is None:
        return None
    try:
        value = bytes(reply.rawHeader(b"retry-after")).decode().strip()
        return float(value) if value else None
    except (ValueError, TypeError, AttributeError):
        return None


class _Request(QtCore.QObject):
    """One POST to the Messages API, with waits and retries."""

    def __init__(
        self, api, api_key: str, body: dict, on_document, on_error, logger_note: str, parent=None, on_wait=None
    ):
        super().__init__(parent)
        self.api = api
        self.api_key = api_key
        self.data = json.dumps(body)
        self.on_document = on_document
        self.on_error = on_error
        self.on_wait = on_wait
        self.note = logger_note
        self.attempt = 0
        self.waits = 0
        self.other_retries = 0
        self.done = False
        self.deadline = QtCore.QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self._timed_out)

    def send(self) -> None:
        self.attempt += 1
        token = self.attempt
        self.deadline.start(DEADLINE_MS)
        self.api.logger.debug(
            "DJ Advisory: Claude POST attempt %d for %s", self.attempt, self.note
        )
        self.api.web_service.post_url(
            url=f"https://{core.HOST}{core.PATH}",
            data=self.data,
            headers=core.headers(self.api_key),
            request_mimetype="application/json",
            handler=lambda document, reply, error: self._on_reply(token, document, reply, error),
        )

    def _timed_out(self) -> None:
        self.attempt += 1  # ignore the reply if it arrives late
        self._retry_or_fail("no reply from Claude")

    def _on_reply(self, token: int, document: Any, reply, error) -> None:
        if self.done or token != self.attempt:
            return
        self.deadline.stop()
        if error is None:
            self._finish()
            self.on_document(document)
            return
        status = _status(reply)
        if core.is_retryable_wait(status) and self.waits < MAX_WAITS:
            self.waits += 1
            wait = _retry_after(reply)
            if wait is None:
                wait = min(MAX_BACKOFF_S, FIRST_BACKOFF_S * 2 ** (self.waits - 1))
            wait = max(1.0, min(wait, 300.0))
            self.api.logger.info(
                "DJ Advisory: Claude asked to slow down (HTTP %d) for %s; waiting %.0f s", status, self.note, wait
            )
            if self.on_wait is not None:
                self.on_wait(wait)
            QtCore.QTimer.singleShot(int(wait * 1000), self._resend)
            return
        message = core.error_message(status, document)
        self.api.logger.debug("DJ Advisory: Claude HTTP %d for %s: %s", status, self.note, message)
        if status in (400, 401, 403, 404):  # the request itself is wrong; retrying won't help
            self._fail(message)
            return
        self._retry_or_fail(message)

    def _resend(self) -> None:
        if not self.done:
            self.send()

    def _retry_or_fail(self, message: str) -> None:
        if self.other_retries < 1:
            self.other_retries += 1
            self.send()
        else:
            self._fail(message)

    def _fail(self, message: str) -> None:
        self._finish()
        self.on_error(message)

    def _finish(self) -> None:
        self.done = True
        self.deadline.stop()
        self.deleteLater()


def classify(
    api,
    api_key: str,
    model: str,
    artist: str,
    title: str,
    lyrics: str,
    callback: Callback,
    parent=None,
    on_wait: Callable[[float], None] | None = None,
):
    """Classify one song's lyrics. Calls back on Picard's main thread."""

    def on_document(document):
        try:
            result = core.parse_response(document)
        except core.ClassificationError as e:
            callback(None, str(e))
            return
        callback(result, "")

    body = core.request_body(model, artist, title, lyrics)
    _Request(
        api,
        api_key,
        body,
        on_document,
        lambda msg: callback(None, msg),
        f"{artist} - {title}",
        parent,
        on_wait,
    ).send()


def test_connection(api, api_key: str, model: str, callback: Callable[[bool, str], None], parent=None) -> None:
    """Send one tiny request. callback(ok, message)."""
    request = _Request(
        api,
        api_key,
        core.test_body(model),
        lambda _doc: callback(True, f"Connected. {model} answered."),
        lambda msg: callback(False, msg),
        "connection test",
        parent,
    )
    request.other_retries = 1  # no silent retry for a test
    request.send()
