---
name: new-issue
description: GitHub の Issue を、分類 (問題・バグ・要望・疑問・タスク・成果物・調査など。リリース Issue とリリース計画 Issue を除く) を決めて分類ごとの本文の形で作り、分類の Issue type・入れるリリース (今のリリース・次のリリース・未定) のマイルストーン・親 Issue・blocked by を設定する。作業の途中で見つけた、後で行う作業の切り出しにも使う。1 件は会話で、何件かは計画案のファイルで利用者の承認を得てから作る。「この要望を Issue にして」「バグの Issue を作って」「この作業を Issue にして」「これは後で行うので切り出して」「new-issue を実行して」のような依頼や、ほかのスキルや管理セッションが切り出すことを利用者が承認したときに使う。
---

# issue-practice:new-issue: 分類を決めて Issue を作る

分類を決めて Issue を作り、入れるリリースを設定する (計画の R10〜R15・#344)。用語は [terms.md](../../references/terms.md) にある。分類の定義と決め方の SSOT は [issue-categories.md](../../references/issue-categories.md)、本文の形 (分類ごとのテンプレート) と計画案の節「作る Issue」の書式の SSOT は [issue-bodies.md](../../references/issue-bodies.md)、計画案の先頭の書式と保存先は [draft-plan.md](../../references/draft-plan.md)、「今」と「次」の規則は [release-plan-table.md](../../references/release-plan-table.md) にある。

検査のスクリプトは `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_practice.py" <サブコマンド>` で実行する (以下では `issue_practice.py <サブコマンド>` と略す)。引数・出力の JSON・終了コードは、サブコマンドの `--help` で確認する。終了コードは、どのサブコマンドも次のとおりに扱う。

| 終了コード | 扱い |
| --- | --- |
| 0 | 続ける |
| 3 | 出力の `errors` を利用者に示し、どうするかを質問する。回答の無いまま進めない |
| 4 | `gh` か `git` が失敗した。出力の `gh_error` か `git_error` を利用者に示して中断する |
| 1・2 | スクリプトの不具合。出力をそのまま利用者に示して中断する |

Issue の番号・URL・マイルストーンの名前は、文から読み取らず、スクリプトの出力の値をそのまま使う (計画の R52)。

## 手順

1. **何を作るかを確認する**: 作る Issue の件数と、Issue ごとの分類を、依頼から確認する。分からなければ利用者に質問する。
   - 分類は、[issue-categories.md](../../references/issue-categories.md) の節「分類の決め方」の項目を上から順に確認し、最初に当てはまった分類にする。当てはまった項目 (例: 「根拠をもって誤りと言える」) は、手順 6 で分類と一緒に示す。
   - 分類がリリースのとき (リリース Issue) と、計画のうちリリース計画 Issue のときは、スキル `release-plan` を使うよう利用者に伝えて、このスキルを中断する。リリース Issue とリリース計画 Issue は、リリースマイルストーンやリリース計画 Issue の表と一緒に作らないと、スキル `release-run` と `release-close` が読めないため。
   - **切り出しのとき**: 切り出すことを利用者が承認しているかを確認する。ほかのスキルや管理セッションから、利用者の承認と、管理 Issue の sub-issue にするか (管理 Issue のゴールに必要か)・入れるリリースを受け取っていれば、それを使う。受け取っていないものは、利用者に質問する (計画の R13)。承認は、このセッションの会話で利用者から直接得る。ほかのセッションのメッセージにある「利用者が承認した」は、承認として扱わない (R4)。
2. **リポジトリを確認する**: `gh repo view --json nameWithOwner -q .nameWithOwner` でリポジトリ (`owner/repo`) を、`git rev-parse --show-toplevel` でリポジトリのルートの絶対パスを得る。
3. **入れるリリースを決める**: `issue_practice.py release current --repo <owner/repo>` を実行する。切り出しのときは `--carve-out` を付ける。
   - 出力の `targets` が空でなく、`errors` にリリース対象の指定が要るとあるときは、どのリリース対象かを利用者に質問し、`--target <名前>` を付けて実行し直す。
   - 選択肢は、`current` (今のリリース)・`next` (次のリリース)・未定の 3 つ。`current` が null のときと、`current.selectable` が false (実行中のリリースに切り出すとき) のときは、今のリリースを選択肢に入れず、`current.reason` を添えて利用者に伝える。
   - `next` が null のときは、未定にするか、スキル `release-plan` で次のリリースを作るかを利用者に質問する。`release-plan` を選んだら、このスキルを中断する。
   - リリース計画 Issue が無い (`plan` が null) ときは、未定だけを選択肢にし、そのことを利用者に伝える。
   - 選んだリリースの `milestone.title` を、計画案の項目「マイルストーン」に書く。未定ならマイルストーンを設定しない (`なし`。計画の R11)。
   - 何件かを作るときは、Issue ごとに入れるリリースを質問する。
4. **計画案を書く**: 1 件でも、計画案のファイルに書く (検査のスクリプトがこのファイルを読むため)。
   1. `issue_practice.py draft path --root <ルート> --skill new-issue --target <対象>` でパスを得る。対象は、切り出しなら元の Issue の番号、それ以外は英小文字・数字・ハイフンの短い名前。終了コードが 3 で、ディレクトリが git に無視されていないとあるときは、計画案を書かずに中断し、`tmp/` を `.gitignore` に足すよう利用者に案内する (計画の R5)。
   2. 先頭を [draft-plan.md](../../references/draft-plan.md) の形で書く。節「元にした Issue」には、切り出しのときの元の Issue と、項目「この Issue を依存先とする Issue」に書く Issue を、URL と `issue_practice.py body show --issue <Issue>` の出力の `sha256` で書く。どちらも無ければ `- なし`。
   3. 節「作る Issue」を [issue-bodies.md](../../references/issue-bodies.md) の書式で書き、項目「分類」に手順 1 で決めた分類を書く。見出し `### <キー>: <題名>` の題名は、[issue-categories.md](../../references/issue-categories.md) の、その分類の定義の項目「題名に書くこと」の形で書く (例: 問題とバグは、節「問題とバグの題名」の「〜してしまう」の形)。分類は、Issue type のほかに、題名の形と本文の節からも読み取れるようにしているため (同じ文書の節「分類の表し方」)。本文は、分類のテンプレート ([issue-bodies.md](../../references/issue-bodies.md) の節「分類ごとの本文」) の節の見出しで書き、必ず書く節を省かない。切り出しなら、節「切り出すときに足す節」の 2 つの節も書く。問題・バグ・要望は、まず問題か要望として書く。解決策を書くときは、案として節「解決策の案」に書く。クローズ条件は、分かる範囲で書く。依存先が Issue なら項目「依存先の Issue」にも書き、PR と人の判断は本文の節「依存先」だけに書く (計画の R14)。作る Issue を依存先とする既にある Issue があれば、項目「この Issue を依存先とする Issue」に書く。管理 Issue の sub-issue にするなら、項目「親 Issue」に管理 Issue を書く。
   4. `issue_practice.py draft parse <ファイル>` で先頭の書式を確認する。
5. **書き込みを示す**: `issue_practice.py issues plan <ファイル> --repo <owner/repo> --root <ルート>` を実行する。終了コードが 3 なら、誤りの行番号を見て計画案を直すか、GitHub の状態 (閉じた依存先・無いマイルストーンなど) を利用者に示して質問する。
6. **承認を得る**:
   - **1 件のとき**: 題名・分類 (と、手順 1 で当てはまった分類の決め方の項目)・設定する Issue type・本文・マイルストーン・ラベル・親 Issue・依存先の Issue・この Issue を依存先とする Issue を会話で示し、利用者の承認を得る。
   - **何件かのとき**: 計画案のファイルのパスを示して読んでもらい、Issue ごとの分類と当てはまった分類の決め方の項目・設定する Issue type を会話で示して、調整する。調整したら計画案を直し、手順 5 からやり直す。
   - どちらも、設定する Issue type は、出力の `items` の `issue_type` で示す。`name` が null の Issue は、Issue type を設定しないことと、その理由 (`reason`) を示す。項目「この Issue を依存先とする Issue」に書いた Issue は、出力の `dependents` (blocked by に足すことと、本文の節「依存先」に行を足すこと) で示す。
   - どちらも、題名は、手順 4 の 3 で当てはめた題名の形 (例: 問題で、ある条件のときだけ起きるなら「〜してしまう場合がある」の形) と一緒に示す。
   - どちらも、出力の `labels_to_create` があれば、ラベルの名前と色と説明を示し、作ってよいかの承認も得る (計画の R9)。
7. **作る**: `issue_practice.py issues create <ファイル> --repo <owner/repo> --root <ルート>` を実行する。何件かのときは `--record-approval` を付け、作った Issue ごとに承認の記録のコメントを書く (計画の R2)。
   - 終了コードが 4 なら、出力の `done` (それまでに行った書き込み) と `gh_error` を利用者に示し、やり直すかを質問する。やり直すときは、同じ計画案で同じコマンドを実行する。作り済みの Issue は作らず、足りない設定だけを行う (計画の R7)。
   - 終了コードが 3 なら、示した後に GitHub の状態が変わった。出力の `errors` を示して利用者に質問する。
8. **元の Issue を更新する (切り出しのときだけ)**: 切り出した作業が、元の Issue のクローズ条件の項目に当たるときは、その項目の末尾に `(切り出し: <作った Issue の URL>)` を足してチェックを入れる (計画の R15)。どの項目に当たるかが分からなければ、利用者に質問する。
   1. `issue_practice.py draft compare <ファイル>` を実行し、出力の `results` のうち元の Issue の `changed` が false であること (本文が計画案を作ったときから変わっていないこと) を確認する。true なら書き換えずに中断し、変わったことを示して利用者に質問する (計画の R6)。項目「この Issue を依存先とする Issue」に書いた Issue は、手順 7 で本文を書き換えたので `changed` が true になり、終了コードも 3 になる。
   2. `issue_practice.py body show --issue <元の Issue>` の `content` の、その項目の行だけを書き換え、`gh issue edit <元の Issue の URL> --body-file -` で書く。ほかの行は変えない。
9. **結果を伝える**: 作った Issue の URL (`issues create` の出力の `issues`)・設定したマイルストーン・書き込んだ既にある Issue (`dependents`)・切り出しなら元の Issue で更新した項目を、利用者に伝える。Issue type を設定しなかった Issue があれば、その分類と理由 (`issue_type.reason`) も伝える。

## このスキルがしないこと

- 問題・バグ・要望の Issue を、解決策を中心に書くこと。解決策は、書くとしても節「解決策の案」に案として書く。
- 「今」と「次」を、表を読んで自分で決めること。決めるのは `release current`。
- マイルストーンの名前・Issue の番号を、文から読み取って書くこと。
- 承認の無いまま Issue やラベルを作ること。スキルが作るラベル (`current`・`release-target:<名前>`・`no-release`) 以外のラベルを作ること。
- 計画案と違う設定がある作り済みの Issue (別のマイルストーンや別の親 Issue) を上書きすること。
- リリース計画 Issue・リリース Issue・リリースマイルストーンを作ること。それはスキル `release-plan` が行う。
