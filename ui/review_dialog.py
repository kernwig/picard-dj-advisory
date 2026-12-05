"""DJ Advisory > Review...: findings, overrides, and the comment for the selected tracks.

Layout and behavior follow docs/ui-design.md, "Review Dialog":
- Cache changes (edited lyrics, overrides) are saved immediately and kept on Cancel.
- OK sets the comment of every track visited in Picard's memory, with the edited notes.
- Cancel changes no comment in Picard.
"""

from __future__ import annotations

import html

from PyQt6 import QtCore, QtGui, QtWidgets

from .. import settings
from ..analyzer import SOURCE_FILE, SOURCE_LRCLIB, SOURCE_USER, Analyzer, apply_comment, track_info
from ..core import analysis as an
from ..core import highlight
from ..core.chartdb import CHARTS
from ..core.comment import (
    LYRICS_FOUND,
    LYRICS_INSTRUMENTAL,
    LYRICS_NONE,
    NONE,
    PASSING,
    PERVASIVE,
    THEMES,
    build_comment,
)
from ..core.language import CLEAN, CURSING, PROFANITY

PROFANITY_COLOR = "#f4a6a6"
CURSING_COLOR = "#fbe29a"
SUBSTANCE_COLOR = "#b8e3d3"
THEME_COLOR = "#b9d8f2"
SET_BY_YOU = "✎ set by you"
GENRE_DATA_ENDS = 2019

LANGUAGE_NAMES = {PROFANITY: "Profanity", CURSING: "Cursing", CLEAN: "Clean"}
SOURCE_NAMES = {SOURCE_FILE: "File", SOURCE_LRCLIB: "LRCLIB", SOURCE_USER: "Entered by you"}


def _grey(text: str) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: grey;")
    return label


def _clear_layout(layout: QtWidgets.QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


def highlighted_html(text: str, spans: list[tuple[int, int, str]]) -> str:
    """Lyrics as HTML with detected words and classifier quotes highlighted."""
    parts = []
    pos = 0
    colors = {
        PROFANITY: PROFANITY_COLOR,
        CURSING: CURSING_COLOR,
        highlight.SUBSTANCE: SUBSTANCE_COLOR,
        highlight.THEME: THEME_COLOR,
    }
    for start, end, kind in highlight.paint(text, spans):
        parts.append(html.escape(text[pos:start]))
        color = colors[kind]
        parts.append(f'<span style="background-color:{color}; color:black;">{html.escape(text[start:end])}</span>')
        pos = end
    parts.append(html.escape(text[pos:]))
    return "<div>" + "".join(parts).replace("\n", "<br>") + "</div>"


class ReviewDialog(QtWidgets.QDialog):
    def __init__(self, analyzer: Analyzer, files: list, parent=None):
        super().__init__(parent)
        self.analyzer = analyzer
        self.api = analyzer.api
        self.files = files
        self.index = 0
        self.notes: dict[int, str] = {}
        self.visited: list = []
        self.pending: set[int] = set()  # id() of files being re-analyzed from here
        self.editing = False
        self.ev: an.Evaluation | None = None
        self.tid = 0

        self.setWindowTitle("DJ Advisory: Review")
        self.resize(1050, 720)
        self._build()
        self.analyzer.hold(self.files)
        self.analyzer.file_analyzed.connect(self._on_file_analyzed)
        self.finished.connect(self._on_finished)
        self._show_track()

    # --- Layout --------------------------------------------------------------

    def _build(self) -> None:
        root = QtWidgets.QVBoxLayout(self)

        # Header
        header = QtWidgets.QGridLayout()
        self.title_label = QtWidgets.QLabel()
        self.title_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.title_label.setStyleSheet("font-weight: bold;")
        self.title_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.position_label = QtWidgets.QLabel()
        self.code_label = QtWidgets.QLabel()
        self.code_label.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.status_label = QtWidgets.QLabel()
        self.status_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        self.retry_button = QtWidgets.QPushButton("Retry")
        self.retry_button.clicked.connect(lambda: self._analyze_current(refetch=False))
        self.prev_button = QtWidgets.QPushButton("◀ Prev")
        self.next_button = QtWidgets.QPushButton("Next ▶")
        self.prev_button.clicked.connect(lambda: self._go(-1))
        self.next_button.clicked.connect(lambda: self._go(1))
        status_row = QtWidgets.QHBoxLayout()
        status_row.addWidget(self.code_label)
        status_row.addSpacing(16)
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.retry_button)
        header.addWidget(self.title_label, 0, 0)
        header.addWidget(self.position_label, 0, 1, QtCore.Qt.AlignmentFlag.AlignRight)
        header.addLayout(status_row, 1, 0)
        nav = QtWidgets.QHBoxLayout()
        nav.addWidget(self.prev_button)
        nav.addWidget(self.next_button)
        header.addLayout(nav, 1, 1, QtCore.Qt.AlignmentFlag.AlignRight)
        header.setColumnStretch(0, 1)
        root.addLayout(header)

        # Middle: findings, or an Analyze button for tracks not analyzed yet
        self.stack = QtWidgets.QStackedWidget()
        self.stack.addWidget(self._build_findings())
        not_analyzed = QtWidgets.QWidget()
        na_layout = QtWidgets.QVBoxLayout(not_analyzed)
        na_layout.addStretch(1)
        na_label = QtWidgets.QLabel("This track has not been analyzed.")
        na_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        na_layout.addWidget(na_label)
        self.analyze_button = QtWidgets.QPushButton("Analyze")
        self.analyze_button.clicked.connect(lambda: self._analyze_current(refetch=False))
        na_layout.addWidget(self.analyze_button, 0, QtCore.Qt.AlignmentFlag.AlignCenter)
        na_layout.addStretch(1)
        self.stack.addWidget(not_analyzed)
        root.addWidget(self.stack, 1)

        # Comment
        comment = QtWidgets.QGridLayout()
        self.note_edit = QtWidgets.QLineEdit()
        self.note_edit.textEdited.connect(self._on_note_edited)
        self.junk_label = _grey("")
        self.junk_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.preview = QtWidgets.QLabel()
        self.preview.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.preview.setWordWrap(True)
        self.preview.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview.setStyleSheet("font-family: monospace;")
        comment.addWidget(QtWidgets.QLabel("Your note:"), 0, 0)
        comment.addWidget(self.note_edit, 0, 1)
        comment.addWidget(self.junk_label, 1, 1)
        comment.addWidget(QtWidgets.QLabel("Comment:"), 2, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        comment.addWidget(self.preview, 2, 1)
        comment.setColumnStretch(1, 1)
        root.addLayout(comment)

        # Buttons
        buttons = QtWidgets.QHBoxLayout()
        self.reanalyze_button = QtWidgets.QPushButton("Re-analyze this track")
        self.reanalyze_button.clicked.connect(lambda: self._analyze_current(refetch=True))
        buttons.addWidget(self.reanalyze_button)
        buttons.addStretch(1)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        buttons.addWidget(box)
        root.addLayout(buttons)

    def _build_findings(self) -> QtWidgets.QWidget:
        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)

        # Left: lyrics
        left = QtWidgets.QWidget()
        left_layout = QtWidgets.QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        lyrics_row = QtWidgets.QHBoxLayout()
        lyrics_row.addWidget(QtWidgets.QLabel("<b>Lyrics</b>"))
        self.source_label = QtWidgets.QLabel()
        lyrics_row.addWidget(self.source_label, 1)
        self.edit_button = QtWidgets.QPushButton("Edit")
        self.edit_button.clicked.connect(self._toggle_edit)
        lyrics_row.addWidget(self.edit_button)
        left_layout.addLayout(lyrics_row)
        self.lyrics_view = QtWidgets.QTextEdit()
        self.lyrics_view.setReadOnly(True)
        self.lyrics_view.setAcceptRichText(False)
        left_layout.addWidget(self.lyrics_view, 1)
        self.lyrics_hint = _grey("")
        left_layout.addWidget(self.lyrics_hint)
        inst_row = QtWidgets.QHBoxLayout()
        self.instrumental_box = QtWidgets.QCheckBox("Instrumental")
        self.instrumental_box.toggled.connect(self._on_instrumental)
        self.instrumental_note = _grey("")
        self.instrumental_mark = _grey(SET_BY_YOU)
        inst_row.addWidget(self.instrumental_box)
        inst_row.addWidget(self.instrumental_note, 1)
        inst_row.addWidget(self.instrumental_mark)
        left_layout.addLayout(inst_row)
        splitter.addWidget(left)

        # Right: findings
        right = QtWidgets.QWidget()
        right_layout = QtWidgets.QVBoxLayout(right)

        right_layout.addWidget(QtWidgets.QLabel("<b>Billboard</b>"))
        self.billboard_layout = QtWidgets.QGridLayout()
        right_layout.addLayout(self.billboard_layout)
        right_layout.addSpacing(10)

        form = QtWidgets.QGridLayout()
        self.language_combo = self._combo(
            [("Clean", CLEAN), ("Cursing", CURSING), ("Profanity", PROFANITY)], an.OV_LANGUAGE
        )
        self.language_mark = _grey(SET_BY_YOU)
        self.words_label = QtWidgets.QLabel()
        self.words_label.setWordWrap(True)
        levels = [("none", NONE), ("passing", PASSING), ("pervasive", PERVASIVE)]
        self.drugs_combo = self._combo(levels, an.OV_DRUGS)
        self.drugs_mark = _grey(SET_BY_YOU)
        self.drugs_evidence = _grey("")
        self.drugs_evidence.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.alcohol_combo = self._combo(levels, an.OV_ALCOHOL)
        self.alcohol_mark = _grey(SET_BY_YOU)
        self.alcohol_evidence = _grey("")
        self.alcohol_evidence.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        form.addWidget(QtWidgets.QLabel("Language"), 0, 0)
        form.addWidget(self.language_combo, 0, 1)
        form.addWidget(self.language_mark, 0, 2)
        form.addWidget(self.words_label, 1, 1, 1, 2)
        form.addWidget(QtWidgets.QLabel("Drugs"), 2, 0)
        form.addWidget(self.drugs_combo, 2, 1)
        form.addWidget(self.drugs_mark, 2, 2)
        form.addWidget(self.drugs_evidence, 3, 1, 1, 2)
        form.addWidget(QtWidgets.QLabel("Alcohol"), 4, 0)
        form.addWidget(self.alcohol_combo, 4, 1)
        form.addWidget(self.alcohol_mark, 4, 2)
        form.addWidget(self.alcohol_evidence, 5, 1, 1, 2)
        form.setColumnStretch(2, 1)
        right_layout.addLayout(form)
        right_layout.addSpacing(10)

        themes_row = QtWidgets.QHBoxLayout()
        themes_row.addWidget(QtWidgets.QLabel("<b>Mature themes</b>"))
        self.themes_mark = _grey(SET_BY_YOU)
        themes_row.addWidget(self.themes_mark)
        themes_row.addStretch(1)
        right_layout.addLayout(themes_row)
        themes_grid = QtWidgets.QGridLayout()
        self.theme_boxes: dict[str, QtWidgets.QCheckBox] = {}
        for i, (key, word) in enumerate(THEMES):
            box = QtWidgets.QCheckBox(word)
            box.toggled.connect(self._on_theme)
            self.theme_boxes[key] = box
            themes_grid.addWidget(box, i // 3, i % 3)
        right_layout.addLayout(themes_grid)
        self.themes_note = _grey("")
        right_layout.addWidget(self.themes_note)

        right_layout.addStretch(1)
        reset = QtWidgets.QPushButton("Reset to automatic")
        reset.clicked.connect(self._reset)
        right_layout.addWidget(reset, 0, QtCore.Qt.AlignmentFlag.AlignLeft)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(right)
        splitter.addWidget(scroll)
        splitter.setSizes([520, 480])
        return splitter

    def _combo(self, items: list[tuple[str, str]], override: str) -> QtWidgets.QComboBox:
        combo = QtWidgets.QComboBox()
        combo.addItem("Auto", None)
        for text, value in items:
            combo.addItem(text, value)
        combo.currentIndexChanged.connect(lambda _i, c=combo, name=override: self._on_combo(c, name))
        return combo

    # --- Showing a track -----------------------------------------------------

    @property
    def file(self):
        return self.files[self.index]

    def _go(self, step: int) -> None:
        self._commit_edit()
        self.index = max(0, min(len(self.files) - 1, self.index + step))
        self._show_track()

    def _show_track(self) -> None:
        file = self.file
        if file not in self.visited:
            self.visited.append(file)
        info = track_info(file)
        self.tid = self.analyzer.track_id(file, info)
        note = self.notes.get(id(file))
        self.ev = self.analyzer.evaluate(file, note=note, info=info)
        if note is None:
            self.notes[id(file)] = self.ev.note
        ev = self.ev

        parts = [p for p in (info.title, info.artist, info.album) if p]
        self.title_label.setText(" · ".join(parts) or file.filename)
        self.position_label.setText(f"Track {self.index + 1} of {len(self.files)}")
        self.prev_button.setEnabled(self.index > 0)
        self.next_button.setEnabled(self.index < len(self.files) - 1)

        busy = id(file) in self.pending
        status = "Analyzing..." if busy else ev.status + (f": {ev.problem}" if ev.problem else "")
        self.code_label.setText(f"Code: <b>{html.escape(ev.code)}</b>")
        self.status_label.setText(f"Status: {status}")
        self.retry_button.setVisible(ev.status == an.INCOMPLETE and not busy)
        self.reanalyze_button.setEnabled(not busy)
        self.analyze_button.setEnabled(not busy)
        self.stack.setCurrentIndex(1 if ev.status == an.NOT_ANALYZED else 0)

        overrides = self.analyzer.cache.get_overrides(self.tid)
        self._show_lyrics(ev)
        self._show_instrumental(ev, overrides)
        self._show_billboard(ev, info)
        self._show_language(ev, overrides)
        self._show_themes(ev, overrides)

        self.note_edit.setText(self.notes[id(file)])
        dropped = self.analyzer.dropped_junk(file, ev)
        self.junk_label.setText(f"Dropped junk comment: {dropped}" if dropped else "")
        self.junk_label.setVisible(bool(dropped))
        self._update_preview()

    def _show_lyrics(self, ev: an.Evaluation) -> None:
        cached = self.analyzer.cache.get_lyrics(self.tid)
        hint = ""
        if cached is None:
            source = "Lookup failed" if ev.problem else "Not looked up"
            text = ""
        elif cached.status == LYRICS_FOUND:
            source = SOURCE_NAMES.get(cached.source, cached.source)
            text = cached.text
        elif cached.status == LYRICS_INSTRUMENTAL:
            source, text = "Instrumental", ""
        else:
            source, text = "None found", ""
            hint = "Paste the lyrics with Edit, if you have them."
        if ev.instrumental and cached is None:
            source = "Instrumental"
        self.source_label.setText(f"Source: {source}")
        self.lyrics_hint.setText(hint)
        self.lyrics_hint.setVisible(bool(hint))
        self.editing = False
        self.edit_button.setText("Edit")
        self.lyrics_view.setReadOnly(True)
        self._raw_lyrics = text
        spans = self.analyzer.detector.spans(text)
        for category, quotes in ev.quotes.items():
            if category in ("drugs", "alcohol"):
                kind = highlight.SUBSTANCE
            elif category in ("sexual", "violence", "self_harm", "crime", "gambling"):
                kind = highlight.THEME
            else:
                continue
            spans.extend((start, end, kind) for quote in quotes for start, end in highlight.find_quote(text, quote))
        self.lyrics_view.setHtml(highlighted_html(text, spans))

    def _show_instrumental(self, ev: an.Evaluation, overrides: dict) -> None:
        with QtCore.QSignalBlocker(self.instrumental_box):
            self.instrumental_box.setChecked(ev.instrumental)
        self.instrumental_note.setText(f"Detected by {ev.auto_instrumental}" if ev.auto_instrumental else "")
        self.instrumental_mark.setVisible(an.OV_INSTRUMENTAL in overrides)

    def _show_billboard(self, ev: an.Evaluation, info) -> None:
        grid = self.billboard_layout
        _clear_layout(grid)
        row = 0
        if not ev.charts_imported:
            grid.addWidget(_grey("Billboard data is not imported yet."), row, 0, 1, 4)
            return
        if not ev.weekly and not ev.year_end:
            grid.addWidget(_grey("No chart history found."), row, 0, 1, 4)
            row += 1
        if ev.weekly:
            grid.addWidget(QtWidgets.QLabel("Weekly"), row, 0, 1, 4)
            row += 1
            for m in ev.weekly:
                key = an.weekly_key(m)
                box = QtWidgets.QCheckBox(m.peak_date[:4])
                box.setChecked(key not in ev.excluded)
                box.toggled.connect(lambda checked, k=key: self._on_chart_toggled(k, checked))
                grid.addWidget(box, row, 0)
                grid.addWidget(QtWidgets.QLabel(CHARTS.get(m.chart, m.chart)), row, 1)
                grid.addWidget(QtWidgets.QLabel(f"#{m.peak}"), row, 2)
                grid.addWidget(QtWidgets.QLabel(f"{m.weeks} wks"), row, 3)
                row += 1
        if ev.year_end:
            grid.addWidget(QtWidgets.QLabel("Year-end"), row, 0, 1, 4)
            row += 1
            for m in ev.year_end:
                key = an.year_end_key(m)
                box = QtWidgets.QCheckBox(str(m.year))
                box.setChecked(key not in ev.excluded)
                box.toggled.connect(lambda checked, k=key: self._on_chart_toggled(k, checked))
                grid.addWidget(box, row, 0)
                grid.addWidget(QtWidgets.QLabel(CHARTS.get(m.chart, m.chart)), row, 1)
                grid.addWidget(QtWidgets.QLabel(f"#{m.rank}"), row, 2)
                row += 1
        if ev.weekly or ev.year_end:
            grid.addWidget(_grey("Uncheck a wrong match to drop it."), row, 0, 1, 4)
            row += 1
        if ev.from_original:
            grid.addWidget(_grey("Chart history of the original song; this remix didn't chart."), row, 0, 1, 4)
            row += 1
        hot_years = [int(m.peak_date[:4]) for m in ev.weekly if m.chart == "Hot"]
        first_year = min(hot_years) if hot_years else info.year
        if first_year and first_year >= GENRE_DATA_ENDS:
            grid.addWidget(_grey("Genre chart data ends in 2018."), row, 0, 1, 4)
        grid.setColumnStretch(1, 1)

    def _set_combo(self, combo: QtWidgets.QComboBox, auto_text: str, value) -> None:
        with QtCore.QSignalBlocker(combo):
            combo.setItemText(0, f"Auto: {auto_text}")
            index = combo.findData(value) if value is not None else 0
            combo.setCurrentIndex(max(index, 0))

    def _show_language(self, ev: an.Evaluation, overrides: dict) -> None:
        auto = LANGUAGE_NAMES.get(ev.auto_language, "not checked")
        self._set_combo(self.language_combo, auto, overrides.get(an.OV_LANGUAGE))
        self.language_mark.setVisible(an.OV_LANGUAGE in overrides)
        result = ev.language_result
        words = result.profanity + result.cursing
        self.words_label.setText(", ".join(f"{w} ×{result.counts.get(w, 1)}" for w in words))
        self.words_label.setVisible(bool(words))

    def _show_themes(self, ev: an.Evaluation, overrides: dict) -> None:
        self._set_combo(self.drugs_combo, ev.auto_drugs or "not checked", overrides.get(an.OV_DRUGS))
        self._set_combo(self.alcohol_combo, ev.auto_alcohol or "not checked", overrides.get(an.OV_ALCOHOL))
        self.drugs_mark.setVisible(an.OV_DRUGS in overrides)
        self.alcohol_mark.setVisible(an.OV_ALCOHOL in overrides)
        for label, name in ((self.drugs_evidence, "drugs"), (self.alcohol_evidence, "alcohol")):
            quotes = ev.quotes.get(name, [])
            lines = []
            for quote in quotes:
                text = f"“{quote}”"
                if not highlight.find_quote(self._raw_lyrics, quote):
                    text += " (not found in lyrics)"
                lines.append(text)
            label.setText("; ".join(lines))
            label.setVisible(bool(lines))
        present = ev.findings.themes or set()
        for key, box in self.theme_boxes.items():
            with QtCore.QSignalBlocker(box):
                box.setChecked(key in present)
            claude_key = "sexual" if key == "sex" else key
            quotes = ev.quotes.get(claude_key, [])
            box.setToolTip("\n".join(f"“{quote}”" for quote in quotes))
        self.themes_mark.setVisible(an.OV_THEMES in overrides)
        note = ""
        if ev.findings.lyrics == LYRICS_FOUND and ev.auto_drugs is None:
            if not settings.api_key(self.api):
                note = "Themes were not checked (no API key)."
            elif ev.status != an.INCOMPLETE:
                note = "Themes were not checked yet. Re-analyze to check them."
        elif ev.findings.lyrics == LYRICS_NONE:
            note = "Themes can't be checked without lyrics."
        if any(ev.quotes.get(k) for k in ("sexual", "violence", "self_harm", "crime", "gambling")):
            note = "Hover over a theme to see Claude's lyric quotes."
        self.themes_note.setText(note)
        self.themes_note.setVisible(bool(note))

    def _update_preview(self) -> None:
        if self.ev is None:
            return
        note = self.notes.get(id(self.file), "")
        self.preview.setText(build_comment(self.ev.findings, note))

    # --- Changes -------------------------------------------------------------

    def _override(self, name: str, value) -> None:
        if value is None:
            self.analyzer.cache.clear_override(self.tid, name)
        else:
            self.analyzer.cache.set_override(self.tid, name, value)
        self._show_track()

    def _on_combo(self, combo: QtWidgets.QComboBox, name: str) -> None:
        self._override(name, combo.currentData())

    def _on_instrumental(self, checked: bool) -> None:
        self._override(an.OV_INSTRUMENTAL, checked)

    def _on_theme(self, _checked: bool) -> None:
        self._override(an.OV_THEMES, [key for key, box in self.theme_boxes.items() if box.isChecked()])

    def _on_chart_toggled(self, key: str, checked: bool) -> None:
        excluded = set(self.analyzer.cache.get_overrides(self.tid).get(an.OV_EXCLUDED) or [])
        if checked:
            excluded.discard(key)
        else:
            excluded.add(key)
        # Rebuilding the list from a checkbox's own signal would delete it mid-signal.
        QtCore.QTimer.singleShot(0, lambda: self._override(an.OV_EXCLUDED, sorted(excluded) or None))

    def _reset(self) -> None:
        self.analyzer.cache.clear_overrides(self.tid)
        self._show_track()

    def _on_note_edited(self, text: str) -> None:
        self.notes[id(self.file)] = text
        self._update_preview()

    def _toggle_edit(self) -> None:
        if self.editing:
            self._commit_edit()
            self._show_track()
            return
        self.editing = True
        self.edit_button.setText("Done")
        self.lyrics_view.setReadOnly(False)
        self.lyrics_view.setPlainText(self._raw_lyrics)
        self.lyrics_view.setFocus()

    def _commit_edit(self) -> None:
        """Save edited lyrics to the cache. Lyrics entered by hand are never replaced by Re-analyze.

        Changed lyrics need new themes: the old Claude result is dropped and, with an
        API key, the track is classified again (one Claude call, no lyrics lookup).
        """
        if not self.editing:
            return
        self.editing = False
        text = self.lyrics_view.toPlainText().strip()
        if text != self._raw_lyrics.strip():
            status = LYRICS_FOUND if text else LYRICS_NONE
            self.analyzer.cache.set_lyrics(self.tid, status, text, SOURCE_USER)
            self.analyzer.cache.clear_themes(self.tid)
            if text and settings.api_key(self.api):
                file = self.file
                self.pending.add(id(file))
                self.analyzer.release([file])
                self.analyzer.submit([file])

    # --- Analysis from the dialog --------------------------------------------

    def _analyze_current(self, refetch: bool) -> None:
        self._commit_edit()
        file = self.file
        self.pending.add(id(file))
        self.analyzer.release([file])
        self.analyzer.submit([file], refetch=refetch)
        self._show_track()

    def _on_file_analyzed(self, file) -> None:
        if id(file) not in self.pending:
            return
        self.pending.discard(id(file))
        self.analyzer.hold([file])
        if file is self.file:
            self._show_track()

    # --- Closing -------------------------------------------------------------

    def accept(self) -> None:
        self._commit_edit()
        changed = 0
        for file in self.visited:
            ev = self.analyzer.evaluate(file, note=self.notes.get(id(file)))
            if ev.status != an.NOT_ANALYZED and apply_comment(file, ev.comment):
                changed += 1
        self.api.logger.info("DJ Advisory: review updated %d comment(s)", changed)
        super().accept()

    def _on_finished(self, _result: int) -> None:
        try:
            self.analyzer.file_analyzed.disconnect(self._on_file_analyzed)
        except TypeError:
            pass
        self.analyzer.release(self.files)
