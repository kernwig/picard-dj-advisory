"""Where the plugin keeps its files.

The plugin folder is read-only to Picard, so everything the plugin writes goes
to a per-user data folder next to Picard's own data.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QStandardPaths, QUrl
from PyQt6.QtGui import QDesktopServices

DATA_FOLDER_NAME = "dj-advisory"


def data_dir() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    path = Path(base) / DATA_FOLDER_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_path() -> Path:
    return data_dir() / "cache.db"


def chart_db_path() -> Path:
    return data_dir() / "charts.db"


def default_data_dir(api) -> Path:
    """The plugin's bundled data files (default word lists, junk patterns)."""
    return Path(api.plugin_dir) / "data"


def open_path(path: Path) -> bool:
    """Open a folder in Explorer or Finder, or a file in its default app."""
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
