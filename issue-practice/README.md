# issue-practice

GitHub の Issue の使い方 (Issue の分類と本文の形・リリースの計画と記録・管理 Issue と作業 Issue の分担・PR との対応・クローズ条件・後で行う作業の切り出し) に従って、Claude Code のセッションが Issue を扱うためのプラグインです。作った経緯と決めたことは、管理 Issue [#239](https://github.com/akm/claude-plugins/issues/239) と、計画 [docs/plans/2026-11-13-2156-feat-issue-practice-plugin-plan.md](../docs/plans/2026-11-13-2156-feat-issue-practice-plugin-plan.md) にあります。

## 使い方

| 文書 | 中身 |
| --- | --- |
| [references/workflow.md](references/workflow.md) | スキルを呼び出すセッションときっかけ・全体の流れの図・GitHub に書くもの・管理 Issue と作業 Issue の流れの図・リリースの流れの図 |
| [references/scenarios.md](references/scenarios.md) | 架空のプロジェクトで、最初のリリース計画から 2 回目のリリースまでを、6 つのシナリオで順に示した例 |

スキルは、どれも依頼の文で呼び出せます (例: 「リリースの計画を立てて」「#12 を作業 Issue に分けて計画して」)。依頼の文の例は、それぞれのスキルの SKILL.md の `description` と、[references/scenarios.md](references/scenarios.md) の「依頼の例」にあります。

前提:

- `gh` が認証済みで、Issue・ラベル・マイルストーンを書く権限がある
- 計画案のファイルを書くディレクトリ `tmp/` が、`.gitignore` で git に無視されている
- スキル `managing-issue-run` (作業セッションの起動とセッション間のメッセージ) は、Claude Code のデスクトップアプリのセッションで使う
- 分類の Issue type を Issue に設定するときは、リポジトリの設定ファイル `.claude/akm-claude-plugins/issue-practice/config.json` に、分類と Issue type の対応を書く (書き方は [references/project-config.md](references/project-config.md))。設定ファイルが無ければ、Issue type を設定せずに Issue を作る。既にある Issue に Issue type を付けるスキル `issue-type-apply` は、設定ファイルが無ければ何もせずに中断する

## 使えるスキル

| スキル | すること |
| --- | --- |
| [new-issue](skills/new-issue/SKILL.md) | 分類 (リリース Issue とリリース計画 Issue を除く) を決めて、分類ごとの本文の形で Issue を作り、分類の Issue type・入れるリリース (今のリリース・次のリリース・未定) のマイルストーン・親 Issue・blocked by を設定する。後で行う作業の切り出しにも使う |
| [issue-type-apply](skills/issue-type-apply/SKILL.md) | 開いている Issue のうち Issue type の無いものの分類を決め、計画案で承認を得てから、分類の Issue type を付ける。付いている Issue type・本文・題名は変えない |
| [managing-issue-plan](skills/managing-issue-plan/SKILL.md) | 管理 Issue を作業 Issue に分ける計画 (クローズ条件・ブランチの構成・PR マージ計画の表と図) を計画案で調整し、承認を得てから作業 Issue を作って管理 Issue の本文に書く。1 つのセッションで進められる Issue は自己管理 Issue として計画する |
| [managing-issue-run](skills/managing-issue-run/SKILL.md) | 管理セッションとして、作業セッションを最初の指示を渡して起動し、報告を受けて PR マージ計画の表を書き換え、管理セッションの交代を扱う |
| [managing-issue-close](skills/managing-issue-close/SKILL.md) | 作業 Issue・管理 Issue・自己管理 Issue を、クローズする前の検査をしてからクローズし、依存先とする Issue に片付いたことを書く |
| [working-issue](skills/working-issue/SKILL.md) | 作業セッションとして作業 Issue を進め、PR を作り、チェックと根拠のリンクを入れて、管理セッションに報告する |
| [release-plan](skills/release-plan/SKILL.md) | リリースの順番と各リリースに含める Issue を計画案で調整し、承認を得てから、リリース計画 Issue・リリース Issue・リリースマイルストーンを作って、ラベル `current` を付け替える。取りやめたリリース・急ぎのリリースの追加・2 つ目のリリース対象の追加も扱う |
| [release-issue-plan](skills/release-issue-plan/SKILL.md) | リリース Issue 1 つの計画 (7 つの項目) を計画案で調整し、承認を得てから本文に書いて、題名の `[DRAFT]` を外す |
| [release-run](skills/release-run/SKILL.md) | リリースの実行を始めたことと実行の記録を書き、リリースの PR とリリース Issue にお互いの URL を書く。実行中の計画の変更と切り出しも扱う |
| [release-close](skills/release-close/SKILL.md) | リリース Issue を、クローズする前の条件を確認してから、利用者の承認を得てリリースマイルストーンと同時にクローズする |

## 今あるもの

| 場所 | 中身 |
| --- | --- |
| [skills/](skills/) | スキル (上の表) |
| [references/](references/) | 使い方の文書 (上の節「使い方」) と、すべてのスキルが参照する、用語と書式の文書 (下の表) |
| [scripts/issue_practice.py](scripts/issue_practice.py) | 検査のスクリプトの入口。GitHub の状態を読み、決めた形になっているかを判定する。サブコマンドの引数・出力・終了コードは `--help` で確認する |
| [scripts/issue_practice/](scripts/issue_practice/) | 検査のスクリプトのパッケージ (`gh` の実行・識別子・記録のコメント・計画案・本文の範囲・クローズ条件のチェックボックス・リリース計画 Issue の順番の表・分類・設定ファイルの読み込み・Issue の作成・既にある Issue への Issue type の設定・PR マージ計画・管理 Issue の計画案の書き込み・クローズする前の検査・リリースの書き込み) |
| [tests/](tests/) | 検査のスクリプトの自動テスト。偽の `gh` と固定データで実行する |

共有の references:

| 文書 | 中身 |
| --- | --- |
| [references/terms.md](references/terms.md) | 用語 (管理 Issue・作業 Issue・計画案・記録のコメントなど) |
| [references/issue-categories.md](references/issue-categories.md) | Issue の分類 (問題・バグ・要望など 12 の分類) の定義と決め方・分類に共通の規則 |
| [references/project-config.md](references/project-config.md) | リポジトリごとの設定ファイル (分類と Issue type の対応) の様式と、未設定のときの扱い |
| [references/closing-conditions.md](references/closing-conditions.md) | 節「クローズ条件」の書き方と、チェックの入れ方 |
| [references/draft-plan.md](references/draft-plan.md) | 計画案のファイルの保存先・名前・書式 |
| [references/record-comments.md](references/record-comments.md) | 記録のコメントの 1 行目の形と、作る Issue の本文の末尾に書く行の形 |
| [references/start-instruction.md](references/start-instruction.md) | 管理セッションが作業セッションに渡す最初の指示の形 |
| [references/issue-bodies.md](references/issue-bodies.md) | 分類ごとの Issue の本文の形 (テンプレートと必ず書く節)・切り出すときに足す節・計画案の節「作る Issue」の書式・スキルが作るラベル |
| [references/release-plan-table.md](references/release-plan-table.md) | リリース計画 Issue の順番の表の書式と、今のリリースと次のリリースの決め方 |

スキル固有の references:

| 文書 | 中身 |
| --- | --- |
| [skills/managing-issue-plan/references/merge-plan.md](skills/managing-issue-plan/references/merge-plan.md) | ブランチの構成・PR マージ計画の表と図の書式・管理 Issue の計画案の書式 |
| [skills/release-plan/references/release-plan-issue.md](skills/release-plan/references/release-plan-issue.md) | リリース計画 Issue・リリース Issue・リリースマイルストーンの名前と本文の形・リリース計画の計画案の書式・書く順とやり直し |
| [skills/release-issue-plan/references/release-issue.md](skills/release-issue-plan/references/release-issue.md) | リリース Issue の本文の 7 つの項目・リリース Issue の計画案の書式・共通の完了の条件 |
| [skills/issue-type-apply/references/plan-format.md](skills/issue-type-apply/references/plan-format.md) | スキル issue-type-apply の計画案の節「Issue type を付ける Issue」の書式 |

## テスト

```bash
python3 -m unittest discover -s issue-practice/tests
```

Python 3.11 以上の標準ライブラリだけを使います。テストは実物の `gh` を使いません。
