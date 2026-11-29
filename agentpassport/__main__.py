"""Command-line entry point."""

import argparse
import os
from pathlib import Path

from .report import render
from .scanner import scan


def main() -> int:
    parser = argparse.ArgumentParser(description="AI エージェントと MCP 設定のローカル棚卸し")
    parser.add_argument("source", type=Path, help="解析するディレクトリ")
    parser.add_argument("-o", "--output", type=Path, default=Path("agentpassport-report.html"),
                        help="新規 HTML レポートの保存先")
    args = parser.parse_args()
    if not args.source.is_dir():
        parser.error("解析対象には、存在するローカルディレクトリを指定してください")
    if args.output.suffix.lower() != ".html":
        parser.error("保存先には .html ファイルを指定してください")

    result = scan(args.source.resolve())
    html = render(result)
    try:
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(html)
    except FileExistsError:
        parser.exit(1, "保存先が既に存在します。別のファイル名を指定してください。\n")
    except OSError as error:
        parser.exit(1, f"レポートを保存できません（{type(error).__name__}）。\n")
    print(f"検出 {len(result.findings)} 件、診断 {len(result.diagnostics)} 件。HTML を保存しました。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
