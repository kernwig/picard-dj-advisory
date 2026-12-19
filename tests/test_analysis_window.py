import importlib
import os
import sys
import types
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtWidgets

from core.progress import RunStats

_plugin_test_package = types.ModuleType("_plugin_test")
_plugin_test_package.__path__ = [str(Path(__file__).resolve().parents[1])]
sys.modules.setdefault("_plugin_test", _plugin_test_package)
AnalysisWindow = importlib.import_module("_plugin_test.ui.analysis_window").AnalysisWindow


def test_analysis_window_updates_wait_cancel_and_summary():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = AnalysisWindow(2)
    cancelled = []
    window.cancel_requested.connect(lambda: cancelled.append(True))

    stats = RunStats(total=2)
    window.set_current("Artist · Song")
    assert window.current.text() == "Now: Artist · Song"
    window.show_wait(3)
    assert window.wait.text() == "Waiting for Claude rate limit: 3 seconds"

    stats.record("Complete", False, "Artist · Song")
    window.update_progress(stats, 59)
    assert window.position.text() == "1 of 2"
    assert window.progress.value() == 1
    assert window.counts.text() == "Complete 1   No lyrics 0   Incomplete 0"
    assert window.time_left.text() == "Less than a minute left"

    window.cancel_button.click()
    assert cancelled == [True]
    assert window.cancel_button.text() == "Cancelling…"

    window.finish("Analysis cancelled.\nComplete 1   No lyrics 0   Incomplete 0")
    assert window.summary.toPlainText().startswith("Analysis cancelled.")
    assert window.cancel_button.text() == "Close"
    assert window.review_button.isHidden()  # nothing to review
    window.close()
    assert cancelled == [True]
    app.processEvents()


def test_closing_analysis_window_requests_cancel():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = AnalysisWindow(2)
    cancelled = []
    window.cancel_requested.connect(lambda: cancelled.append(True))

    window.close()

    assert cancelled == [True]
    app.processEvents()

def test_review_button_after_the_run_closes_the_window_and_asks_for_review():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = AnalysisWindow(2)
    asked, cancelled = [], []
    window.review_requested.connect(lambda: asked.append(True))
    window.cancel_requested.connect(lambda: cancelled.append(True))
    window.show()
    assert window.review_button.isHidden()

    window.finish("Analysis finished.", can_review=True)
    assert not window.review_button.isHidden() and window.review_button.isDefault()
    window.review_button.click()
    assert asked == [True] and cancelled == [] and not window.isVisible()
    app.processEvents()
