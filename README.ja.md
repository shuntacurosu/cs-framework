# cs-framework (csfw) v2

ルールを文章ではなくコードで強制する、Python の Concept-Synchronization フレームワークです。
AI エージェントが書き、人間が1行ずつレビューしないソフトウェアのために作っています。

[English](README.md) · [設計](docs/design.md)

- **Concept** は独立した状態の単位で、型付きの action と読み取り専用の query だけを持ちます。
- **Reaction**（`when` / `where` / `then`）だけが concept 同士をつなぎます。
- **すべての層を検査します。**
  - App の組み立て時に定義を検査する。
  - ソースコードから concept の独立性を検査する。
  - 実行時に契約と invariant を検査する。
  - 有界の総当たり探索で、実装そのものを検査する。
  - reaction 単位の変異で、テストそのものを検査する。

実行時の依存はゼロで、Python 3.11 以上で動きます。

## 信頼ピラミッドとの対応

| 層（強い順） | csfw の仕組み |
|---|---|
| コードベース設計 | concept は互いを参照しない。`@action` / `@query` の規則に反する定義は使えない。外から呼べるのは entry だけ |
| 静的解析 | `csfw check`（CS1xx〜3xx）。App を作るとき、そしてエージェントが編集するたびに走る |
| 検証 | 実行時の契約、concept の invariant、settled 時のアプリ invariant、トランザクション。`csfw explore`（CS4xx）と `csfw mutate`（CS501） |
| 文章 | 機械にできない判断だけを書いた短い AGENTS.md。ルールの理由と直し方は検査結果と一緒に届く（`csfw explain`） |
| 人間のレビュー | コードのレビューは不要。人間が持つのは requirements（invariant と ok/nok シナリオ）だけ。エージェントには編集させず、hook・権限ルール・シェル実行の監視・CI の4段で守る |

使い方、設定、hook の設定例は [README.md](README.md) を、実行の意味論と元になった研究は
[docs/design.md](docs/design.md) を参照してください。
