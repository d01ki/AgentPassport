import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentpassport.report import render
from agentpassport.scanner import scan

PROJECT = Path(__file__).resolve().parents[1]


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def test_sample(self):
        result = scan(PROJECT / "examples/sample")
        self.assertEqual(result.diagnostics, [])
        self.assertEqual({(f.name, f.path, f.location) for f in result.findings}, {
            ("reader.agent.md", ".github/agents/reader.agent.md", "ファイル名"),
            ("docs", ".mcp.json", "1 行 · /mcpServers/docs"),
            ("docs", ".codex/config.toml", "1 行 · /mcp_servers/docs"),
            ("docs / read_document", ".codex/config.toml", "4 行 · /mcp_servers/docs/enabled_tools/0"),
            ("docs / write_document", ".codex/config.toml", "5 行 · /mcp_servers/docs/disabled_tools/0"),
            ("agents.Agent", "demo.py", "6 行"),
            ("read_document", "demo.py", "10 行"),
        })
        self.assertIn("実効権限は未検証", render(result))

    def test_configs_and_redaction(self):
        self.write(".vscode/mcp.json", '{"servers":{"docs":{"url":"https://example.invalid/SAMPLE_SECRET"}}}')
        self.write("mcp.json", '{"mcpServers":{"docs":{"command":"SAMPLE_SECRET","env":{"VAR":"SAMPLE_SECRET"}}}}')
        self.write(".claude/settings.json", '{"permissions":{"allow":["mcp__docs__read"],"deny":["mcp__docs__write","Bash(SAMPLE_SECRET)"]}}')
        result = scan(self.root)
        self.assertEqual(result.diagnostics, [])
        self.assertEqual(len(result.findings), 4)
        self.assertNotIn("SAMPLE_SECRET", render(result))

    def test_imports_and_rebinding(self):
        self.write("app.py", """from agents import Agent as Make
from fastmcp import FastMCP as MCP
Make = Make()
Make()
server = MCP("demo")
@server.tool(name="read_one")
def read(): pass
@unknown.tool()
def other(): pass
server = object()
@server.tool()
def after_rebind(): pass
raise RuntimeError("source must never execute")
""")
        self.assertEqual([f.name for f in scan(self.root).findings], ["agents.Agent", "read_one"])

    def test_exclusion_size_malformed_and_escaping(self):
        self.write(".env/must_skip.py", "from agents import Agent\nAgent()")
        self.write("secrets/must_skip.py", "from agents import Agent\nAgent()")
        self.write(".mcp.json", '{"mcpServers":{},"mcpServers":{}}')
        self.write("bad&file.py", "not python!")
        self.write("large.py", "#" * (512 * 1024 + 1))
        result = scan(self.root)
        self.assertEqual(result.findings, [])
        self.assertEqual({path for path, _ in result.diagnostics},
                         {".mcp.json", "bad&file.py", "large.py"})
        self.assertIn("bad&amp;file.py", render(result))

    def test_symlinks_are_skipped(self):
        hidden = self.write(".env/must_skip.py", "from agents import Agent\nAgent()")
        try:
            (self.root / "linked.py").symlink_to(hidden)
            (self.root / "linked-dir").symlink_to(hidden.parent, target_is_directory=True)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                self.skipTest("Windows symlink privilege unavailable")
            raise
        self.assertEqual(scan(self.root).findings, [])

    def test_jsonc_preserves_source_lines_and_string_literals(self):
        self.write(".vscode/mcp.json", """{
  // comment
  "servers": {
    /* next is on line six
       even after normalization */
    "docs": {"url": "https://example.invalid/SAMPLE_PRIVATE",},
    "local": {"command": "literal/*text*/",},
  },
}
""")
        self.write(".claude/settings.json", """{
  "permissions": {
    "deny": [
      "mcp__docs__write"
    ]
  }
}
""")
        result = scan(self.root)
        self.assertEqual(result.diagnostics, [])
        self.assertEqual({item.location for item in result.findings}, {
            "6 行 · /servers/docs", "7 行 · /servers/local", "4 行 · /permissions/deny/0",
        })
        self.assertNotIn("SAMPLE_PRIVATE", render(result))

    def test_invalid_jsonc_and_strict_json_are_rejected(self):
        self.write(".vscode/mcp.json", '{"servers": {,}}')
        self.write(".mcp.json", '{"mcpServers": {},}')
        result = scan(self.root)
        self.assertEqual(result.findings, [])
        self.assertEqual({path for path, _ in result.diagnostics},
                         {".vscode/mcp.json", ".mcp.json"})
        self.write(".vscode/mcp.json", '{"servers": {"docs": {}}}')
        self.write(".mcp.json", '{"mcpServers": {"docs": {}, "docs": {}}}')
        self.assertEqual([path for path, _ in scan(self.root).diagnostics], [".mcp.json"])
        for text in ('{"servers": {}} /* unterminated', '{"servers": {}} /*/'):
            self.write(".vscode/mcp.json", text)
            self.assertIn(".vscode/mcp.json", {path for path, _ in scan(self.root).diagnostics})

    def test_toml_lines_only_when_unambiguous(self):
        self.write(".codex/config.toml", """# header
[mcp_servers."a.b"]
url = "https://example.invalid/SAMPLE_PRIVATE"
enabled_tools = [
  "first",
]
disabled_tools = ["x", 'y'] # note

[mcp_servers."a.b".env]
enabled_tools = ["not_a_server_field"]

[other]
enabled_tools = ["ignored"]

[mcp_servers]
inline = { command = "SAMPLE_PRIVATE", enabled_tools = ["t"] }
""")
        result = scan(self.root)
        self.assertEqual(result.diagnostics, [])
        self.assertEqual({(f.name, f.location) for f in result.findings}, {
            ("a.b", "2 行 · /mcp_servers/a.b"),
            ("a.b / first", "/mcp_servers/a.b/enabled_tools/0"),
            ("a.b / x", "7 行 · /mcp_servers/a.b/disabled_tools/0"),
            ("a.b / y", "7 行 · /mcp_servers/a.b/disabled_tools/1"),
            ("inline", "/mcp_servers/inline"),
            ("inline / t", "/mcp_servers/inline/enabled_tools/0"),
        })
        self.assertNotIn("SAMPLE_PRIVATE", render(result))
        self.write(".codex/config.toml", '[mcp_servers.docs]\ncommand = """\n[mcp_servers.docs]\n"""\n')
        self.assertEqual([f.location for f in scan(self.root).findings], ["/mcp_servers/docs"])

    def test_vscode_duplicate_keys_use_last_value(self):
        self.write(".vscode/mcp.json", """{
  "servers": {
    "docs": {"command": "SAMPLE_PRIVATE"},
    "other": {"command": "x"},
    "docs": {"url": "https://example.invalid/SAMPLE_PRIVATE"},
  },
  "nested": {"a": 1, "b": {"a": 2}},
}
""")
        result = scan(self.root)
        self.assertEqual(sorted((f.name, f.observation, f.location) for f in result.findings), [
            ("docs", "URL接続", "5 行 · /servers/docs"),
            ("other", "ローカルコマンド", "4 行 · /servers/other"),
        ])
        # Only the sibling repeat is reported; "a" in another object is not.
        self.assertEqual(result.diagnostics, [
            (".vscode/mcp.json", "重複キー（5 行）。VS Code と同じく後の値を採用"),
        ])
        self.assertNotIn("SAMPLE_PRIVATE", render(result))

    def test_vscode_duplicate_details(self):
        from agentpassport.json_document import load_document
        _, locations, _ = load_document(
            '{"servers": {"docs": {"command": "a", "tools": ["t"]},\n"docs": {"url": "u"}}}',
            comments=True, allow_duplicates=True)
        self.assertEqual(locations, {"": 1, "/servers": 1, "/servers/docs": 2, "/servers/docs/url": 2})
        self.write(".vscode/mcp.json", '{"servers": {"a": {}, "a": {}, "b": {}, "b": {}}}')
        self.assertEqual(scan(self.root).diagnostics, [
            (".vscode/mcp.json", "重複キー（1 行）。VS Code と同じく後の値を採用"),
        ])
        # A file that fails after duplicates must not claim the value was adopted.
        self.write(".vscode/mcp.json", '{"servers": {}, "servers": []}')
        diagnostics = [message for _, message in scan(self.root).diagnostics]
        self.assertEqual(len(diagnostics), 2)
        self.assertEqual(diagnostics[0], "重複キー（1 行）あり。後の値の採用が原因の可能性")
        self.assertIn("ValueError", diagnostics[1])
        self.assertFalse(any("後の値を採用" in message for message in diagnostics))
        # More than ten duplicate lines are capped on both paths.
        repeated = "".join(f'"inputs": [],\n' for _ in range(12))
        expected = "、".join(f"{line} 行" for line in range(3, 13)) + " ほか"
        for servers, suffix in (("{}", "。VS Code と同じく後の値を採用"), ("[]", "あり。後の値の採用が原因の可能性")):
            self.write(".vscode/mcp.json", "{\n" + repeated + f'"servers": {servers}}}')
            self.assertEqual(scan(self.root).diagnostics[0], (".vscode/mcp.json", f"重複キー（{expected}）{suffix}"))
        # Discarded values whose keys look like indexes must not break cleanup.
        for discarded in ('{"\u00b2": 1}', '{"01": 1}'):
            _, locations, _ = load_document(
                '{"servers": {"x": %s, "x": [1, 2]}, "docs": {}}' % discarded,
                comments=True, allow_duplicates=True)
            self.assertEqual(sorted(locations), [
                "", "/docs", "/servers", "/servers/x", "/servers/x/0", "/servers/x/1"])

    def test_hostile_jsonc_is_rejected(self):
        # Regression guard: this input took minutes when each unterminated
        # quote rescanned to the end. It normally finishes well under a
        # second; the generous subprocess timeout fails a quadratic regression
        # without making the test sensitive to ordinary CI load.
        self.write(".vscode/mcp.json", '\\"' * 200_000)
        self.write("mcp.json", "/*a" * 150_000)
        code = ("import sys; from pathlib import Path; from agentpassport.scanner import scan; "
                "print(sorted(path for path, _ in scan(Path(sys.argv[1])).diagnostics))")
        completed = subprocess.run([sys.executable, "-c", code, str(self.root)], cwd=PROJECT,
                                   capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), "['.vscode/mcp.json', 'mcp.json']")

    def test_deep_json_nesting_keeps_findings(self):
        depth = 3_000  # Deeper than Python's default recursion limit
        text = '{"mcpServers": {"a": {"command": "x"}},\n"z": ' + "[" * depth + "]" * depth + "}"
        try:
            json.loads(text)
        except RecursionError:
            # Python 3.11's C decoder shares the Python recursion limit, so the
            # decoder itself rejects this depth before the line indexer runs.
            self.skipTest("json decoder rejects this nesting depth on this interpreter")
        self.write(".mcp.json", text)
        result = scan(self.root)
        self.assertEqual(result.diagnostics, [])
        self.assertEqual([f.location for f in result.findings], ["1 行 · /mcpServers/a"])

    def test_toml_nested_arrays_and_comments(self):
        self.write(".codex/config.toml", """[mcp_servers.a]
args = [
  ["x"],
  "[not a table]",
]
enabled_tools = ["t"] # "u"
""")
        result = scan(self.root)
        self.assertEqual(sorted(f.location for f in result.findings), [
            "1 行 · /mcp_servers/a", "6 行 · /mcp_servers/a/enabled_tools/0",
        ])
        from agentpassport.toml_document import toml_locations
        self.assertNotIn("/mcp_servers/a/enabled_tools/1",
                         toml_locations('[mcp_servers.a]\nenabled_tools = ["t"] # "u"\n'))

    def test_file_limit(self):
        for name in ("a.py", "b.py"):
            self.write(name, "from agents import Agent\nAgent()")
        with patch("agentpassport.scanner.MAX_FILES", 1):
            result = scan(self.root)
        self.assertEqual([f.path for f in result.findings], ["a.py"])
        self.assertEqual(len(result.diagnostics), 1)

    def test_cli_output_and_overwrite_protection(self):
        self.write("app.py", "from agents import Agent\nAgent()")
        report = self.root / "report.html"
        cli = [sys.executable, "-m", "agentpassport", str(self.root)]
        first = subprocess.run(cli + ["-o", str(report)], cwd=PROJECT, capture_output=True)
        self.assertEqual(first.returncode, 0, first.stderr)
        original = report.read_text(encoding="utf-8")
        self.assertIn("agents.Agent", original)
        second = subprocess.run(cli + ["-o", str(report)], cwd=PROJECT, capture_output=True)
        self.assertEqual(second.returncode, 1, second.stderr)
        self.assertEqual(report.read_text(encoding="utf-8"), original)
