#!/usr/bin/env python3
"""既にある Issue に Issue type を付けるサブコマンドのグループ issue-types のテスト (#344 の 3 つ目の PR)。

開いている Issue の一覧は、偽の gh (ファイル `issue-practice/tests/fake-gh`) で、確認用のリポジトリで取った固定データを返して読む。
Issue type の付いた Issue・付いていない Issue・クローズした Issue・PR が混ざる場合は、状態を持つ偽の GitHub
(ファイル `issue-practice/tests/fakegithub.py`) で確認する。計画案の節「Issue type を付ける Issue」は、文字列と一時ファイルで確認する。
"""

import json
import os
import tempfile
import unittest
from unittest import mock

from fakegh_case import FakeGhCase, fixture_json
from fakegithub import FakeGitHub

from issue_practice import categories, config, gh, issuetypes  # noqa: E402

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
        self.gh.add_issue("クローズした", state="CLOSED")
        self.gh.add_pr()
        listed, failure = issuetypes.list_open("o/r")
        self.assertIsNone(failure)
        self.assertEqual([(i["number"], i["issue_type"]) for i in listed["issues"]], [(untyped, None), (typed, "Bug")],
                         "クローズした Issue と PR は含めない")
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


DRAFT_NAME = "20261207-1200-issue-type-apply-open.md"
ISSUE_TYPES = {"problem": "Problem", "request": "Request", "release": "Release"}


def write_config(root, issue_types=ISSUE_TYPES, text=None):
    path = config.config_path(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text if text is not None else json.dumps({"issue_types": issue_types}))


def write_plan(root, rows):
    """表の行 ((番号, 分類の名前) の配列) から計画案を書き、パスを返す。表の行は 11 行目から。"""
    table = "".join(f"| #{number} | 題 | {name} | 項目 |\n" for number, name in rows)
    path = os.path.join(root, DRAFT_NAME)
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# 計画案: x\n\n## 元にした Issue\n\n- なし\n\n## {issuetypes.SECTION_TITLE}\n\n"
                f"| {' | '.join(issuetypes.HEADER)} |\n| --- | --- | --- | --- |\n{table}")
    return path


class PlanApplyTest(unittest.TestCase):
    """示すと実行する (関数 plan・apply)。状態を持つ偽の GitHub で、付けた後の状態を再度読み込んで確認する。"""

    def setUp(self):
        self.gh = FakeGitHub("o/r")
        self.gh.issue_types = {"Problem": True, "Request": True, "Release": True, "Bug": True}
        patcher = mock.patch.object(gh, "run", self.gh.run)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        write_config(self.root)

    def edits(self):
        return [c["args"] for c in self.gh.calls if c["args"][:2] == ["issue", "edit"]]

    def test_plan_shows_set_type_only_for_untyped(self):
        untyped = self.gh.add_issue("付いていない")
        typed = self.gh.add_issue("付いている")
        self.gh.issues[typed]["issue_type"] = "Request"
        result = issuetypes.plan(write_plan(self.root, [(untyped, "問題"), (typed, "要望")]), "o/r", self.root)
        self.assertEqual((result["status"], result["errors"]), ("ok", []))
        self.assertEqual([(i["number"], i["issue_type"], i["current"], i["actions"]) for i in result["items"]],
                         [(untyped, "Problem", None, [{"action": "set-type", "type": "Problem"}]),
                          (typed, "Request", "Request", [])], "既に目的の Issue type なら何もしない")
        self.assertEqual(result["items"][0]["url"], self.gh.url(untyped))
        self.assertEqual(self.edits(), [], "示すときは書き込まない")

    def test_apply_sets_type_and_can_be_repeated(self):
        first, second = self.gh.add_issue("一つ目"), self.gh.add_issue("二つ目")
        path = write_plan(self.root, [(second, "リリース"), (first, "問題")])
        result = issuetypes.apply(path, "o/r", self.root)
        self.assertEqual(result["status"], "ok")
        self.assertEqual([(d["number"], d["type"]) for d in result["done"]], [(second, "Release"), (first, "Problem")],
                         "表の上から順に付ける")
        self.assertEqual((self.gh.issues[first]["issue_type"], self.gh.issues[second]["issue_type"]), ("Problem", "Release"))
        self.gh.calls.clear()
        again = issuetypes.apply(path, "o/r", self.root)
        self.assertEqual((again["status"], again["done"]), ("ok", []))
        self.assertEqual(self.edits(), [])
        self.assertFalse(any(c["args"][:2] == ["issue", "comment"] for c in self.gh.calls), "記録のコメントは書かない")

    def test_other_type_and_not_open_are_errors(self):
        typed, untyped = self.gh.add_issue("別の Issue type"), self.gh.add_issue("付いていない")
        self.gh.issues[typed]["issue_type"] = "Bug"
        closed = self.gh.add_issue("クローズした", state="CLOSED")
        pr = self.gh.add_pr()
        path = write_plan(self.root, [(untyped, "問題"), (typed, "問題"), (closed, "問題"), (pr, "問題"), (99, "問題")])
        result = issuetypes.apply(path, "o/r", self.root)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertEqual([e["line"] for e in result["errors"]], [12, 13, 14, 15])
        self.assertIn("別の Issue type 'Bug' が付いている (上書きしない", result["errors"][0]["message"])
        for error in result["errors"][1:]:
            self.assertIn("開いている Issue の一覧に無い", error["message"])
        self.assertEqual((self.edits(), result["done"]), ([], []), "誤りがあれば何も書き込まない")
        self.assertEqual(self.gh.issues[typed]["issue_type"], "Bug")

    def test_unusable_issue_type_is_error(self):
        self.gh.issue_types["Problem"] = False
        number = self.gh.add_issue("付いていない")
        result = issuetypes.apply(write_plan(self.root, [(number, "問題")]), "o/r", self.root)
        self.assertEqual([(e["line"], "リポジトリで使えない" in e["message"]) for e in result["errors"]], [(11, True)])
        self.assertEqual(self.edits(), [])

    def test_config_problems_are_errors_without_gh(self):
        number = self.gh.add_issue("付いていない")
        cases = [
            ("設定ファイルが無い", None, [None], "が無い (付ける Issue type は"),
            ("キー issue_types が無い", "{}", [None], "キー issue_types が無い"),
            ("JSON ではない", "{", [None], "JSON として読めない"),
            ("分類の対応が無い", json.dumps({"issue_types": {"request": "Request"}}), [11], "分類「問題」(problem) が無い"),
        ]
        for name, text, lines, message in cases:
            with self.subTest(name=name):
                os.remove(config.config_path(self.root))
                if text is not None:
                    write_config(self.root, text=text)
                self.gh.calls.clear()
                result = issuetypes.apply(write_plan(self.root, [(number, "問題")]), "o/r", self.root)
                self.assertEqual(result["status"], "unsatisfied")
                self.assertEqual([e["line"] for e in result["errors"]], lines)
                self.assertIn(message, result["errors"][0]["message"])
                self.assertEqual(self.gh.calls, [], "gh を実行しない")
                write_config(self.root)

    def test_malformed_plan_is_error_without_gh(self):
        number = self.gh.add_issue("付いていない")
        result = issuetypes.apply(write_plan(self.root, [(number, "不具合")]), "o/r", self.root)
        self.assertEqual([e["line"] for e in result["errors"]], [11])
        self.assertEqual(self.gh.calls, [])

    def test_gh_failure_stops_and_retry_sets_the_rest(self):
        first, second, third = (self.gh.add_issue(t) for t in ("一つ目", "二つ目", "三つ目"))
        path = write_plan(self.root, [(first, "問題"), (second, "問題"), (third, "要望")])
        self.gh.fail_when = lambda args: args[:3] == ["issue", "edit", self.gh.url(second)]
        result = issuetypes.apply(path, "o/r", self.root)
        self.assertEqual(result["status"], "gh_failed")
        self.assertEqual([d["number"] for d in result["done"]], [first], "失敗した Issue の前までを返す")
        self.assertEqual([self.gh.issues[n]["issue_type"] for n in (first, second, third)], ["Problem", None, None],
                         "残りの Issue には付けない")
        again = issuetypes.apply(path, "o/r", self.root)
        self.assertEqual((again["status"], [d["number"] for d in again["done"]]), ("ok", [second, third]))


class PlanApplyCliTest(FakeGhCase):
    """サブコマンド issue-types plan・apply の出力と終了コード。"""

    def setUp(self):
        super().setUp()
        write_config(self.root)
        self.number = fixture_json("sandbox2-issue-list-open-types")[0]["number"]
        self.path = write_plan(self.root, [(self.number, "問題")])

    def github(self, edit=None):
        types = [{"name": n, "isEnabled": True} for n in ISSUE_TYPES.values()]
        entries = [{"prefix": ["api", "graphql"], "substring": "RepositoryIssueTypes",
                    "stdout": {"data": {"repository": {"issueTypes": {"totalCount": len(types), "nodes": types}}}}},
                   {"prefix": ["issue", "list"], "stdout": {"fixture": "sandbox2-issue-list-open-types"}}]
        self.responses(entries + ([{"prefix": ["issue", "edit"], **edit}] if edit else []))

    def test_plan(self):
        self.github()
        code, out, _ = self.cli("issue-types", "plan", self.path, "--repo", SANDBOX2, "--root", self.root)
        self.assertEqual(code, 0)
        self.assertEqual((out["draft"], out["errors"]), (DRAFT_NAME, []))
        self.assertEqual(out["items"][0]["actions"], [{"action": "set-type", "type": "Problem"}])
        self.assertFalse(any(args[:2] == ["issue", "edit"] for args in self.recorded()))

    def test_apply(self):
        self.github(edit={"stdout": ""})
        code, out, _ = self.cli("issue-types", "apply", self.path, "--repo", SANDBOX2, "--root", self.root)
        self.assertEqual(code, 0)
        url = f"https://github.com/{SANDBOX2}/issues/{self.number}"
        self.assertEqual(out["done"], [{"number": self.number, "url": url, "action": "set-type", "type": "Problem"}])
        self.assertEqual(self.recorded()[-1], ["issue", "edit", url, "--type", "Problem"])

    def test_apply_gh_failure(self):
        self.github(edit={"exit": 1, "stderr": "HTTP 502: Bad Gateway"})
        code, out, _ = self.cli("issue-types", "apply", self.path, "--repo", SANDBOX2, "--root", self.root)
        self.assertEqual(code, 4)
        self.assertEqual((out["done"], out["gh_error"]["args"][:2]), ([], ["issue", "edit"]))

    def test_unsatisfied_without_gh(self):
        os.remove(config.config_path(self.root))
        for command in ("plan", "apply"):
            with self.subTest(command=command):
                code, out, _ = self.cli("issue-types", command, self.path, "--repo", SANDBOX2, "--root", self.root)
                self.assertEqual(code, 3)
                self.assertTrue(out["errors"])
        code, out, _ = self.cli("issue-types", "plan", self.path, "--repo", "not-a-repo", "--root", self.root)
        self.assertEqual(code, 3)
        self.assertEqual(self.recorded(), [], "gh を実行しない")


if __name__ == "__main__":
    unittest.main()
