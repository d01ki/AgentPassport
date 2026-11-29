# AgentPassport

クローン済みの GitHub リポジトリやローカルのソースを調べ、AI エージェント、MCP サーバー、ツールの登録・アクセス制御の手掛かりを根拠付きで表示します。Python 3.11 以上の標準ライブラリで動作します。

## 実行

リポジトリのルートから実行し、生成した HTML をブラウザーで開きます。保存先には新しいファイル名を指定してください。

```sh
python3 -m agentpassport /path/to/cloned-repository -o agentpassport-report.html
python3 -m agentpassport examples/sample -o sample-report.html
python3 -m unittest discover -s tests -v
```

- エージェントは `.github/agents/*.md`、`.claude/agents/*.md` と、Python の代表的な SDK のモジュール直下にある直接呼び出しを検出します。
- MCP はルートの `.mcp.json`、`mcp.json`、`.vscode/mcp.json`、`.codex/config.toml` に対応します。VS Code の設定はコメントと末尾カンマを含む JSONC にも対応し、重複キーは VS Code と同じく後の値を採用して診断に行番号を示します。その他の JSON は重複キーを解析不能として扱います。
- ツールは Codex の許可・除外リスト、Claude Code の MCP 向け許可・確認・拒否の宣言、Python の FastMCP デコレーターを表示します。
- 根拠はファイル名と、Python・JSON・JSONC・TOML の行番号や設定内の位置です。TOML は行を一意に特定できる書き方の場合だけ行番号を示します。識別子とファイルパスはレポートに含まれます。
- 静的解析の結果です。動的設定や対象環境の実効権限は未検証です。

## 設計資料

- [要件定義](docs/requirements.md)
- [アーキテクチャ](docs/architecture.md)
- [脅威モデル](docs/threat-model.md)
- [実装計画](docs/plans/mvp.md)

開発ルールは [Claude Engineering Template](https://github.com/d01ki/Claude-Engineering-Template) の [CLAUDE.md](CLAUDE.md) と関連ルールをベースにしています。
