"""Claude theme classification: the prompt, the request body, and reading the answer.

No network code here; themes.py sends the request through Picard's web service.
API: POST https://api.anthropic.com/v1/messages with structured output
(output_config.format, a JSON schema), so the answer is always valid JSON.
"""

from __future__ import annotations

import json
from typing import Any

from .comment import SUBSTANCE_LEVELS

HOST = "api.anthropic.com"
PATH = "/v1/messages"
API_VERSION = "2023-06-01"
MAX_TOKENS = 4000  # includes any thinking; the answer itself is a few hundred tokens
EFFORT = "low"
MAX_LYRICS_CHARS = 12000

SUBSTANCES = ("drugs", "alcohol")
FLAGS = ("sexual", "violence", "self_harm", "crime", "gambling")

SYSTEM_PROMPT = """\
You classify song lyrics for a DJ who needs to know which songs are suitable for \
family events, schools, and other audiences. You read the lyrics of one song and \
report which themes it contains. Judge what the lyrics actually say, including \
slang, euphemisms, and clear implications. Don't guess from the title or the \
artist's reputation, and don't flag a theme because of a single ambiguous word.

Substances, each rated "none", "passing", or "pervasive":
- drugs: illegal drugs or misuse of medication, including getting high, dealing, \
and drug slang (weed, coke, molly, lean, "rolling").
- alcohol: drinking alcohol, being drunk, bars and drinks named as alcohol \
(beer, whiskey, shots, champagne, "tipsy").
- "passing": a brief mention or a single reference, such as one line about having \
a drink at a party.
- "pervasive": a recurring or central theme, such as a chorus about getting drunk \
or a song about dealing drugs.
- "none": not mentioned. A word with an innocent meaning, such as "high" for a \
mood or "pot" for cooking, is not a mention.

Mature themes, each true or false:
- sexual: sexual activity or sexual innuendo, described or clearly implied. \
Romance, kissing, attraction, and love alone are not sexual.
- violence: harm to others, such as fighting, assault, shooting, murder, or war. \
Harm to oneself is self_harm, not violence.
- self_harm: harm to oneself, such as suicide, self-injury, or wanting to die.
- crime: illegal acts other than violence and drug use, such as theft, robbery, \
burglary, or fraud.
- gambling: betting, casinos, or card and dice games for money.
A song can have several themes. A murder-suicide is both violence and self_harm. \
Breakup songs, sadness, and heartbreak are not self_harm unless they describe \
wanting to die or hurting oneself. Figurative language ("you're killing me", \
"I'm dying to see you") is not violence or self_harm.

For each category, give a short evidence string: a brief quote or paraphrase of \
the lines that support the rating, under 15 words. Use an empty string when the \
rating is "none" or false.

Examples:
- "One more drink and I'll call you" once in a love song: alcohol passing.
- A chorus repeating "we're getting wasted tonight": alcohol pervasive.
- "Rolling up a blunt" in one verse: drugs passing.
- A verse about robbing a liquor store with a gun: violence true, crime true.
- "I don't want to live without you" as a love line: self_harm false.
"""


def _evidence() -> dict[str, Any]:
    return {"type": "string", "description": "Short quote or paraphrase, under 15 words; empty if none."}


def _schema() -> dict[str, Any]:
    props: dict[str, Any] = {}
    for name in SUBSTANCES:
        props[name] = {
            "type": "object",
            "properties": {"level": {"type": "string", "enum": list(SUBSTANCE_LEVELS)}, "evidence": _evidence()},
            "required": ["level", "evidence"],
            "additionalProperties": False,
        }
    for name in FLAGS:
        props[name] = {
            "type": "object",
            "properties": {"present": {"type": "boolean"}, "evidence": _evidence()},
            "required": ["present", "evidence"],
            "additionalProperties": False,
        }
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


SCHEMA = _schema()


def user_message(artist: str, title: str, lyrics: str) -> str:
    text = lyrics.strip()
    if len(text) > MAX_LYRICS_CHARS:
        text = text[:MAX_LYRICS_CHARS] + "\n[lyrics cut short]"
    return f"Title: {title}\nArtist: {artist}\n\n<lyrics>\n{text}\n</lyrics>"


def request_body(model: str, artist: str, title: str, lyrics: str) -> dict[str, Any]:
    # The system prompt is the same for every track, so it is marked for prompt caching.
    return {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": user_message(artist, title, lyrics)}],
        "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
    }


def test_body(model: str) -> dict[str, Any]:
    """The smallest useful request, for the options page's Test connection button."""
    return {"model": model, "max_tokens": 16, "messages": [{"role": "user", "content": "Reply with OK."}]}


def headers(api_key: str) -> dict[str, str]:
    return {"x-api-key": api_key, "anthropic-version": API_VERSION, "content-type": "application/json"}


class ClassificationError(Exception):
    pass


KEY_REJECTED = "the API key was not accepted"


def parse_response(document: Any) -> dict[str, Any]:
    """Turn a Messages API response into the cached result.

    Result: {"drugs": level, "alcohol": level, "sexual": bool, ..., "evidence": {category: text}}.
    Raises ClassificationError if the answer can't be used.
    """
    if not isinstance(document, dict):
        raise ClassificationError("unexpected response from Claude")
    stop = document.get("stop_reason")
    if stop == "refusal":
        raise ClassificationError("Claude declined to classify these lyrics")
    if stop == "max_tokens":
        raise ClassificationError("Claude's answer was cut short")
    texts = [b.get("text", "") for b in document.get("content") or [] if isinstance(b, dict) and b.get("type") == "text"]
    try:
        answer = json.loads("".join(texts))
    except ValueError:
        raise ClassificationError("Claude's answer was not valid JSON") from None
    if not isinstance(answer, dict):
        raise ClassificationError("Claude's answer was not a JSON object")

    result: dict[str, Any] = {}
    evidence: dict[str, str] = {}
    for name in SUBSTANCES:
        item = answer.get(name) or {}
        level = str(item.get("level", "")).strip().lower()  # enum case isn't guaranteed
        if level not in SUBSTANCE_LEVELS:
            raise ClassificationError(f"Claude gave no valid level for {name}")
        result[name] = level
        evidence[name] = str(item.get("evidence") or "").strip()
    for name in FLAGS:
        item = answer.get(name) or {}
        present = item.get("present")
        if not isinstance(present, bool):
            raise ClassificationError(f"Claude gave no answer for {name}")
        result[name] = present
        evidence[name] = str(item.get("evidence") or "").strip()
    result["evidence"] = evidence
    return result


def error_message(status: int, body: Any) -> str:
    """A readable reason from an error response."""
    message = ""
    data = body
    if isinstance(body, (bytes, bytearray)):
        try:
            data = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            data = None
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            message = str(err.get("message") or err.get("type") or "")
    if status == 401:
        return KEY_REJECTED + (f": {message}" if message else "")
    if status:
        return f"Claude returned HTTP {status}" + (f": {message}" if message else "")
    return message or "network error"


def is_retryable_wait(status: int) -> bool:
    """Rate limit (429) and overloaded (529): wait and try again, as often as needed."""
    return status in (429, 529)
