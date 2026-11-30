from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"

from core.language import CLEAN, CURSING, PROFANITY, Detector, mask, masked_words, parse_word_list


def detector():
    cursing = parse_word_list((DATA / "cursing_words.txt").read_text(encoding="utf-8").splitlines())
    profanity = parse_word_list((DATA / "profanity_words.txt").read_text(encoding="utf-8").splitlines())
    return Detector(cursing, profanity)


def test_parse_word_list_skips_comments_and_duplicates():
    assert parse_word_list(["# header", "", "Hell", "hell  # again", "damn"]) == ["hell", "damn"]


def test_default_lists_load():
    d = detector()
    assert d.detect("what the hell").level == CURSING
    assert d.detect("oh shit").level == PROFANITY


def test_clean_and_whole_words_only():
    d = detector()
    r = d.detect("Hello, the class sat on the dam by the Shitake? No: shiitake.")
    assert r.level == CLEAN
    assert r.profanity == [] and r.cursing == []


def test_order_of_first_appearance_and_counts():
    d = detector()
    r = d.detect("Damn, damn, DAMN. Hell no. Shit!")
    assert r.cursing == ["damn", "hell"]
    assert r.profanity == ["shit"]
    assert r.counts == {"damn": 3, "hell": 1, "shit": 1}
    assert r.level == PROFANITY


def test_apostrophes_and_inflections():
    d = detector()
    assert d.detect("hell's bells").cursing == ["hell"]
    assert d.detect("fuckin' around").profanity == ["fuckin"]


def test_longest_word_wins():
    d = detector()
    assert d.detect("motherfucker").profanity == ["motherfucker"]


def test_word_on_both_lists_is_profanity():
    d = Detector(cursing=["ass", "damn"], profanity=["ass"])
    r = d.detect("ass and damn")
    assert r.profanity == ["ass"]
    assert r.cursing == ["damn"]


def test_empty_lists_or_lyrics():
    assert Detector([], []).detect("anything").level == CLEAN
    assert detector().detect("").level == CLEAN


def test_mask():
    assert mask("hell") == "H**"
    assert mask("fucking") == "F**"


def test_masked_words_profanity_first_and_merged_letters():
    assert masked_words(["fuck", "shit", "slut"], ["hell", "damn"]) == ["F**", "S**", "H**", "D**"]
    # "dick" (profanity) and "damn" (cursing) share D: listed once, under profanity.
    assert masked_words(["dick"], ["hell", "damn"]) == ["D**", "H**"]


def test_spans_for_highlighting():
    from core.language import CURSING, PROFANITY, Detector

    d = Detector(cursing=["hell"], profanity=["fuck"])
    text = "Hell no, fuck that"
    assert d.spans(text) == [(0, 4, CURSING), (9, 13, PROFANITY)]
    assert Detector([], []).spans(text) == []
