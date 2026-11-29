"""Strict JSON loading with optional VS Code comments and evidence locations."""

import json
import re
from bisect import bisect_right

# Unterminated strings and block comments match to the end of the input, so
# hostile files are tokenized in linear time instead of rescanning per quote.
_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"?|//[^\r\n]*|/\*[\s\S]*?(?:\*/|\Z)|[{}\[\]:,]|[^\s"{}\[\]:,/]+|[\s\S]')


def _unique_object(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _invalid_constant(_: str) -> None:
    raise ValueError


def _blank(text: str) -> str:
    return re.sub(r"[^\r\n]", " ", text)


def _jsonc(text: str) -> str:
    """Mask comments and trailing commas while preserving source offsets."""
    parts = []
    significant = []
    for match in _TOKEN.finditer(text):
        token = match.group()
        if token.startswith(("//", "/*")):
            if token.startswith("/*") and (len(token) < 4 or not token.endswith("*/")):
                raise ValueError  # Unterminated block comment
            parts.append(_blank(token))
            continue
        if not token.isspace():
            if (token in ("}", "]") and len(significant) >= 2
                    and parts[significant[-1]] == ","
                    and parts[significant[-2]] not in ("{", "[", ",", ":")):
                parts[significant[-1]] = " "
            significant.append(len(parts))
        parts.append(token)
    return "".join(parts)


def load_document(text: str, *, comments: bool = False) -> tuple[dict, dict[str, int]]:
    """Decode a JSON object and index source lines by JSON pointer."""
    if comments:
        text = _jsonc(text)
    data = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    if not isinstance(data, dict):
        raise ValueError

    tokens = (match for match in _TOKEN.finditer(text) if not match.group().isspace())
    line_breaks = [match.end() for match in re.finditer(r"\r\n|\r|\n", text)]
    locations = {}

    def read(pointer: str, token: re.Match, anchor: int) -> None:
        locations[pointer] = bisect_right(line_breaks, anchor) + 1
        if token.group() == "{":
            key = next(tokens)
            while key.group() != "}":
                name = json.loads(key.group()).replace("~", "~0").replace("/", "~1")
                next(tokens)  # Colon
                read(f"{pointer}/{name}", next(tokens), key.start())
                separator = next(tokens)
                key = next(tokens) if separator.group() == "," else separator
        elif token.group() == "[":
            item = next(tokens)
            index = 0
            while item.group() != "]":
                read(f"{pointer}/{index}", item, item.start())
                separator = next(tokens)
                item = next(tokens) if separator.group() == "," else separator
                index += 1

    read("", next(tokens), 0)
    return data, locations
