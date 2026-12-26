---
name: issue-type-apply
description: GitHub のリポジトリの開いている Issue のうち Issue type の無いものについて、分類 (問題・バグ・要望・タスク・成果物など 12 の分類) を決め方の順に決め、計画案のファイルで利用者の承認を得てから、分類の Issue type を付ける。既に Issue type の付いている Issue・クローズした Issue・本文・題名は変えない。設定ファイルに分類と Issue type の対応を書いた後に、それより前に作った Issue に Issue type を付けるときに使う。「既にある Issue に Issue type を付けて」「Issue type の無い Issue を分類して」「issue-type-apply を実行して」のような依頼で使う。
---

# issue-practice:issue-type-apply: 既にある Issue に Issue type を付ける

開いている Issue のうち Issue type の無いものの分類を決め、分類の Issue type を付ける。用語は [terms.md](../../references/terms.md) にある。分類の定義と決め方の SSOT は [issue-categories.md](../../references/issue-categories.md)、分類と Issue type の対応の書き方は [project-config.md](../../references/project-config.md)、計画案の先頭の書式と保存先は [draft-plan.md](../../references/draft-plan.md)、計画案の節「Issue type を付ける Issue」の書式は [plan-format.md](references/plan-format.md) にある。

このスキル (issue-type-apply) は、サブコマンド `issue-types list`・`issue-types plan`・`issue-types apply` を順に実行する。名前が似ているので、この文書では「スキル」と「サブコマンド」を添えて区別する。

検査のスクリプトは `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_practice.py" <サブコマンド>` で実行する (以下では `issue_practice.py <サブコマンド>` と略す)。引数・出力の JSON・終了コードは、サブコマンドの `--help` で確認する。終了コードは、どのサブコマンドも次のとおりに扱う。

| 終了コード | 扱い |
| --- | --- |
| 0 | 続ける |
| 3 | 出力の `errors` を利用者に示し、どうするかを質問する。回答の無いまま進めない |
| 4 | `gh` か `git` が失敗した。出力の `gh_error` か `git_error` を利用者に示して中断する |
| 1・2 | スクリプトの不具合。出力をそのまま利用者に示して中断する |

Issue の番号・URL・題名・Issue type の名前は、文から読み取らず、スクリプトの出力の値をそのまま使う。

## 手順

1. **リポジトリと設定を確認する**: `gh repo view --json nameWithOwner -q .nameWithOwner` でリポジトリ (`owner/repo`) を、`git rev-parse --show-toplevel` でリポジトリのルートの絶対パスを得る。リポジトリのルートの設定ファイル `.claude/akm-claude-plugins/issue-practice/config.json` を読み、キー `issue_types` に分類と Issue type の対応が書いてあることを確認する。設定ファイルかキー `issue_types` が無ければ、付ける Issue type が決まらないので、設定ファイルを書くよう利用者に案内して中断する (書き方は [project-config.md](../../references/project-config.md))。
2. **Issue type の無い Issue を読む**: `issue_practice.py issue-types list --repo <owner/repo>` を実行する。出力の `untyped` (開いている Issue のうち、Issue type の無いものの番号) が対象になる。`untyped` が空なら、付ける Issue が無いことを伝えて終える。
3. **分類を決める**: `untyped` の Issue ごとに、題名・本文・コメントを `gh issue view <URL> --json title,body,comments` で読み、分類を決める。`--comments` は使わない。端末の無い実行 (Claude の Bash ツールなど) では、`--comments` を付けるとコメントだけを出力し、題名と本文を出力しないため (`gh` 2.106.0 で確認した)。
   - [issue-categories.md](../../references/issue-categories.md) の節「分類の決め方」の項目を上から順に確認し、最初に当てはまった分類にする。当てはまった項目の番号と要点は、計画案の表の「決め方の項目」に書く。
   - 分類を決められない Issue (何を成り立たせたいかが、題名と本文とコメントから読み取れないなど) は、利用者に質問する。回答の無いまま分類を決めない。回答で決まらなければ、計画案に入れない。
   - 本文と題名が分類の形 (分類ごとのテンプレートと題名の規則) に合っていなくても、変えない。分類の形に合わせるのは、その Issue に着手するとき。
4. **計画案を書く**:
   1. `issue_practice.py draft path --root <ルート> --skill issue-type-apply --target <対象>` でパスを得る。対象は英小文字・数字・ハイフンの短い名前 (例: `open-issues`)。終了コードが 3 で、ディレクトリが git に無視されていないとあるときは、計画案を書かずに中断し、`tmp/` を `.gitignore` に足すよう利用者に案内する。
   2. 先頭を [draft-plan.md](../../references/draft-plan.md) の形で書く。節「元にした Issue」は `- なし` にする (本文を書き換えないため)。
   3. 節「Issue type を付ける Issue」を [plan-format.md](references/plan-format.md) の書式で書く。列「題名」には、手順 2 の出力の `title` を書く。
   - Issue が多くて、1 つの計画案では利用者が確認しにくいときは、計画案を分けてよい (例: 番号の範囲ごと)。承認は計画案ごとに得る。1 つの Issue は、どれか 1 つの計画案にだけ書く。
5. **書き込みを示す**: `issue_practice.py issue-types plan <ファイル> --repo <owner/repo> --root <ルート>` を実行する。終了コードが 3 なら、計画案の誤りは行番号を見て直し、GitHub の状態 (クローズした Issue・別の Issue type が付いた Issue・リポジトリで使えない Issue type) と設定ファイルの誤りは、利用者に示して質問する。
6. **承認を得る**: 計画案のファイルのパスを示して読んでもらい、Issue ごとの分類・当てはまった分類の決め方の項目・付ける Issue type (出力の `items` の `issue_type`) を会話で示して、調整する。調整したら計画案を直し、手順 5 からやり直す。承認は、このセッションの会話で利用者から直接得る。
7. **付ける**: `issue_practice.py issue-types apply <ファイル> --repo <owner/repo> --root <ルート>` を実行する。承認の記録のコメントは書かない (理由は [draft-plan.md](../../references/draft-plan.md) の節「承認の記録」)。
   - 終了コードが 4 なら、出力の `done` (それまでに付けた Issue) と `gh_error` を利用者に示し、やり直すかを質問する。やり直すときは、同じ計画案で同じコマンドを実行する。付け済みの Issue には何もしない。
   - 終了コードが 3 なら、示した後に GitHub の状態が変わった。出力の `errors` を示して利用者に質問する。
8. **結果を伝える**: 付けた Issue (出力の `done`)・既に目的の Issue type が付いていて何もしなかった Issue (`items` のうち `actions` が空のもの)・計画案に入れなかった Issue とその理由を、利用者に伝える。計画案を分けたときは、次の計画案で手順 5 から繰り返す。

## このスキルがしないこと

- 既に Issue type の付いている Issue の Issue type を変えること。分類を変えるときは、[issue-categories.md](../../references/issue-categories.md) の節「分類を変えるとき」に従って変える。
- クローズした Issue と PR に Issue type を付けること。
- Issue の本文・題名・ラベルを変えること。分類ごとの必ず書く節の検査もしない。
- 承認の記録のコメントを書くこと。
- 承認の無いまま Issue type を付けること。
- GitHub に Issue type を作ること・設定ファイルを書くこと。
