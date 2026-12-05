"""Non-modal progress for importing Billboard chart data."""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets


class ProgressWindow(QtWidgets.QDialog):
    cancel_requested = QtCore.pyqtSignal()
    import_finished = QtCore.pyqtSignal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._finished = False
        self._total = 1
        self.setWindowTitle("DJ Advisory: Import Billboard Data")
        self.setWindowModality(QtCore.Qt.WindowModality.NonModal)
        self.setMinimumWidth(440)

        layout = QtWidgets.QVBoxLayout(self)
        self.status = QtWidgets.QLabel("Preparing import…")
        self.status.setWordWrap(True)
        self.status.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        layout.addWidget(self.status)

        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QtWidgets.QPushButton("Cancel")
        self.cancel_button.clicked.connect(self._button_clicked)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)

    @QtCore.pyqtSlot(str, int, int)
    def update_progress(self, text: str, step: int, total: int) -> None:
        self._total = max(1, total)
        self.status.setText(text)
        self.progress.setRange(0, self._total)
        self.progress.setValue(min(step, self._total))

    @QtCore.pyqtSlot(bool, str)
    def finish_import(self, ok: bool, message: str) -> None:
        self._finished = True
        self.status.setText(message)
        if ok:
            self.progress.setValue(self._total)
        self.cancel_button.setText("Close")
        self.cancel_button.setEnabled(True)
        self.import_finished.emit(ok, message)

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