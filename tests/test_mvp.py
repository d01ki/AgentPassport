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
            ("docs", ".mcp.json", "/mcpServers/docs"),
            ("docs", ".codex/config.toml", "/mcp_servers/docs"),
            ("docs / read_document", ".codex/config.toml", "/mcp_servers/docs/enabled_tools/0"),
            ("docs / write_document", ".codex/config.toml", "/mcp_servers/docs/disabled_tools/0"),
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
        hidden = self.write(".env/must_skip.py", "from agents import Agent\nAgent()")
        self.write("secrets/must_skip.py", "from agents import Agent\nAgent()")
        (self.root / "linked.py").symlink_to(hidden)
        (self.root / "linked-dir").symlink_to(hidden.parent, target_is_directory=True)
        self.write(".mcp.json", '{"mcpServers":{},"mcpServers":{}}')
        self.write("bad<file.py", "not python!")
        self.write("large.py", "#" * (512 * 1024 + 1))
        result = scan(self.root)
        self.assertEqual(result.findings, [])
        self.assertEqual({path for path, _ in result.diagnostics},
                         {".mcp.json", "bad<file.py", "large.py"})
        self.assertIn("bad&lt;file.py", render(result))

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
