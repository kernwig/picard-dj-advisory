import json

import pytest

from core import analysis as an
from core import themes
from core.cache import Lyrics
from core.language import Detector


def _answer(**over):
    answer = {
        "drugs": {"level": "none", "evidence": ""},
        "alcohol": {"level": "Passing", "evidence": "one more drink"},
        "sexual": {"present": False, "evidence": ""},
        "violence": {"present": True, "evidence": "shot a man"},
        "self_harm": {"present": False, "evidence": ""},
        "crime": {"present": False, "evidence": ""},
        "gambling": {"present": False, "evidence": ""},
    }
    answer.update(over)
    return answer


def _response(answer, stop="end_turn"):
    return {
        "content": [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": json.dumps(answer)}],
        "stop_reason": stop,
    }


def test_request_body_shape():
    body = themes.request_body("claude-haiku-5-5", "Artist", "Song", "la la")
    assert body["model"] == "claude-haiku-5-5"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["effort"] == "low"
    assert "temperature" not in body  # Haiku 5.5: omit sampling parameters
    assert "<lyrics>\nla la\n</lyrics>" in body["messages"][0]["content"]
    schema = body["output_config"]["format"]["schema"]
    assert schema["required"] == ["drugs", "alcohol", "sexual", "violence", "self_harm", "crime", "gambling"]
    assert schema["additionalProperties"] is False


def test_system_prompt_is_long_enough_to_cache():
    # Haiku 5.5 caches prompts of 512 tokens or more; a token is roughly 4 characters.
    assert len(themes.SYSTEM_PROMPT) / 4 > 600


def test_long_lyrics_are_cut():
    message = themes.user_message("A", "T", "x" * (themes.MAX_LYRICS_CHARS + 500))
    assert "[lyrics cut short]" in message
    assert len(message) < themes.MAX_LYRICS_CHARS + 100


def test_parse_response():
    result = themes.parse_response(_response(_answer()))
    assert result["alcohol"] == "passing"  # enum case is normalized
    assert result["violence"] is True and result["sexual"] is False
    assert result["evidence"]["violence"] == "shot a man"


@pytest.mark.parametrize(
    "doc, message",
    [
        (_response(_answer(), stop="refusal"), "declined"),
        (_response(_answer(), stop="max_tokens"), "cut short"),
        ({"content": [{"type": "text", "text": "not json"}]}, "not valid JSON"),
        (_response(_answer(drugs={"level": "lots", "evidence": ""})), "drugs"),
        (_response(_answer(crime={"evidence": ""})), "crime"),
        (b"bytes", "unexpected"),
    ],
)
def test_parse_response_errors(doc, message):
    with pytest.raises(themes.ClassificationError, match=message):
        themes.parse_response(doc)


def test_error_message():
    body = json.dumps({"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})
    assert themes.error_message(401, body.encode()) == "the API key was not accepted: invalid x-api-key"
    assert themes.error_message(500, b"<html>") == "Claude returned HTTP 500"
    assert themes.error_message(0, b"") == "network error"
    assert themes.is_retryable_wait(429) and themes.is_retryable_wait(529) and not themes.is_retryable_wait(500)


def test_evaluate_uses_classification_and_evidence():
    result = themes.parse_response(_response(_answer()))
    ev = an.evaluate(
        an.TrackInfo(artist="A", title="T"),
        lyrics=Lyrics("found", "words", "lrclib"),
        overrides={},
        charts=None,
        detector=Detector([], []),
        themes=result,
    )
    assert ev.code == "?-aV"
    assert ev.status == an.COMPLETE
    assert ev.evidence == {"alcohol": "one more drink", "violence": "shot a man"}
    assert ev.comment == "?-aV alcohol Violence"


def test_evaluate_marks_failed_theme_check():
    ev = an.evaluate(
        an.TrackInfo(artist="A", title="T"),
        lyrics=Lyrics("found", "words", "lrclib"),
        overrides={},
        charts=None,
        detector=Detector([], []),
        themes_error="Claude returned HTTP 500",
    )
    assert ev.status == an.INCOMPLETE
    assert ev.code == "?-??" and ev.comment.endswith("Unchecked")
    assert "theme check failed" in ev.problem
