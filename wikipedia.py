"""Song article lookups through Wikipedia's MediaWiki Action API.

Per track, at most two Wikipedia requests, one after the other:
1. A search that returns up to ten pages with their short descriptions.
2. The source of the chosen page, or of up to three pages with a matching
   title when no short description names the track's artist.
Then, only for a page the parser can't read reliably and only when an
Anthropic API key is set, one Claude request (through themes.py, so it shares
the key, model, rate-limit waits and deadlines of the theme check).

The callback gets (result, error):
- (WikiCharts, ""): the article's data, to cache.
- (None, ""): no matching article, to cache as "not found".
- (None, error): Wikipedia failed; nothing is cached, so the next run tries again.
- (WikiCharts with retry=True, error): Claude failed; the parser's result is
  used for now, and the track is looked up again on the next Analyze.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Any, Callable

from PyQt6 import QtCore
from PyQt6.QtNetwork import QNetworkRequest

from . import themes as claude_request
from .core import network
from .core.wikicharts import (
    Candidate,
    ClaudeAnswerError,
    WikiCharts,
    check_claude_answer,
    choose_article,
    claude_answer,
    claude_excerpt,
    claude_request_body,
    fetch_candidates,
    song_name,
)
from .core.wikitext import api_query_url, pages_from_response
from .lyrics import user_agent

DEADLINE_MS = 120_000
# Search results to check. Only titles and short descriptions come back, so ten
# cost little more than five, and a cover's own article ("I Will Always Love You
# (Whitney Houston recording)") can rank below the original's.
SEARCH_RESULTS = 10
# MediaWiki answers "maxlag" (its database replicas are behind) inside an HTTP 200
# reply, so Picard's own retry of 429 and 503 replies doesn't cover it.
MAXLAG_RETRIES = 3
MAXLAG_WAIT_S = 5
Callback = Callable[[WikiCharts | None, str], None]


@dataclass(frozen=True)
class ClaudeAccess:
    """What the Claude fallback needs. None when no API key is set."""

    api_key: str
    model: str
    on_wait: Callable[[float], None] | None = None


@dataclass(frozen=True)
class TrackQuery:
    artist: str
    title: str
    year: int | None = None
    genres: str = ""


def _status_code(reply) -> int:
    code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) if reply is not None else None
    return int(code) if code else 0


def _decode_document(document: Any) -> dict:
    if isinstance(document, dict):
        return document
    if isinstance(document, (bytes, bytearray, memoryview, QtCore.QByteArray)):
        document = bytes(document).decode("utf-8", errors="replace")
    if isinstance(document, str):
        parsed = json.loads(document)
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Wikipedia returned an unexpected response format.")


def _api_error(data: dict) -> str:
    """MediaWiki reports some errors, such as maxlag, inside an HTTP 200 reply."""
    error = data.get("error")
    if isinstance(error, dict):
        return f"Wikipedia error {error.get('code', '')}: {error.get('info', '')}".strip(" :")
    return ""


class _Lookup(QtCore.QObject):
    """Search for a validated song article, fetch its wikitext, and read it."""

    def __init__(self, api, query: TrackQuery, callback: Callback, parent=None, claude: ClaudeAccess | None = None):
        super().__init__(parent)
        self.api = api
        self.query = query
        self.callback = callback
        self.claude = claude
        self.done = False
        self.candidates: list[Candidate] = []
        self.last_request: tuple[str, Any] | None = None
        self.maxlag_retries = 0
        self.network_retries = 0
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self._finish(None, "no reply from Wikipedia"))

    def start(self) -> None:
        self.timer.start(DEADLINE_MS)
        self.api.logger.debug("DJ Advisory: Wikipedia search %s - %s", self.query.artist, self.query.title)
        params = {
            "action": "query",
            "generator": "search",
            "gsrsearch": f'"{song_name(self.query.title)}" {self.query.artist} song',
            "gsrlimit": SEARCH_RESULTS,
            "prop": "description",
            "redirects": 1,
        }
        self._request(api_query_url(params), self._on_search)

    def _request(self, url: str, handler) -> None:
        self.last_request = (url, handler)
        try:
            self.api.web_service.get_url(
                url=url,
                unencoded_queryargs={},
                headers={"User-Agent": user_agent(self.api)},
                parse_response_type=None,
                handler=handler,
            )
        except Exception as error:
            self._finish(None, str(error) or "network request failed")

    @staticmethod
    def _describe(reply, error) -> str:
        code = _status_code(reply)
        if code:
            return f"Wikipedia returned HTTP {code}"
        text = str(error) if error else ""
        if text:
            return text
        text = reply.errorString() if reply is not None else ""
        return text or "network error"

    def _reply_data(self, document: Any, reply, error) -> dict | None:
        """The decoded reply, or None after finishing with an error."""
        code = _status_code(reply)
        if error is not None or (code and not 200 <= code < 300) or document is None:
            problem = self._describe(reply, error)
            if network.is_transient(code) and self.network_retries < network.NETWORK_RETRIES:
                self.network_retries += 1
                self._retry_later(network.retry_wait_s(self.network_retries), f"{problem}; trying again")
                return None
            self._finish(None, problem)
            return None
        try:
            data = _decode_document(document)
        except (TypeError, ValueError) as problem:
            self._finish(None, f"could not read Wikipedia's response: {problem}")
            return None
        problem = _api_error(data)
        if problem and data["error"].get("code") == "maxlag" and self.maxlag_retries < MAXLAG_RETRIES:
            self.maxlag_retries += 1
            self._retry_later(MAXLAG_WAIT_S * self.maxlag_retries, "Wikipedia is lagging; trying again")
            return None
        if problem:
            self._finish(None, problem)
            return None
        return data

    def _retry_later(self, wait: int, note: str) -> None:
        """Send the last request again after `wait` seconds, with a fresh deadline."""
        self.api.logger.debug("DJ Advisory: %s in %d s (%s - %s)", note, wait, self.query.artist, self.query.title)
        self.timer.start(DEADLINE_MS + wait * 1000)
        QtCore.QTimer.singleShot(wait * 1000, self._resend)

    def _resend(self) -> None:
        if not self.done and self.last_request is not None:
            self._request(*self.last_request)

    def _on_search(self, document: Any, reply, error) -> None:
        if self.done:
            return
        data = self._reply_data(document, reply, error)
        if data is None:
            return
        pages = data.get("query", {}).get("pages", [])
        if isinstance(pages, dict):
            pages = list(pages.values())
        pages = sorted(pages, key=lambda page: page.get("index", 0)) if isinstance(pages, list) else []
        self.candidates = fetch_candidates(pages, self.query.artist, self.query.title)
        if not self.candidates:
            self.api.logger.debug(
                "DJ Advisory: Wikipedia found no matching article for %s - %s", self.query.artist, self.query.title
            )
            self._finish(None, "")
            return
        self.api.logger.debug("DJ Advisory: Wikipedia pages %s", ", ".join(c.title for c in self.candidates))
        url = api_query_url({
            "action": "query",
            "pageids": "|".join(str(candidate.pageid) for candidate in self.candidates),
            "prop": "revisions",
            "rvprop": "content",
            "rvslots": "main",
        })
        self._request(url, self._on_pages)

    def _on_pages(self, document: Any, reply, error) -> None:
        if self.done:
            return
        data = self._reply_data(document, reply, error)
        if data is None:
            return
        texts = pages_from_response(data)
        choice = choose_article(
            ((c, texts.get(c.title)) for c in self.candidates), self.query.artist, self.query.title
        )
        if choice is None:
            self.api.logger.debug("DJ Advisory: no Wikipedia page has a version by %s", self.query.artist)
            self._finish(None, "")
            return
        candidate, text, parsed = choice
        for chart in parsed.unknown:
            self.api.logger.debug("DJ Advisory: skipped US Billboard chart %r in %s", chart, candidate.title)
        if not parsed.fallback:
            self._finish(parsed.charts, "")
            return
        if self.claude is None:
            self.api.logger.debug(
                "DJ Advisory: %s has %s; no API key, so the parser's result is used", candidate.title, parsed.fallback
            )
            self._finish(parsed.charts, "")
            return
        self._ask_claude(candidate, text, parsed.charts, parsed.fallback)

    def _ask_claude(self, candidate: Candidate, text: str, parsed: WikiCharts | None, reason: str) -> None:
        self.api.logger.debug("DJ Advisory: asking Claude to read %s (%s)", candidate.title, reason)
        self.timer.stop()  # the Claude request has its own deadlines and rate-limit waits
        excerpt = claude_excerpt(text)
        body = claude_request_body(
            self.claude.model, self.query.artist, self.query.title, self.query.year, self.query.genres, excerpt
        )

        def on_document(document) -> None:
            try:
                answer = claude_answer(document)
            except ClaudeAnswerError as problem:
                on_error(str(problem))
                return
            result = check_claude_answer(answer, excerpt, self.query.artist, candidate.title, parsed)
            self.api.logger.debug(
                "DJ Advisory: Claude read %s: %s",
                candidate.title,
                "no recording by this artist" if result is None else
                f"{len(result.weekly)} weekly, {len(result.year_end)} year-end",
            )
            self._finish(result, "")

        def on_error(message: str) -> None:
            fallback = parsed if parsed is not None else WikiCharts(candidate.title)
            self._finish(replace(fallback, retry=True), message or "Claude request failed")

        claude_request._Request(
            self.api,
            self.claude.api_key,
            body,
            on_document,
            on_error,
            f"Wikipedia {candidate.title}",
            self,
            self.claude.on_wait,
        ).send()

    def _finish(self, result: WikiCharts | None, error: str) -> None:
        if self.done:
            return
        self.done = True
        self.timer.stop()
        try:
            self.callback(result, error)
        finally:
            self.deleteLater()


def lookup(api, query: TrackQuery, callback: Callback, parent=None, claude: ClaudeAccess | None = None) -> None:
    """Look up one track; the callback runs on Picard's main thread."""
    if not query.artist.strip() or not query.title.strip():
        callback(None, "")
        return
    _Lookup(api, query, callback, parent, claude).start()
