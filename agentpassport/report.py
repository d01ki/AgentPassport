"""Render an offline report without loading resources or executing scripts."""

from html import escape

from .scanner import Scan


def render(scan: Scan) -> str:
    rows = []
    for finding in scan.findings:
        evidence = f"{escape(finding.path)} · {escape(finding.location)}"
        rows.append(
            "<tr>"
            f"<td>{escape(finding.kind)}</td><th scope=\"row\">{escape(finding.name)}</th>"
            f"<td>{escape(finding.observation)}</td><td><code>{evidence}</code></td>"
            "</tr>"
        )
    findings = "".join(rows) or '<tr><td colspan="4">対応パターンの検出はありません。</td></tr>'
    diagnostics = "".join(
        f"<li><code>{escape(path)}</code> — {escape(message)}</li>"
        for path, message in scan.diagnostics
    )
    details = f"<h2>解析時の診断</h2><ul>{diagnostics}</ul>" if diagnostics else ""
    return f"""<!doctype html>
<html lang="ja">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>AgentPassport — ローカル解析</title>
<style>
* {{ box-sizing: border-box; }}
body {{ font: 16px/1.6 system-ui, sans-serif; margin: 0; color: #192a31; background: #f4f7f6; }}
main {{ max-width: 74rem; padding: clamp(1rem, 4vw, 4rem); margin: auto; }}
h1 {{ font-size: clamp(2.25rem, 6vw, 4.25rem); letter-spacing: -.06em; margin: 0; color: #103e39; }}
h2 {{ font-size: 1.2rem; margin-top: 2rem; }}
.table {{ overflow-x: auto; border: 1px solid #bdcdc9; border-radius: .65rem; background: white; }}
table {{ border-collapse: collapse; width: 100%; min-width: 42rem; text-align: left; }}
th, td {{ padding: .8rem 1rem; vertical-align: top; overflow-wrap: anywhere; }}
thead {{ background: #193e39; color: white; }}
tbody tr + tr {{ border-top: 1px solid #dce7e3; }}
code {{ font-size: .9em; }}
</style>
<main>
<h1>AgentPassport</h1>
<p>ローカル静的解析で {len(scan.findings)} 件を検出しました。実行時のアクセスと実効権限は未検証です。</p>
<h2>エージェント・MCP・ツール</h2>
<div class="table" tabindex="0" role="region" aria-label="検出結果">
<table>
<thead><tr><th scope="col">種類</th><th scope="col">識別子</th>
<th scope="col">観測内容</th><th scope="col">根拠</th></tr></thead>
<tbody>{findings}</tbody>
</table>
</div>
{details}
</main>
</html>
"""
