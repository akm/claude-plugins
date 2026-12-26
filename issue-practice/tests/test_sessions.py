#!/usr/bin/env python3
"""動いている作業セッションを、記録のコメントから集めること (sessions active) のテスト (計画の U3・R29・KTD17)。

偽の gh (ファイル `issue-practice/tests/fake-gh`) で、管理 Issue の PR マージ計画と sub-issue、作業 Issue のコメントを返す。
"""

import os
import unittest

from fakegh_case import FakeGhCase

from issue_practice import bodies, mergeplan, records  # noqa: E402

REPO = "o/r"
LOGIN = "akm"


def issue_url(n):
    return f"https://github.com/{REPO}/issues/{n}"


def comment(n, cid, first_line, body, login=LOGIN):
    return {"id": cid, "html_url": f"{issue_url(n)}#issuecomment-{cid}", "created_at": f"2026-11-14T00:00:{cid:02d}Z",
            "updated_at": f"2026-11-14T00:00:{cid:02d}Z", "body": f"{first_line}\n\n{body}", "user": {"login": login}}


def working_record(n, cid, session, name, previous=None):
    line = f"issue-practice: session role=working session={session} branch=feat/{n}-x"
    if previous:
        line += f" previous={previous}"
    return comment(n, cid, line, f"起動した。\n\n- 作業セッションの名前: {name}\n- 報告先の管理セッション: r#10 管理: x (local_m)")


def approval(n, cid):
    return comment(n, cid, "issue-practice: approval draft=20261114-0010-managing-issue-plan-10.md", "承認した。")


def sub_issues_entry(n, subs):
    """sub-issue の一覧の応答。subs は (番号, 状態) の配列。"""
    nodes = [{"id": f"I_{m}", "number": m, "state": state, "title": f"#{m}", "url": issue_url(m)} for m, state in subs]
    return {"prefix": ["issue", "view", str(n), "-R", REPO, "--json", records.SUB_ISSUE_FIELDS],
            "stdout": {"number": n, "url": issue_url(n), "subIssues": {"nodes": nodes, "totalCount": len(nodes)}}}


def managing_body():
    rows = [(str(i + 1), f"#{n}", f"PR {n}", f"`feat/{n}-x`", "main", "なし", "") for i, n in enumerate((12, 13, 14, 15, 16))]
    text = "- ブランチの構成: 1\n- PR をマージする人: 利用者\n\n| " + " | ".join(mergeplan.WORK_HEADER) + " |\n" \
        + "|" + "|".join([" --- "] * len(mergeplan.WORK_HEADER)) + "|\n" + "\n".join(f"| {' | '.join(r)} |" for r in rows) + "\n"
    content = mergeplan.render(mergeplan.parse(text))
    return f"## PR マージ計画\n\n<!-- issue-practice:merge-plan -->\n\n{content}\n\n<!-- /issue-practice:merge-plan -->\n"


class SessionNameTest(unittest.TestCase):

    def test_reads_name_line(self):
        self.assertEqual(records.session_name("起動した。\n\n- 作業セッションの名前: r#12 作業: 一覧\n- 報告先: x"), "r#12 作業: 一覧")
        self.assertEqual(records.session_name("- 管理セッションの名前: r#10 管理: 全体"), "r#10 管理: 全体")
        self.assertIsNone(records.session_name("名前の行が無い"))


class SubIssuesTest(FakeGhCase):

    def test_reads_the_shape_of_real_gh(self):
        """確認用のリポジトリで取った gh issue view --json number,url,subIssues の応答を読める。"""
        self.responses([{"prefix": ["issue", "view", "1", "-R", "akm/issue-practice-sandbox", "--json", records.SUB_ISSUE_FIELDS],
                         "stdout": {"fixture": "sandbox-issue-view-sub-issues"}}])
        ref = {"owner": "akm", "repo": "issue-practice-sandbox", "number": 1}
        subs, failure = records.fetch_sub_issues(ref)
        self.assertIsNone(failure)
        self.assertEqual(subs, [{"number": 2, "url": "https://github.com/akm/issue-practice-sandbox/issues/2", "state": "OPEN",
                                 "title": "作業 Issue (確認用)"}])


class ActiveSessionsTest(FakeGhCase):

    def setUp(self):
        super().setUp()
        states = {12: "OPEN", 13: "OPEN", 14: "CLOSED", 15: "OPEN", 16: "OPEN", 17: "OPEN"}
        comments = {
            10: [comment(10, 1, "issue-practice: session role=managing session=local_m1", "- 管理セッションの名前: r#10 管理: x"),
                 comment(10, 2, "issue-practice: session role=managing session=local_m2 previous=local_m1",
                         "- 管理セッションの名前: r#10 管理: x\n- 前の管理セッション: r#10 管理: x (local_m1)")],
            12: [approval(12, 20), working_record(12, 3, "local_w12", "r#12 作業: 一つ目"),
                 comment(12, 4, "issue-practice: report type=pr pr=https://github.com/o/r/pull/20", "PR を作った")],
            13: [approval(13, 21), working_record(13, 5, "local_w13", "r#13 作業: 二つ目"),
                 comment(13, 6, "issue-practice: abandon session=local_w13", "中断した")],
            15: [approval(15, 22), working_record(15, 7, "local_w15a", "r#15 作業: 四つ目"),
                 working_record(15, 8, "local_w15b", "r#15 作業: 四つ目", previous="local_w15a"),
                 working_record(15, 9, "local_other", "偽物", ) | {"user": {"login": "someone"}}],
            16: [approval(16, 23)],
            17: [comment(17, 24, "issue-practice: approval draft=20261114-0010-new-issue-1.md", "承認した。", login="someone")],
        }
        entries = [{"prefix": ["issue", "view", "10", "-R", REPO, "--json", bodies.ISSUE_FIELDS],
                    "stdout": {"number": 10, "url": issue_url(10), "state": "OPEN", "title": "管理", "body": managing_body(),
                               "updatedAt": "x"}},
                   {"prefix": ["api", "user"], "stdout": {"login": LOGIN}}]
        entries.append(sub_issues_entry(10, list(states.items())))
        for n, items in comments.items():
            entries.append({"prefix": ["api", f"repos/{REPO}/issues/{n}/comments"], "stdout": [items]})
        self.responses(entries)

    def test_collects_active_working_sessions(self):
        code, out, err = self.cli("sessions", "active", "--issue", f"{REPO}#10")
        self.assertEqual(code, 0, err)
        self.assertEqual([(s["number"], s["session"], s["name"]) for s in out["sessions"]],
                         [(12, "local_w12", "r#12 作業: 一つ目"), (15, "local_w15b", "r#15 作業: 四つ目")],
                         "交代した作業 Issue は最後の session の記録を使い、投稿者が違うコメントは読まない")
        self.assertEqual(out["sessions"][0]["branch"], "feat/12-x")
        self.assertEqual(out["sessions"][1]["previous"], "local_w15a")
        self.assertEqual({e["number"]: e["reason"] for e in out["excluded"]},
                         {13: "abandoned", 14: "closed", 16: "no-session"})
        self.assertEqual((out["managing"]["session"], out["managing"]["previous"], out["managing"]["name"]),
                         ("local_m2", "local_m1", "r#10 管理: x"))
        self.assertFalse([a for a in self.recorded() if a[:2] == ["api", f"repos/{REPO}/issues/14/comments"]],
                         "クローズした作業 Issue のコメントは読まない")
        self.assertEqual(out["unplanned"], [{"number": 17, "url": issue_url(17), "title": "#17"}],
                         "承認の記録が無い sub-issue は、計画に無い sub-issue (投稿者が違う approval は読まない)")

    def test_work_issues_come_from_sub_issues_not_table(self):
        """表の行に無くても、承認の記録がある sub-issue は作業 Issue として扱う。"""
        self.responses([{"prefix": ["issue", "view", "10", "-R", REPO, "--json", bodies.ISSUE_FIELDS],
                         "stdout": {"number": 10, "url": issue_url(10), "state": "OPEN", "title": "管理",
                                    "body": managing_body(), "updatedAt": "x"}},
                        {"prefix": ["api", "user"], "stdout": {"login": LOGIN}},
                        {"prefix": ["api", f"repos/{REPO}/issues/10/comments"], "stdout": [[]]},
                        sub_issues_entry(10, [(30, "OPEN")]),
                        {"prefix": ["api", f"repos/{REPO}/issues/30/comments"],
                         "stdout": [[approval(30, 1), working_record(30, 2, "local_w30", "r#30 作業: 表に無い")]]}])
        code, out, err = self.cli("sessions", "active", "--issue", f"{REPO}#10")
        self.assertEqual(code, 0, err)
        self.assertEqual([s["number"] for s in out["sessions"]], [30])

    def test_sub_issues_not_all_read(self):
        entry = sub_issues_entry(10, [(12, "OPEN")])
        entry["stdout"]["subIssues"]["totalCount"] = 101
        self.responses([{"prefix": ["issue", "view", "10", "-R", REPO, "--json", bodies.ISSUE_FIELDS],
                         "stdout": {"number": 10, "url": issue_url(10), "state": "OPEN", "title": "管理",
                                    "body": managing_body(), "updatedAt": "x"}},
                        {"prefix": ["api", "user"], "stdout": {"login": LOGIN}},
                        {"prefix": ["api", f"repos/{REPO}/issues/10/comments"], "stdout": [[]]}, entry])
        code, out, _ = self.cli("sessions", "active", "--issue", f"{REPO}#10")
        self.assertEqual(code, 4, "sub-issue をすべては読めなければ、gh の失敗として扱う")
        self.assertIn("totalCount", out["gh_error"]["json_error"])

    def test_gh_failure(self):
        os.environ["FAKE_GH_MODE"] = "auth_expired"
        code, out, _ = self.cli("sessions", "active", "--issue", f"{REPO}#10")
        self.assertEqual(code, 4)
        self.assertEqual(out["gh_error"]["failure"], "auth")

    def test_no_merge_plan(self):
        self.responses([{"prefix": ["issue", "view", "10"], "stdout": {"number": 10, "url": issue_url(10), "state": "OPEN",
                                                                      "title": "管理", "body": "本文だけ", "updatedAt": "x"}}])
        code, out, _ = self.cli("sessions", "active", "--issue", f"{REPO}#10")
        self.assertEqual(code, 3)
        self.assertTrue(out["errors"])


if __name__ == "__main__":
    unittest.main()
