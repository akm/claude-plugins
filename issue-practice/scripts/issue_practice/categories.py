"""Issue の分類の識別子と名前と、分類ごとの必ず書く節。

分類の定義の SSOT は、文書 `issue-practice/references/issue-categories.md`。必ず書く節の SSOT は、文書
`issue-practice/references/issue-bodies.md` と定数 REQUIRED_SECTIONS。テスト (ファイル `issue-practice/tests/test_categories.py`)
が、文書の分類の一覧の表と定数 CATEGORIES、文書の「必ず書く節」の行と定数 REQUIRED_SECTIONS が一致することを確認する。
"""

# 分類の識別子と名前の組。順序は文書の分類の一覧の表の順
CATEGORIES = (
    ("problem", "問題"),
    ("bug", "バグ"),
    ("request", "要望"),
    ("question", "疑問"),
    ("task", "タスク"),
    ("deliverable", "成果物"),
    ("research", "調査"),
    ("maintenance", "メンテナンス"),
    ("fix", "修正"),
    ("release", "リリース"),
    ("plan", "計画"),
    ("record", "記録"),
)

# 分類ごとの、本文に必ず書く節の見出し (レベル 2)。順序は文書 issue-bodies.md のテンプレートの順。
# リリースは無い (リリース Issue はスキル release-plan が作り、本文の形はスキル release-issue-plan の文書が決める)
REQUIRED_SECTIONS = {
    "problem": ("今の状態", "誰がどの場面で困るか", "クローズ条件"),
    "bug": ("今の状態", "誰がどの場面で困るか", "根拠", "誤っているもの", "クローズ条件"),
    "request": ("したいこと", "動機", "クローズ条件"),
    "question": ("疑問", "動機", "クローズ条件"),
    "task": ("行う作業", "動機", "クローズ条件"),
    "deliverable": ("作るもの・変えるもの", "行う作業", "動機", "クローズ条件"),
    "research": ("調べる対象と範囲", "動機", "クローズ条件"),
    "maintenance": ("行う作業", "変えずに保つこと", "動機", "クローズ条件"),
    "fix": ("行う作業", "この Issue で無くす範囲", "動機", "クローズ条件"),
    "plan": ("計画の対象", "決めた順番と範囲", "決めた根拠"),
    "record": ("記録すること", "経緯"),
}

# 節「クローズ条件」を書かない分類 (文書 issue-categories.md の計画と記録の定義)
WITHOUT_CLOSING = ("plan", "record")
