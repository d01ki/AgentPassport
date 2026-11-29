"""Inspect selected files without importing or running project code."""

import ast
import os
import re
import stat
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

from .json_document import load_document
from .toml_document import toml_locations

MAX_BYTES = 512 * 1024
MAX_FILES = 5_000
EXCLUDED = {".git", ".hg", ".svn", ".venv", "venv", "node_modules",
            "__pycache__", "secrets", "vendor", "dist", "build"}
CONFIGS = {
    ".mcp.json": "mcpServers",
    "mcp.json": "mcpServers",
    ".vscode/mcp.json": "servers",
    ".codex/config.toml": "mcp_servers",
}
SETTINGS = {".claude/settings.json", ".claude/settings.local.json"}
AGENT_SYMBOLS = {
    "agents.Agent", "langgraph.prebuilt.create_react_agent",
    "langchain.agents.create_agent", "crewai.Agent",
    "autogen_agentchat.agents.AssistantAgent",
    "pydantic_ai.Agent",
}
MCP_SYMBOLS = {"mcp.server.fastmcp.FastMCP", "fastmcp.FastMCP"}
IDENTIFIER = re.compile(r"[a-zA-Z0-9_.:-]{1,120}")


@dataclass(frozen=True)
class Finding:
    kind: str
    name: str
    observation: str
    path: str
    location: str


@dataclass
class Scan:
    findings: list[Finding] = field(default_factory=list)
    diagnostics: list[tuple[str, str]] = field(default_factory=list)


def _read(path: Path) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise OverflowError
    return data.decode("utf-8-sig")


def _settings(data: dict, path: str, result: Scan) -> None:
    permissions = data.get("permissions", {})
    if not isinstance(permissions, dict):
        raise ValueError
    for key, label in (("allow", "許可"), ("ask", "確認"), ("deny", "拒否")):
        rules = permissions.get(key, [])
        if not isinstance(rules, list):
            result.diagnostics.append((path, f"/permissions/{key} の形式が非対応"))
            continue
        for index, rule in enumerate(rules):
            if isinstance(rule, str) and re.fullmatch(r"mcp__[a-zA-Z0-9_-]{1,110}", rule):
                result.findings.append(Finding("ツール設定", rule, f"Claude Code の{label}宣言",
                                               path, f"/permissions/{key}/{index}"))


def _mcp(data: dict, path: str, result: Scan) -> None:
    is_toml = path.endswith(".toml")
    key = CONFIGS[path]
    servers = data.get(key, {})
    if not isinstance(servers, dict):
        raise ValueError
    for name, declaration in sorted(servers.items()):
        if not isinstance(declaration, dict) or not IDENTIFIER.fullmatch(name):
            result.diagnostics.append((path, "形式または識別子が非対応のサーバー宣言を省略"))
            continue
        pointer = f"/{key}/{name}"
        has_command = bool(declaration.get("command")) and isinstance(declaration["command"], str)
        has_url = bool(declaration.get("url")) and isinstance(declaration["url"], str)
        if has_command and has_url:
            transport = "コマンドとURLの両方が宣言"
        elif has_command:
            transport = "ローカルコマンド"
        elif has_url:
            transport = "URL接続"
        else:
            transport = "接続方式不明"
        if is_toml and declaration.get("enabled") is False:
            transport += "・無効化を宣言"
        result.findings.append(Finding("MCP 設定", name, transport, path, pointer))
        if not is_toml:
            continue
        for field_name, label in (("enabled_tools", "クライアントのツール許可一覧"),
                                  ("disabled_tools", "クライアントのツール除外一覧")):
            if field_name not in declaration:
                continue
            items = declaration[field_name]
            location = f"{pointer}/{field_name}"
            if not isinstance(items, list):
                result.diagnostics.append((path, f"{location} の形式が非対応"))
                continue
            if not items:
                result.findings.append(Finding("ツール設定", name, label + "（空）", path, location))
            for index, item in enumerate(items):
                if isinstance(item, str) and IDENTIFIER.fullmatch(item):
                    result.findings.append(Finding("ツール設定", f"{name} / {item}", label,
                                                   path, f"{location}/{index}"))
                else:
                    result.diagnostics.append((path, f"{location}/{index} の識別子を省略"))


def _configuration(text: str, path: str, result: Scan) -> None:
    if path.endswith(".toml"):
        data, locations, duplicates = tomllib.loads(text), toml_locations(text), []
    else:
        vscode = path == ".vscode/mcp.json"
        data, locations, duplicates = load_document(text, comments=vscode, allow_duplicates=vscode)
    # Duplicate notes list lines only: member names may be sensitive.
    unique = list(dict.fromkeys(duplicates))
    lines = "、".join(f"{line} 行" for line in unique[:10]) + (" ほか" if len(unique) > 10 else "")
    start = len(result.findings)
    try:
        if path in SETTINGS:
            _settings(data, path, result)
        else:
            _mcp(data, path, result)
    except ValueError:
        if unique:  # Explain that a later duplicate may have hidden a valid value.
            result.diagnostics.append((path, f"重複キー（{lines}）あり。後の値の採用が原因の可能性"))
        raise
    if unique:
        result.diagnostics.append((path, f"重複キー（{lines}）。VS Code と同じく後の値を採用"))
    for index in range(start, len(result.findings)):
        finding = result.findings[index]
        line = locations.get(finding.location)
        if line is not None:  # Omit rather than guess an unmapped line.
            result.findings[index] = replace(finding, location=f"{line} 行 · {finding.location}")


def _symbol(expr: ast.expr, imports: dict[str, str]) -> str:
    if isinstance(expr, ast.Name):
        return imports.get(expr.id, "")
    if isinstance(expr, ast.Attribute):
        base = _symbol(expr.value, imports)
        if base:
            return f"{base}.{expr.attr}"
    return ""


def _python(text: str, path: str, result: Scan) -> None:
    tree = ast.parse(text)
    # Module-level imports and assignments, in lexical order. Local aliases
    # and runtime rebinding are beyond the scope of these heuristics.
    imports: dict[str, str] = {}
    mcp_instances: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.Expr)):
            # Resolve only a direct module-level call. Nested lexical scopes
            # can shadow framework imports.
            value = node.value
            symbol = _symbol(value.func, imports) if isinstance(value, ast.Call) else ""
            if symbol in AGENT_SYMBOLS:
                result.findings.append(Finding("エージェント候補", symbol, "Python の生成呼び出し",
                                               path, f"{value.lineno} 行"))

        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                imports[local] = alias.name if alias.asname else local
                mcp_instances.discard(local)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for alias in node.names:
                local = alias.asname or alias.name
                imports[local] = f"{node.module}.{alias.name}"
                mcp_instances.discard(local)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            constructor = (isinstance(node.value, ast.Call)
                           and _symbol(node.value.func, imports) in MCP_SYMBOLS)
            for target in targets:
                if isinstance(target, ast.Name):
                    imports.pop(target.id, None)
                    mcp_instances.discard(target.id)
                    if constructor:
                        mcp_instances.add(target.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for decorator in node.decorator_list:
                attr = decorator.func if isinstance(decorator, ast.Call) else decorator
                if (isinstance(attr, ast.Attribute) and attr.attr == "tool"
                        and isinstance(attr.value, ast.Name) and attr.value.id in mcp_instances):
                    name = node.name
                    if isinstance(decorator, ast.Call):
                        explicit = next((arg.value for arg in decorator.keywords if arg.arg == "name"),
                                        decorator.args[0] if decorator.args else None)
                        if explicit is not None:
                            if (not isinstance(explicit, ast.Constant)
                                    or not isinstance(explicit.value, str)
                                    or not IDENTIFIER.fullmatch(explicit.value)):
                                name = "ツール名不明"
                            else:
                                name = explicit.value
                    result.findings.append(Finding("ツール登録候補", name, "FastMCP のソース",
                                                   path, f"{decorator.lineno} 行"))
            imports.pop(node.name, None)
            mcp_instances.discard(node.name)
        elif isinstance(node, ast.ClassDef):
            imports.pop(node.name, None)
            mcp_instances.discard(node.name)


def _definition(path: str) -> str | None:
    if path.startswith(".github/agents/") and path.endswith(".md"):
        return "GitHub Copilot のエージェント定義"
    if path.startswith(".claude/agents/") and path.endswith(".md"):
        return "Claude Code のエージェント定義"
    return None


def _excluded(name: str) -> bool:
    return (name.lower() in EXCLUDED or name.lower() == ".env"
            or name.lower().startswith(".env."))


def scan(root: Path) -> Scan:
    """Inventory a local tree using bounded, deterministic file reads."""
    result = Scan()
    count = 0

    def traversal_error(error: OSError) -> None:
        result.diagnostics.append((".", f"ディレクトリを列挙できません（{type(error).__name__}）"))

    for directory, dirs, files in os.walk(root, onerror=traversal_error):
        base = Path(directory)
        dirs[:] = sorted(name for name in dirs if not _excluded(name)
                         and (not name.startswith(".") or name in {".claude", ".github", ".vscode", ".codex"})
                         and not (base / name).is_symlink())
        for filename in sorted(files):
            file = base / filename
            path = file.relative_to(root).as_posix()
            definition = _definition(path)
            if _excluded(filename) or not (definition or path in CONFIGS or path in SETTINGS
                                               or path.endswith(".py")):
                continue
            try:
                if not stat.S_ISREG(file.lstat().st_mode):
                    continue
                if count >= MAX_FILES:
                    result.diagnostics.append((".", "解析対象ファイル数の上限に到達"))
                    return result
                count += 1
                if definition:
                    result.findings.append(Finding("エージェント定義", filename, definition, path, "ファイル名"))
                elif path in CONFIGS or path in SETTINGS:
                    _configuration(_read(file), path, result)
                else:
                    _python(_read(file), path, result)
            except (SyntaxError, ValueError, RecursionError, OSError, OverflowError) as error:
                line = getattr(error, "lineno", None)
                location = f"・{line} 行" if line else ""
                result.diagnostics.append((path, f"解析を省略（{type(error).__name__}{location}）"))
    return result
