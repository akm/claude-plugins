#!/usr/bin/env python3
"""既にある Issue に Issue type を付けるサブコマンドのグループ issue-types のテスト (#344 の 3 つ目の PR)。

開いている Issue の一覧は、偽の gh (ファイル `issue-practice/tests/fake-gh`) で、確認用のリポジトリで取った固定データを返して読む。
Issue type の付いた Issue・付いていない Issue・閉じた Issue・PR が混ざる場合は、状態を持つ偽の GitHub
(ファイル `issue-practice/tests/fakegithub.py`) で確認する。
"""

import os
import unittest
from unittest import mock

from fakegh_case import FakeGhCase, fixture_json
from fakegithub import FakeGitHub

from issue_practice import gh, issuetypes  # noqa: E402

SANDBOX2 = "akm/issue-practice-sandbox2"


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


if __name__ == "__main__":
    unittest.main()
