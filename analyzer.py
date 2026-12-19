"""Runs Analyze inside Picard: the Qt driver for core/jobs.py.

Everything here runs on Picard's main thread. The only slow part, the LRCLIB
lookup, is asynchronous through Picard's web service; chart matching and word
detection take a few milliseconds per track.

Per track:
1. Read the tags Picard has in memory.
2. Use cached lyrics, else lyrics embedded in the file, else ask LRCLIB.
   Tracks already known to be instrumental skip the lookup.
3. Look the song up on Wikipedia when it isn't cached (charts and genre).
4. Classify themes with Claude when a key is set and they aren't cached.
5. Match the chart database, merge Wikipedia's entries, detect words, apply
   overrides, build the comment.
6. Set the comment, and the genre tag combined with Wikipedia's genres, on the
   file (and its track) in Picard's memory.
"""

from __future__ import annotations

import math
import sqlite3
import time
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from PyQt6 import QtCore, QtWidgets

from picard.plugin3.api import File, Track

from . import lyrics as lyrics_lookup
from . import paths, settings
from . import themes as themes_lookup
from . import wikipedia as wikipedia_lookup
from .core import chartdb
from .core import wikicharts
from .core import themes as themes_core
from .core.analysis import (
    Evaluation,
    OV_INSTRUMENTAL,
    TrackInfo,
    current_comment,
    evaluate,
    known_instrumental,
    other_language_comment_tags,
)
from .core.cache import Cache
from .core.comment import LYRICS_FOUND, LYRICS_NONE, compile_junk_patterns, existing_note, is_generated
from .core.jobs import JobQueue, Run, needs_confirmation, needs_progress_window
from .core.language import Detector
from .core.progress import DEFAULT_TRACK_SECONDS, RunStats, confirmation_text, estimate_remaining, summary_text
from .core.wordlists import WordLists
from .ui.analysis_window import AnalysisWindow

SOURCE_USER = "user"
SOURCE_FILE = "file"
SOURCE_LRCLIB = "lrclib"


@dataclass
class _RunProgress:
    run: Run
    stats: RunStats
    has_key: bool
    network: set[int] = field(default_factory=set)
    network_timings: list[float] = field(default_factory=list)
    local_timings: list[float] = field(default_factory=list)
    recorded: bool = False
    finished: bool = False


def files_of(objs: Iterable) -> list:
    """The files behind the selected files, tracks, albums, and clusters, in order, without repeats."""
    files: list = []
    seen: set[int] = set()
    for obj in objs or ():
        iterfiles = getattr(obj, "iterfiles", None)
        if iterfiles is None:
            continue
        for f in iterfiles():
            if isinstance(f, File) and id(f) not in seen:
                seen.add(id(f))
                files.append(f)
    return files


def _year(text: str) -> int | None:
    text = (text or "").strip()
    return int(text[:4]) if len(text) >= 4 and text[:4].isdigit() else None


def comment_tags(md) -> dict[str, str]:
    return {name: md[name] for name in md if name == "comment" or name.startswith("comment:")}


def track_info(file) -> TrackInfo:
    md = file.metadata
    names = list(md)
    embedded = ""
    for name in names:
        if (name == "lyrics" or name.startswith("lyrics:")) and md[name].strip():
            embedded = md[name]
            break
    comments = comment_tags(md)
    length = md.length or 0
    return TrackInfo(
        artist=md["artist"],
        title=md["title"],
        album=md["album"],
        duration=length / 1000 if length else None,
        recording_id=md["musicbrainz_recordingid"],
        language=md["language"],
        embedded_lyrics=embedded,
        comment=current_comment(comments),
        year=_year(md["originaldate"]) or _year(md["date"]),
        genres=md["genre"],
    )


def _targets(file) -> list:
    """The file, and its track when it is matched to one."""
    targets = [file]
    parent = getattr(file, "parent_item", None)
    if isinstance(parent, Track):
        targets.append(parent)
    return targets


def refresh_items(file) -> None:
    """Have Picard show changed tags on the file and its track."""
    for obj in _targets(file):
        obj.update()


def _genre_values(md) -> list[str]:
    getall = getattr(md, "getall", None)
    if getall is not None:
        return [str(value) for value in getall("genre")]
    value = md["genre"]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return [value] if value else []


def apply_genres(file, genres: list[str]) -> bool:
    """Add Wikipedia's genres to the genre tag of the file and its track (decision 12).

    Picard's values come first; new ones are appended, ignoring case. True if
    anything changed. Picard writes the tag on Save; this doesn't refresh the view.
    """
    if not genres:
        return False
    changed = False
    for obj in _targets(file):
        current = _genre_values(obj.metadata)
        combined = wikicharts.union_genres(current, genres)
        if combined != current:
            obj.metadata["genre"] = combined
            changed = True
    return changed


def apply_comment(file, text: str, refresh: bool = True) -> bool:
    """Set the comment in Picard's memory on the file and its track. True if it changed.

    Other empty-description comments in other languages are removed, so only
    the English one is saved. Comments with a description are left alone.
    """
    targets = _targets(file)
    changed = False
    for obj in targets:
        md = obj.metadata
        for name in other_language_comment_tags(list(md)):
            del md[name]
            changed = True
        if md["comment"] != text:
            md["comment"] = text
            changed = True
    if changed and refresh:
        refresh_items(file)
    return changed


class Analyzer(QtCore.QObject):
    """One per plugin. Queues files and analyzes them one at a time."""

    # Emitted with the file after its comment was rebuilt.
    file_analyzed = QtCore.pyqtSignal(object)

    def __init__(self, api, parent=None):
        super().__init__(parent)
        self.api = api
        self.queue = JobQueue()
        self._cache: Cache | None = None
        self._refetch: set[int] = set()  # id() of files to look up again
        self._failures: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
        self._theme_failures: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
        self._rejected_key = ""  # an API key Claude refused this session
        self._told_no_charts = False
        self._busy = False
        self._run_progress: dict[int, _RunProgress] = {}
        self._run_windows: dict[int, AnalysisWindow] = {}
        self._active_progress: _RunProgress | None = None
        self._detector: Detector | None = None
        self._junk = None
        self._charts: sqlite3.Connection | None = None
        self._charts_mtime: float | None = None
        self._pump_timer = QtCore.QTimer(self)
        self._pump_timer.setSingleShot(True)
        self._pump_timer.timeout.connect(self._pump)

    # --- Resources -----------------------------------------------------------

    @property
    def cache(self) -> Cache:
        if self._cache is None:
            self._cache = Cache(str(paths.cache_path()))
        return self._cache

    def close(self) -> None:
        if self._cache is not None:
            self._cache.close()
            self._cache = None
        self.close_charts()

    def close_charts(self) -> None:
        if self._charts is not None:
            self._charts.close()
            self._charts = None
        self._charts_mtime = None

    def reload_settings(self) -> None:
        """Re-read the word lists and junk patterns, so edits apply to the next run."""
        lists = WordLists(paths.default_data_dir(self.api), paths.data_dir())
        self._detector = Detector(lists.load("cursing"), lists.load("profanity"))
        junk_file = paths.default_data_dir(self.api) / "junk_comments.txt"
        self._junk = compile_junk_patterns(junk_file.read_text(encoding="utf-8").splitlines())

    @property
    def detector(self) -> Detector:
        if self._detector is None:
            self.reload_settings()
        return self._detector

    @property
    def junk(self):
        if self._junk is None:
            self.reload_settings()
        return self._junk

    def charts(self) -> sqlite3.Connection | None:
        """The chart database, reopened if it was rebuilt. None if not imported."""
        path: Path = paths.chart_db_path()
        if not path.is_file():
            if self._charts is not None:
                self._charts.close()
                self._charts = None
            if not self._told_no_charts:
                self._told_no_charts = True
                self.api.logger.info(
                    "DJ Advisory: no Billboard data at %s, so the first code character is '?'", path
                )
            return None
        mtime = path.stat().st_mtime
        if self._charts is None or mtime != self._charts_mtime:
            if self._charts is not None:
                self._charts.close()
            try:
                # check_same_thread=False: Picard may disable the plugin (closing this) from a worker thread.
                self._charts = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
                self._charts_mtime = mtime
                self._told_no_charts = False
                self.api.logger.debug("DJ Advisory: opened chart database %s", path)
            except sqlite3.Error as e:
                self.api.logger.error("DJ Advisory: can't open the chart database %s: %s", path, e)
                self._charts = None
        return self._charts

    # --- Per-track context, shared with the review dialog --------------------

    def track_id(self, file, info: TrackInfo | None = None) -> int:
        info = info or track_info(file)
        return self.cache.track_id(info.artist, info.title, info.duration, info.recording_id or None)

    def _wikipedia_enabled(self) -> bool:
        try:
            return bool(self.api.plugin_config[settings.WIKIPEDIA_LOOKUP])
        except KeyError:
            return settings.DEFAULTS[settings.WIKIPEDIA_LOOKUP]

    def wiki_data(self, info: TrackInfo, tid: int | None = None):
        """The cached Wikipedia data for a track, or None (option off, not looked up, or no article)."""
        if not self._wikipedia_enabled():
            return None
        cached = self.cache.get_wiki(self.track_id(None, info) if tid is None else tid)
        if cached is None or cached.payload is None:
            return None
        return wikicharts.from_json(cached.payload)

    def _wiki_needed(self, file, info: TrackInfo, tid: int) -> bool:
        """Whether this track needs a Wikipedia lookup now."""
        if not self._wikipedia_enabled() or not info.artist.strip() or not info.title.strip():
            return False
        if id(file) in self._refetch:
            return True
        cached = self.cache.get_wiki(tid)
        return cached is None or bool(cached.payload and cached.payload.get("retry"))

    def _claude_access(self, run_id: int):
        key = settings.api_key(self.api)
        if not key or key == self._rejected_key:
            return None
        return wikipedia_lookup.ClaudeAccess(
            key,
            settings.claude_model(self.api),
            lambda seconds, run_id=run_id: self._on_wait(run_id, seconds),
        )

    def chart_matches(self, info: TrackInfo):
        conn = self.charts()
        local = None
        if conn is not None:
            try:
                local = chartdb.match(conn, info.artist, info.title)
            except sqlite3.Error as e:
                self.api.logger.error("DJ Advisory: chart matching failed for %s - %s: %s", info.artist, info.title, e)
        wiki = self.wiki_data(info)
        if local is None and (wiki is None or not wiki.weekly and not wiki.year_end):
            return None
        m = wikicharts.merge(local, wiki, info.genres)
        self.api.logger.debug(
            "DJ Advisory: charts for %s - %s: %s%s",
            info.artist,
            info.title,
            ", ".join(
                [f"{w.chart} #{w.peak} ({w.peak_date[:4]})" for w in m.weekly]
                + [f"{y.chart} year-end #{y.rank} ({y.year})" for y in m.year_end]
            )
            or "no match",
            " [original song's history]" if m.from_original else "",
        )
        return m

    def failure(self, file) -> str:
        return self._failures.get(file, "")

    def dropped_junk(self, file, ev: Evaluation) -> str:
        """The junk comment this analysis dropped: from the current comment, or, once the
        comment was replaced, from the comment last read from the file."""
        if ev.dropped_junk:
            return ev.dropped_junk
        if not is_generated(track_info(file).comment):
            return ""
        orig = getattr(file, "orig_metadata", None)
        if orig is None:
            return ""
        return existing_note(current_comment(comment_tags(orig)), self.junk)[1]

    def evaluate(self, file, note: str | None = None, info: TrackInfo | None = None) -> Evaluation:
        info = info or track_info(file)
        tid = self.track_id(file, info)
        return evaluate(
            info,
            lyrics=self.cache.get_lyrics(tid),
            overrides=self.cache.get_overrides(tid),
            charts=self.chart_matches(info),
            detector=self.detector,
            use_title_rule=bool(self.api.plugin_config[settings.TITLE_INSTRUMENTAL]),
            themes=self.cache.get_themes(tid),
            lookup_error=self.failure(file),
            themes_error=self._theme_failures.get(file, ""),
            junk=self.junk,
            note=note,
        )

    # --- Submitting ----------------------------------------------------------

    def submit(self, files: Iterable, refetch: bool = False, automatic: bool = False) -> int:
        """Queue files for analysis. Returns how many were added."""
        files = [f for f in files if f.state != File.State.REMOVED]
        if not files:
            return 0
        if not self.queue.runs:
            self.reload_settings()  # pick up word-list edits made since the last run
        if refetch:
            self._refetch.update(id(f) for f in files)
        run = self.queue.submit(files, automatic=automatic)
        self._schedule()
        return len(run.items) if run else 0

    def hold(self, files: Iterable) -> None:
        self.queue.hold(files)

    def release(self, files: Iterable) -> None:
        self.queue.release(files)
        self._schedule()

    def _schedule(self, delay_ms: int = 0) -> None:
        if not self._pump_timer.isActive():
            self._pump_timer.start(delay_ms)

    # --- Working -------------------------------------------------------------

    def _pump(self) -> None:
        if self._busy:
            return
        for run in self.queue.ready_runs():
            uncached = 0
            network = set()
            for file in run.items:
                try:
                    needs_lookup = self._needs_lookup(file)
                    uncached += needs_lookup
                    if needs_lookup:
                        network.add(id(file))
                except Exception:
                    self.api.logger.exception("DJ Advisory: couldn't estimate lookup work for %r", file)
                    uncached += 1
                    network.add(id(file))
            has_key = bool(settings.api_key(self.api))
            if needs_confirmation(uncached) and not self._confirm_run(run, uncached, has_key):
                self.queue.cancel(run)
                continue
            self.queue.start(run)
            progress = _RunProgress(run, RunStats(total=len(run.items)), has_key, network=network)
            self._run_progress[run.id] = progress
            if needs_progress_window(run) and uncached > 0:
                self._open_run_window(progress)
        file = self.queue.next_item()
        if file is None:
            if any(not r.started for r in self.queue.runs):
                seconds = self.queue.seconds_until_ready()
                self._schedule(math.ceil(seconds * 1000) if seconds is not None else 0)
            return
        self._busy = True
        run = self.queue.run_of(file)
        self._active_progress = self._run_progress.get(run.id) if run is not None else None
        if self._active_progress is not None:
            self._active_progress.recorded = False
            window = self._run_windows.get(self._active_progress.run.id)
            if window is not None:
                window.set_current(self._track_label(file))
                self._update_run_window(self._active_progress)
        started = time.monotonic()
        try:
            self._process(file, started)
        except Exception as error:
            self.api.logger.exception("DJ Advisory: analysis failed for %r", file)
            self._record_failure(file, str(error))
            self._done(file)

    def _needs_lookup(self, file) -> bool:
        """Whether this track will need a lyric, Wikipedia or Claude network request."""
        if file.state == File.State.REMOVED:
            return False
        info = track_info(file)
        tid = self.track_id(file, info)
        cached_lyrics = self.cache.get_lyrics(tid)
        cached_themes = self.cache.get_themes(tid)
        wikipedia_needed = self._wiki_needed(file, info, tid)
        if id(file) in self._refetch:
            if cached_lyrics is not None and cached_lyrics.source != SOURCE_USER:
                cached_lyrics = None
            cached_themes = None
        overrides = self.cache.get_overrides(tid)
        use_title = bool(self.api.plugin_config[settings.TITLE_INSTRUMENTAL])
        instrumental = known_instrumental(info, overrides, use_title)
        embedded_lyrics = info.embedded_lyrics.strip()
        if (
            cached_lyrics is None
            and not instrumental
            and not embedded_lyrics
            and info.artist.strip()
            and info.title.strip()
        ):
            return True
        key = settings.api_key(self.api)
        has_lyrics = bool(
            embedded_lyrics
            or (
                cached_lyrics is not None
                and cached_lyrics.status == LYRICS_FOUND
                and cached_lyrics.text.strip()
            )
        )
        return bool(
            wikipedia_needed
            or (
                key
                and key != self._rejected_key
                and cached_themes is None
                and has_lyrics
                and not instrumental
            )
        )

    def _confirm_run(self, run: Run, uncached: int, has_key: bool) -> bool:
        message = QtWidgets.QMessageBox(self.api.tagger.window)
        message.setIcon(QtWidgets.QMessageBox.Icon.Question)
        message.setWindowTitle("Analyze tracks?")
        message.setText(
            confirmation_text(
                run.remaining,
                uncached,
                has_key,
                self.cache.average_timing(DEFAULT_TRACK_SECONDS),
                self._wikipedia_enabled(),
            )
        )
        analyze = message.addButton("Analyze", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        cancel = message.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        message.setDefaultButton(cancel)
        message.exec()
        return message.clickedButton() is analyze

    def _open_run_window(self, progress: _RunProgress) -> None:
        run = progress.run
        window = AnalysisWindow(len(run.items), self.api.tagger.window)
        window.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
        window.cancel_requested.connect(lambda run=run: self._cancel_run(run))
        window.review_requested.connect(lambda run=run: self._review_run(run))
        window.destroyed.connect(lambda _obj=None, run_id=run.id: self._run_windows.pop(run_id, None))
        self._run_windows[run.id] = window
        self._update_run_window(progress)
        window.show()
        window.raise_()

    def _cancel_run(self, run: Run) -> None:
        progress = self._run_progress.get(run.id)
        if progress is None or progress.finished:
            return
        self.queue.cancel(run)
        active = self.queue.active
        if not any(item is active for item in run.items):
            self._finish_run(progress)
        self._schedule()

    def _finish_run(self, progress: _RunProgress) -> None:
        if progress.finished:
            return
        progress.finished = True
        window = self._run_windows.get(progress.run.id)
        if window is not None:
            window.finish(
                summary_text(progress.stats, progress.run.cancelled, progress.has_key),
                bool(self._reviewable(progress.run)),
            )
        self._run_progress.pop(progress.run.id, None)

    @staticmethod
    def _reviewable(run: Run) -> list:
        """The run's analyzed files that are still loaded, in the order they were queued."""
        done = {id(item) for item in run.done}
        return [f for f in run.items if id(f) in done and getattr(f, "state", None) != File.State.REMOVED]

    def _review_run(self, run: Run) -> None:
        """Open the review dialog on a finished run's tracks, once its progress window has closed."""
        files = self._reviewable(run)
        if not files:
            return

        def open_review() -> None:
            from .ui.review_dialog import ReviewDialog  # imports this module

            ReviewDialog(self, files, self.api.tagger.window).exec()

        QtCore.QTimer.singleShot(0, open_review)

    def _on_wait(self, run_id: int, seconds: float) -> None:
        window = self._run_windows.get(run_id)
        if window is not None:
            window.show_wait(seconds)

    def _update_run_window(self, progress: _RunProgress) -> None:
        window = self._run_windows.get(progress.run.id)
        if window is None:
            return
        remaining = [item for item in progress.run.items if item not in progress.run.done]
        network_left = sum(id(item) in progress.network for item in remaining)
        local_left = len(remaining) - network_left
        window.update_progress(
            progress.stats,
            estimate_remaining(
                network_left,
                local_left,
                progress.network_timings,
                progress.local_timings,
                self.cache.average_timing(DEFAULT_TRACK_SECONDS),
            ),
        )

    def _record_failure(self, file, problem: str) -> None:
        progress = self._active_progress
        if progress is None or progress.recorded:
            return
        label = self._track_label(file)
        progress.stats.record("Incomplete", False, label, problem or "Analysis failed; see Picard log")
        progress.recorded = True

    @staticmethod
    def _track_label(file) -> str:
        try:
            info = track_info(file)
            return f"{info.artist} – {info.title}".strip(" –") or str(file)
        except Exception:
            return str(file)

    def _process(self, file, started: float) -> None:
        if file.state == File.State.REMOVED:
            self._done(file)
            return
        info = track_info(file)
        tid = self.track_id(file, info)
        self.api.logger.debug("DJ Advisory: analyzing %s - %s (tid=%d)", info.artist, info.title, tid)
        cache = self.cache
        if id(file) in self._refetch:
            self._refetch.discard(id(file))
            cached = cache.get_lyrics(tid)
            if cached is not None and cached.source != SOURCE_USER:
                cache.clear_lyrics(tid)
                self.api.logger.debug("DJ Advisory: cleared cached lyrics for re-analyze")
            cache.clear_themes(tid)
            if self._wikipedia_enabled():
                cache.clear_wiki(tid)

        overrides = cache.get_overrides(tid)
        use_title = bool(self.api.plugin_config[settings.TITLE_INSTRUMENTAL])
        if cache.get_lyrics(tid) is None and not known_instrumental(info, overrides, use_title):
            if info.embedded_lyrics.strip():
                self.api.logger.debug("DJ Advisory: using embedded lyrics")
                cache.set_lyrics(tid, LYRICS_FOUND, info.embedded_lyrics.strip(), SOURCE_FILE)
            elif not info.artist.strip() or not info.title.strip():
                self.api.logger.debug("DJ Advisory: no artist or title, skipping lyrics lookup")
                cache.set_lyrics(tid, LYRICS_NONE, "", SOURCE_LRCLIB)
            else:
                self.api.logger.debug("DJ Advisory: fetching lyrics from LRCLIB")
                lyrics_lookup.fetch(
                    self.api, info, lambda outcome, error: self._on_lyrics(file, tid, outcome, error, started), self
                )
                return
        else:
            reason = "instrumental (manual)" if overrides.get(OV_INSTRUMENTAL) else \
                     "instrumental (title/zxx)" if known_instrumental(info, overrides, use_title) else \
                     "lyrics cached"
            self.api.logger.debug("DJ Advisory: skipping lyrics lookup (%s)", reason)
        self._complete(file, started, looked_up=False)

    def _on_lyrics(self, file, tid: int, outcome, error: str, started: float) -> None:
        try:
            if outcome is not None:
                self.api.logger.debug(
                    "DJ Advisory: lyrics %s (source=lrclib)", outcome.status
                )
                self.cache.set_lyrics(tid, outcome.status, outcome.text, SOURCE_LRCLIB)
                self._failures.pop(file, None)
            else:
                self._failures[file] = error
                self.api.logger.warning("DJ Advisory: lyrics lookup failed for %r: %s", file, error)
            self._complete(file, started, looked_up=True)
        except Exception:
            self.api.logger.exception("DJ Advisory: analysis failed for %r", file)
            self._done(file)

    def _complete(self, file, started: float, looked_up: bool, wiki_done: bool = False) -> None:
        """After lyrics and Wikipedia lookups: classify themes, then build the comment."""
        if file.state == File.State.REMOVED:
            self._done(file)
            return
        if not looked_up:
            self._failures.pop(file, None)
        info = track_info(file)
        tid = self.track_id(file, info)
        if not wiki_done and self._wiki_needed(file, info, tid):
            self.api.logger.debug("DJ Advisory: fetching Wikipedia charts and genre for %s - %s", info.artist, info.title)
            run_id = self._active_progress.run.id if self._active_progress is not None else -1
            claude = self._claude_access(run_id)
            wikipedia_lookup.lookup(
                self.api,
                wikipedia_lookup.TrackQuery(info.artist, info.title, info.year, info.genres),
                lambda result, error: self._on_wikipedia(file, tid, result, error, started, claude),
                self,
                claude,
            )
            return
        job = self._themes_job(file)
        if job is None:
            self.api.logger.debug(
                "DJ Advisory: skipping Claude (key=%s, themes_cached=%s)",
                bool(settings.api_key(self.api)),
                self.cache.get_themes(self.track_id(file)) is not None,
            )
            self._finish_track(file, started, looked_up)
            return
        key, info, text, tid = job
        model = settings.claude_model(self.api)
        self.api.logger.debug("DJ Advisory: calling Claude (%s) for %s - %s", model, info.artist, info.title)

        def on_themes(result, error):
            try:
                if result is not None:
                    self.api.logger.debug(
                        "DJ Advisory: Claude themes for %s - %s: drugs=%s alcohol=%s themes=%s",
                        info.artist,
                        info.title,
                        result.get("drugs"),
                        result.get("alcohol"),
                        {k: v for k in themes_core.FLAGS if (v := result.get(k)) not in (None, "none")},
                    )
                    self.cache.set_themes(tid, result, model)
                    self._theme_failures.pop(file, None)
                else:
                    self._theme_failures[file] = error
                    if error.startswith(themes_core.KEY_REJECTED):
                        self._rejected_key = key
                    self.api.logger.warning("DJ Advisory: theme check failed for %r: %s", file, error)
                self._finish_track(file, started, True)
            except Exception:
                self.api.logger.exception("DJ Advisory: analysis failed for %r", file)
                self._done(file)

        run_id = self._active_progress.run.id if self._active_progress is not None else -1
        themes_lookup.classify(
            self.api,
            key,
            model,
            info.artist,
            info.title,
            text,
            on_themes,
            self,
            on_wait=lambda seconds, run_id=run_id: self._on_wait(run_id, seconds),
        )

    def _on_wikipedia(self, file, tid: int, result, error: str, started: float, claude=None) -> None:
        """Cache a Wikipedia result. A Wikipedia failure caches nothing, so the next run tries again;
        a Claude failure caches the parser's result marked for another try."""
        if file.state == File.State.REMOVED:
            self._done(file)
            return
        try:
            if result is None and error:
                self.api.logger.warning("DJ Advisory: Wikipedia lookup failed for %r: %s", file, error)
            elif result is None:
                self.cache.set_wiki(tid, "", None)
                self.api.logger.debug("DJ Advisory: Wikipedia found no matching article")
            else:
                if error:
                    self.api.logger.warning("DJ Advisory: Claude couldn't read %s for %r: %s", result.article, file, error)
                    if claude is not None and error.startswith(themes_core.KEY_REJECTED):
                        self._rejected_key = claude.api_key
                self.cache.set_wiki(tid, result.article, wikicharts.to_json(result))
                self.api.logger.debug("DJ Advisory: Wikipedia parsed %s", result.article)
        except Exception:
            self.api.logger.exception("DJ Advisory: couldn't cache Wikipedia result for %r", file)
        self._complete(file, started, True, wiki_done=True)

    def _themes_job(self, file):
        """(api key, info, lyrics, track id) when the track needs a Claude call, else None."""
        key = settings.api_key(self.api)
        info = track_info(file)
        tid = self.track_id(file, info)
        if self.cache.get_themes(tid) is not None:
            self._theme_failures.pop(file, None)
            return None
        if not key:
            return None
        lyrics = self.cache.get_lyrics(tid)
        if lyrics is None or lyrics.status != LYRICS_FOUND or not lyrics.text.strip():
            return None
        if self.evaluate(file, info=info).instrumental:
            return None
        if key == self._rejected_key:
            self._theme_failures[file] = themes_core.KEY_REJECTED
            return None
        return key, info, lyrics.text, tid

    def _finish_track(self, file, started: float, looked_up: bool) -> None:
        if file.state != File.State.REMOVED:
            result = self.evaluate(file)
            elapsed = time.monotonic() - started
            if result.dropped_junk:
                self.api.logger.info("DJ Advisory: dropped junk comment on %r: %s", file, result.dropped_junk)
            self.api.logger.debug(
                "DJ Advisory: done %s - %s: code=%s status=%s elapsed=%.1fs",
                result.findings.weekly and track_info(file).artist or "",
                track_info(file).title,
                result.code,
                result.status,
                time.monotonic() - started,
            )
            genres_changed = self._apply_wiki_genres(file)
            if apply_comment(file, result.comment, refresh=False) or genres_changed:
                refresh_items(file)
            progress = self._active_progress
            if looked_up:
                self.cache.record_timing(elapsed)
                if progress is not None:
                    progress.network_timings.append(max(0.0, elapsed))
            elif progress is not None:
                progress.local_timings.append(max(0.0, elapsed))
            self.file_analyzed.emit(file)
            self._record_evaluation(file, result)
        self._done(file)

    def _apply_wiki_genres(self, file) -> bool:
        """Combine the genre tag with the matching infobox's genres. Runs on every analysis,
        cached tracks included, so a re-match that resets the genres gets them back."""
        try:
            info = track_info(file)
            wiki = self.wiki_data(info, self.track_id(file, info))
            if wiki is None or not wiki.tag_genres:
                return False
            changed = apply_genres(file, wiki.tag_genres)
            if changed:
                self.api.logger.debug("DJ Advisory: genre tag now includes %s", ", ".join(wiki.tag_genres))
            return changed
        except Exception:
            self.api.logger.exception("DJ Advisory: couldn't apply Wikipedia genres to %r", file)
            return False

    def _done(self, file) -> None:
        active_progress = self._active_progress
        if active_progress is not None and not active_progress.recorded:
            if file.state == File.State.REMOVED:
                active_progress.stats.record_removed()
                active_progress.recorded = True
            else:
                self._record_failure(file, "Analysis failed; see Picard log")
        self._busy = False
        finished = self.queue.finish(file)
        if active_progress is not None:
            self._update_run_window(active_progress)
        self._active_progress = None
        for run in finished:
            progress = self._run_progress.get(run.id)
            if progress is not None:
                self._finish_run(progress)
        if active_progress is not None and active_progress.run.cancelled:
            self._finish_run(active_progress)
        self._schedule()

    def _record_evaluation(self, file, result: Evaluation) -> None:
        progress = self._active_progress
        if progress is None or progress.recorded:
            return
        no_key_themes = (
            not progress.has_key
            and result.findings.lyrics == LYRICS_FOUND
            and not result.instrumental
            and result.auto_themes is None
        )
        progress.stats.record(
            result.status,
            result.findings.lyrics == LYRICS_NONE,
            self._track_label(file),
            result.problem,
            themes_skipped=no_key_themes,
        )
        progress.recorded = True
