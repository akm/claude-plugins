#!/usr/bin/env python3
"""分類の定数のテスト。

- 文書 `issue-practice/references/issue-categories.md` の分類の一覧の表の名前と識別子が、
  モジュール categories の定数 CATEGORIES と一致する (順序も)
- 文書 `issue-practice/references/issue-bodies.md` の分類ごとの「必ず書く節」の行が、定数 REQUIRED_SECTIONS と一致する。
  節「クローズ条件」を書かない分類が、定数 WITHOUT_CLOSING と一致する
"""

import os
import re
import unittest

from fakegh_case import HERE

from issue_practice import bodies, categories  # noqa: E402

DOC = os.path.join(HERE, "..", "references", "issue-categories.md")
BODIES_DOC = os.path.join(HERE, "..", "references", "issue-bodies.md")


def subsections(text, parent):
    """文書の見出し `## parent` の節を、見出し `### ` ごとに分けた本文の辞書。コードブロックの中の見出しでは区切らない。"""
    lines = text.split("\n")
    visible = bodies.outside_fences(lines)
    out, current, inside = {}, None, False
    for i, line in enumerate(lines):
        h = bodies.heading(line) if i in visible else None
        if h and h[0] == 2:
            inside, current = h[1] == parent, None
        elif inside and h and h[0] == 3:
            current = h[1]
            out[current] = []
        elif inside and current is not None:
            out[current].append(line)
    return {name: "\n".join(part) for name, part in out.items()}


class DocTest(unittest.TestCase):

    def test_list_table_matches_constants(self):
        with open(DOC, encoding="utf-8") as f:
            doc = f.read()
        table = doc.split("| 分類 | 識別子 | 意味の要点 |\n| --- | --- | --- |\n")[1].split("\n\n")[0]
        rows = re.findall(r"^\| ([^|`]+?) \| `([a-z]+)` \| [^|]+ \|$", table, re.MULTILINE)
        self.assertEqual(tuple((ident, name) for name, ident in rows), categories.CATEGORIES,
                         "文書の分類の一覧の表と categories.CATEGORIES が一致すること (順序も)")

    def test_required_sections_match_constants(self):
        with open(BODIES_DOC, encoding="utf-8") as f:
            parts = subsections(f.read(), "分類ごとの本文")
        self.assertEqual(list(parts), [name for _, name in categories.CATEGORIES], "分類ごとに小節があること (順序も)")
        documented, without_closing = {}, []
        for ident, name in categories.CATEGORIES:
            m = re.search(r"^必ず書く節: ((?:「[^」]+」)+)", parts[name], re.MULTILINE)
            if m:
                documented[ident] = tuple(re.findall(r"「([^」]+)」", m.group(1)))
            if "節「クローズ条件」は書きません" in parts[name]:
                without_closing.append(ident)
        self.assertEqual(documented, categories.REQUIRED_SECTIONS, "文書の「必ず書く節」の行と REQUIRED_SECTIONS が一致すること")
        self.assertEqual(tuple(without_closing), categories.WITHOUT_CLOSING)
        for ident, required in categories.REQUIRED_SECTIONS.items():
            self.assertEqual("クローズ条件" in required, ident not in categories.WITHOUT_CLOSING, ident)


if __name__ == "__main__":
    unittest.main()
