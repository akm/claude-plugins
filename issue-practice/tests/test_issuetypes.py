#!/usr/bin/env python3
"""既にある Issue に Issue type を付けるサブコマンドのグループ issue-types のテスト (#344 の 3 つ目の PR)。

開いている Issue の一覧は、偽の gh (ファイル `issue-practice/tests/fake-gh`) で、確認用のリポジトリで取った固定データを返して読む。
Issue type の付いた Issue・付いていない Issue・閉じた Issue・PR が混ざる場合は、状態を持つ偽の GitHub
(ファイル `issue-practice/tests/fakegithub.py`) で確認する。計画案の節「Issue type を付ける Issue」は、文字列と一時ファイルで確認する。
"""

import os
import tempfile
import unittest
from unittest import mock

from fakegh_case import FakeGhCase, fixture_json
from fakegithub import FakeGitHub

from issue_practice import categories, gh, issuetypes  # noqa: E402

SANDBOX2 = "akm/issue-practice-sandbox2"
HERE = os.path.dirname(os.path.abspath(__file__))

TABLE = """| Issue | 題名 | 分類 | 決め方の項目 |
| --- | --- | --- | --- |
| #12 | 設定ファイルが無いと終了してしまう | 問題 | 1.2 困っている状態を無くしたい |
| #15 | a \\| b を分けたい | 要望 | 2 したいことができる状態にしたい |
| #3 | 版を公開する |  リリース  |  |
"""

PLAN = f"""# 計画案: 開いている Issue に Issue type を付ける

## 元にした Issue

- なし

## Issue type を付ける Issue

説明の文。

{TABLE}
後ろの説明の文。

## メモ

| Issue | 題名 | 分類 | 決め方の項目 |
"""


class FetchOpenTest(FakeGhCase):
    """開いている Issue を Issue type と一緒に読むこと (関数 fetch_open)。"""

    def listing(self, stdout):
        self.responses([{"prefix": ["issue", "list"], "stdout": stdout}])

    def test_reads_open_issues_without_type(self):
        self.listing({"fixture": "sandbox2-issue-list-open-types"})
        found, failure = issuetypes.fetch_open(SANDBOX2)
        self.assertIsNone(failure)
        numbers = sorted(i["number"] for i in fixture_json("sandbox2-issue-list-open-types"))
        self.assertEqual([i["number"] for i in found], numbers, "番号の小さい順に並べる")
        self.assertTrue(all(i["issue_type"] is None for i in found))
        self.assertEqual(self.recorded(), [["issue", "list", "-R", SANDBOX2, "--state", "open", "--json",
                                            "number,url,title,issueType", "--limit", "1000"]])

    def test_reads_issue_type_name(self):
        # 固定データ sandbox2-issue-list-closed-types は --state closed で取ったもの。Issue type の付いた Issue の応答の形を
        # 確認するために使う
        self.listing({"fixture": "sandbox2-issue-list-closed-types"})
        found, failure = issuetypes.fetch_open(SANDBOX2)
        self.assertIsNone(failure)
        types = {i["number"]: i["issue_type"] for i in found}
        self.assertEqual([types[n] for n in (36, 37, 38, 39, 40)], ["Task", None, "Request", "Bug", "Research"])
        self.assertEqual(found[0]["url"], "https://github.com/akm/issue-practice-sandbox2/issues/1")

    def test_list_reaching_limit_is_failure(self):
        self.listing([{"number": n, "url": f"https://github.com/o/r/issues/{n}", "title": "t", "issueType": None}
                      for n in range(1, issuetypes.LIST_LIMIT + 1)])
        found, failure = issuetypes.fetch_open("o/r")
        self.assertIsNone(found)
        self.assertIn("すべては読めていない", failure["json_error"])

    def test_unexpected_shape_is_failure(self):
        cases = ({"number": 1},
                 [{"number": 1, "url": "u", "title": "t", "issueType": "Bug"}],
                 [{"url": "u", "title": "t", "issueType": None}])
        for stdout in cases:
            with self.subTest(stdout=stdout):
                self.listing(stdout)
                found, failure = issuetypes.fetch_open("o/r")
                self.assertIsNone(found)
                self.assertIn("Issue の配列ではない", failure["json_error"])

    def test_gh_failure(self):
        os.environ["FAKE_GH_MODE"] = "network"
        found, failure = issuetypes.fetch_open("o/r")
        self.assertIsNone(found)
        self.assertTrue(gh.failed(failure))


class ListOpenTest(unittest.TestCase):
    """Issue type の付いた Issue と付いていない Issue が混ざるリポジトリで、一覧と、Issue type の無い Issue を返すこと。"""

    def setUp(self):
        self.gh = FakeGitHub("o/r")
        patcher = mock.patch.object(gh, "run", self.gh.run)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_untyped_is_open_issues_without_type(self):
        untyped = self.gh.add_issue("付いていない")
        typed = self.gh.add_issue("付いている")
        self.gh.issues[typed]["issue_type"] = "Bug"
        self.gh.add_issue("閉じた", state="CLOSED")
        self.gh.add_pr()
        listed, failure = issuetypes.list_open("o/r")
        self.assertIsNone(failure)
        self.assertEqual([(i["number"], i["issue_type"]) for i in listed["issues"]], [(untyped, None), (typed, "Bug")],
                         "閉じた Issue と PR は含めない")
        self.assertEqual(listed["untyped"], [untyped])


class CliTest(FakeGhCase):
    """サブコマンド issue-types list の出力と終了コード。"""

    def test_list(self):
        self.responses([{"prefix": ["issue", "list"], "stdout": {"fixture": "sandbox2-issue-list-open-types"}}])
        code, out, _ = self.cli("issue-types", "list", "--repo", SANDBOX2)
        self.assertEqual(code, 0)
        self.assertEqual(out["repo"], SANDBOX2)
        self.assertEqual(out["untyped"], [i["number"] for i in out["issues"]])
        self.assertEqual(out["errors"], [])

    def test_bad_repo(self):
        code, out, _ = self.cli("issue-types", "list", "--repo", "not-a-repo")
        self.assertEqual(code, 3)
        self.assertTrue(out["errors"])
        self.assertEqual(self.recorded(), [], "--repo の形が違えば gh を実行しない")

    def test_gh_failure(self):
        os.environ["FAKE_GH_MODE"] = "network"
        code, out, _ = self.cli("issue-types", "list", "--repo", "o/r")
        self.assertEqual(code, 4)
        self.assertIn("gh_error", out)


class ParseTableTest(unittest.TestCase):
    """計画案の節「Issue type を付ける Issue」の表を読むこと (関数 parse_table)。"""

    def test_valid(self):
        parsed = issuetypes.parse_table(PLAN)
        self.assertEqual(parsed["errors"], [])
        self.assertEqual(parsed["rows"], [{"number": 12, "category": "problem", "line": 13},
                                          {"number": 15, "category": "request", "line": 14},
                                          {"number": 3, "category": "release", "line": 15}],
                         "表の上から順。題名の \\| は列の区切りにしない。リリースも書ける")

    def test_every_category_name(self):
        rows = "".join(f"| #{n} | t | {name} | x |\n" for n, (_, name) in enumerate(categories.CATEGORIES, start=1))
        parsed = issuetypes.parse_table(f"## {issuetypes.SECTION_TITLE}\n\n{TABLE.splitlines()[0]}\n| --- | --- | --- | --- |\n{rows}")
        self.assertEqual(parsed["errors"], [])
        self.assertEqual([r["category"] for r in parsed["rows"]], [ident for ident, _ in categories.CATEGORIES])

    def errors(self, section):
        return issuetypes.parse_table(f"# 計画案: x\n\n## {issuetypes.SECTION_TITLE}\n\n{section}")["errors"]

    def test_errors_have_line_numbers(self):
        header = TABLE.splitlines()[0] + "\n| --- | --- | --- | --- |\n"
        cases = [
            ("説明だけ\n", [(3, "表が無い")]),
            ("```\n" + TABLE + "```\n", [(3, "表が無い")]),
            (TABLE + "\n" + TABLE, [(11, "表が複数ある")]),
            ("| Issue | 分類 |\n| --- | --- |\n| #1 | 問題 |\n", [(5, "見出しの行")]),
            (TABLE.splitlines()[0] + "\n| #1 | t | 問題 | x |\n", [(6, "区切りの行")]),
            (header, [(3, "行が無い")]),
            (header + "| #1 | a | b | 問題 | x |\n| 12 | t | 問題 | x |\n| #0 | t | 問題 | x |\n"
                      "| #2 | t | 不具合 | x |\n| #3 | t | 問題 | x |\n| #3 | t | バグ | x |\n",
             [(7, "列の数"), (8, "#<番号> の形ではない"), (9, "#<番号> の形ではない"), (10, "分類の名前ではない"),
              (12, "#3 が 2 回ある (行 11)")]),
        ]
        for section, expected in cases:
            with self.subTest(section=section):
                found = self.errors(section)
                self.assertEqual([e["line"] for e in found], [line for line, _ in expected])
                for error, (_, text) in zip(found, expected):
                    self.assertIn(text, error["message"])

    def test_missing_or_duplicated_section(self):
        self.assertEqual(issuetypes.parse_table("# 計画案: x\n\n## 元にした Issue\n\n- なし\n")["errors"][0]["line"], None)
        twice = f"## {issuetypes.SECTION_TITLE}\n\n{TABLE}\n## {issuetypes.SECTION_TITLE}\n\n{TABLE}"
        found = issuetypes.parse_table(twice)["errors"]
        self.assertEqual([(e["line"], "複数ある" in e["message"]) for e in found], [(9, True)])


class ReadTest(unittest.TestCase):
    """計画案のファイルを読むこと (関数 read)。先頭の書式の誤りと、節「元にした Issue」の項目も誤りにする。"""

    def read(self, text, name="20261207-1200-issue-type-apply-open.md"):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            return issuetypes.read(path)

    def test_valid(self):
        parsed = self.read(PLAN)
        self.assertEqual((parsed["file_name"], parsed["errors"]), ("20261207-1200-issue-type-apply-open.md", []))
        self.assertEqual([r["number"] for r in parsed["rows"]], [12, 15, 3])

    def test_sources_must_be_none(self):
        url = "https://github.com/o/r/issues/12"
        text = PLAN.replace("- なし", f"- {url} 本文の SHA-256: {'0' * 64}")
        parsed = self.read(text)
        self.assertEqual([e["line"] for e in parsed["errors"]], [5])
        self.assertIn("「- なし」だけにする", parsed["errors"][0]["message"])

    def test_head_and_table_errors_are_sorted_by_line(self):
        text = PLAN.replace("# 計画案: ", "# 題: ").replace("| #15 |", "| 15 |")
        parsed = self.read(text, name="plan.md")
        self.assertEqual([e["line"] for e in parsed["errors"]], [None, 1, 14])


class DocTest(unittest.TestCase):
    """文書 `issue-practice/skills/issue-type-apply/references/plan-format.md` の書式が、定数と一致すること。"""

    def test_section_and_header(self):
        path = os.path.join(HERE, "..", "skills", "issue-type-apply", "references", "plan-format.md")
        with open(path, encoding="utf-8") as f:
            doc = f.read()
        example = doc.split("```markdown\n", 1)[1].split("\n```\n", 1)[0]
        parsed = issuetypes.parse_table(example)
        self.assertEqual(parsed["errors"], [], "例の計画案を、そのまま読めること")
        self.assertIn(f"\n## {issuetypes.SECTION_TITLE}\n", example)
        columns = doc.split("| 列 | 書くこと | スクリプトが読むか |\n| --- | --- | --- |\n")[1].split("\n\n")[0]
        self.assertEqual(tuple(line.split("|")[1].strip() for line in columns.splitlines()), issuetypes.HEADER)


if __name__ == "__main__":
    unittest.main()
