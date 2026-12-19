"""Helpers for reading MediaWiki Action API responses and wikitext."""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from urllib.parse import urlencode

API_URL = "https://en.wikipedia.org/w/api.php"


@dataclass(frozen=True)
class Template:
    name: str
    positional: tuple[str, ...]
    named: dict[str, str]


@dataclass(frozen=True)
class Section:
    level: int
    title: str
    text: str


def api_query_url(params: dict[str, object] | list[tuple[str, object]]) -> str:
    """Build an Action API URL with JSON, formatversion 2 and maxlag etiquette."""
    values = dict(params)
    values.setdefault("format", "json")
    values.setdefault("formatversion", 2)
    values.setdefault("maxlag", 5)
    return API_URL + "?" + urlencode(values)


def pages_from_response(response: str | dict) -> dict[str, str | None]:
    """Return page title to wikitext, preserving missing and redirected titles."""
    data = json.loads(response) if isinstance(response, str) else response
    query = data.get("query", {})
    redirects = {item.get("from"): item.get("to") for item in query.get("redirects", [])}
    normalized = {item.get("from"): item.get("to") for item in query.get("normalized", [])}
    aliases = {**normalized, **redirects}
    pages = query.get("pages", [])
    if isinstance(pages, dict):
        pages = list(pages.values())
    result: dict[str, str | None] = {}
    for page in pages:
        title = page.get("title", "")
        if not title:
            continue
        content = None
        revisions = page.get("revisions") or []
        if revisions:
            revision = revisions[0]
            content = revision.get("slots", {}).get("main", {}).get("content")
            if content is None:
                content = revision.get("*") or revision.get("content")
        result[title] = None if page.get("missing") else content
    for source, target in aliases.items():
        if target in result:
            result[source] = result[target]
    return result


def sections(text: str) -> list[Section]:
    """Split wikitext into heading sections; each section ends at its sibling/parent."""
    lines = text.splitlines(keepends=True)
    headings: list[tuple[int, int, str]] = []
    for index, line in enumerate(lines):
        match = re.match(r"^(={2,6})\s*(.*?)\s*\1\s*$", line.rstrip("\r\n"))
        if match:
            headings.append((index, len(match.group(1)), match.group(2).strip()))
    result: list[Section] = []
    for position, (start, level, title) in enumerate(headings):
        end = len(lines)
        for next_start, next_level, _ in headings[position + 1 :]:
            if next_level <= level:
                end = next_start
                break
        result.append(Section(level, title, "".join(lines[start + 1 : end])))
    return result


def _split_top_level(text: str, delimiter: str, *, maxsplit: int = -1) -> list[str]:
    parts: list[str] = []
    start = 0
    braces = brackets = 0
    index = 0
    splits = 0
    while index < len(text):
        if text.startswith("{{", index):
            braces += 1
            index += 2
            continue
        if text.startswith("}}", index) and braces:
            braces -= 1
            index += 2
            continue
        if text.startswith("[[", index):
            brackets += 1
            index += 2
            continue
        if text.startswith("]]", index) and brackets:
            brackets -= 1
            index += 2
            continue
        if not braces and not brackets and text.startswith(delimiter, index) and (maxsplit < 0 or splits < maxsplit):
            parts.append(text[start:index])
            index += len(delimiter)
            start = index
            splits += 1
            continue
        index += 1
    parts.append(text[start:])
    return parts


def _template_spans(text: str):
    stack: list[int] = []
    index = 0
    while index < len(text) - 1:
        if text.startswith("{{", index):
            stack.append(index)
            index += 2
        elif text.startswith("}}", index) and stack:
            start = stack.pop()
            end = index + 2
            yield start, end, text[start + 2 : index]
            index = end
        else:
            index += 1


def templates(text: str, name: str | None = None) -> list[Template]:
    """Read balanced templates, retaining their top-level positional/named args."""
    wanted = name.casefold().replace("_", " ").strip() if name else None
    found: list[Template] = []
    for _, _, body in _template_spans(text):
        parts = _split_top_level(body, "|")
        template_name = parts[0].strip().replace("_", " ")
        positional: list[str] = []
        named: dict[str, str] = {}
        for part in parts[1:]:
            key_value = _split_top_level(part, "=", maxsplit=1)
            if len(key_value) == 2:
                key = key_value[0].strip().casefold()
                if key:
                    named[key] = key_value[1].strip()
                    continue
            positional.append(part.strip())
        normalized = re.sub(r"\s+", " ", template_name).casefold()
        if wanted is None or normalized == wanted:
            found.append(Template(template_name, tuple(positional), named))
    return found


def _split_cells(text: str, delimiter: str) -> list[str]:
    return [cell.strip() for cell in _split_top_level(text, delimiter)]


def _strip_cell_attributes(cell: str) -> str:
    match = re.match(
        r"^\s*(?:(?:[\w-]+)\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s|]+)\s*)+\|\s*(.*)$",
        cell,
        re.S,
    )
    return match.group(1).strip() if match else cell.strip()


def tables(text: str) -> list[list[list[str]]]:
    """Parse basic MediaWiki tables into tables of rows of raw cell wikitext."""
    result: list[list[list[str]]] = []
    current: list[list[str]] | None = None
    row: list[str] | None = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("{|"):
            if current is not None:
                if row:
                    current.append(row)
                result.append(current)
            current, row = [], None
            continue
        if current is None:
            continue
        if stripped.startswith("|}"):
            if row:
                current.append(row)
            result.append(current)
            current, row = None, None
            continue
        if stripped.startswith("|-"):
            if row:
                current.append(row)
            row = None
            continue
        if stripped.startswith(("|+", "!+")):
            continue
        if stripped.startswith(("|", "!")):
            marker = stripped[0]
            content = stripped[1:]
            delimiter = "||" if marker == "|" else "!!"
            cells = [_strip_cell_attributes(cell) for cell in _split_cells(content, delimiter)]
            if row is None:
                row = []
            row.extend(cells)
        elif stripped.startswith("{{"):
            if row:
                current.append(row)
            row = [stripped]
        elif row and stripped and not stripped.startswith(("{|", "|}")):
            row[-1] += "\n" + line
    if current is not None:
        if row:
            current.append(row)
        result.append(current)
    return result


LIST_TEMPLATES = frozenset({
    "hlist", "flatlist", "flat list", "plainlist", "plain list", "ubl", "ubil", "unbulleted list",
    "bulleted list", "blist", "nowrap", "hlist-comma", "ublist",
})


def unwrap_lists(text: str, joiner: str = "\n") -> str:
    """Replace list templates such as {{hlist|A|B}} or {{flatlist|* A * B}} with their items."""
    for _ in range(50):
        for start, end, body in _template_spans(text):
            parts = _split_top_level(body, "|")
            name = re.sub(r"\s+", " ", parts[0].replace("_", " ")).strip().casefold()
            if name not in LIST_TEMPLATES:
                continue
            items = [part.strip() for part in parts[1:] if not re.match(r"^\s*[\w-]+\s*=", part)]
            text = text[:start] + joiner.join(items) + text[end:]
            break
        else:
            return text
    return text


def strip_refs(text: str) -> str:
    """Remove comments and <ref> footnotes."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<ref\b[^>]*/\s*>", "", text, flags=re.I)
    return re.sub(r"<ref\b[^>]*>.*?</ref\s*>", "", text, flags=re.I | re.S)


def strip_templates(text: str) -> str:
    """Remove every template, nested ones included, innermost first."""
    previous = None
    while previous != text:
        previous = text
        text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    return text


def plain(text: str) -> str:
    """Reduce wikitext to visible cell/infobox text, dropping unknown templates."""
    text = strip_refs(text)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = strip_templates(text)

    def link_text(match):
        parts = _split_top_level(match.group(1), "|")
        shown = parts[-1] if len(parts) > 1 else parts[0]
        return shown.split("#", 1)[0]

    text = re.sub(r"\[\[(.*?)\]\]", link_text, text, flags=re.S)
    text = re.sub(r"\[(?:https?:)?//[^\s\]]+\s+([^\]]+)\]", r"\1", text)
    text = text.replace("'''", "").replace("''", "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()