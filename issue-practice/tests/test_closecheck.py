#!/usr/bin/env python3
"""クローズする前の検査 (close check)・共通の条件のコピーの比較 (checkboxes common)・依存先が片付いたことの書き込み
(dependents plan・dependents resolve) のテスト (計画の U3・KTD9・KTD10・R19・R20・R22・R49・R50 と #344)。

偽の gh (ファイル `issue-practice/tests/fake-gh`) で、管理 Issue・作業 Issue・PR を返す。
"""

import os
import unittest

from fakegh_case import FakeGhCase, fixture_json

from issue_practice import bodies, closecheck, mergeplan, records  # noqa: E402

REPO = "o/r"
LOGIN = "akm"


def issue_url(n):
    return f"https://github.com/{REPO}/issues/{n}"


def pr_url(n):
    return f"https://github.com/{REPO}/pull/{n}"


COMMON = """### すべての作業 Issue に共通するクローズ条件

期待する状態:

- [ ] 自動テストが CI で成功する

確認するポイント:

- [ ] 確認用のリポジトリで実行した
    - 確認の方法: 手で確認する
    - 記録先: 作業 Issue のコメント"""


def merge_plan_region(rows, settings=("ブランチの構成: 1", "PR をマージする人: 利用者"), header=mergeplan.HEADER):
    """マーク merge-plan で囲んだ節「PR マージ計画」。rows の要素は、値を header と同じ順に並べたもの。"""
    text = "\n".join(f"- {s}" for s in settings) + "\n\n| " + " | ".join(header) + " |\n" \
        + "|" + "|".join([" --- "] * len(header)) + "|\n" + "".join(f"| {' | '.join(r)} |\n" for r in rows)
    content = mergeplan.render(mergeplan.parse(text))
    return f"## PR マージ計画\n\n<!-- issue-practice:merge-plan -->\n\n{content}\n\n<!-- /issue-practice:merge-plan -->\n"


def managing_body(rows, own="- [x] 作業 Issue がすべてクローズされている (根拠: https://github.com/o/r/issues/10#issuecomment-1)",
                  settings=("ブランチの構成: 1", "PR をマージする人: 利用者"), common=COMMON, header=mergeplan.HEADER):
    return (f"## 問題\n\n本文\n\n## クローズ条件\n\n<!-- issue-practice:closing-conditions -->\n\n"
            f"### 管理 Issue (#10) 自身のクローズ条件\n\n期待する状態:\n\n{own}\n\n{common}\n\n"
            f"<!-- /issue-practice:closing-conditions -->\n\n" + merge_plan_region(rows, settings, header))


# 表の 1 行が PR 1 つの表の行 (列は mergeplan.HEADER の順)
ROWS = [("1", "PR の名前 1", "#12 一つ目", "`feat/12-a`", "main", "なし", pr_url(20)),
        ("2", "PR の名前 2", "#13 二つ目", "`feat/13-b`", "main", "1", "")]


def working_body(common_items=("- [x] 自動テストが CI で成功する (根拠: https://github.com/o/r/pull/20)",
                               "- [x] 確認用のリポジトリで実行した (根拠: https://github.com/o/r/issues/12#issuecomment-5)\n"
                               "    - 確認の方法: 手で確認する\n    - 記録先: この Issue のコメント"),
                 own="- [x] 図を作る (切り出し: https://github.com/o/r/issues/30)"):
    expected, verification = common_items
    return (f"作業 Issue の説明\n\n## クローズ条件\n\n### 共通 (#10 の「すべての作業 Issue に共通するクローズ条件」からコピー)\n\n"
            f"期待する状態:\n\n{expected}\n\n確認するポイント:\n\n{verification}\n\n### この作業 Issue に固有の条件\n\n"
            f"期待する状態:\n\n{own}\n")


class CloseCase(FakeGhCase):

    def view_body(self, n, body, state="OPEN"):
        return {"prefix": ["issue", "view", str(n), "-R", REPO, "--json", bodies.ISSUE_FIELDS],
                "stdout": {"number": n, "url": issue_url(n), "state": state, "title": f"#{n}", "body": body,
                           "updatedAt": "2026-11-14T00:00:00Z"}}

    def view_meta(self, n, state="OPEN", milestone=None, blocking=(), blocked_by=()):
        def nodes(pairs):
            return {"nodes": [{"number": b, "url": issue_url(b), "state": s, "title": f"#{b}"} for b, s in pairs],
                    "totalCount": len(pairs)}
        return {"prefix": ["issue", "view", str(n), "-R", REPO, "--json", closecheck.META_FIELDS],
                "stdout": {"number": n, "url": issue_url(n), "state": state,
                           "milestone": {"number": 1, "title": milestone, "description": "", "dueOn": None} if milestone else None,
                           "blocking": nodes(blocking), "blockedBy": nodes(blocked_by)}}

    def sub_issues(self, n, subs):
        """sub-issue の一覧の応答。subs は (番号, 状態) の配列。"""
        nodes = [{"id": f"I_{m}", "number": m, "state": state, "title": f"#{m}", "url": issue_url(m)} for m, state in subs]
        return {"prefix": ["issue", "view", str(n), "-R", REPO, "--json", records.SUB_ISSUE_FIELDS],
                "stdout": {"number": n, "url": issue_url(n), "subIssues": {"nodes": nodes, "totalCount": len(nodes)}}}

    def user(self):
        return {"prefix": ["api", "user"], "stdout": {"login": "akm"}}

    def comments(self, n, items):
        return {"prefix": ["api", f"repos/{REPO}/issues/{n}/comments"], "stdout": [items]}

    def record(self, n, cid, line, body="理由を書いた。"):
        """Issue #n の記録のコメント。line は 1 行目。"""
        return {"id": cid, "html_url": f"{issue_url(n)}#issuecomment-{cid}", "created_at": "2026-11-14T00:00:00Z",
                "updated_at": "2026-11-14T00:00:00Z", "user": {"login": "akm"}, "body": f"{line}\n\n{body}"}

    def approval(self, n, cid=1):
        return self.record(n, cid, "issue-practice: approval draft=20261114-0010-managing-issue-plan-10.md", "承認した。")

    def pr_view(self, n, state="MERGED", base="main"):
        return {"prefix": ["pr", "view", pr_url(n), "--json", closecheck.PR_FIELDS],
                "stdout": {"number": n, "url": pr_url(n), "state": state, "baseRefName": base, "isDraft": False,
                           "mergedAt": "2026-11-14T00:00:00Z" if state == "MERGED" else None}}

    def working(self, work_body=None, pr_state="MERGED", pr_base="main", work_milestone=None, managing_milestone=None,
                blocking=(), blocked_by=(), managing=None, records=(), extra=()):
        self.responses([self.view_body(12, work_body or working_body()),
                        self.view_meta(12, milestone=work_milestone, blocking=blocking, blocked_by=blocked_by),
                        self.view_body(10, managing or managing_body(ROWS)),
                        self.view_meta(10, milestone=managing_milestone),
                        self.user(), self.comments(12, list(records)),
                        self.pr_view(20, state=pr_state, base=pr_base), *extra])
        return self.cli("close", "check", "--issue", f"{REPO}#12", "--role", "working", "--managing", f"{REPO}#10")


class WorkingCheckTest(CloseCase):

    def test_satisfied(self):
        code, out, err = self.working(blocking=[(40, "OPEN"), (41, "CLOSED")])
        self.assertEqual(code, 0, err)
        self.assertTrue(out["satisfied"])
        self.assertEqual(out["unsatisfied"], [])
        self.assertEqual([(p["order"], p["kind"], p["url"], p["merged"]) for p in out["pr"]], [(1, "planned", pr_url(20), True)])
        self.assertIn(pr_url(20), out["evidence"])
        self.assertIn("https://github.com/o/r/issues/12#issuecomment-5", out["evidence"])
        self.assertIn("https://github.com/o/r/issues/30", out["evidence"], "切り出し済みの項目は満たすとして数える")
        self.assertEqual([b["number"] for b in out["blocking"]], [40], "クローズする Issue を依存先とする開いた Issue を返す")

    def test_evidence_has_no_duplicates(self):
        same = "https://github.com/o/r/issues/12#issuecomment-5"
        body = working_body(common_items=(f"- [x] 自動テストが CI で成功する (根拠: {same})",
                                          f"- [x] 確認用のリポジトリで実行した (根拠: {same})"),
                            own=f"- [x] 図を作る (根拠: {same})")
        code, out, err = self.working(work_body=body)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["evidence"], [same, pr_url(20)], "同じ根拠の URL は 1 回だけ返す (現れた順)")

    def test_unchecked_and_without_evidence(self):
        cases = {
            "チェックが無い": working_body(own="- [ ] 図を作る"),
            "根拠が無い": working_body(own="- [x] 図を作る"),
        }
        for name, body in cases.items():
            with self.subTest(name):
                code, out, _ = self.working(work_body=body)
                self.assertEqual(code, 3)
                self.assertFalse(out["satisfied"])
                self.assertEqual([(u["kind"], u["line"]) for u in out["unsatisfied"]], [("checkbox", 21)])

    def test_pr_not_merged(self):
        for name, kwargs in {"マージされていない": {"pr_state": "OPEN"}, "クローズした": {"pr_state": "CLOSED"},
                             "別のブランチにマージした": {"pr_base": "dev"}}.items():
            with self.subTest(name):
                code, out, _ = self.working(**kwargs)
                self.assertEqual(code, 3)
                self.assertEqual([u["kind"] for u in out["unsatisfied"]], ["pr"])

    def test_no_pr_in_table(self):
        rows = [("1", "PR の名前 1", "#12 一つ目", "`feat/12-a`", "main", "なし", "")]
        code, out, _ = self.working(managing=managing_body(rows))
        self.assertEqual(code, 3)
        self.assertEqual(out["unsatisfied"][0]["kind"], "pr")
        self.assertIn("PR が無い", out["unsatisfied"][0]["message"])

    def test_every_row_of_the_work_issue(self):
        """表の行が複数ある作業 Issue は、どの行の PR もマージされている (#344)。"""
        rows = ROWS[:1] + [("2", "PR の名前 2", "#12 一つ目", "`feat/12-b`", "main", "1", pr_url(21))] + \
            [("3", "PR の名前 3", "#13 二つ目", "`feat/13-c`", "main", "なし", pr_url(22))]
        for state, code_expected in (("MERGED", 0), ("OPEN", 3)):
            with self.subTest(state):
                code, out, err = self.working(managing=managing_body(rows), extra=[self.pr_view(21, state=state)])
                self.assertEqual(code, code_expected, err)
                self.assertEqual([p["order"] for p in out["pr"]], [1, 2], "ほかの作業 Issue の行の PR は読まない")
                if state == "OPEN":
                    self.assertEqual([(u["kind"], u["url"]) for u in out["unsatisfied"]], [("pr", pr_url(21))])

    def test_work_issue_without_rows(self):
        """表に行が無い作業 Issue は、クローズ条件などだけを検査する (#344)。"""
        code, out, err = self.working(managing=managing_body([("1", "PR の名前 1", "#13 二つ目", "`feat/13-b`", "main", "なし", "")]))
        self.assertEqual(code, 0, err)
        self.assertEqual(out["pr"], [])

    def test_planned_pr_skipped(self):
        """記録のコメント planned-pr-skipped がある行は、PR が無くても満たす (#344)。"""
        rows = ROWS[:1] + [("2", "PR の名前 2", "#12 一つ目", "`feat/12-b`", "main", "1", "")]
        skipped = self.record(12, 7, "issue-practice: planned-pr-skipped planned-branch=feat/12-b")
        code, out, err = self.working(managing=managing_body(rows), records=[skipped])
        self.assertEqual(code, 0, err)
        self.assertEqual([(p["order"], p["kind"], p["record"]) for p in out["pr"]],
                         [(1, "planned", None), (2, "skipped", skipped["html_url"])])
        self.assertIn(skipped["html_url"], out["evidence"])
        other = self.record(12, 7, "issue-practice: planned-pr-skipped planned-branch=feat/12-c")
        code, out, _ = self.working(managing=managing_body(rows), records=[other])
        self.assertEqual(code, 3, "キー planned-branch が行にある列「ブランチ」と違う記録は、その行の記録として読まない")

    def test_base_change(self):
        """PR のマージ先が計画と違っても、記録のコメント base-change のキー base が実際のマージ先なら満たす (#344)。"""
        change = self.record(12, 8, f"issue-practice: base-change pr={pr_url(20)} base=dev")
        code, out, err = self.working(pr_base="dev", records=[change])
        self.assertEqual(code, 0, err)
        self.assertEqual(out["pr"][0]["record"], change["html_url"])
        self.assertIn(change["html_url"], out["evidence"])
        other = self.record(12, 8, f"issue-practice: base-change pr={pr_url(20)} base=release")
        code, out, _ = self.working(pr_base="dev", records=[other])
        self.assertEqual(code, 3, "キー base が実際のマージ先と違う記録では満たさない")
        self.assertIn("base-change", out["unsatisfied"][0]["message"])

    def test_unplanned_pr(self):
        """記録のコメント unplanned-pr の PR も、マージされている (#344)。"""
        unplanned = self.record(12, 9, f"issue-practice: unplanned-pr pr={pr_url(23)}")
        same_as_row = self.record(12, 10, f"issue-practice: unplanned-pr pr={pr_url(20)}")
        for state, code_expected in (("MERGED", 0), ("OPEN", 3)):
            with self.subTest(state):
                code, out, err = self.working(records=[unplanned, same_as_row, unplanned],
                                              extra=[self.pr_view(23, state=state)])
                self.assertEqual(code, code_expected, err)
                self.assertEqual([(p["order"], p["kind"], p["url"]) for p in out["pr"]],
                                 [(1, "planned", pr_url(20)), (None, "unplanned", pr_url(23))],
                                 "表の行の PR と、同じ PR の 2 つ目の記録は、計画に無い PR として 2 回読まない")
                if state == "MERGED":
                    self.assertIn(unplanned["html_url"], out["evidence"])
                else:
                    self.assertEqual([(u["kind"], u["url"]) for u in out["unsatisfied"]], [("pr", pr_url(23))])

    def test_old_table_is_read(self):
        """表の 1 行が作業 Issue 1 つの表 (列が 7 つ) も読む。"""
        rows = [("1", "#12 一つ目", "PR の名前 1", "`feat/12-a`", "main", "なし", pr_url(20)),
                ("2", "#13 二つ目", "PR の名前 2", "`feat/13-b`", "main", "#12", "")]
        code, out, err = self.working(managing=managing_body(rows, header=mergeplan.WORK_HEADER))
        self.assertEqual(code, 0, err)
        self.assertEqual([p["url"] for p in out["pr"]], [pr_url(20)])

    def test_open_blocked_by(self):
        """依存先 (blocked by) の Issue が開いていれば満たさない (#344)。"""
        code, out, _ = self.working(blocked_by=[(40, "OPEN"), (41, "CLOSED")])
        self.assertEqual(code, 3)
        self.assertEqual([(u["kind"], u["url"]) for u in out["unsatisfied"]], [("blocked-by", issue_url(40))])
        self.assertEqual([b["number"] for b in out["blocked_by"]], [40])

    def test_blocked_by_not_all_read(self):
        meta = self.view_meta(12, blocked_by=[(40, "CLOSED")])
        meta["stdout"]["blockedBy"]["totalCount"] = 51
        self.responses([self.view_body(12, working_body()), meta])
        code, out, _ = self.cli("close", "check", "--issue", f"{REPO}#12", "--role", "working", "--managing", f"{REPO}#10")
        self.assertEqual(code, 4, "blocked by の Issue をすべては読めなければ、gh の失敗として扱う")
        self.assertIn("totalCount", out["gh_error"]["json_error"])

    def test_outdated_common_copy(self):
        changed = COMMON.replace("自動テストが CI で成功する", "自動テストがあり、CI で成功する")
        code, out, _ = self.working(managing=managing_body(ROWS, common=changed))
        self.assertEqual(code, 3)
        self.assertEqual([u["kind"] for u in out["unsatisfied"]], ["common"])

    def test_milestone_differs_from_managing_issue(self):
        code, out, _ = self.working(work_milestone="R5 (a)", managing_milestone="R6 (b)")
        self.assertEqual(code, 3)
        self.assertEqual([u["kind"] for u in out["unsatisfied"]], ["milestone"])

    def test_gh_failure(self):
        os.environ["FAKE_GH_MODE"] = "rate_limited"
        code, out, _ = self.cli("close", "check", "--issue", f"{REPO}#12", "--role", "working", "--managing", f"{REPO}#10")
        self.assertEqual(code, 4)
        self.assertEqual(out["gh_error"]["failure"], "rate_limit")

    def test_working_needs_managing(self):
        code, out, _ = self.cli("close", "check", "--issue", f"{REPO}#12", "--role", "working")
        self.assertEqual(code, 3)
        self.assertEqual(self.recorded(), [])


class ManagingCheckTest(CloseCase):

    def managing(self, body, states=("CLOSED", "CLOSED"), extra=(), records=(), blocked_by=()):
        subs = list(zip((12, 13), states))
        self.responses([self.view_body(10, body), self.view_meta(10, blocking=[(50, "OPEN")], blocked_by=blocked_by),
                        self.sub_issues(10, subs), self.user(), self.comments(10, list(records)),
                        *[self.comments(n, [self.approval(n)]) for n, _ in subs], *extra])
        return self.cli("close", "check", "--issue", f"{REPO}#10", "--role", "managing")

    def test_all_work_issues_closed(self):
        code, out, err = self.managing(managing_body(ROWS))
        self.assertEqual(code, 0, err)
        self.assertEqual([w["number"] for w in out["work_issues"]], [12, 13])
        self.assertEqual(out["checkboxes"]["counts"]["unchecked"], 0,
                         "節「すべての作業 Issue に共通するクローズ条件」の項目は数えない")
        self.assertEqual([b["number"] for b in out["blocking"]], [50])

    def test_open_work_issue(self):
        code, out, _ = self.managing(managing_body(ROWS), states=("CLOSED", "OPEN"))
        self.assertEqual(code, 3)
        self.assertEqual([(u["kind"], u["url"]) for u in out["unsatisfied"]], [("work-issue", issue_url(13))])

    def test_work_issues_come_from_sub_issues(self):
        """作業 Issue は、表ではなく管理 Issue の sub-issue から読む。承認の記録が無い開いた sub-issue は、計画に無い sub-issue
        として出し、満たさない項目にはしない (#344)。"""
        self.responses([self.view_body(10, managing_body(ROWS[:1])), self.view_meta(10),
                        self.sub_issues(10, [(12, "CLOSED"), (13, "CLOSED"), (14, "OPEN"), (15, "OPEN")]), self.user(),
                        self.comments(14, [self.approval(14)]), self.comments(15, [])])
        code, out, _ = self.cli("close", "check", "--issue", f"{REPO}#10", "--role", "managing")
        self.assertEqual(code, 3)
        self.assertEqual([w["number"] for w in out["work_issues"]], [12, 13, 14], "表に行の無い #13 も作業 Issue")
        self.assertEqual([(u["kind"], u["url"]) for u in out["unsatisfied"]], [("work-issue", issue_url(14))])
        self.assertEqual(out["unplanned"], [{"number": 15, "url": issue_url(15), "title": "#15"}])

    def test_open_blocked_by(self):
        code, out, _ = self.managing(managing_body(ROWS), blocked_by=[(60, "OPEN")])
        self.assertEqual(code, 3)
        self.assertEqual([u["kind"] for u in out["unsatisfied"]], ["blocked-by"])

    def test_own_condition_unchecked(self):
        code, out, _ = self.managing(managing_body(ROWS, own="- [ ] 作業 Issue がすべてクローズされている"))
        self.assertEqual(code, 3)
        self.assertEqual([u["kind"] for u in out["unsatisfied"]], ["checkbox"])

    def test_config_2_needs_merged_managing_pr(self):
        rows = [r[:4] + ("feat/10-list",) + r[5:] for r in ROWS]
        settings = ("ブランチの構成: 2", "PR をマージする人: 利用者", "管理 Issue のブランチ: feat/10-list",
                    "管理 Issue のブランチのマージ先: main", "管理 Issue の PR の名前 (計画時の案): 一覧の機能")
        code, out, _ = self.managing(managing_body(rows, settings=settings + ("管理 Issue の PR: なし",)))
        self.assertEqual(code, 3)
        self.assertEqual([u["kind"] for u in out["unsatisfied"]], ["managing-pr"])
        os.remove(self.args_file)
        code, out, _ = self.managing(managing_body(rows, settings=settings + (f"管理 Issue の PR: {pr_url(25)}",)),
                                     extra=[self.pr_view(25, state="OPEN")])
        self.assertEqual(code, 3)
        self.assertEqual([u["kind"] for u in out["unsatisfied"]], ["managing-pr"])
        os.remove(self.args_file)
        code, out, err = self.managing(managing_body(rows, settings=settings + (f"管理 Issue の PR: {pr_url(25)}",)),
                                       extra=[self.pr_view(25)])
        self.assertEqual(code, 0, err)
        self.assertEqual((out["managing_pr"]["url"], out["managing_pr"]["merged"]), (pr_url(25), True))

    def test_config_2_managing_pr_base_change(self):
        rows = [r[:4] + ("feat/10-list",) + r[5:] for r in ROWS]
        settings = ("ブランチの構成: 2", "PR をマージする人: 利用者", "管理 Issue のブランチ: feat/10-list",
                    "管理 Issue のブランチのマージ先: main", "管理 Issue の PR の名前 (計画時の案): 一覧の機能",
                    f"管理 Issue の PR: {pr_url(25)}")
        change = self.record(10, 3, f"issue-practice: base-change pr={pr_url(25)} base=release")
        for listed, code_expected in (([], 3), ([change], 0)):
            with self.subTest(len(listed)):
                code, out, err = self.managing(managing_body(rows, settings=settings), records=listed,
                                               extra=[self.pr_view(25, base="release")])
                self.assertEqual(code, code_expected, err)


class SelfManagingCheckTest(CloseCase):

    def self_managing(self, rows, records=(), extra=()):
        body = working_body().replace("### 共通 (#10 の「すべての作業 Issue に共通するクローズ条件」からコピー)", "### 条件") \
            + "\n" + merge_plan_region(rows)
        self.responses([self.view_body(12, body), self.view_meta(12), self.user(), self.comments(12, list(records)),
                        self.pr_view(20), *extra])
        return self.cli("close", "check", "--issue", f"{REPO}#12", "--role", "self-managing")

    def test_self_managing(self):
        code, out, err = self.self_managing([("1", "PR の名前 1", "#12 自分", "`fix/12-a`", "main", "なし", pr_url(20))])
        self.assertEqual(code, 0, err)
        self.assertEqual([p["url"] for p in out["pr"]], [pr_url(20)])

    def test_self_managing_zero_or_more_rows(self):
        """自己管理 Issue の表の行は 0 個以上で、どの行の PR もマージされている (#344)。"""
        code, out, err = self.self_managing([])
        self.assertEqual(code, 0, err)
        self.assertEqual(out["pr"], [])
        rows = [("1", "PR の名前 1", "#12 自分", "`fix/12-a`", "main", "なし", pr_url(20)),
                ("2", "PR の名前 2", "#12 自分", "`fix/12-b`", "main", "1", pr_url(21))]
        code, out, _ = self.self_managing(rows, extra=[self.pr_view(21, state="OPEN")])
        self.assertEqual(code, 3)
        self.assertEqual([(u["kind"], u["url"]) for u in out["unsatisfied"]], [("pr", pr_url(21))])

    def test_self_managing_row_must_be_itself(self):
        code, out, _ = self.self_managing([("1", "PR の名前 1", "#99 別の Issue", "`fix/99-a`", "main", "なし", pr_url(20))])
        self.assertEqual(code, 3)
        self.assertTrue(out["errors"])


class CommonCopiesTest(CloseCase):

    def test_lists_outdated_open_work_issues(self):
        changed = COMMON.replace("自動テストが CI で成功する", "自動テストがあり、CI で成功する")
        self.responses([self.view_body(10, managing_body(ROWS, common=changed)), self.view_body(12, working_body()),
                        self.view_body(13, working_body(), state="CLOSED"),
                        self.view_body(14, working_body().replace("自動テストが CI で成功する", "自動テストがあり、CI で成功する")),
                        self.sub_issues(10, [(12, "OPEN"), (13, "CLOSED"), (14, "OPEN"), (15, "OPEN")]),
                        self.user(), self.comments(12, [self.approval(12)]), self.comments(14, [self.approval(14)]),
                        self.comments(15, [])])
        code, out, err = self.cli("checkboxes", "common", "--issue", f"{REPO}#10")
        self.assertEqual(code, 3, err)
        self.assertEqual([o["number"] for o in out["outdated"]], [12], "表に行の無い作業 Issue #14 も、sub-issue なので比べる")
        self.assertEqual(out["outdated"][0]["expected"][0], {"group": "expected", "text": "自動テストがあり、CI で成功する"})
        self.assertEqual([s["number"] for s in out["skipped"]], [13], "クローズした作業 Issue は比べない")
        self.assertEqual([u["number"] for u in out["unplanned"]], [15], "承認の記録が無い sub-issue は比べない")

    def test_all_up_to_date(self):
        self.responses([self.view_body(10, managing_body(ROWS)), self.view_body(12, working_body()),
                        self.view_body(13, working_body()), self.sub_issues(10, [(12, "OPEN"), (13, "OPEN")]),
                        self.user(), self.comments(12, [self.approval(12)]), self.comments(13, [self.approval(13)])])
        code, out, err = self.cli("checkboxes", "common", "--issue", f"{REPO}#10")
        self.assertEqual(code, 0, err)
        self.assertEqual(out["outdated"], [])


class RemoveDependencyTest(unittest.TestCase):

    BODY = ("## 問題\n\n困っている。\n\n## 依存先\n\n- #12 の修正を待つ\n    - 補足の行\n- https://github.com/o/r/pull/7 のマージ\n"
            "- #120 の判断\n\n## クローズ条件\n\n- [ ] x\n")

    def test_removes_only_the_item(self):
        ref = {"owner": "o", "repo": "r", "number": 12, "key": "o/r#12", "url": issue_url(12)}
        result = closecheck.remove_dependency(self.BODY, ref, "o/r")
        self.assertEqual(result["removed"], ["- #12 の修正を待つ", "    - 補足の行"])
        self.assertFalse(result["section_removed"])
        self.assertIn("- #120 の判断", result["body"], "#120 は #12 として扱わない")
        self.assertIn("## クローズ条件\n\n- [ ] x\n", result["body"])

    def test_removes_section_when_empty(self):
        body = "## 問題\n\n困っている。\n\n## 依存先\n\n- https://github.com/o/r/issues/12 の修正\n\n## クローズ条件\n\n- [ ] x\n"
        ref = {"owner": "o", "repo": "r", "number": 12, "key": "o/r#12", "url": issue_url(12)}
        result = closecheck.remove_dependency(body, ref, "o/r")
        self.assertTrue(result["section_removed"])
        self.assertEqual(result["body"], "## 問題\n\n困っている。\n\n## クローズ条件\n\n- [ ] x\n")

    def test_other_repository_reference(self):
        body = "## 依存先\n\n- other/x#12 の修正\n- #12 の修正\n"
        ref = {"owner": "other", "repo": "x", "number": 12, "key": "other/x#12", "url": "https://github.com/other/x/issues/12"}
        result = closecheck.remove_dependency(body, ref, "o/r")
        self.assertEqual(result["removed"], ["- other/x#12 の修正"], "別のリポジトリの Issue は #番号 では照合しない")

    def test_no_section(self):
        ref = {"owner": "o", "repo": "r", "number": 12, "key": "o/r#12", "url": issue_url(12)}
        result = closecheck.remove_dependency("## 問題\n\nx\n", ref, "o/r")
        self.assertEqual((result["removed"], result["section_removed"]), ([], False))


class DependentsTest(CloseCase):

    DEPENDENT = "## 問題\n\nx\n\n## 依存先\n\n- #12 の修正を待つ\n\n## クローズ条件\n\n- [ ] y\n"

    def setup(self, state="CLOSED", comments=()):
        self.responses([self.view_meta(12, state=state, blocking=[(40, "OPEN"), (41, "CLOSED")]),
                        self.view_body(40, self.DEPENDENT),
                        {"prefix": ["api", "user"], "stdout": {"login": LOGIN}},
                        {"prefix": ["api", f"repos/{REPO}/issues/40/comments"], "stdout": [list(comments)]},
                        {"prefix": ["issue", "comment"], "stdout": issue_url(40) + "#issuecomment-9\n"},
                        {"prefix": ["issue", "edit"], "stdout": ""}])

    def test_plan(self):
        self.setup()
        code, out, err = self.cli("dependents", "plan", "--issue", f"{REPO}#12")
        self.assertEqual(code, 0, err)
        self.assertEqual([d["number"] for d in out["dependents"]], [40], "クローズした Issue は対象にしない")
        actions = [a["action"] for a in out["dependents"][0]["actions"]]
        self.assertEqual(actions, ["comment", "edit-dependencies"])
        self.assertEqual(out["dependents"][0]["actions"][0]["line"], "issue-practice: dependency-resolved issue=#12")
        self.assertFalse([a for a in self.recorded() if a[:2] in (["issue", "comment"], ["issue", "edit"])])

    def test_resolve(self):
        self.setup()
        code, out, err = self.cli("dependents", "resolve", "--issue", f"{REPO}#12")
        self.assertEqual(code, 0, err)
        comments = [r for r in self.recorded_full() if r["args"][:2] == ["issue", "comment"]]
        self.assertEqual(len(comments), 1)
        self.assertTrue(comments[0]["stdin"].startswith("issue-practice: dependency-resolved issue=#12\n\n"))
        edits = [r for r in self.recorded_full() if r["args"][:2] == ["issue", "edit"]]
        self.assertEqual(edits[0]["stdin"], "## 問題\n\nx\n\n## クローズ条件\n\n- [ ] y\n")
        self.assertEqual([d["action"] for d in out["done"]], ["comment", "edit-dependencies"])

    def test_resolve_skips_recorded_comment(self):
        self.setup(comments=[{"id": 1, "html_url": issue_url(40) + "#issuecomment-1", "created_at": "x", "updated_at": "x",
                              "body": "issue-practice: dependency-resolved issue=#12\n\n済み", "user": {"login": LOGIN}}])
        code, out, err = self.cli("dependents", "resolve", "--issue", f"{REPO}#12")
        self.assertEqual(code, 0, err)
        self.assertFalse([a for a in self.recorded() if a[:2] == ["issue", "comment"]], "記録が既にあれば書かない")

    def test_resolve_needs_closed_issue(self):
        self.setup(state="OPEN")
        code, out, _ = self.cli("dependents", "resolve", "--issue", f"{REPO}#12")
        self.assertEqual(code, 3)
        self.assertFalse([a for a in self.recorded() if a[:2] in (["issue", "comment"], ["issue", "edit"])])


class FixtureShapeTest(unittest.TestCase):
    """固定データの形が、モジュールが読む形と合うこと。"""

    def test_pr_view(self):
        merged = fixture_json("pr-view-273")
        self.assertEqual(sorted(merged), sorted(closecheck.PR_FIELDS.split(",")))
        self.assertTrue(closecheck.pr_merged(merged))
        self.assertFalse(closecheck.pr_merged(fixture_json("pr-view-48")), "クローズされたがマージされていない PR")

    def test_blocking(self):
        data = fixture_json("sandbox-issue-view-blocking")
        self.assertEqual([n["number"] for n in closecheck.open_blocking(data)], [2])

    def test_blocked_by(self):
        data = fixture_json("sandbox-issue-view-blocked-by")
        self.assertEqual([n["number"] for n in closecheck.open_blocked_by(data)], [4])
        self.assertEqual(data["blockedBy"]["totalCount"], len(data["blockedBy"]["nodes"]))


if __name__ == "__main__":
    unittest.main()
