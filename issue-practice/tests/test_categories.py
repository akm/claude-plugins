#!/usr/bin/env python3
"""分類の定数のテスト。

- 文書 `issue-practice/references/issue-categories.md` の分類の一覧の表の名前と識別子が、
  モジュール categories の定数 CATEGORIES と一致する (順序も)
"""

import os
import re
import unittest

from fakegh_case import HERE

from issue_practice import categories  # noqa: E402

DOC = os.path.join(HERE, "..", "references", "issue-categories.md")


class DocTest(unittest.TestCase):

    def test_list_table_matches_constants(self):
        with open(DOC, encoding="utf-8") as f:
            doc = f.read()
        table = doc.split("| 分類 | 識別子 | 意味の要点 |\n| --- | --- | --- |\n")[1].split("\n\n")[0]
        rows = re.findall(r"^\| ([^|`]+?) \| `([a-z]+)` \| [^|]+ \|$", table, re.MULTILINE)
        self.assertEqual(tuple((ident, name) for name, ident in rows), categories.CATEGORIES,
                         "文書の分類の一覧の表と categories.CATEGORIES が一致すること (順序も)")


if __name__ == "__main__":
    unittest.main()
