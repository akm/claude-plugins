---
name: managing-issue-close
description: 管理セッションとして、PR がマージされたら、着手できるようになった PR を作業セッションに知らせ、作業 Issue を、検査のスクリプトで PR のマージとクローズ条件のチェックと根拠のリンクを確認してからクローズする。作業 Issue がすべてクローズされたら、管理 Issue (と自己管理 Issue) を、確認の結果を利用者に示して承認を得てからクローズする。クローズした Issue を依存先とする Issue に、片付いたことを書く。「PR をマージした」「この作業 Issue をクローズして」「管理 Issue をクローズして」「managing-issue-close を実行して」のような依頼や、PR をマージした人がマージしたことを伝えたときに使う。
---

# issue-practice:managing-issue-close: 確認してクローズする

作業 Issue・管理 Issue・自己管理 Issue を、クローズする前の検査をしてからクローズする。作業 Issue は利用者の承認を得ずにクローズし、管理 Issue と自己管理 Issue は承認を得てからクローズする。

用語は [terms.md](../../references/terms.md) にある。クローズする前に検査することは [closing-conditions.md](../../references/closing-conditions.md) の節「クローズの仕方」、記録のコメントの 1 行目は [record-comments.md](../../references/record-comments.md) にある。

検査のスクリプトは `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_practice.py" <サブコマンド>` で実行する (以下では `issue_practice.py <サブコマンド>` と略す)。引数・出力の JSON・終了コードは、サブコマンドの `--help` で確認する。終了コードは、どのサブコマンドも次のとおりに扱う。

| 終了コード | 扱い |
| --- | --- |
| 0 | 続ける |
| 3 | 出力の満たさない項目 (`unsatisfied`) と `errors` を利用者に示し、どうするかを質問する。回答の無いまま進めない |
| 4 | `gh` が失敗して検査できなかった。出力の `gh_error` を利用者に示して中断する。満たさないものとして扱わない |
| 1・2 | スクリプトの不具合。出力をそのまま利用者に示して中断する |

Issue の番号・URL は、文から読み取らず、スクリプトの出力の値をそのまま使う。記録のコメントの 1 行目は `issue_practice.py records format <種類> <キー>=<値> ...` で作り、出力の JSON の `line` の値だけを書く (JSON をそのまま書かない)。

## クローズした後にすること

Issue をクローズしたら、どの種類の Issue でも次のことをする。

1. **記録する**: クローズした Issue に、記録のコメント `close-check` (1 行目は `issue_practice.py records format close-check result=pass`) を書く。本文には、確認した項目と、`close check` の出力の `evidence` (根拠の URL) を書く。
2. **依存先とする Issue に知らせる**: `issue_practice.py dependents plan --issue <クローズした Issue>` で書き込みを確認し、`issue_practice.py dependents resolve --issue <クローズした Issue>` で、クローズした Issue を依存先とする開いた Issue に記録のコメント `dependency-resolved` を書き、節「依存先」から項目を消す。依存先が無くなった Issue に着手するかは、利用者に質問する。

## 手順

### 作業 Issue

1. **作業 Issue を決める**: マージされた PR から、PR マージ計画の表 (`issue_practice.py merge-plan show --issue <管理 Issue>` の `rows[].pr_url`) で表の行と作業 Issue (`rows[].work`) を決める。表に無い PR は、PR の本文にある作業 Issue へのリンクで作業 Issue を決め、その作業 Issue に記録のコメント `unplanned-pr` (キー `pr` がその PR) があることを `issue_practice.py records list --issue <作業 Issue> --kind unplanned-pr` で確認する。無ければ、利用者に示して質問する。
2. **着手できるようになった PR を知らせる**: 表の行のうち、`after` にマージされた PR の行の順番を含み、先にマージが要る PR がすべてマージされた行 (`gh pr view <URL> --json state` で確認する) を探す。先にマージが要る行のうち、PR を作らないことにした記録のコメント `planned-pr-skipped` がある行 (`issue_practice.py records list --issue <その行の作業 Issue> --kind planned-pr-skipped` の、キー `planned-branch` が、その行にある列「ブランチ」と同じ) は、マージを待機しない。そのような行があれば、作らないことにした PR と理由を示して、着手してよいかを利用者に質問し、よければ次のとおり知らせる。その行の作業 Issue に動いている作業セッション (`issue_practice.py sessions active --issue <管理 Issue>` の `sessions`) があれば、その作業セッションに、着手できる行の順番をメッセージで知らせる。メッセージは、[start-instruction.md](../../references/start-instruction.md) の節「メッセージの送り方」のとおりに送る。作業セッションが無い作業 Issue は、スキル `managing-issue-run` の手順 B で起動の候補にする。
3. **検査する**: `issue_practice.py close check --issue <作業 Issue> --role working --managing <管理 Issue>` を実行する。
   - 終了コードが 0 なら、利用者の承認を得ずに `gh issue close <作業 Issue の URL> --reason completed` でクローズする。チェックを入れるセッション (作業セッション) とクローズするセッションを分けて、確認の漏れに気づけるようにするため。
   - 終了コードが 3 で、満たさない項目 (`unsatisfied`) が、その作業 Issue の後の行の PR がまだ無いかマージされていないこと (`kind` が `pr`) と、その後の行の PR で満たす、未チェックの項目だけで、作業セッションが動いているなら、クローズせずに次の PR のマージを待機する。利用者には質問しない。後の行の PR で満たす項目かは、条件の文・確認の方法・報告 (`check`) の本文から判断する。
   - 終了コードが 3 で、満たさない項目に、PR のマージの後に満たせるようになった項目 (「変更が PR で main にマージされている」や、main の内容を画面で見る項目など) があり、ほかの満たさない項目が上の項目に書いたものだけで、作業セッションが動いているなら、クローズせずに、その項目を確認してチェックを入れるよう、作業セッションにメッセージで頼む。利用者には質問しない。手順 2 で知らせることもあれば、1 通にまとめる。報告 (`check`) を受けたら、もう一度検査する。頼んだ項目が報告の後も未チェックのままなら、同じことを再度頼まずに、報告にある理由を添えて利用者に質問する。
   - それ以外で終了コードが 3 なら、クローズしない。満たさない項目を利用者に示し、どうするか (作業セッションにチェックや根拠を足してもらう・条件を変えるなど) を質問する。PR がマージされずにクローズされて作り直されたときは、表の URL を書き換え (スキル `managing-issue-run` の報告 `pr` と同じ手順)、作業セッションに、クローズした PR を根拠にしていたチェックを確認し直してもらう。
4. **クローズした後にすること** (上の節) をする。
5. **作業セッションを片付ける**: 作業セッションをアーカイブするかを利用者に質問し、承認を得てから `archive_session` でアーカイブする。

### 管理 Issue

作業 Issue がすべてクローズされたら、管理 Issue をクローズする。

1. **管理 Issue の PR (構成 2・3)**: 構成 2 では、draft の PR を ready にするかを利用者に質問する。構成 3 では、ここで管理 Issue の PR を作り (題名は `merge-plan show` の出力の `settings.managing_pr_name`。本文に `Closes` を書かず、管理 Issue へのリンクを書く)、違う題名にしたときは、管理 Issue に記録のコメント `pr-name-change` を書き (本文の形は [record-comments.md](../../references/record-comments.md) の節「PR の名前を変えた理由の記録」)、`issue_practice.py merge-plan set-pr --issue <管理 Issue> --pr <URL> --expect-sha256 <merge-plan show の sha256>` で書く。マージ先を「管理 Issue のブランチのマージ先」と違うブランチにしたときは、管理 Issue に記録のコメント `base-change` を書く (本文の形は [record-comments.md](../../references/record-comments.md) の節「計画と異なる PR の記録」)。PR をマージする人がマージするまで待機する。PR をマージする人が管理セッションなら、スキル `managing-issue-run` の節「C. 報告を受ける」と同じく、マージの方法を示して利用者の承認を得てからマージする。
2. **管理 Issue 自身の条件にチェックを入れる**: マーク `closing-conditions` の中の管理 Issue 自身の条件 (作業 Issue がすべてクローズされている・管理 Issue の PR がマージされたなど) を確認し、`issue_practice.py checkboxes check --issue <管理 Issue> --line <行番号> --evidence <根拠の URL> --expect-sha256 <checkboxes list の sha256>` で入れる。根拠は、作業 Issue の `close-check` の記録のコメントや PR の URL。
3. **検査する**: `issue_practice.py close check --issue <管理 Issue> --role managing` を実行する。
4. **承認を得てクローズする**: 確認の結果 (満たした項目と根拠の URL・作業 Issue の一覧) を利用者に示し、承認を得てから `gh issue close <管理 Issue の URL> --reason completed` でクローズする。終了コードが 3 なら、満たさない項目を示して質問する。出力の `unplanned` に計画に無い sub-issue があれば、満たさない項目ではないが、利用者に示す。
5. **クローズした後にすること** (上の節) をする。

### 自己管理 Issue

1. `issue_practice.py close check --issue <自己管理 Issue> --role self-managing` を実行する。
2. 確認の結果を利用者に示し、承認を得てからクローズする。
3. **クローズした後にすること** (上の節) をする。

## クローズした Issue が開き直されたとき

クローズした作業 Issue が開き直されたときは、チェックを外すか・管理 Issue も開き直すか・マイルストーンをどうするか・作業セッションを起動し直すかを、利用者に質問する。

## このスキルがしないこと

- 作業 Issue と自己管理 Issue の PR をマージすること。マージする人は、計画で決めた人 (作業 Issue はスキル `managing-issue-run` の節「C. 報告を受ける」、自己管理 Issue はスキル `working-issue` の手順 5)。
- 満たさない項目が残っている Issue をクローズすること。
- `close check` の終了コード 4 (検査できなかった) を、満たさないものとして扱うこと。
- 管理 Issue と自己管理 Issue を、利用者の承認の無いままクローズすること。
