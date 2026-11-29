# アーキテクチャ

`python3 -m agentpassport` → ローカルファイル列挙 → 設定／Python AST 解析 → 検出結果と診断 → HTML。

Python 3.11 以上の標準ライブラリのみ。CLI がパスの検証と出力を担当し、scanner が読み取りとドメイン解析、report が HTML エスケープと表示を担当する。単発のスキャンを HTML に保存する構成を採用し、サーバー起動、ポート公開、アプリ用 DB を省く。

結果は種類、識別子、観測内容、根拠パス、任意の行番号または構造内の位置を持つ。設定の宣言とソース上の手掛かりを区別する。設定にサーバーがあっても、どのエージェントが利用するかは推定しない。FastMCP が構築された変数への直接的なデコレーターだけをツール登録候補とする。

スキャン対象は現在の作業ツリー。未コミットの対応ファイルも対象になる。各ファイルは 512 KiB 以下。UTF-8、厳密な JSON、VS Code 設定用の JSONC、標準 TOML を扱う。厳密な JSON は重複キーを拒否する。VS Code の JSONC は jsonc-parser と同じく後の値を採用し、重複を診断する（VS Code が MCP 設定をこのパーサーで読むことは前提で、未検証。[ADR 0001](decisions/0001-vscode-duplicate-keys.md)）。Git ignore は参照せず、除外規則は実装に定義する。設定の根拠行は、JSON・JSONC はオフセットを保持した字句解析から、TOML は一意に特定できる表見出しとキー行からのみ求める。

設定形式の参照先は [GitHub のカスタムエージェント](https://docs.github.com/en/copilot/reference/custom-agents-configuration) と [VS Code の MCP 設定](https://code.visualstudio.com/docs/agents/reference/mcp-configuration)。
