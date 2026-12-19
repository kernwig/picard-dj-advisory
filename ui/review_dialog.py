"""DJ Advisory > Review...: findings, overrides, and the comment for the selected tracks.

Layout and behavior follow docs/ui-design.md, "Review Dialog":
- Cache changes (edited lyrics, overrides) are saved immediately and kept on Cancel.
- OK sets the comment of every track visited in Picard's memory, with the edited notes.
- Cancel changes no comment in Picard.
"""

from __future__ import annotations

import html
from urllib.parse import quote

from PyQt6 import QtCore, QtGui, QtWidgets

from .. import settings
from ..analyzer import SOURCE_FILE, SOURCE_LRCLIB, SOURCE_USER, Analyzer, apply_comment, track_info
from ..core import analysis as an
from ..core import highlight
from ..core.chartdb import CHARTS
from ..core.wikicharts import chart_label_name
from ..core.comment import (
    EXPLICIT,
    IMPLIED,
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
BILLBOARD_MAX_HEIGHT = 170  # about 6 rows; longer chart histories scroll inside their frame

LANGUAGE_NAMES = {PROFANITY: "Profanity", CURSING: "Cursing", CLEAN: "Clean"}
SOURCE_NAMES = {SOURCE_FILE: "File", SOURCE_LRCLIB: "LRCLIB", SOURCE_USER: "Entered by you"}


def chart_name(match) -> str:
    """The chart column: Wikipedia's own chart name for a Wikipedia entry, else the full Billboard name."""
    if match.source == "wiki" and match.label:
        name = chart_label_name(match.label)
        if name:
            return name
    return CHARTS.get(match.chart, match.chart)


def wiki_tooltip(match) -> str:
    """Tooltip of the W mark on a Wikipedia chart entry."""
    lines = [f"Wikipedia article: {match.article}"]
    if match.label:
        lines.append(f"Original chart label: {match.label}")
    lines.append(f"Counted as: {CHARTS.get(match.chart, match.chart)}")
    year_from, year_to = getattr(match, "year_from", 0), getattr(match, "year_to", 0)
    if year_from and year_to:
        shown = int(match.peak_date[:4]) if hasattr(match, "peak_date") else year_from
        if shown != year_from:
            lines.append(f"The table covers {year_from}–{year_to}; {shown} is the song's US Hot 100 year.")
        else:
            lines.append(f"The table covers {year_from}–{year_to}; this is the first year.")
    elif match.approximate:
        lines.append("The table covers several years; this is the first.")
    if match.claude:
        lines.append("Read by Claude")
    return "\n".join(lines)


def _grey(text: str) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: grey;")
    return label


def _mark() -> QtWidgets.QLabel:
    """A 'set by you' mark that keeps its space when hidden, so rows don't shift."""
    label = QtWidgets.QLabel(SET_BY_YOU)
    label.setStyleSheet("color: grey;")
    policy = label.sizePolicy()
    policy.setRetainSizeWhenHidden(True)
    label.setSizePolicy(policy)
    return label


class ElidedLabel(QtWidgets.QLabel):
    """One line of grey text, cut off with an ellipsis; the tooltip shows it all."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = ""
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.setStyleSheet("color: grey;")
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)

    def set_full_text(self, text: str, tooltip: str = "") -> None:
        self._full = text
        self.setToolTip(tooltip or text)
        self._elide()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        metrics = QtGui.QFontMetrics(self.font())
        super().setText(metrics.elidedText(self._full, QtCore.Qt.TextElideMode.ElideRight, max(self.width(), 0)))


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
        self.resize(1200, 720)
        # Width only: the height minimum comes from the layout, so rows can never be squeezed into each other.
        self.setMinimumWidth(900)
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
        billboard = QtWidgets.QWidget()
        self.billboard_layout = QtWidgets.QGridLayout(billboard)
        self.billboard_layout.setContentsMargins(0, 0, 0, 0)
        self.billboard_layout.setVerticalSpacing(2)
        # Only a long chart history scrolls, inside this capped frame; the panel itself never does.
        self.billboard_frame = QtWidgets.QScrollArea()
        self.billboard_frame.setWidgetResizable(True)
        self.billboard_frame.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.billboard_frame.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.billboard_frame.setWidget(billboard)
        self.billboard_frame.setMaximumHeight(BILLBOARD_MAX_HEIGHT)
        right_layout.addWidget(self.billboard_frame)
        right_layout.addSpacing(6)

        # One grid: label | dropdown | set-by-you mark | quotes or words.
        form = QtWidgets.QGridLayout()
        form.setVerticalSpacing(4)
        self.language_combo = self._combo(
            [("Clean", CLEAN), ("Cursing", CURSING), ("Profanity", PROFANITY)], an.OV_LANGUAGE
        )
        self.language_mark = _mark()
        self.words_label = ElidedLabel()
        levels = [("none", NONE), ("passing", PASSING), ("pervasive", PERVASIVE)]
        self.drugs_combo = self._combo(levels, an.OV_DRUGS)
        self.drugs_mark = _mark()
        self.drugs_quotes = ElidedLabel()
        self.alcohol_combo = self._combo(levels, an.OV_ALCOHOL)
        self.alcohol_mark = _mark()
        self.alcohol_quotes = ElidedLabel()
        rows = [
            ("Language", self.language_combo, self.language_mark, self.words_label),
            ("Drugs", self.drugs_combo, self.drugs_mark, self.drugs_quotes),
            ("Alcohol", self.alcohol_combo, self.alcohol_mark, self.alcohol_quotes),
        ]
        for row, (name, combo, mark, text) in enumerate(rows):
            form.addWidget(QtWidgets.QLabel(name), row, 0)
            form.addWidget(combo, row, 1)
            form.addWidget(mark, row, 2)
            form.addWidget(text, row, 3)
        row = len(rows)
        heading = QtWidgets.QLabel("<b>Mature themes</b>")
        heading.setContentsMargins(0, 8, 0, 0)
        form.addWidget(heading, row, 0, 1, 4)
        row += 1
        theme_levels = [("none", NONE), ("implied", IMPLIED), ("explicit", EXPLICIT)]
        self.theme_combos: dict[str, QtWidgets.QComboBox] = {}
        self.theme_marks: dict[str, QtWidgets.QLabel] = {}
        self.theme_quotes: dict[str, ElidedLabel] = {}
        for key, word in THEMES:
            self.theme_combos[key] = self._combo(theme_levels, an.theme_override(key))
            self.theme_marks[key] = _mark()
            self.theme_quotes[key] = ElidedLabel()
            form.addWidget(QtWidgets.QLabel(word), row, 0)
            form.addWidget(self.theme_combos[key], row, 1)
            form.addWidget(self.theme_marks[key], row, 2)
            form.addWidget(self.theme_quotes[key], row, 3)
            row += 1
        form.setColumnStretch(3, 1)
        right_layout.addLayout(form)
        self.themes_note = _grey("")
        right_layout.addWidget(self.themes_note)

        right_layout.addStretch(1)
        reset = QtWidgets.QPushButton("Reset to automatic")
        reset.clicked.connect(self._reset)
        right_layout.addWidget(reset, 0, QtCore.Qt.AlignmentFlag.AlignLeft)

        self.right_panel = right
        splitter.addWidget(right)
        splitter.setSizes([540, 660])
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
        # A compact table: year box | Weekly / Year-end | chart | rank | weeks, then an empty stretch column,
        # so each column is only as wide as its longest text.
        columns = 7
        row = 0
        if not ev.charts_imported and not ev.weekly and not ev.year_end:
            grid.addWidget(_grey("Billboard data is not imported yet."), row, 0, 1, columns)
            self._fit_billboard()
            return
        notes = []
        if not ev.weekly and not ev.year_end:
            notes.append("No chart history found.")
        entries = [
            (an.weekly_key(m), m.peak_date[:4], "Weekly", m.chart, m.peak, f"{m.weeks} wks" if m.weeks else "", m)
            for m in ev.weekly
        ] + [(an.year_end_key(m), str(m.year), "Year-end", m.chart, m.rank, "", m) for m in ev.year_end]
        right = QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter
        wiki_article = ""
        for key, year, kind, chart, rank, weeks, match in entries:
            box = QtWidgets.QCheckBox(("~" if match.approximate else "") + year)
            box.setChecked(key not in ev.excluded)
            box.setToolTip("Uncheck a wrong match to drop it.")
            box.toggled.connect(lambda checked, k=key: self._on_chart_toggled(k, checked))
            grid.addWidget(box, row, 0)
            grid.addWidget(QtWidgets.QLabel(kind), row, 1)
            grid.addWidget(QtWidgets.QLabel(chart_name(match)), row, 2)
            grid.addWidget(QtWidgets.QLabel(f"#{rank}"), row, 3, right)
            if weeks:
                grid.addWidget(QtWidgets.QLabel(weeks), row, 4, right)
            source_label = QtWidgets.QLabel("W" if match.source == "wiki" else "")
            if match.source == "wiki":
                source_label.setToolTip(wiki_tooltip(match))
                wiki_article = wiki_article or match.article
            grid.addWidget(source_label, row, 5)
            row += 1
        if wiki_article:
            url = "https://en.wikipedia.org/wiki/" + quote(wiki_article.replace(" ", "_"), safe="()")
            link = QtWidgets.QLabel(f'<a href="{html.escape(url, quote=True)}">Open Wikipedia article</a>')
            link.setOpenExternalLinks(True)
            grid.addWidget(link, row, 0, 1, columns)
            row += 1
        if ev.from_original:
            notes.append("Chart history of the original song; this remix didn't chart.")
        hot_years = [int(m.peak_date[:4]) for m in ev.weekly if m.chart == "Hot"]
        first_year = min(hot_years) if hot_years else info.year
        has_wiki = any(m.source == "wiki" for m in [*ev.weekly, *ev.year_end])
        if first_year and first_year >= GENRE_DATA_ENDS and not has_wiki:
            notes.append("Genre chart data ends in 2018.")
        if notes:
            note = _grey(" ".join(notes))
            grid.addWidget(note, row, 0, 1, columns)
        for column in range(columns - 1):
            grid.setColumnStretch(column, 0)
        grid.setColumnStretch(columns - 1, 1)
        grid.setHorizontalSpacing(12)
        self._fit_billboard()

    def _fit_billboard(self) -> None:
        """Size the Billboard frame to its rows, up to the cap; beyond that it scrolls.

        Rows added to a visible dialog are shown on the next event loop pass, so measure again then.
        """

        def fit() -> None:
            try:
                self.billboard_layout.activate()
                height = self.billboard_layout.sizeHint().height()
                self.billboard_frame.setFixedHeight(min(height, BILLBOARD_MAX_HEIGHT))
            except RuntimeError:  # the dialog was closed and deleted first
                pass

        fit()
        QtCore.QTimer.singleShot(0, fit)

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
        self.words_label.set_full_text(", ".join(f"{w} ×{result.counts.get(w, 1)}" for w in words))

    def _set_quotes(self, label: ElidedLabel, quotes: list[str]) -> None:
        lines = []
        for quote in quotes:
            text = f"“{quote}”"
            if not highlight.find_quote(self._raw_lyrics, quote):
                text += " (not found in lyrics)"
            lines.append(text)
        label.set_full_text("; ".join(lines), "\n".join(lines))

    def _show_themes(self, ev: an.Evaluation, overrides: dict) -> None:
        self._set_combo(self.drugs_combo, ev.auto_drugs or "not checked", overrides.get(an.OV_DRUGS))
        self._set_combo(self.alcohol_combo, ev.auto_alcohol or "not checked", overrides.get(an.OV_ALCOHOL))
        self.drugs_mark.setVisible(an.OV_DRUGS in overrides)
        self.alcohol_mark.setVisible(an.OV_ALCOHOL in overrides)
        self._set_quotes(self.drugs_quotes, ev.quotes.get("drugs", []))
        self._set_quotes(self.alcohol_quotes, ev.quotes.get("alcohol", []))
        for key, combo in self.theme_combos.items():
            name = an.theme_override(key)
            auto = ev.auto_themes.get(key, NONE) if ev.auto_themes is not None else "not checked"
            self._set_combo(combo, auto, overrides.get(name))
            self.theme_marks[key].setVisible(name in overrides)
            self._set_quotes(self.theme_quotes[key], ev.quotes.get("sexual" if key == "sex" else key, []))
        note = ""
        if ev.findings.lyrics == LYRICS_FOUND and ev.auto_drugs is None:
            if not settings.api_key(self.api):
                note = "Themes were not checked (no API key)."
            elif ev.status != an.INCOMPLETE:
                note = "Themes were not checked yet. Re-analyze to check them."
        elif ev.findings.lyrics == LYRICS_NONE:
            note = "Themes can't be checked without lyrics."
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
