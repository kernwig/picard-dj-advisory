"""The analysis job queue, without any Qt: what to run next, and when to ask first.

- One queue for all runs. A track already waiting is not added twice.
- Automatic submissions (files matched in Picard) arriving within a short
  window are grouped into one run, so a whole album counts as one run.
- Tracks open in the review dialog are held and skipped until released.

The Qt driver in the plugin calls these methods from timers and callbacks.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Hashable, Iterable

GROUP_WINDOW = 2.0  # seconds
PROGRESS_THRESHOLD = 1  # show the progress window for runs with more tracks than this
CONFIRM_THRESHOLD = 22  # ask first for runs with more uncached tracks than this


@dataclass
class Run:
    id: int
    automatic: bool
    items: list[Hashable] = field(default_factory=list)
    done: list[Hashable] = field(default_factory=list)
    last_added: float = 0.0
    started: bool = False  # True once confirmed (or no confirmation needed)
    cancelled: bool = False

    @property
    def remaining(self) -> int:
        return len(self.items) - len(self.done)

    @property
    def finished(self) -> bool:
        return self.cancelled or self.remaining == 0


def needs_progress_window(run: Run) -> bool:
    return len(run.items) > PROGRESS_THRESHOLD


def needs_confirmation(uncached: int) -> bool:
    return uncached > CONFIRM_THRESHOLD


class JobQueue:
    def __init__(self, clock: Callable[[], float] = time.monotonic, group_window: float = GROUP_WINDOW):
        self._clock = clock
        self._window = group_window
        self._runs: list[Run] = []
        self._next_id = 1
        self._held: set[Hashable] = set()
        self._active: Hashable | None = None

    # --- Submitting ----------------------------------------------------------

    def submit(self, items: Iterable[Hashable], automatic: bool = False) -> Run | None:
        """Queue tracks. Returns the run they joined, or None if all were already queued."""
        now = self._clock()
        waiting = self._waiting()
        new = []
        for item in items:
            if item not in waiting and item not in new:
                new.append(item)
        if not new:
            return None
        run = self._open_automatic_run(now) if automatic else None
        if run is None:
            run = Run(self._next_id, automatic)
            self._next_id += 1
            self._runs.append(run)
        run.items.extend(new)
        run.last_added = now
        return run

    def _open_automatic_run(self, now: float) -> Run | None:
        for run in reversed(self._runs):
            if run.automatic and not run.started and not run.cancelled and now - run.last_added <= self._window:
                return run
        return None

    def _waiting(self) -> set[Hashable]:
        waiting: set[Hashable] = set()
        for run in self._runs:
            if not run.cancelled:
                waiting.update(i for i in run.items if i not in run.done)
        if self._active is not None:
            waiting.add(self._active)
        return waiting

    # --- Starting runs -------------------------------------------------------

    def ready_runs(self) -> list[Run]:
        """Runs waiting to start. Automatic runs wait until the grouping window has passed."""
        now = self._clock()
        return [
            r
            for r in self._runs
            if not r.started and not r.cancelled and (not r.automatic or now - r.last_added >= self._window)
        ]

    def seconds_until_ready(self) -> float | None:
        """Time until the earliest unstarted automatic run is ready, or None if there is none."""
        now = self._clock()
        waiting = [
            max(0.0, run.last_added + self._window - now)
            for run in self._runs
            if run.automatic and not run.started and not run.cancelled
        ]
        return min(waiting) if waiting else None

    def start(self, run: Run) -> None:
        run.started = True

    def cancel(self, run: Run) -> None:
        """Stop a run. A track already being analyzed finishes; the rest are dropped."""
        run.cancelled = True
        self._runs = [r for r in self._runs if r is not run]

    def run_of(self, item: Hashable) -> Run | None:
        """Return the active or waiting run that contains an item."""
        return next((run for run in self._runs if item in run.items and item not in run.done), None)

    # --- Working -------------------------------------------------------------

    def next_item(self) -> Hashable | None:
        """Claim the next track to analyze, skipping held tracks. None if nothing is ready."""
        if self._active is not None:
            return None
        for run in self._runs:
            if not run.started or run.cancelled:
                continue
            for item in run.items:
                if item not in run.done and item not in self._held:
                    self._active = item
                    return item
        return None

    def finish(self, item: Hashable) -> list[Run]:
        """Mark a track done. Returns runs that just finished; they leave the queue."""
        if self._active == item:
            self._active = None
        finished = []
        for run in self._runs:
            if item in run.items and item not in run.done:
                run.done.append(item)
                if run.finished:
                    finished.append(run)
        self._runs = [r for r in self._runs if not r.finished]
        return finished

    # --- Review dialog -------------------------------------------------------

    def hold(self, items: Iterable[Hashable]) -> None:
        self._held.update(items)

    def release(self, items: Iterable[Hashable]) -> None:
        self._held.difference_update(items)

    @property
    def active(self) -> Hashable | None:
        return self._active

    @property
    def runs(self) -> list[Run]:
        return list(self._runs)
