# 設定

issue-practice は、リポジトリのルートからの相対パス `.claude/akm-claude-plugins/issue-practice/config.json` の設定ファイルを読みます。設定ファイルはリポジトリにコミットします。

この文書が、設定のキーと、未設定のときの扱いの [SSOT](../../CONCEPTS.md#ssot) です。読み込みはモジュール `issue-practice/scripts/issue_practice/config.py` が行います。テスト (ファイル `issue-practice/tests/test_config.py`) が、下のキーの表のキーが、モジュールの定数 KEYS と一致することを確認します。

## 様式

```json
{
  "issue_types": {
    "problem": "Problem",
    "bug": "Bug",
    "request": "Request",
    "question": "Question",
    "task": "Task",
    "deliverable": "Feature",
    "research": "Research",
    "maintenance": "Maintenance",
    "fix": "Fix",
    "release": "Release",
    "plan": "Plan",
    "record": "Record"
  }
}
```

## キーの表

| キー | 意味 | 未設定のときの扱い |
| --- | --- | --- |
| `issue_types` | 分類の識別子から、GitHub の Issue type の名前への対応 (下の「分類と Issue type の対応の書き方」) | Issue type を使わないリポジトリとして扱い、どの分類の Issue にも Issue type を設定しない |

設定ファイルが無いときも、キー `issue_types` が無いときと同じに扱います。

## 分類と Issue type の対応の書き方

- キーには分類の識別子 ([issue-categories.md](issue-categories.md) の分類の一覧) を、値には Issue type の名前を書きます。
- 2 つの分類に同じ Issue type を書くことはできません。分類を Issue type で 1 対 1 に表すためです。
- 一部の分類だけを書いてもかまいません。書かなかった分類の Issue には Issue type を設定せず、スキルが設定しなかったことを報告します。
- スキル `issue-type-apply` (既にある Issue に Issue type を付ける) は、Issue type を付けることだけを行うので、設定ファイルかキー `issue_types` が無いときと、計画案に書いた分類に Issue type の対応が書かれていないときは、誤りにして何も付けません。
- Issue type は、GitHub の設定で前もって作っておきます。issue-practice は Issue type を作りません。

## 誤りとして扱うもの

設定ファイルに次の誤りがあると、スクリプトは誤りを報告し、Issue を作りません。設定が無いものとしては扱いません。書いたつもりの対応が使われないまま、Issue が作られないようにするためです。

- JSON として読めない。最上位がオブジェクトではない
- キーの表に無いキーがある (例: `issue_types` を `issue_type` と書き誤った)
- キー `issue_types` の値がオブジェクトではない
- 分類の識別子ではないキーがある
- 値が、空でない文字列ではない
- 2 つの分類に同じ Issue type を書いている

設定ファイルが形どおりでも、対応に書いた Issue type がリポジトリで使えない (無いか、有効ではない) ときは、スクリプトはその分類の Issue を作る前に誤りを報告し、何も作りません。書いた Issue type を GitHub で作り忘れたまま、Issue type の無い Issue が作られないようにするためです。
