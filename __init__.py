"""DJ Advisory: Picard plugin entry point.

Milestone 3 skeleton: settings, the options page, and the Tools menu. The
analysis actions arrive in later milestones (see docs/plan.md).
"""

from __future__ import annotations

from picard.plugin3.api import BaseAction, PluginApi

from . import paths, settings
from .options_page import DJAdvisoryOptionsPage

MENU = ("DJ Advisory",)


class OpenDataFolder(BaseAction):
    TITLE = "Open Data Folder"
    MENU = MENU

    def callback(self, objs):
        folder = paths.data_dir()
        if not paths.open_path(folder):
            self.api.logger.warning("Could not open the data folder: %s", folder)


def enable(api: PluginApi) -> None:
    settings.register(api)
    api.register_options_page(DJAdvisoryOptionsPage)
    api.register_tools_menu_action(OpenDataFolder)
    api.logger.info("DJ Advisory enabled")
