import importlib
import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtWidgets

_plugin_test_package = types.ModuleType("_plugin_test")
_plugin_test_package.__path__ = [str(Path(__file__).resolve().parents[1])]
sys.modules.setdefault("_plugin_test", _plugin_test_package)
review = importlib.import_module("_plugin_test.ui.review_dialog")
an = importlib.import_module("_plugin_test.core.analysis")
chartdb = importlib.import_module("_plugin_test.core.chartdb")
APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _billboard(weekly, year_end=(), year=None, charts_imported=True):
    holder = QtWidgets.QWidget()
    layout = QtWidgets.QGridLayout(holder)
    dialog = SimpleNamespace(billboard_layout=layout, _fit_billboard=lambda: None, _on_chart_toggled=lambda *_: None)
    ev = SimpleNamespace(
        weekly=list(weekly), year_end=list(year_end), excluded={"w:Hot"},
        charts_imported=charts_imported, from_original=False,
    )
    review.ReviewDialog._show_billboard(dialog, ev, an.TrackInfo(year=year))
    widgets = [layout.itemAt(i).widget() for i in range(layout.count())]
    APP.processEvents()
    return holder, widgets


def _wiki_weekly(chart, peak, year, **kw):
    return chartdb.WeeklyMatch(f"wiki:w:{chart}", chart, "", "Johnny Mathis", peak, f"{year}-01-01", 0, "wiki",
                               kw.get("approximate", False), "Misty (song)", kw.get("label", ""), kw.get("claude", False),
                               kw.get("year_from", 0), kw.get("year_to", 0))


def test_wikipedia_entries_show_w_approximate_year_and_article_link():
    holder, widgets = _billboard([
        _wiki_weekly("R&B/Hip-Hop", 10, 1959, approximate=True, label="Billboardrandbhiphop"),
        _wiki_weekly("Hot", 12, 1959, approximate=True, claude=True),
    ])
    boxes = [w for w in widgets if isinstance(w, QtWidgets.QCheckBox)]
    assert [(b.text(), b.isChecked()) for b in boxes] == [("~1959", True), ("~1959", False)]
    marks = [w for w in widgets if isinstance(w, QtWidgets.QLabel) and w.text() == "W"]
    assert len(marks) == 2
    assert marks[0].toolTip().startswith(
        "Wikipedia article: Misty (song)\nOriginal chart label: Billboardrandbhiphop\nCounted as: Hot R&B/Hip-Hop Songs"
    )
    assert "Read by Claude" not in marks[0].toolTip() and marks[1].toolTip().endswith("Read by Claude")
    links = [w for w in widgets if isinstance(w, QtWidgets.QLabel) and "Open Wikipedia article" in w.text()]
    assert len(links) == 1 and "https://en.wikipedia.org/wiki/Misty_(song)" in links[0].text()
    assert not any(isinstance(w, QtWidgets.QLabel) and w.text().endswith(" wks") for w in widgets)  # weeks unknown


def test_genre_data_note_hidden_when_wikipedia_supplied_entries():
    local = chartdb.WeeklyMatch(1, "Hot", "Song", "Artist", 29, "2024-11-16", 8)
    _holder, widgets = _billboard([local], year=2024)
    assert any(isinstance(w, QtWidgets.QLabel) and "Genre chart data ends in 2018." in w.text() for w in widgets)
    _holder, widgets = _billboard([local, _wiki_weekly("Country", 6, 2024)], year=2024)
    assert not any(isinstance(w, QtWidgets.QLabel) and "Genre chart data ends" in w.text() for w in widgets)


def test_wikipedia_entries_show_without_imported_charts():
    _holder, widgets = _billboard([_wiki_weekly("Country", 6, 2024)], charts_imported=False)
    assert not any(isinstance(w, QtWidgets.QLabel) and "not imported" in w.text() for w in widgets)
    assert any(isinstance(w, QtWidgets.QCheckBox) and w.text() == "2024" for w in widgets)


def test_wikipedia_rows_show_the_charts_own_name_and_the_chosen_year():
    entry = _wiki_weekly("Pop", 5, 1983, approximate=True, label="US Billboard Adult Contemporary",
                         year_from=1982, year_to=1983)
    _holder, widgets = _billboard([entry])
    texts = [w.text() for w in widgets if isinstance(w, QtWidgets.QLabel)]
    assert "Adult Contemporary" in texts and "Pop Airplay" not in texts
    assert any(isinstance(w, QtWidgets.QCheckBox) and w.text() == "~1983" for w in widgets)
    mark = next(w for w in widgets if isinstance(w, QtWidgets.QLabel) and w.text() == "W")
    assert "Counted as: Pop Airplay" in mark.toolTip()
    assert "The table covers 1982–1983; 1983 is the song's US Hot 100 year." in mark.toolTip()
