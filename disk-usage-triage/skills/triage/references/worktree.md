# アプリの worktree を案内する

スキル `triage` の [SKILL.md](../SKILL.md) で、次のときに読む。案内と判定の決め方の SSOT は計画 [docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md](../../../../docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md) の R33〜R36・KD5〜KD7・KTD12。

- 節「下の階層を一覧にする」で、`scan` の出力の `dedicated_list` が `worktree` のとき (`.claude/worktrees` の下の階層を一覧にしようとした)。
- 節「項目を選ぶ」で、`select add` の出力の `rejected` に、`app_worktree` が `true` の要素があるとき。
- 節「削除のシェルスクリプトを作る」で、`script create` の出力の `excluded` に、`app_worktree` が `true` の要素があるとき。
- 利用者が、アプリの worktree か残された worktree について依頼したとき (SKILL.md の本文の冒頭の段落)。
- 節「削除のシェルスクリプトを作る」で、`script create` の出力の `items` に、`kind` が `git-worktree` の項目があるとき (節「git の worktree を削除のシェルスクリプトに入れたとき」だけを行う)。

この文書で使う語:

- **アプリの worktree**: Claude Desktop が Code のセッションのために、リポジトリの下のディレクトリ `.claude/worktrees/` に作った worktree。
- **残された worktree**: アプリの worktree のうち、セッションをアーカイブしたときにコミットしていない変更があったために、アプリが消さずに残したもの。
- **git の worktree**: アプリが作ったものでない git の worktree (`git worktree add` で作ったもの)。一覧では「確認が要る」になり、削除のシェルスクリプトで `git worktree remove` で消す。
- **設定の画面**: Claude Desktop の設定の画面 (設定 › デスクトップアプリ › ストレージ。`/storage` で開く) の Clean up inactive sessions。名前は日本語の表示で確認したもの。

## 守ること

- アプリの worktree を、Claude は消さない。`rm`・`git worktree remove`・削除のシェルスクリプトでも消さない。消すのは利用者で、設定の画面で消す。例外は残された worktree で、節「残された worktree を消す」の手順で、利用者の同意を得てから消す。
- このスキルの手順では、MCP ツール `mcp__ccd_host__clean_up_worktrees` を呼び出さない。auto モードでは、承認のカードを出さずに消すことがあるため (計画の KD5)。
- MCP ツール `mcp__ccd_host__discard_kept_worktree` は、節「残された worktree を消す」の手順で、利用者が消すと回答したセッションだけに呼び出す。

## 案内する

1. 1 つの会話で 2 回目の案内なら、前に示した案内のとおりであることを短く伝えて終える。利用者が、量を測り直すよう依頼したときと、残された worktree を消すよう依頼したときは、手順 2 から行う。
2. ツール `ToolSearch` で、`select:mcp__ccd_host__get_storage_usage,mcp__ccd_host__discard_kept_worktree` を 1 回で読み込む。読み込むだけでは何も消えない。どちらも見つからなければ、節「Claude Desktop のセッションでないとき」を行って終える。
3. `mcp__ccd_host__get_storage_usage` を、引数 `refresh: true` を付けて呼び出す。付けないと、前に計算した値が返ることがあるため (計画の KTD12)。
4. 結果の `code.worktrees` から、次の表を作って示す。量は、一覧と同じく、1 GB を 1,000,000,000 バイトとして、1 GB 以上は GB、未満は MB の小数 1 桁で示す。
   | 内訳 | 数 | 量 | 説明 |
   | --- | --- | --- | --- |
   | アプリの worktree の全体 | `count` (リポジトリは `repo_count` 個) | `bytes` | |
   | セッションが使っているもの | `held_by_sessions_count` | `held_by_sessions_bytes` | 設定の画面で、長く使っていないセッションのものを消せる。アーカイブ後に残されたものを含む |
   | 新しいセッションのために用意してあるもの | `kept_ready_count` | `kept_ready_bytes` | アプリが再利用するか消すので、利用者が消すものではない |
   | アーカイブ後に残されたもの | `kept_dirty_count` | (結果に無い) | 節「残された worktree を消す」 |
5. 数と量は、このコンピューターのアプリの worktree 全体のものであることを伝える。項目を選ぼうとしたときは、その項目のリポジトリだけのものではないことも伝える。結果の `incomplete` が `true` なら、数字の一部しか測れていないことも伝える。
6. 残された worktree を除いて、アプリの worktree は Claude が消さず、利用者が設定の画面で消すことを伝える。
7. `kept_after_archive` が空でなければ、節「残された worktree を消す」を行う。
8. 利用者が設定の画面で消したと伝えたら、もう一度 `refresh: true` で呼び出し、手順 4 の表の前と後を示す。

## 残された worktree を消す

1. `kept_after_archive` の要素ごとに、セッションのタイトル (`title`)・worktree のパス (`worktree`)・残してからの日数 (`kept_days`) を示し、消したいセッションがあるかを質問する。利用者が選ばなければ、何もしない。
2. 利用者が選んだセッションの worktree ごとに、`git -C <worktree のパス> status --short --branch --untracked-files=normal` (読むだけ) を Bash ツールで実行し、コミットしていない変更のファイルと追跡していないファイルを示す。何が失われるかまで示すため。`--untracked-files=normal` を付けるのは、利用者の git の設定 `status.showUntrackedFiles` が `no` でも、追跡していないファイルを示すため。`--branch` を付けると、出力の 1 行目にブランチが示され、detached HEAD なら `## HEAD (no branch)` になる。detached HEAD なら、`git -C <worktree のパス> log --oneline HEAD --not --branches --tags --remotes` (読むだけ) も実行し、ブランチにもタグにも無いコミットを示す。
3. 選んだセッションごとに、消すかを質問する。そのときに、次のことを伝える。
   - コミットしていない変更と追跡していないファイルは失われ、戻せない。
   - git が無視するファイル (`.env`・ビルドの出力) も消える。
   - セッションはアーカイブのままで、ブランチは残る。
   - detached HEAD の worktree では、手順 2 で示したブランチにもタグにも無いコミットが、消した後にどこからもたどれなくなり、後で git gc が消す。残したいコミットがあれば、消す前に利用者が `git -C <worktree のパス> branch <ブランチの名前>` でブランチを作る。
   - アプリが承認のカード (セッション・worktree・コミットしていない変更の数) を出すので、カードでも承認する。
4. 利用者が消すと回答したセッションごとに、`mcp__ccd_host__discard_kept_worktree` を、引数 `session_id` だけを渡して 1 回ずつ呼び出す。`folder` は渡さず、そのセッションの残された worktree をすべて消す。利用者がカードで拒否したら、そのセッションの worktree は消えない。次のセッションに進む。
5. 呼び出した後に、`get_storage_usage` を `refresh: true` でもう一度呼び出し、案内の手順 4 の表の前と後を示す。

## Claude Desktop のセッションでないとき

端末の Claude Code と、SSH や WSL のセッションでは、`get_storage_usage` と `discard_kept_worktree` を使えない (計画の R33)。次のことを伝える。

- アプリの worktree の量と、残された worktree の削除は、Claude Desktop の Code タブのローカルのセッションからだけ扱える。
- アプリの worktree は、Claude Desktop の設定の画面で消す。

## git の worktree を削除のシェルスクリプトに入れたとき

`script create` の出力の `items` に、`kind` が `git-worktree` の項目があれば、次のことを伝える (計画の R36)。

- `git -c status.showUntrackedFiles=normal -c core.fsmonitor=false -c core.hooksPath=/dev/null -C <メインのリポジトリ> worktree remove <パス>` で消す。`--force` を付けないので、コミットしていない変更か追跡していないファイルがある worktree と、submodule を含む worktree と、ロックされた worktree は、git が消さずに失敗にする。`-c status.showUntrackedFiles=normal` は、利用者の git の設定 `status.showUntrackedFiles` が `no` でも、追跡していないファイルがある worktree を git が消さないようにする。
- git が無視するファイル (`.env`・`node_modules`・ビルドの出力) は、確認されずに消える。残したいファイルがあれば、実行する前に移す。
- git は、メインのリポジトリの設定と hook に書かれたコマンドを実行しうる。コマンドの `-c core.fsmonitor=false` と `-c core.hooksPath=/dev/null` は、その一部を無効にするだけで、すべてを実行させないようにはできない (計画の KTD12)。メインのリポジトリが、利用者が作ったものか信頼できるものでなければ、その項目を選ぶのをやめる ([SKILL.md](../SKILL.md) の節「項目を選ぶ」の手順 3)。
- ブランチのある worktree では、ブランチとコミットは、メインのリポジトリに残る。項目の理由が「ブランチなし (detached HEAD)」の worktree と、「ブランチを読めない」の worktree のうち detached HEAD のものでは、ブランチにもタグにも無いコミットが、消した後にどこからもたどれなくなり、後で git gc が消す。残したいコミットがあれば、実行する前に `git -C <worktree のパス> branch <ブランチの名前>` でブランチを作る。
- 項目の理由に書かれたメインのリポジトリも選んでいれば、`git worktree remove` を `rm` より前に実行する (計画の R43)。git が消さずに失敗した worktree は、その後の `rm` がメインのリポジトリを消すので、git の情報を失ったディレクトリとして残る (ファイルは残る)。ブランチとコミットも、メインのリポジトリと一緒に消える。
- 実行の直前に、作った時と同じディレクトリかを確認し、同じパスに作り直された worktree は実行しない。
- git の worktree の項目は、選んで削除のシェルスクリプトに入れても、利用者の「消してよい」として記録しない。
