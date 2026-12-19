"""Options > Plugins > DJ Advisory. Layout follows docs/ui-design.md, "Options Page"."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from PyQt6 import QtCore, QtWidgets

from picard.plugin3.api import OptionsPage

from . import paths, settings
from .core import chartdb
from .core.wordlists import WordLists

LIST_LABELS = {"cursing": "Cursing", "profanity": "Profanity"}


def chart_data_status() -> str:
    """One line describing the imported Billboard data, or that there is none."""
    path = paths.chart_db_path()
    if not path.is_file():
        return "Not imported yet. Billboard matching is skipped until it is."
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            imported = chartdb.get_meta(conn, "imported") or "unknown date"
            summary = chartdb.get_meta(conn, "summary") or ""
        finally:
            conn.close()
    except sqlite3.Error as e:
        return f"The chart database can't be read ({e}). Import it again."
    return f"{summary} · Imported {imported}".strip(" ·")


class DJAdvisoryOptionsPage(OptionsPage):
    NAME = "dj_advisory"
    TITLE = "DJ Advisory"
    PARENT = "plugins"

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)

        # Claude
        claude = QtWidgets.QGroupBox("Claude (optional, for theme classification)")
        form = QtWidgets.QFormLayout(claude)
        self.api_key = QtWidgets.QLineEdit()
        self.api_key.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.api_key_note = QtWidgets.QLabel()
        form.addRow("API key:", self.api_key)
        form.addRow("", self.api_key_note)
        self.model = QtWidgets.QLineEdit()
        self.model.setPlaceholderText(settings.DEFAULT_CLAUDE_MODEL)
        self.test_button = QtWidgets.QPushButton("Test connection")
        self.test_button.clicked.connect(self._test_connection)
        model_row = QtWidgets.QHBoxLayout()
        model_row.addWidget(self.model, 1)
        model_row.addWidget(self.test_button)
        form.addRow("Model:", model_row)
        self.test_result = QtWidgets.QLabel()
        self.test_result.setWordWrap(True)
        self.test_result.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        form.addRow("", self.test_result)
        layout.addWidget(claude)

        # Word lists
        words = QtWidgets.QGroupBox("Word lists")
        grid = QtWidgets.QGridLayout(words)
        self._list_status: dict[str, QtWidgets.QLabel] = {}
        for row, (name, label) in enumerate(LIST_LABELS.items()):
            grid.addWidget(QtWidgets.QLabel(f"{label}:"), row, 0)
            status = QtWidgets.QLabel()
            self._list_status[name] = status
            grid.addWidget(status, row, 1)
            edit = QtWidgets.QPushButton("Edit")
            edit.clicked.connect(lambda _=False, n=name: self._edit_list(n))
            grid.addWidget(edit, row, 2)
            restore = QtWidgets.QPushButton("Restore default")
            restore.clicked.connect(lambda _=False, n=name: self._restore_list(n))
            grid.addWidget(restore, row, 3)
        grid.setColumnStretch(1, 1)
        layout.addWidget(words)

        # Billboard data
        charts = QtWidgets.QGroupBox("Billboard data")
        charts_layout = QtWidgets.QVBoxLayout(charts)
        status_row = QtWidgets.QHBoxLayout()
        self.chart_status = QtWidgets.QLabel()
        self.chart_status.setWordWrap(True)
        status_row.addWidget(self.chart_status, 1)
        self.import_button = QtWidgets.QPushButton("Import / Update")
        self.import_button.clicked.connect(self._import_billboard)
        status_row.addWidget(self.import_button)
        charts_layout.addLayout(status_row)
        layout.addWidget(charts)

        # Behavior
        behavior = QtWidgets.QGroupBox("Behavior")
        behavior_layout = QtWidgets.QVBoxLayout(behavior)
        self.auto_analyze = QtWidgets.QCheckBox("Analyze automatically when a file is matched to a track")
        self.title_instrumental = QtWidgets.QCheckBox('Treat "Instrumental" in a title as instrumental')
        self.wikipedia_lookup = QtWidgets.QCheckBox("Look up songs on Wikipedia (charts and genre)")
        behavior_layout.addWidget(self.auto_analyze)
        behavior_layout.addWidget(self.title_instrumental)
        behavior_layout.addWidget(self.wikipedia_lookup)
        layout.addWidget(behavior)

        # Data folder
        data = QtWidgets.QHBoxLayout()
        self.data_folder = QtWidgets.QLabel()
        self.data_folder.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        open_folder = QtWidgets.QPushButton("Open folder")
        open_folder.clicked.connect(lambda: paths.open_path(paths.data_dir()))
        data.addWidget(QtWidgets.QLabel("Data folder:"))
        data.addWidget(self.data_folder, 1)
        data.addWidget(open_folder)
        layout.addLayout(data)

        layout.addStretch(1)

    # --- Load and save -------------------------------------------------------

    def load(self):
        config = self.api.plugin_config
        env_key = settings.env_api_key()
        if env_key:
            self.api_key.setText("")
            self.api_key.setEnabled(False)
            self.api_key_note.setText(f"Using the {settings.API_KEY_ENV} environment variable.")
        else:
            self.api_key.setEnabled(True)
            self.api_key.setText(config[settings.ANTHROPIC_API_KEY])
            self.api_key_note.setText(
                "Optional. Without a key, themes are skipped and everything else still runs. "
                f"Setting the {settings.API_KEY_ENV} environment variable keeps the key out of Picard's settings file."
            )
        self.test_result.setText("" if self._entered_key() else "Themes are off: no API key.")
        self.model.setText(settings.claude_model(self.api))
        self.auto_analyze.setChecked(bool(config[settings.AUTO_ANALYZE]))
        self.title_instrumental.setChecked(bool(config[settings.TITLE_INSTRUMENTAL]))
        self.wikipedia_lookup.setChecked(bool(config[settings.WIKIPEDIA_LOOKUP]))
        self.data_folder.setText(str(paths.data_dir()))
        self.chart_status.setText(chart_data_status())
        self._refresh_lists()

    def save(self):
        config = self.api.plugin_config
        if self.api_key.isEnabled():
            config[settings.ANTHROPIC_API_KEY] = self.api_key.text().strip()
        config[settings.CLAUDE_MODEL] = self.model.text().strip()
        config[settings.AUTO_ANALYZE] = self.auto_analyze.isChecked()
        config[settings.TITLE_INSTRUMENTAL] = self.title_instrumental.isChecked()
        config[settings.WIKIPEDIA_LOOKUP] = self.wikipedia_lookup.isChecked()

    # --- Claude connection test ------------------------------------------------

    def _entered_key(self) -> str:
        return settings.env_api_key() or self.api_key.text().strip()

    def _test_connection(self) -> None:
        from . import themes

        key = self._entered_key()
        if not key:
            self.test_result.setText("Enter an API key first.")
            return
        model = self.model.text().strip() or settings.DEFAULT_CLAUDE_MODEL
        self.test_button.setEnabled(False)
        self.test_result.setText("Testing...")

        def done(ok: bool, message: str) -> None:
            try:
                self.test_button.setEnabled(True)
                self.test_result.setText(("✓ " if ok else "✗ ") + message)
            except RuntimeError:
                pass  # the options dialog was closed before the reply came

        themes.test_connection(self.api, key, model, done)

    def _import_billboard(self) -> None:
        from . import analyzer as get_analyzer
        from .billboard import start_import

        self.import_button.setEnabled(False)
        window = start_import(
            self.api,
            self.api.tagger.window,
            lambda: get_analyzer(self.api).close_charts(),
        )
        window.import_finished.connect(self._billboard_import_finished)

    def _billboard_import_finished(self, _ok: bool, _message: str) -> None:
        try:
            self.chart_status.setText(chart_data_status())
            self.import_button.setEnabled(True)
        except RuntimeError:
            pass  # the options dialog was closed before the import finished

    # --- Word lists ----------------------------------------------------------

    def _word_lists(self) -> WordLists:
        return WordLists(paths.default_data_dir(self.api), paths.data_dir())

    def _refresh_lists(self) -> None:
        lists = self._word_lists()
        for name, label in self._list_status.items():
            if lists.has_user_copy(name):
                edited = datetime.fromtimestamp(lists.user_path(name).stat().st_mtime).strftime("%Y-%m-%d")
                label.setText(f"Your copy (edited {edited})")
            else:
                label.setText("Default")

    def _edit_list(self, name: str) -> None:
        lists = self._word_lists()
        if not lists.has_user_copy(name):
            answer = QtWidgets.QMessageBox.warning(
                self,
                "Edit word list",
                "This makes your own copy in the data folder. From now on, updates to the "
                "plugin's default list won't reach you. Use Restore default to go back.",
                QtWidgets.QMessageBox.StandardButton.Ok | QtWidgets.QMessageBox.StandardButton.Cancel,
            )
            if answer != QtWidgets.QMessageBox.StandardButton.Ok:
                return
        path = lists.make_user_copy(name)
        if not paths.open_path(path):
            QtWidgets.QMessageBox.information(
                self, "Edit word list", f"Open this file in a text editor to edit it:\n{path}"
            )
        self._refresh_lists()

    def _restore_list(self, name: str) -> None:
        lists = self._word_lists()
        if not lists.has_user_copy(name):
            return
        answer = QtWidgets.QMessageBox.question(
            self,
            "Restore default",
            f"Delete your copy of the {LIST_LABELS[name].lower()} list and use the plugin's default?",
        )
        if answer == QtWidgets.QMessageBox.StandardButton.Yes:
            lists.restore_default(name)
            self._refresh_lists()
