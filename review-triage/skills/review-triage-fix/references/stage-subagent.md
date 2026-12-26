# フェーズを sub-agent で実行する

**このファイルが、`review-triage-fix` のフェーズ (調査 / 立案 / 修正。定義と手順との対応の SSOT は [SKILL.md](../SKILL.md) の「手順」の冒頭) を sub-agent で実行するときの、実行方法の決定・依頼文・呼び出し元の検証の SSOT。** フェーズの中身の規範 (調査の 2 方向・束ねる基準・順序・検証の観点 A〜F・機械検査の関門・1 問題 1 コミット) は [SKILL.md](../SKILL.md) の手順と references/ 配下の各文書が SSOT で、ここでは言い直さない。sub-agent で実行しても、そのフェーズの規範は変わらない。設定と引数の様式・優先順位・値の検査は [arguments.md](arguments.md) と [project-config.md](../../review-triage/references/project-config.md) の「`fix`」が SSOT。agent 定義 (`review-triage/agents/fix-stage.md`。フェーズにも effort にもよらず、この 1 つを使う) の中身はその定義が SSOT。

## なぜフェーズごとに sub-agent に出せるか

- **フェーズのあいだの受け渡しは記録 YAML だけ** (SKILL.md の前提知識)。フェーズの結果は記録に書いてから次のフェーズに渡すので、フェーズをどこで実行しても、次のフェーズは記録の状態だけから続けられる。
- **フェーズごとに model と effort を選べる。** 調査は広く読むフェーズ、修正はコミットまで行うフェーズで、向く model と effort が違う。
- **既定はどのフェーズもセッション内** (現行と同じ)。sub-agent に出すのは、設定か引数で選んだフェーズだけ。

モデルを指す語は [review-invocation.md](../../review-triage-loop/references/review-invocation.md) の「実効モデル」と同じ 2 つだけ。**指定** (設定 `fix.stages.<フェーズ>.model` / 引数 `--stage` に書かれた生の表記) と **実効モデル** (指定を解決した後、呼び出し時に `model` に渡す値) である。effort の**指定** (設定 `fix.stages.<フェーズ>.effort` / 引数の `:<effort>`) は別の値に解決せず、下の「effort の渡し方」のとおり渡す。

## フェーズと手順・文書の対応

| フェーズ | 名前 (設定・引数) | sub-agent に含める手順 (番号の SSOT は [SKILL.md](../SKILL.md) の「手順」の直下にあるフェーズと手順の対応) | フェーズの規範 (references/) | 進める状態 |
| --- | --- | --- | --- | --- |
| 調査フェーズ | `investigate` | 調査フェーズの手順のうち、**末尾の「立案者の選択」は含めない。** 人間に問うのは呼び出し元のセッション | [grouping.md](grouping.md)・[investigation.md](investigation.md)・[doc-fix-form.md](doc-fix-form.md) | 覆われていない採択 → `plans` (`status: investigated`) か `plan_ref` |
| 立案フェーズ | `plan` | 立案フェーズの手順 | [fix-decision.md](fix-decision.md)・[ordering.md](ordering.md)・[doc-fix-form.md](doc-fix-form.md) | `investigated` → `pending` か `awaiting-human` |
| 修正フェーズ | `fix` | 修正フェーズの手順のうち、**報告と `doc-dag` の確認は含めない。** 呼び出し元のセッションで行う | [committing.md](committing.md)・[verification.md](verification.md) | `pending` → `done` (`sha`) か `done-external` |

全フェーズに共通して読ませる文書: [SKILL.md](../SKILL.md) (該当の手順と「原則」)、[record-schema.md](../../review-triage/references/record-schema.md) (記録の様式・状態・コミット節)、[project-config.md](../../review-triage/references/project-config.md) (設定のキーの意味)。

手順 1 (入力を読む・対象の解決・人間の回答の反映) はどのフェーズにも含めず、呼び出し元のセッションで行う。

## 実行方法の決定

フェーズごとに「セッション内か sub-agent か」を決め、sub-agent なら渡す effort と実効モデルを決める。値の優先順位 (引数 > 設定 > 既定) と値の検査の SSOT は [arguments.md](arguments.md)。ここは決定の結果を求める規則だけを持つ。

1. **セッション内か sub-agent か**: 引数 `--stage <フェーズ>` があれば、値が `session` ならセッション内、それ以外は sub-agent。無ければ設定 `fix.stages.<フェーズ>.subagent` (`true` なら sub-agent)。どちらにも無ければセッション内。
2. **渡す effort** (sub-agent のとき): effort の指定から下の「effort の渡し方」で決める。
3. **実効モデル** (sub-agent のとき): モデルの指定から下の「実効モデルの解決」で決める。
4. **N+1 回目以降の立案フェーズは、この決定を使わない。** 手順 4 の「立案者の選択」の回答が優先する。設定 `fix.stages.plan` と引数 `--stage plan` は使わず、指定があれば「使わなかった」と報告に書く。調査フェーズと修正フェーズの決定は回の番号に関わらず使う。

**決定は手順 1 で 3 つのフェーズについてまとめて行い、報告 (手順 8) に書く。** フェーズの直前に決めると、後のフェーズの設定や引数の誤りに前のフェーズを実行した後で気づく。

### effort の渡し方 (SSOT)

| effort の指定 | Agent ツールの引数 `effort` |
| --- | --- |
| 未設定 (空) | 渡さない。effort は Claude Code が決める。環境変数 `CLAUDE_CODE_SUBAGENT_EFFORT` やセッションの effort などから決まり、順序と条件は、公式ドキュメントの [Choose an effort level](https://code.claude.com/docs/en/sub-agents#choose-an-effort-level) にある |
| `low` / `medium` / `high` / `xhigh` / `max` | 指定をそのまま渡す |

- 立案者の選択で指定された effort は、上の表に無い値か、Agent ツールに引数 `effort` が無ければ、渡せないとする。渡せないときの扱いは、[SKILL.md](../SKILL.md) の手順 4 の B と C。
- **報告の effort は、渡した値を書く** (渡さなかったら「指定なし」)。sub-agent は自分の effort を確認できないので、自己申告を根拠にしない。

**限界**: 値の検査では、実効モデルがその effort に対応していない (受け付けない、または別の値として扱われる) ことは検出できない。環境変数 `CLAUDE_CODE_EFFORT_LEVEL` があれば、渡した値や、渡さなかったときに Claude Code が決める値よりそれが優先されることも検出できない。

### 実効モデルの解決

Agent ツールの `model` は、モデルの別名 (`opus` / `sonnet` のような、版を含まない短い名前) の列挙で受ける。**列挙に無い表記は、別名に置き換わるのではなく入力エラーになりうる。** 列挙は環境 (Claude Code の版) で決まるので、ここに写さない。起動するセッションが Agent ツールの定義で確認する。

| 指定 | 実効モデル |
| --- | --- |
| 未設定 (空) | 呼び出し元 (このセッションが動いているモデル) の別名 |
| 別名 (列挙にある表記) | そのまま |
| 名前 (`claude-opus-5` のような、版を含む表記) | その名前のうち版を除いた部分が列挙にあれば、その別名 |
| 上のいずれにも解決できない | **中断して報告する** (指定と、それが引数と設定のどちらから来たかを添える)。推測で別名を選ばない |

**sub-agent には実効モデルを `model` として必ず明示して渡す。** [review-invocation.md](../../review-triage-loop/references/review-invocation.md) の「G0 より後の規則」と同じ理由による。省略すると agent 定義・環境変数・親のモデルの順で解決され、呼び出し元が知らないモデルで実行されうる。指定が未設定でも省略しない。

## 起動の形

- **Agent ツール**で、`subagent_type` に `review-triage:fix-stage`、`model` に実効モデル、`prompt` に依頼文 (下の雛形を埋めたもの) を渡す。effort の指定があれば、`effort` に渡す (「effort の渡し方」)。
- **sub-agent が完了し、「呼び出し元の検証」が通るまで、次のフェーズに進まない。** Agent ツールに引数 `run_in_background` があれば `false` を渡す。結果が同じターンで返らないとき (引数が無いデスクトップアプリなど) は、ほかの作業をせずにターンを終え、この sub-agent の報告のメッセージか完了の通知を受けるまで、フェーズを進めない。受けたら検証から続ける。両方が届くことがあるので、検証を始めた後に届いた方では何もしない。
- **フェーズは逐次で、同時に実行する sub-agent は 1 つ。** 記録 YAML を複数の sub-agent が同時に書くと、後から書いた sub-agent が先の結果を消す。
- **`isolation` は渡さない。** フェーズは呼び出し元と同じ作業ツリーで実行される。修正フェーズのコミットと記録の更新が呼び出し元の HEAD に載る必要があり、agent 定義が `isolation` を持たないのも同じ理由。
- **停止した sub-agent を再開しない** (追加の指示を送らない)。途中で中断したフェーズは、記録の状態から新しいフェーズの実行として始める。再開に必要な情報は記録にあり、停止した sub-agent の文脈には無い (SKILL.md の前提知識「フェーズのあいだの受け渡しは記録 YAML だけ」)。
- **sub-agent を起動する前に記録の写しを取らない。** 記録はブランチ単位で短命で、壊れれば呼び出し元の検証が検出し、人間が直す。記録のディレクトリを git の追跡内にしている利用者は git で戻せる。写しは記録のディレクトリにファイルを増やし、検査の対象の扱いを決める必要を生むので、費用に見合わない。

## 依頼文

[review-request-template.md](../../review-triage/references/review-request-template.md) と同じ流儀で書く。**値は依頼文に書き、sub-agent に自分で別の値を選ばせない。報告の様式を定め、様式のとおり報告させる。禁止事項を節にして書く。** 雛形の `{{…}}` を埋め、埋め残しが無いことを確認してから渡す。雛形の各節はそのまま写し、生成のたびに言い直さない。

### 運ぶもの

| 埋める箇所 | 値 |
| --- | --- |
| `{{stage_name}}` / `{{steps}}` | フェーズの名前 (調査・立案・修正) と、そのフェーズの手順の範囲 (手順の範囲は [SKILL.md](../SKILL.md) のフェーズと手順の対応から写す。「フェーズと手順・文書の対応」の除外を引いた範囲) |
| `{{record_path}}` | 記録 YAML の絶対パス |
| `{{config_path}}` | 設定ファイル `.claude/akm-claude-plugins/review-triage/config.json` の絶対パス |
| `{{repo_dir}}` / `{{branch}}` | `git rev-parse --show-toplevel` / 現在のブランチ名 |
| `{{round}}` | 対象の回の番号 (記録の `runs` の要素数) |
| `{{targets}}` | 手順 1 で解決した対象。調査フェーズ: 覆われていない採択の回と `id`。立案フェーズ: `status: investigated` の問題の回と `problem_id`。修正フェーズ: `status: pending` の問題の回と `problem_id` |
| `{{consider_design_change}}` | 設計・仕様変更を含めて検討するか (`true` / `false`)。N+1 回目以降の立案フェーズなら `true`、それ以外 (調査フェーズ・修正フェーズと、N 回目までの立案フェーズ) は `false`。**N+1 回目以降かどうかを sub-agent に計算させない。** N の決め方は呼び出し元にしか無い |
| `{{skill_md_path}}` / `{{record_schema_path}}` / `{{project_config_path}}` / `{{stage_references}}` | 読ませる文書の絶対パス (「フェーズと手順・文書の対応」)。**プラグインの展開先の絶対パスで書く。** 依頼文を書くセッションは自分のスキルの配置先 (この SKILL.md を読んだディレクトリ) を知っている。相対パスは sub-agent の作業ディレクトリ (リポジトリ) から解決できない |
| `{{human_decides_all}}` | すべての問題について人間が決めるか (`true` / `false`)。手順 4 で立案者 C を選んだ回の立案フェーズなら `true`、それ以外は `false`。`true` のときの規則の SSOT は [SKILL.md](../SKILL.md) の手順 5。**C を選んだかどうかを sub-agent に判断させない。** 立案者の選択は呼び出し元にしか無い |
| `{{stage_prohibitions}}` | 下の「フェーズごとの禁止事項」の該当するフェーズの項目 |

### 運ばないもの

- **指摘や計画の中身の言い直し。** 記録が SSOT で、sub-agent は記録から読む。依頼文に写すと、写し間違いがフェーズの前提になる。
- **回数の閾値 N、対象の回が N+1 以上かどうか、立案者の選択の回答。** フェーズが受け取るのは「設計・仕様変更を含めて検討するか」と「すべての問題について人間が決めるか」の真偽だけ。

### フェーズごとの禁止事項

全フェーズに共通:

- `git push` しない。
- 記録に行内コメント (` #` 以降) を書かない。YAML は「半角スペース + `#`」以降をコメントとして取り除くので、値が警告なく切り詰められる。
- `status: awaiting-human` の問題を扱わない (修正を実装せず、記録も書き換えない)。人間に返した判断を代わりに決めない。
- 指示されたフェーズの前後のフェーズに進まない。
- sub-agent を入れ子で立てた場合、その結果も検証してから使う。
- 人間に問えない。人間の判断が要るものは、記録の該当の問題を `status: awaiting-human` にして `options` に案とトレードオフを書き (案ごとに行を分け、行の先頭にラベルを書く)、報告に残す。**ただしフェーズごとの項目が優先する。** 調査フェーズは下のとおり選択待ちにしない。
- 案のパッチ (`option_patches`) を作らない・書かない。パッチは呼び出し元が作る ([SKILL.md](../SKILL.md) の「案のパッチ」)。そのため、選択待ちにした問題の案の要素が `option_patches` に無いという記録の検査の報告は、呼び出し元がパッチを作るまで出る。**この報告だけなら失敗として扱わず**、報告の「通した関門と結果」にそのまま書く。

調査フェーズ・立案フェーズ:

- 記録 YAML と生成サマリ以外のファイルを作らない・変えない・消さない。
- コミットしない。**記録のコミットも含む。** 記録のディレクトリが git の追跡内でも、コミットは呼び出し元が検証の後に行う。
- 調査フェーズは `approach` と `order` を書かない (`investigated` の条件の SSOT は record-schema.md の `plans[]` の表)。立案フェーズは記録の外のファイルを変えない。
- 調査フェーズは手順 4 の末尾の「立案者の選択」を行わない。回の番号と回数の閾値 N を比べず、人間に質問せず、問題を `status: awaiting-human` にしない。調査フェーズの結果はすべて `status: investigated` で返す (立案者の選択は呼び出し元のセッションが行う)。**束ね方や直し方に人間の判断が要ると思ったときも選択待ちにせず**、`investigated` で返す。**調べた事実は記録の `investigation` に書き、判断が要るという見解は報告に書く** (見解の記載先は下の「報告の様式」の「できなかったこと」。様式に項目を足さない)。次のフェーズに渡るのは記録だけで (SKILL.md の前提知識)、記録に見解を書く欄は無い (様式の SSOT は [record-schema.md](../../review-triage/references/record-schema.md) の調査の表)。**立案フェーズは記録の事実から判断する。** 見解は、報告を読む呼び出し元と人間のためのものである。

修正フェーズ:

- 対象 (`{{targets}}`) 以外の問題を直さない。
- `chosen_option` のある問題は、`approach` の文からではなく、その案のパッチを当てて直す ([SKILL.md](../SKILL.md) の「案のパッチ」の「当て方」)。パッチが当たらないときと、当てた後に検証を通らないときは、「当て方」のとおり `chosen_option` を消して `status: awaiting-human` に戻し、報告の「できなかったこと」に書く。パッチは作り直さない (呼び出し元が作る)。
- 1 問題 1 コミット。各コミットの前に、設定の `gates` の関門と観点 A〜F を通す (SSOT は committing.md・verification.md)。
- コミットしたら記録の該当の問題を `status: done`・`sha` に更新する。区切り (全問題の完了、または中断) で、記録のディレクトリが git の追跡内なら記録とサマリをコミットする (分け方の SSOT は record-schema.md のコミット節)。**未コミットの変更を残して返らない。**
- 手順 8 (報告)・手順 9 (`doc-dag`)・手順 10 (説明の HTML) を行わない。

### 雛形

````markdown
# review-triage-fix のフェーズの依頼: {{stage_name}}フェーズ — {{branch}} の {{round}} 回目

この依頼文は、スキル `review-triage-fix` (採択したレビュー指摘を原因で束ねて直すスキル) が、フェーズを sub-agent で実行するために書いたものである。受け取った sub-agent はこの依頼文と「読む文書」だけを読んで、指示されたフェーズを 1 つ実行し、結果を記録 YAML に書き、「報告の様式」のとおり報告する。依頼文の作り方と呼び出し元の検証の SSOT は `review-triage-fix` の `references/stage-subagent.md`。受け取った sub-agent が読む必要は無い。

## 値 — この値で動く。自分で別の値を選ばない

- フェーズ: {{stage_name}}フェーズ — SKILL.md の手順 {{steps}} の範囲。ただし「禁止事項」に挙げた部分は、この範囲の手順にあっても行わない。前後のフェーズに進まない。
- 記録 YAML: `{{record_path}}`
- 設定ファイル: `{{config_path}}` — `record_dir`・`gates`・`triage_check_command`・`triage_summary_command` はここから読む
- リポジトリ: `{{repo_dir}}` / ブランチ: `{{branch}}`
- 対象の回: {{round}} (記録の `runs` の要素数)。新しく書く `plans` は、その採択が属する回に置く (別の回の採択を同じ原因で束ねるときは、束ね先の問題に `plan_ref` を書く。規則の SSOT は record-schema.md の `finding_ids` と `plan_ref` の行)。
- 対象: {{targets}}
- 設計・仕様変更を含めて検討する: {{consider_design_change}} — この値をそのまま使う。回の番号から自分で判断しない。
- すべての問題について人間が決める: {{human_decides_all}} — この値をそのまま使う。`true` なら、修正方法を決めず、対象のすべての問題について `options` に案とトレードオフを書いて `status: awaiting-human` にする。

## 読む文書 (絶対パス)

- `{{skill_md_path}}` — 手順 {{steps}} と「原則」。他の手順は行わない。
- `{{record_schema_path}}` — 記録の様式・状態・コミット節
- `{{project_config_path}}` — 設定のキーの意味
- フェーズの規範: {{stage_references}}

指摘と計画の中身は記録 YAML が SSOT で、この依頼文には写していない。記録から読む。

## 禁止事項

{{stage_prohibitions}}

## 報告の様式

最後に、次の 7 項目をこの順で、地の文ではなく箇条書きで返す。**項目を足さず、省かない。** 分からない項目は「不明」と書き、推測で埋めない。

- 動いているモデル: (自分がどのモデルで動いているか。環境が与える情報から書く。推測しない)
- フェーズ: {{stage_name}}
- 書いた問題: (回と `problem_id` と、進めた状態。調査フェーズは書いた `plan_ref` も)
- コミット: (`problem_id` → 短縮 SHA の一覧。コミットしないフェーズは「無し」)
- 通した関門と結果: (実行したコマンドごとの成否。`triage_check_command` の成否を含む。実行していないものは「実行していない」)
- できなかったこと: (フェーズの中で行えなかったこと、`status: awaiting-human` にした問題、途中で中断した理由、調査フェーズで束ね方や直し方に人間の判断が要ると見たときはその見解。無ければ「無し」)
- HEAD と作業ツリー: (フェーズの前後の HEAD の短縮 SHA。記録のディレクトリの外に変更が無いこと。修正フェーズは未コミットの変更が無いこと)
````

## 呼び出し元の検証 (フェーズが返ったら必ず)

**sub-agent の報告は要約であって、判定の材料は記録 YAML と git の状態である。結果は検証してから反映する** ([premise-check.md](../../review-triage/references/premise-check.md) と同じ原則。上流の結果を追認せず、自分で確認する)。

フェーズを起動する前に控えるもの: HEAD の SHA と `git status --porcelain` の出力。**修正フェーズの前は、作業ツリーに未コミットの変更が無いことを確認する** (あれば始めずに報告する)。フェーズの後の「未コミットの変更が無い」の確認が、フェーズの前からあった変更とフェーズが残した変更を区別できないため。

全フェーズに共通:

1. **報告が様式のとおりか** — 項目の不足・様式に無い項目・「不明」の項目。
2. **記録 YAML を再度読み込み、パッチを作る問題があれば作ってから、設定の `triage_check_command` を実行する** (パッチを作るのは、立案フェーズが `status: awaiting-human` にした問題と、修正フェーズでパッチが当たらずに選択待ちに戻った問題。作り方の SSOT は [SKILL.md](../SKILL.md) の「案のパッチ」)。パッチを作る前に実行すると、sub-agent がパッチを書かないことによる報告で失敗する (未設定なら実行していないことを報告に書く。[project-config.md](../../review-triage/references/project-config.md) を参照)。
3. **モデルの突き合わせ** — 報告の「動いているモデル」が実効モデルの指すモデルと同じか。比べ方の SSOT は [review-invocation.md](../../review-triage-loop/references/review-invocation.md) の「モデルの名前の比べ方」。**一致しなければ人間に報告する** ([review-request.md](../../review-triage/references/review-request.md) の「値で明記し、報告させる」の規則と同じ。sub-agent で変わった値を、依頼どおりの値として報告しないため)。
4. **effort** — 報告には、渡した effort を書く (「effort の渡し方」)。

フェーズごとに確認すること:

| フェーズ | 状態の遷移 | HEAD と作業ツリー |
| --- | --- | --- |
| 調査フェーズ | `{{targets}}` の採択がすべて `plans` (`status: investigated`) か `plan_ref` で覆われた。`investigated` に `investigation` がある (検査が報告する)。`investigated` に `approach`・`order` が無い (検査が報告する) | HEAD がフェーズの前と同じ。`git status --porcelain` の差分が記録のディレクトリ (`record_dir`) 配下だけ |
| 立案フェーズ | `{{targets}}` の `investigated` がすべて `pending` か `awaiting-human` に進んだ。`awaiting-human` に `options` と、呼び出し元が作った `option_patches` がある (検査が報告する)。`investigated` のまま残った問題があれば、理由が報告の「できなかったこと」にある | 同上 |
| 修正フェーズ | `{{targets}}` の `pending` が `done` (`sha`) か `done-external` に進んだか、パッチが当たらないか当てた後に検証を通らずに `awaiting-human` に戻った (理由が報告の「できなかったこと」にある)。**`done` の各 `sha` が HEAD の履歴にある** (`git merge-base --is-ancestor <sha> HEAD`)。`pending` のまま残った問題があれば、理由が報告にある (区切りでの中断は失敗ではない。次の再開が修正フェーズから続ける) | **作業ツリーに未コミットの変更が無い** (`git status --porcelain` が空)。**最終 HEAD で設定の `gates` を 1 度実行する。** sub-agent がコミットごとに通したと報告していても、呼び出し元は最終状態を自分で確認する。`gates` が未設定なら、実行していないことを報告に書く |

検証が通ったら次のフェーズに進む (調査フェーズの後は、手順 4 の末尾の「立案者の選択」を呼び出し元のセッションで行ってから)。

## 失敗時

次のどれかなら、**中断して、検査の出力と sub-agent の報告を一緒に人間に報告する。** 再試行しない。セッション内に切り替えて続けない。停止した sub-agent を再開しない。

- 記録の検査 (`triage_check_command`) が失敗した
- 記録を書かずに返った (状態が進んでいない、`{{targets}}` が覆われていない)
- 指示されたフェーズの範囲を越えた (調査フェーズ・立案フェーズで記録のディレクトリの外が変わった、HEAD が変わった。修正フェーズで対象外の問題を直した、未コミットの変更が残った)
- 報告が様式に合わない、動いているモデルが実効モデルと一致しない
- 修正フェーズの `done` の `sha` が HEAD の履歴に無い、最終 HEAD で `gates` が失敗した

**再試行しない理由**: 同じ依頼文で実行しても同じ結果になりやすく、壊れた記録の上に 2 度目の結果が重なる。**セッション内に切り替えない理由**: 実行方法は手順 1 で決めて報告するもので、失敗を契機に呼び出し元が変えると、報告した実行方法と実態が一致しなくなる。壊れた記録は人間が直す (記録のディレクトリが git の追跡内なら git で戻せる)。

## 記録のディレクトリが git の追跡内のとき

- **調査フェーズ・立案フェーズの後**: 検証が通ったら、**呼び出し元が**記録とサマリをコミットする (分け方の SSOT は [record-schema.md](../../review-triage/references/record-schema.md#コミット) のコミット節)。sub-agent はコミットしない (禁止事項)。
- **修正フェーズ**: 現行の手順 7 どおり、区切りで sub-agent が記録とサマリをコミットする。呼び出し元は未コミットの変更が無いことを確認する (上の表)。
- 追跡外 (既定のディレクトリ) では、どのフェーズでも記録のコミットは無い。

## フェーズの実行情報は報告に書き、記録には残さない

手順 8 の報告に、フェーズごとに「セッション内か sub-agent か」を書き、sub-agent なら effort (渡した値)・実効モデル (と sub-agent が申告したモデル) を書く。**記録 YAML には書かない。** 記録の様式を変えないため。セッションが切れた後の再開では実行方法の出所が失われるが、再開は記録の状態から新しいフェーズとして始め、N+1 回目以降なら立案者の選択を再度求める (SKILL.md の手順 1) ので、判断には影響しない。
