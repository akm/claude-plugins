---
name: working-issue
description: 管理セッションから受け持った作業 Issue 1 つを進める作業セッションの手順。最初の指示 (無ければ作業 Issue の記録のコメントと管理 Issue の PR マージ計画) から受け持ちを読み、PR マージ計画の表の行の順にブランチを作って作業し、Closes を書かない PR を作り、計画と異なる PR は記録のコメントに残し、クローズ条件にチェックと根拠のリンクを入れ、報告 (PR を作った・チェックを入れた・PR マージ計画を変えたい・条件を変えたい・切り出したい・中断する) を作業 Issue の記録のコメントとメッセージで管理セッションに送る。自己管理 Issue では報告を省いて同じ手順で進める。最初の指示に「スキル issue-practice:working-issue を使って」とあるときや、「この作業 Issue を進めて」「working-issue を実行して」のような依頼で使う。
---

# issue-practice:working-issue: 作業 Issue を進めて報告する

作業セッションとして、作業 Issue 1 つを受け持って進め、管理セッションに報告する。作業 Issue の PR は、管理 Issue の PR マージ計画の表で、列「作業 Issue」がその作業 Issue の行 (0 個以上) で、表の順に作る。自己管理 Issue を進めるセッションも、報告を省いてこの手順で進める。

用語は [terms.md](../../references/terms.md) にある。最初の指示と記録のコメント `session` の形は [start-instruction.md](../../references/start-instruction.md)、記録のコメントの 1 行目と本文の形は [record-comments.md](../../references/record-comments.md)、チェックの入れ方は [closing-conditions.md](../../references/closing-conditions.md) にある。

検査のスクリプトは `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_practice.py" <サブコマンド>` で実行する (以下では `issue_practice.py <サブコマンド>` と略す)。引数・出力の JSON・終了コードは、サブコマンドの `--help` で確認する。終了コードは、どのサブコマンドも次のとおりに扱う。

| 終了コード | 扱い |
| --- | --- |
| 0 | 続ける |
| 3 | 出力の `errors` (や満たさない項目) を利用者に示し、どうするかを質問する。回答の無いまま進めない |
| 4 | `gh` か `git` が失敗した。出力の `gh_error` か `git_error` を利用者に示して中断する |
| 1・2 | スクリプトの不具合。出力をそのまま利用者に示して中断する |

Issue の番号・URL は、文から読み取らず、スクリプトの出力の値をそのまま使う。記録のコメントの 1 行目は `issue_practice.py records format <種類> <キー>=<値> ...` で作り、出力の JSON の `line` の値だけを書く (JSON をそのまま書かない)。

## 報告の送り方

報告は、作業 Issue に記録のコメント `report` を書き、そのコメントの URL を、報告先の管理セッションにセッション間のメッセージで知らせる。自己管理 Issue では報告を省く。

1. 1 行目を `issue_practice.py records format report type=<種類> [pr=<PR の URL>]` で作る。種類は `pr`・`check`・`merge-plan-change`・`condition-change`・`carve-out`・`suspend` のどれか。
2. `gh issue comment <作業 Issue の URL> --body-file -` で、1 行目・空行・本文 (何をしたか・何を判断してほしいか・根拠の URL) を書く。出力のコメントの URL を控える。
3. 報告先の管理セッションに、1 行目に「<作業 Issue の URL> の報告 (<種類>): <コメントの URL>」と書いたメッセージを、[start-instruction.md](../../references/start-instruction.md) の節「メッセージの送り方」のとおりに送る。報告は記録のコメントに残っているので、送り直すまでの間に失われることは無い。

## 手順

1. **受け持ちを読む**: 最初の指示から、作業 Issue・管理 Issue・報告先の管理セッションの名前と ID・PR をマージする人と、PR (表の行。行ごとに順番・PR の名前 (計画時の案)・ブランチ・マージ先・先にマージが要る PR) を読む。最初の指示が見当たらないとき (会話が要約されたときなど) は、`issue_practice.py records list --issue <作業 Issue> --kind session` の最後の記録を読む。報告先の管理セッションと管理 Issue は記録の本文の行にあり、PR は `issue_practice.py merge-plan show --issue <管理 Issue>` の `rows` のうち作業 Issue (`rows[].work.number`) がこの作業 Issue の行を使う。以前に書かれた記録で、1 行目にキー `branch` があるときは、今までどおりキー `branch` をブランチに、本文の行 `- PR の名前 (計画時の案): ` を PR の名前に使う。報告先の管理セッションが替わったというメッセージを受け取ったら、それ以降はその名前に宛てる。
2. **条件を確認する**: `issue_practice.py checkboxes list --issue <作業 Issue>` でクローズ条件を読み (着手する前は項目が未チェックなので、終了コードは 3 になる。`errors` が空なら、冒頭の表の 3 として扱わずに続ける)、`issue_practice.py records list --issue <作業 Issue> --kind approval` で承認の記録があることを確認する。条件が足りない・作業の形で書かれている・承認の記録が無いときは、着手せずに報告 (`condition-change`) を送り、管理セッションの判断があるまで待機する。PR マージ計画と異なる PR が要るとわかったときは、節「計画と異なる PR」の「作業を始める前」の扱いにする。
3. **表の行ごとに PR を作る**: 表の行を順番の順に、節「PR を作る」の手順で PR にする。表に行が無いとき (PR を予定していない) は、PR を作らずに作業し (節「PR を作る」の手順 3)、手順 4 に進む。作業の途中で計画と異なる PR が要るとわかったときは、節「計画と異なる PR」に従う。
4. **チェックを入れる**: クローズ条件の項目ごとに、確認できたものからチェックを入れる。
   - `issue_practice.py checkboxes list --issue <作業 Issue>` で項目の行番号と `sha256` を得て、`issue_practice.py checkboxes check --issue <作業 Issue> --line <行番号> --evidence <根拠の URL> --expect-sha256 <sha256>` で入れる。1 つ入れるたびに本文のハッシュ値が変わるので、次の項目は `checkboxes list` を実行し直してから入れる。
   - 根拠は、テストを実行した PR・CI の実行・確認を記録したコメントなどの URL。手で確認した結果は、先に作業 Issue のコメントに書き、そのコメントの URL を根拠にする。
   - CI の項目は、CI の実行がすべて完了して成功してからチェックを入れる。
   - 切り出した項目は、`--carved-out <切り出した Issue の URL>` で入れる。
   - チェックを入れたら、作業 Issue なら報告 (`check`) を送る。チェックを入れていない項目が残っているときは、その理由も本文に書く。
5. **マージまで待機する**: PR をマージする人が利用者なら、利用者がマージする。管理セッションなら、管理セッションが (自己管理 Issue では、このセッションが)、スキル `managing-issue-run` の節「C. 報告を受ける」と同じく、マージの方法を示して利用者の承認を得てからマージする。PR がマージされずにクローズされて作り直したら、その PR を根拠にしていたチェックを確認し直し、報告 (`pr`) で新しい PR を知らせる。作業 Issue をクローズするのは管理セッション。自己管理 Issue は、スキル `managing-issue-close` でクローズする。PR のマージの後に満たせるようになった項目の確認を管理セッションから頼まれたら、手順 4 のとおりに確認してチェックを入れ、報告 (`check`) を送る。確認できない項目や満たしていない項目は、チェックを入れずに、その理由を報告の本文に書く。
6. **作業 Issue をクローズせずに終えるとき**: `issue_practice.py records format abandon session=<このセッションの ID>` で 1 行目を作り、理由を本文に書いて作業 Issue に記録のコメント `abandon` を書く。作業 Issue なら、報告 (`suspend`) も送る。このセッションの ID は、環境変数 `CLAUDE_CODE_HOST_SESSION_ID` で確認する。

## PR を作る

表の行 1 つごとに、次の順に進める。

1. **着手できるかを確認する**: その行の先にマージが要る PR (`merge-plan show` の、その行の `after` の順番の行の `pr_url`) がすべてマージされたかを、`gh pr view <URL> --json state` で確認する。PR の URL がまだ無い行は、マージされていないとして扱う。マージされていなければ、着手せずに待機する。作業 Issue なら、マージされていない行が、どれも、この作業 Issue の行で、PR を作らないことにした記録のコメント `planned-pr-skipped` がある行のとき (`issue_practice.py records list --issue <作業 Issue> --kind planned-pr-skipped` の、キー `planned-branch` が、その行にある列「ブランチ」と同じ) は、その PR はマージされないので、待機せずに、作らないことにした理由を示して、着手するかを利用者に質問する。ほかにマージされていない行があれば、管理セッションから着手できるというメッセージがあるまで待機する。自己管理 Issue なら、先にマージが要る行のうち、マージされていない行ごとに、次のことをする。
   - PR が無い (その行の PR を作らないことにしたときなど): 着手するかを利用者に質問する。
   - PR があり、PR をマージする人が利用者: 利用者にマージされたかを質問する。
   - PR があり、PR をマージする人が管理セッション: 節「手順」の 5 と同じく、マージの方法を示して利用者の承認を得てから、このセッションがマージする。
2. **ブランチを作る**: `git fetch origin` の後、`git switch -c <ブランチ> origin/<マージ先>` でブランチを作る。push は `git push -u origin <ブランチ>` で行う (上流が `origin/<マージ先>` になっているので、`git push` だけでは push できないことがある)。ブランチの名前を、表の行にある列「ブランチ」と違う名前にしたときは、節「計画と異なる PR」の記録のコメント `branch-name-change` を、手順 4 の報告 (`pr`) より前に書く。管理セッションは、この記録で PR の表の行を決めるため。
3. **作業する**: プロジェクトの規約 (`CLAUDE.md` やほかのスキル) に従って作業する。作業の途中で次のことが分かったら、作業を中断して報告を送り、管理セッションの判断があるまで待機する。
   - クローズ条件を変えたい (`condition-change`)
   - 後で行う作業を、別の Issue に切り出したい (`carve-out`)。切り出すかを決めるのは利用者で、Issue を作るのは管理セッション (スキル `new-issue`)
   - 作業を続けられない (`suspend`)
4. **PR を作る**: `gh pr create --base <マージ先> --head <ブランチ> --title <PR の名前>` で PR を作る。本文には作業 Issue へのリンクを書き、`Closes #<番号>` は書かない。
   - PR の題名は、表の行の PR の名前 (計画時の案) にする。計画に書いた名前は案なので、実装した結果に合わないときは違う題名にしてよい。違う題名にしたとき (PR を作った後に題名を変えたときも) は、`issue_practice.py records format pr-name-change pr=<PR の URL>` で 1 行目を作り、計画に書いた名前・実際の題名・変えた理由を本文に書いて、作業 Issue (自己管理 Issue ならその Issue) に記録のコメント `pr-name-change` を書く (本文の形は [record-comments.md](../../references/record-comments.md) の節「PR の名前を変えた理由の記録」)。計画の PR の名前は書き換えない。
   - PR の名前が無いとき (計画の表が、列が 6 つの古い形のとき) は、プロジェクトの規約に従って題名を決める。
   - 作業 Issue なら、報告 (`pr`、`pr=<PR の URL>`) を送る。管理セッションが、PR マージ計画の表に PR の URL を書く。
   - 自己管理 Issue なら、`issue_practice.py merge-plan show --issue <Issue>` の `sha256` を使って、`issue_practice.py merge-plan set-pr --issue <Issue> --work <Issue> --pr <PR の URL> --expect-sha256 <sha256>` で表に書く。計画に無い PR (表に行の無い PR) は、表に書かない。
   - 次の行の PR を作る前にこの PR のマージを待機するときは、待機する前に、この PR で満たした項目に、節「手順」の 4 のとおりにチェックを入れる。チェックが無いと、管理セッションがマージの前の確認で、この PR で満たすはずの項目がまだ満たされていないとして、利用者に質問するため。

## 計画と異なる PR

PR マージ計画は予定なので、根拠を示せば、計画と異なる PR を作ってよく、計画した PR を作らなくてもかまわない。計画と異なる PR が要るとわかった時期によって、次のように扱う。

| わかった時期 | 扱い |
| --- | --- |
| 作業を始める前 (最初の PR のブランチを作る前) | 影響の大きさを問わず、報告 (`merge-plan-change`) で計画の変更を頼み、管理セッションの判断があるまで待機する。管理セッションが計画を変えてから着手する。自己管理 Issue なら、このセッションがスキル `managing-issue-plan` で計画を変えてから着手する |
| 作業の途中 (PR を作ってみた結果) で、次の作業に影響する (ほかの作業 Issue の PR とのマージの順番に関わる。ほかの作業 Issue の行の「先にマージが要る PR」にある PR を作らないことにしたときも含む・変更が計画したマージ先に届かないか、届くのが次の作業の後になる) | 下の表の記録のコメントを書き、その URL を本文に書いて報告 (`merge-plan-change`) を送り、待機せずに続ける。管理セッションが、作業の完了後か PR のマージ後に計画を変える |
| 作業の途中で、次の作業に影響しない | 下の表の記録のコメントを書いて続ける。計画は変えない |

記録のコメントは、PR に対応する Issue (作業 Issue か自己管理 Issue) に書く。前もって利用者の承認は得ない。1 行目は `issue_practice.py records format <種類> <キー>=<値> ...` で作り、本文には根拠と経緯を書く (本文の形は [record-comments.md](../../references/record-comments.md) の節「計画と異なる PR の記録」)。クローズする前の検査は、この記録のコメントを読んで、表の行と PR を検査する。

| 計画と異なること | 記録のコメント |
| --- | --- |
| 表に行の無い PR を作った | `unplanned-pr` (`pr=<PR の URL>`)。作業 Issue なら、報告 (`pr`) より前に書く |
| 表の行の PR を作らないことにした | `planned-pr-skipped` (`planned-branch=<その行にある列「ブランチ」>`) |
| PR のブランチの名前を、表の行にある列「ブランチ」と違う名前にした | `branch-name-change` (`pr=<PR の URL> planned-branch=<その行にある列「ブランチ」>`)。報告 (`pr`) より前に書く |
| PR のマージ先を、表の行にある列「マージ先」と違うブランチにした | `base-change` (`pr=<PR の URL> base=<実際のマージ先>`) |

## 自己管理 Issue のとき

- 最初の指示は無い。手順 1 では、自己管理 Issue の本文の PR マージ計画 (`merge-plan show`) の表の行 (`rows`) を読む。行は 0 個以上で、どの行の作業 Issue もその Issue 自身。
- 着手するときに、自己管理 Issue に記録のコメント `session` (`role=self-managing`。形は [start-instruction.md](../../references/start-instruction.md) の節「起動の後の記録」) を書く。
- 報告は送らない。チェックを入れるのも、表に PR を書くのも、作業を始める前に計画を変えるのも、このセッションが行う。

## このスキルがしないこと

- 作業 Issue をクローズすること・PR マージ計画の表を書き換えること (自己管理 Issue の表の列「PR の URL」と、作業を始める前に自己管理 Issue の計画を変えることを除く)。それは管理セッションが行う。
- 切り出す Issue を作ること・クローズ条件を書き換えること。報告して、管理セッションと利用者の判断があるまで待機する。
- PR の本文に `Closes` を書くこと。
- 根拠のリンクの無いチェックを入れること。
