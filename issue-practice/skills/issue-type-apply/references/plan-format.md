# 計画案の節「Issue type を付ける Issue」

スキル `issue-type-apply` が、既にある Issue に Issue type を付ける前に書く計画案 (用語は [terms.md](../../../references/terms.md)) の、節「Issue type を付ける Issue」の書式を決めます。サブコマンド `issue-types plan` (示す) と `issue-types apply` (実行する) が、この節を読みます。計画案の先頭の書式と保存先は [draft-plan.md](../../../references/draft-plan.md)、分類の定義と決め方は [issue-categories.md](../../../references/issue-categories.md) にあります。

この文書と、モジュール `issue-practice/scripts/issue_practice/issuetypes.py` が、ここで決める書式の [SSOT](../../../../CONCEPTS.md#ssot) です。テスト (ファイル `issue-practice/tests/test_issuetypes.py`) が、下の例の計画案をスクリプトがそのまま読めることと、節「表の列」の表の 1 列目が、モジュールの定数と一致することを確認します。

## 計画案の形

```markdown
# 計画案: 開いている Issue に Issue type を付ける

## 元にした Issue

- なし

## Issue type を付ける Issue

| Issue | 題名 | 分類 | 決め方の項目 |
| --- | --- | --- | --- |
| #12 | 設定ファイルが無いと、説明の無いエラーで終了してしまう | 問題 | 1.2 困っている状態を無くしたい (根拠をもって誤りとは言えない) |
| #15 | 計画案を Issue ごとに分けて承認したい | 要望 | 2 したいことができる状態にしたい |
| #20 | 依存するライブラリの版を上げる | メンテナンス | 4.2 振る舞いや内容を変えることを目的としない変更 |
```

- 節「元にした Issue」は、`- なし` だけにします。スキル issue-type-apply は Issue の本文を書き換えないので、本文の照合 ([draft-plan.md](../../../references/draft-plan.md) の節「本文の照合」) をしないためです。Issue の項目があれば、サブコマンドは誤りを返します。
- 節「Issue type を付ける Issue」には、表を 1 つだけ書きます。表の前後に説明の文を書いてもかまいません (スクリプトは読みません)。

## 表の列

| 列 | 書くこと | スクリプトが読むか |
| --- | --- | --- |
| Issue | `#<番号>`。計画案の対象のリポジトリ (サブコマンドの引数 `--repo`) の Issue | 読む |
| 題名 | 計画案を作ったときの Issue の題名 | 読まない |
| 分類 | 12 の分類の名前 (例: 問題・バグ。一覧は [issue-categories.md](../../../references/issue-categories.md) の節「分類の一覧」) のどれか | 読む |
| 決め方の項目 | 分類を決めたときに、節「分類の決め方」で最初に当てはまった項目の番号と要点。入れ子の項目は、`4.2` のように親の番号と続けて書く | 読まない |

- 列「題名」と列「決め方の項目」は、利用者が計画案を承認するときに読むためのものです。
- 題名に `|` があるときは、`\|` と書きます。表の列の区切りと区別するためです。
- 分類には、リリースと計画も書けます。スキル new-issue はこの 2 つの分類の Issue を作りませんが (スキル release-plan が作る)、既にある Issue に付けることはあるためです。
- 付ける Issue type は、表に書きません。サブコマンド `issue-types plan` が、分類と設定ファイル ([project-config.md](../../../references/project-config.md)) の対応から決めて示します。分類と Issue type を 2 か所に書いて、不一致が起きないようにするためです。
- 1 つの Issue は、1 行だけ書きます。行の順番は決めません。

形が違うとき (節が無いか複数ある・表が無いか複数ある・表の見出しの行や区切りの行が違う・列の数が違う・`#<番号>` の形ではない・分類の名前ではない・同じ Issue が 2 行ある・行が無い) は、サブコマンドは行番号を付けた誤りを返し、何も書き込みません。
