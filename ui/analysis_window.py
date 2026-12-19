"""Non-modal progress and results for a multi-track analysis run."""

from __future__ import annotations

import math

from PyQt6 import QtCore, QtWidgets

from ..core.progress import RunStats, format_duration


class AnalysisWindow(QtWidgets.QDialog):
    cancel_requested = QtCore.pyqtSignal()
    review_requested = QtCore.pyqtSignal()  # Review clicked after the run: the window closes itself

    def __init__(self, total: int, parent=None):
        super().__init__(parent)
        self._finished = False
        self._total = max(0, total)
        self._wait_remaining = 0
        self.setWindowTitle("DJ Advisory: Analyzing")
        self.setWindowModality(QtCore.Qt.WindowModality.NonModal)
        self.setMinimumWidth(440)

        layout = QtWidgets.QVBoxLayout(self)

        self.position = QtWidgets.QLabel(f"0 of {self._total}")
        layout.addWidget(self.position)

        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, max(1, self._total))
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        self.current = QtWidgets.QLabel("Now: —")
        self.current.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.current.setToolTip("")
        layout.addWidget(self.current)

        self.counts = QtWidgets.QLabel("Complete 0   No lyrics 0   Incomplete 0")
        layout.addWidget(self.counts)

        self.time_left = QtWidgets.QLabel("Estimating time left…")
        layout.addWidget(self.time_left)

        self.wait = QtWidgets.QLabel()
        self.wait.hide()
        layout.addWidget(self.wait)
        self._wait_timer = QtCore.QTimer(self)
        self._wait_timer.setInterval(1000)
        self._wait_timer.timeout.connect(self._tick_wait)

        self.summary = QtWidgets.QPlainTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setMaximumHeight(160)
        self.summary.hide()
        layout.addWidget(self.summary)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.review_button = QtWidgets.QPushButton("Review")
        self.review_button.setToolTip("Close this window and review the analyzed tracks.")
        self.review_button.clicked.connect(self._review_clicked)
        self.review_button.hide()
        buttons.addWidget(self.review_button)
        self.cancel_button = QtWidgets.QPushButton("Cancel")
        self.cancel_button.clicked.connect(self._button_clicked)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)

    def set_current(self, label: str) -> None:
        self.current.setText(f"Now: {label}")
        self.current.setToolTip(label)

    def update_progress(self, stats: RunStats, seconds_left: float) -> None:
        processed = min(self._total, max(0, stats.processed))
        self.position.setText(f"{processed} of {self._total}")
        self.progress.setValue(processed)
        self.counts.setText(
            f"Complete {stats.complete}   No lyrics {stats.no_lyrics}   Incomplete {len(stats.incomplete)}"
        )
        duration = format_duration(seconds_left)
        self.time_left.setText(
            "Less than a minute left" if duration == "less than a minute" else f"{duration.capitalize()} left"
        )

    def show_wait(self, seconds: float) -> None:
        self._wait_remaining = max(0, math.ceil(seconds))
        if self._wait_remaining:
            self._update_wait_label()
            self.wait.show()
            self._wait_timer.start()
        else:
            self._wait_timer.stop()
            self.wait.hide()

    def finish(self, text: str, can_review: bool = False) -> None:
        """Show the summary. can_review: some tracks were analyzed, so offer Review."""
        self._finished = True
        self._wait_timer.stop()
        self.wait.hide()
        self.current.setText("Finished")
        self.current.setToolTip("")
        self.time_left.setText("Done")
        self.summary.setPlainText(text)
        self.summary.show()
        self.cancel_button.setText("Close")
        self.cancel_button.setEnabled(True)
        if can_review:
            self.review_button.show()
            self.review_button.setDefault(True)
            self.review_button.setFocus()

    def _tick_wait(self) -> None:
        self._wait_remaining -= 1
        if self._wait_remaining <= 0:
            self._wait_timer.stop()
            self.wait.hide()
        else:
            self._update_wait_label()

    def _update_wait_label(self) -> None:
        self.wait.setText(f"Waiting for Claude rate limit: {self._wait_remaining} seconds")

    def _review_clicked(self) -> None:
        self.review_requested.emit()
        self.close()

    def _button_clicked(self) -> None:
        if self._finished:
            self.close()
            return
        self.cancel_button.setEnabled(False)
        self.cancel_button.setText("Cancelling…")
        self.cancel_requested.emit()

    def closeEvent(self, event) -> None:
        if not self._finished:
            self.cancel_requested.emit()
        event.accept()