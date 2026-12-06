"""Issue の分類の識別子と名前。

分類の定義の SSOT は、文書 `issue-practice/references/issue-categories.md`。
テスト (ファイル `issue-practice/tests/test_categories.py`) が、文書の分類の一覧の表と定数 CATEGORIES が一致することを確認する。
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
