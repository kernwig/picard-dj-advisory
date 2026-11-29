from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"

from core.wordlists import WordLists


def test_default_until_edited_then_user_copy(tmp_path):
    lists = WordLists(DATA, tmp_path / "user")
    assert not lists.has_user_copy("cursing")
    assert lists.active_path("cursing") == DATA / "cursing_words.txt"
    assert "hell" in lists.load("cursing")

    copy = lists.make_user_copy("cursing")
    assert copy == tmp_path / "user" / "cursing_words.txt"
    assert lists.active_path("cursing") == copy
    copy.write_text("heck\n", encoding="utf-8")
    assert lists.load("cursing") == ["heck"]

    # A second edit keeps the user's copy.
    lists.make_user_copy("cursing")
    assert lists.load("cursing") == ["heck"]

    lists.restore_default("cursing")
    assert lists.active_path("cursing") == DATA / "cursing_words.txt"
    lists.restore_default("cursing")  # no copy: no error


def test_lists_are_independent(tmp_path):
    lists = WordLists(DATA, tmp_path)
    lists.make_user_copy("profanity")
    assert lists.has_user_copy("profanity")
    assert not lists.has_user_copy("cursing")
