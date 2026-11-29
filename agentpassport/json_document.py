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


# RFC 6901 array index: ASCII digits without leading zeros. str.isdigit would
# also accept "01" and Unicode digits such as "²" that int() rejects.
_INDEX = re.compile(r"0|[1-9][0-9]*")


def _resolves(data: object, pointer: str) -> bool:
    """Return whether a JSON pointer names a value in the decoded data."""
    for part in pointer.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(data, dict) and part in data:
            data = data[part]
        elif isinstance(data, list) and _INDEX.fullmatch(part) and int(part) < len(data):
            data = data[int(part)]
        else:
            return False
    return True


def load_document(text: str, *, comments: bool = False, allow_duplicates: bool = False,
                  ) -> tuple[dict, dict[str, int], list[int]]:
    """Decode a JSON object and index source lines by JSON pointer.

    Returns the data, the line of each JSON pointer, and the lines of duplicate
    object members. Duplicates raise ValueError unless ``allow_duplicates`` is
    set; then the later member wins, as in VS Code's jsonc-parser.
    """
    if comments:
        text = _jsonc(text)
    data = json.loads(text, object_pairs_hook=None if allow_duplicates else _unique_object,
                      parse_constant=_invalid_constant)
    if not isinstance(data, dict):
        raise ValueError

    # Iterative walk over the already-validated token stream: nesting accepted
    # by the C decoder can exceed Python's recursion limit.
    line_breaks = [match.end() for match in re.finditer(r"\r\n|\r|\n", text)]
    locations: dict[str, int] = {}
    duplicates: list[int] = []
    stack: list[list] = []  # [pointer, is_object, next array index, member names]
    key: tuple[str, int] | None = None  # Pending object member name and offset
    for match in _TOKEN.finditer(text):
        token = match.group()
        if token.isspace() or token in (",", ":"):
            continue
        if token in ("}", "]"):
            stack.pop()
            continue
        if stack and stack[-1][1] and key is None:
            name = json.loads(token).replace("~", "~0").replace("/", "~1")
            key = (name, match.start())
            continue
        if not stack:
            pointer, anchor = "", 0
        elif stack[-1][1]:
            pointer, anchor = f"{stack[-1][0]}/{key[0]}", key[1]
            if key[0] in stack[-1][3]:
                duplicates.append(bisect_right(line_breaks, anchor) + 1)
            stack[-1][3].add(key[0])
            key = None
        else:
            pointer, anchor = f"{stack[-1][0]}/{stack[-1][2]}", match.start()
            stack[-1][2] += 1
        locations[pointer] = bisect_right(line_breaks, anchor) + 1
        if token in ("{", "["):
            stack.append([pointer, token == "{", 0, set()])
    if duplicates:
        # A later duplicate replaces the earlier value, so drop lines of
        # descendants that only the discarded value had.
        locations = {pointer: line for pointer, line in locations.items() if _resolves(data, pointer)}
    return data, locations, duplicates
