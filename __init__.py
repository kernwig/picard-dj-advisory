"""DJ Advisory: Picard plugin entry point.

Registers the DJ Advisory context menu on files, tracks, albums, and clusters,
the Tools menu, and the options page. See docs/plan.md for the milestones.
"""

from __future__ import annotations

from PyQt6 import QtWidgets

from picard.plugin3.api import BaseAction, PluginApi

from . import paths, settings
from .analyzer import Analyzer, files_of
from .core.analysis import OV_INSTRUMENTAL
from .options_page import DJAdvisoryOptionsPage

MENU = ("DJ Advisory",)

_analyzer: Analyzer | None = None


def analyzer(api: PluginApi) -> Analyzer:
    global _analyzer
    if _analyzer is None:
        _analyzer = Analyzer(api)
    return _analyzer


def _on_file_added(api: PluginApi, track, file) -> None:
    try:
        if api.plugin_config[settings.AUTO_ANALYZE]:
            analyzer(api).submit([file], automatic=True)
    except Exception:
        api.logger.exception("DJ Advisory: could not queue matched file for analysis")


def _selected_files(action: BaseAction, objs) -> list:
    files = files_of(objs)
    if not files:
        action.api.logger.info("DJ Advisory: no files in the selection")
    return files


class Analyze(BaseAction):
    TITLE = "Analyze"
    MENU = MENU

    def callback(self, objs):
        analyzer(self.api).submit(_selected_files(self, objs))


class Reanalyze(BaseAction):
    TITLE = "Re-analyze"
    MENU = MENU

    def callback(self, objs):
        analyzer(self.api).submit(_selected_files(self, objs), refetch=True)


class Review(BaseAction):
    TITLE = "Review..."
    MENU = MENU

    def callback(self, objs):
        files = _selected_files(self, objs)
        parent = self.api.tagger.window
        if not files:
            QtWidgets.QMessageBox.information(
                parent, "DJ Advisory", "Select files, tracks with files, albums, or clusters to review."
            )
            return
        from .ui.review_dialog import ReviewDialog

        ReviewDialog(analyzer(self.api), files, parent).exec()


class MarkInstrumental(BaseAction):
    TITLE = "Mark as Instrumental"
    MENU = MENU

    def callback(self, objs):
        a = analyzer(self.api)
        files = _selected_files(self, objs)
        for file in files:
            a.cache.set_override(a.track_id(file), OV_INSTRUMENTAL, True)
        a.submit(files)


class OpenDataFolder(BaseAction):
    TITLE = "Open Data Folder"
    MENU = MENU

    def callback(self, objs):
        folder = paths.data_dir()
        if not paths.open_path(folder):
            self.api.logger.warning("Could not open the data folder: %s", folder)


class ImportBillboardData(BaseAction):
    TITLE = "Import Billboard Data…"
    MENU = MENU

    def callback(self, objs):
        from .billboard import start_import

        start_import(
            self.api,
            self.api.tagger.window,
            lambda: analyzer(self.api).close_charts(),
        )


ITEM_ACTIONS = (Analyze, Reanalyze, Review, MarkInstrumental)


def enable(api: PluginApi) -> None:
    settings.register(api)
    api.register_options_page(DJAdvisoryOptionsPage)
    api.register_file_post_addition_to_track_processor(_on_file_added)
    for action in ITEM_ACTIONS:
        api.register_file_action(action)
        api.register_track_action(action)
        api.register_album_action(action)
        api.register_cluster_action(action)
    api.register_tools_menu_action(ImportBillboardData)
    api.register_tools_menu_action(OpenDataFolder)
    api.logger.info("DJ Advisory enabled")


def disable() -> None:
    # Must not raise: Picard removes the plugin's menu items only after this returns,
    # so an error here leaves duplicates behind on the next enable.
    global _analyzer
    analyzer_, _analyzer = _analyzer, None
    if analyzer_ is not None:
        try:
            analyzer_.close()
        except Exception:
            analyzer_.api.logger.error("DJ Advisory: error closing on disable", exc_info=True)
