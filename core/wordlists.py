"""Default word lists ship with the plugin; an edited copy in the data folder overrides them.

The default is used, and updated with the plugin, until the user edits a list.
Editing first copies the default to the data folder; from then on that copy is
used. Restoring the default deletes the copy.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from .language import parse_word_list

LISTS = {
    "cursing": "cursing_words.txt",
    "profanity": "profanity_words.txt",
}


class WordLists:
    def __init__(self, default_dir: Path, user_dir: Path):
        self.default_dir = Path(default_dir)
        self.user_dir = Path(user_dir)

    def default_path(self, name: str) -> Path:
        return self.default_dir / LISTS[name]

    def user_path(self, name: str) -> Path:
        return self.user_dir / LISTS[name]

    def has_user_copy(self, name: str) -> bool:
        return self.user_path(name).is_file()

    def active_path(self, name: str) -> Path:
        return self.user_path(name) if self.has_user_copy(name) else self.default_path(name)

    def make_user_copy(self, name: str) -> Path:
        """Copy the default list to the data folder, unless a copy already exists."""
        target = self.user_path(name)
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.default_path(name), target)
        return target

    def restore_default(self, name: str) -> None:
        self.user_path(name).unlink(missing_ok=True)

    def load(self, name: str) -> list[str]:
        return parse_word_list(self.active_path(name).read_text(encoding="utf-8").splitlines())
