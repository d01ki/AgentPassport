"""Conservative source lines for Codex MCP tables in already-validated TOML."""

import re

_HEADER = re.compile(
    r"""\s*\[\s*mcp_servers\s*\.\s*(?:"([^"\\]*)"|'([^']*)'|([A-Za-z0-9_-]+))\s*\]\s*(?:\#.*)?""")
_TABLE = re.compile(r"\s*\[")
_FIELD = re.compile(r"\s*(enabled_tools|disabled_tools)\s*=\s*\[(.*)")
_ITEM = r"""(?:"[a-zA-Z0-9_.:-]*"|'[a-zA-Z0-9_.:-]*')"""
_SINGLE_LINE = re.compile(rf"\s*((?:{_ITEM}\s*,\s*)*(?:{_ITEM}\s*,?\s*)?)\]\s*(?:#.*)?")
# Strings and comments, removed before counting brackets of multi-line values.
_INERT = re.compile(r""""(?:\\.|[^"\\])*"|'[^']*'|\#.*""")


def toml_locations(text: str) -> dict[str, int]:
    """Map JSON-pointer-style locations to lines when the layout is unambiguous.

    The text must already have been parsed by ``tomllib``. Locations that cannot
    be tied to exactly one line are omitted rather than guessed.
    """
    if '"""' in text or "'''" in text:
        return {}  # Multi-line strings can contain lines that look like tables.
    locations: dict[str, int] = {}
    ambiguous: set[str] = set()

    def add(pointer: str, line: int) -> None:
        if pointer in locations:
            ambiguous.add(pointer)
        locations[pointer] = line

    server = None
    depth = 0  # Open brackets of a multi-line array value
    # TOML ends lines only with LF or CRLF; str.splitlines would also split on
    # characters such as U+2028 inside strings and shift the numbering.
    for number, line in enumerate(text.split("\n"), start=1):
        inside_value = depth > 0
        bare = _INERT.sub("", line)
        depth = max(0, depth + bare.count("[") - bare.count("]"))
        if inside_value:
            continue  # Continuation lines such as `  ["x"],` are not tables.
        header = _HEADER.fullmatch(line)
        if header:
            server = next(group for group in header.groups() if group is not None)
            add(f"/mcp_servers/{server}", number)
            continue
        if _TABLE.match(line):
            server = None
            continue
        field = _FIELD.fullmatch(line) if server is not None else None
        if field:
            pointer = f"/mcp_servers/{server}/{field.group(1)}"
            add(pointer, number)
            items = _SINGLE_LINE.fullmatch(field.group(2))
            if items:
                for index in range(len(re.findall(_ITEM, items.group(1)))):
                    add(f"{pointer}/{index}", number)
    return {key: value for key, value in locations.items() if key not in ambiguous}
