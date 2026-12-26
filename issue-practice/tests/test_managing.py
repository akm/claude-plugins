#!/usr/bin/env python3
"""管理 Issue の計画案の解析と、計画案を GitHub に書く「示す」(managing plan) と「実行する」(managing apply) のテスト
(計画の U3・KTD3・KTD5・KTD7・KTD8・R6・R7・R19・R49 と #344)。

偽の gh (ファイル `issue-practice/tests/fake-gh`) で、計画する Issue・リポジトリのラベルとマイルストーン・作り済みの Issue を返す。
"""

import os
import re
import unittest

from fakegh_case import HERE, FakeGhCase

from issue_practice import bodies, closecheck, issues, managing, mergeplan, records  # noqa: E402

REPO = "o/r"
LOGIN = "akm"
NAME = "20261114-1200-managing-issue-plan-10.md"
SELF_NAME = "20261114-1200-managing-issue-plan-12.md"


def url(n):
    return f"https://github.com/{REPO}/issues/{n}"


TARGET_BODY = "## 問題\n\n一覧が使いにくい。\n\n## クローズ条件\n\n決まっていない。\n"
SELF_BODY = "## 問題\n\n誤字がある。\n\n## クローズ条件\n\n- [ ] 誤字が無い\n"

CLOSING = """### 管理 Issue (#10) 自身のクローズ条件

期待する状態:

- [ ] 作業 Issue がすべてクローズされている

### すべての作業 Issue に共通するクローズ条件

期待する状態:

- [ ] 自動テストが CI で成功する"""

MERGE = """- ブランチの構成: 1
- PR をマージする人: 利用者

| 順番 | PR の名前 (計画時の案) | 作業 Issue | ブランチ | マージ先 | 先にマージが要る PR | PR の URL |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | ✨ feat: 一覧を絞り込めるようにする | a 一覧の絞り込み | `feat/<番号>-filter` | main | なし | |
| 2 | ✨ feat: 一覧を並べ替えられるようにする | b 一覧の並べ替え | `feat/<番号>-sort` | main | 1 | |"""

MERGE_HEAD = MERGE.split("| 1 |")[0]

# 表の 1 行が作業 Issue 1 つの、列が 7 つの表。計画を立てた後の本文では読めるが、計画案には書けない
WORK_MERGE = """- ブランチの構成: 1
- PR をマージする人: 利用者

| 順番 | 作業 Issue | PR の名前 (計画時の案) | ブランチ | マージ先 | 先にマージが要る作業 Issue | PR の URL |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | a 一覧の絞り込み | ✨ feat: 一覧を絞り込めるようにする | `feat/<番号>-filter` | main | なし | |
| 2 | b 一覧の並べ替え | ✨ feat: 一覧を並べ替えられるようにする | `feat/<番号>-sort` | main | a | |"""

# 列「PR の名前 (計画時の案)」が無い、列が 6 つの古い表。計画を立てた後の本文では読めるが、計画案には書けない
LEGACY_MERGE = """- ブランチの構成: 1
- PR をマージする人: 利用者

| 順 | 作業 Issue | ブランチ | マージ先 | 先にマージが要る作業 Issue | PR |
| --- | --- | --- | --- | --- | --- |
| 1 | a 一覧の絞り込み | `feat/<番号>-filter` | main | なし | |
| 2 | b 一覧の並べ替え | `feat/<番号>-sort` | main | a | |"""

WORK_BODY = """## 行う作業

一覧を状態で絞り込めるようにする。

## 動機

- #10

## クローズ条件

### 共通 (#10 の「すべての作業 Issue に共通するクローズ条件」からコピー)

期待する状態:

- [ ] 自動テストが CI で成功する"""


def work_item(key, title, milestone="なし", parent="#10", blocking="なし"):
    return (f"### {key}: {title}\n\n- 分類: タスク\n- 親 Issue: {parent}\n- 依存先の Issue: なし\n"
            f"- この Issue を依存先とする Issue: {blocking}\n- マイルストーン: {milestone}\n- ラベル: なし\n\n"
            f"~~~markdown\n{WORK_BODY}\n~~~\n")


def draft_text(target_body=TARGET_BODY, kind="管理 Issue", closing=CLOSING, merge=MERGE, items=None, number=10,
               target=None):
    items = [work_item("a", "一覧の絞り込み"), work_item("b", "一覧の並べ替え")] if items is None else items
    text = (f"# 計画案: 一覧の改善\n\n## 元にした Issue\n\n- {url(number)} 本文の SHA-256: {bodies.body_sha256(target_body)}\n\n"
            f"## 対象\n\n- Issue: {target or url(number)}\n- 種類: {kind}\n\n## クローズ条件\n\n{closing}\n\n"
            f"## PR マージ計画\n\n{merge}\n")
    if items:
        text += "\n## 作る Issue\n\n" + "\n".join(items)
    return text


class ReadTest(unittest.TestCase):

    def test_reads_managing_draft(self):
        parsed = managing.parse(draft_text(), NAME, REPO)
        self.assertEqual(parsed["errors"], [])
        self.assertEqual((parsed["target"]["ref"]["number"], parsed["target"]["kind"]), (10, "管理 Issue"))
        self.assertEqual(parsed["closing"], CLOSING)
        self.assertEqual([r["work"]["key"] for r in parsed["merge_plan"]["rows"]], ["a", "b"])
        self.assertEqual([r["pr_name"] for r in parsed["merge_plan"]["rows"]],
                         ["✨ feat: 一覧を絞り込めるようにする", "✨ feat: 一覧を並べ替えられるようにする"])
        self.assertEqual([i["key"] for i in parsed["items"]], ["a", "b"])

    def test_errors(self):
        self_merge = MERGE_HEAD + "| 1 | 🐛 fix: 誤字を直す | #12 誤字 | `fix/12-typo` | main | なし | |"
        cases = {
            "対象が元にした Issue に無い": draft_text(target=url(99)),
            "知らない種類": draft_text(kind="親 Issue"),
            "自己管理 Issue に作る Issue": draft_text(target_body=SELF_BODY, kind="自己管理 Issue", number=12, merge=self_merge,
                                               closing="- [ ] 誤字が無い"),
            "自己管理 Issue の表が自分ではない": draft_text(target_body=SELF_BODY, kind="自己管理 Issue", number=12, items=[],
                                                 closing="- [ ] 誤字が無い"),
            "表のキーが作る Issue に無い": draft_text(items=[work_item("a", "一覧の絞り込み")]),
            "クローズ条件にマーク": draft_text(closing="<!-- issue-practice:closing-conditions -->\n\n- [ ] x"),
            "クローズ条件が空": draft_text(closing=""),
            "節の順序": draft_text().replace("## 対象", "## 対象X"),
            "列が 6 つの古い表": draft_text(merge=LEGACY_MERGE),
            "列が 7 つの、表の 1 行が作業 Issue 1 つの表": draft_text(merge=WORK_MERGE),
            "作る Issue の親 Issue が管理 Issue ではない": draft_text(items=[work_item("a", "一覧の絞り込み"),
                                                              work_item("b", "一覧の並べ替え", parent="#99")]),
            "作る Issue に親 Issue が無い": draft_text(items=[work_item("a", "一覧の絞り込み"),
                                                       work_item("b", "一覧の並べ替え", parent="なし")]),
            "自己管理 Issue の表に別の Issue": draft_text(target_body=SELF_BODY, kind="自己管理 Issue", number=12, items=[],
                                               closing="- [ ] 誤字が無い",
                                               merge=MERGE_HEAD + "| 1 | 🐛 fix: 誤字を直す | #12 誤字 | `fix/12-typo` | main | なし | |\n"
                                                     "| 2 | 📝 docs: x | #13 x | `docs/13-x` | main | なし | |"),
            "PR の名前が空": draft_text(merge=MERGE.replace("✨ feat: 一覧を絞り込めるようにする", "")),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertTrue(managing.parse(text, NAME, REPO)["errors"], name)

    def test_self_managing(self):
        merge = MERGE_HEAD + "| 1 | 🐛 fix: 誤字を直す | #12 誤字 | `fix/12-typo` | main | なし | |"
        parsed = managing.parse(draft_text(target_body=SELF_BODY, kind="自己管理 Issue", number=12, merge=merge, items=[],
                                           closing="- [ ] 誤字が無い\n- [ ] 文書の検査が成功する"), SELF_NAME, REPO)
        self.assertEqual(parsed["errors"], [])
        self.assertEqual(parsed["items"], [])

    def test_work_issue_must_not_block_target(self):
        parsed = managing.parse(draft_text(items=[work_item("a", "一覧の絞り込み", blocking="#10"),
                                                  work_item("b", "一覧の並べ替え")]), NAME, REPO)
        self.assertEqual(len(parsed["errors"]), 1, parsed["errors"])
        self.assertIn("計画する Issue (#10) を、項目「この Issue を依存先とする Issue」に書かない", parsed["errors"][0]["message"])

    def test_self_managing_with_zero_or_more_rows(self):
        """自己管理 Issue の表は、行が 0 個以上で、どの行の作業 Issue もその Issue 自身。"""
        for merge in (MERGE_HEAD.rstrip("\n"),
                      MERGE_HEAD + "| 1 | ♻️ refactor: 準備 | #12 誤字 | `refactor/12-prep` | main | なし | |\n"
                                   "| 2 | 🐛 fix: 誤字を直す | #12 誤字 | `fix/12-typo` | main | 1 | |"):
            with self.subTest(rows=merge.count("| #12")):
                parsed = managing.parse(draft_text(target_body=SELF_BODY, kind="自己管理 Issue", number=12, merge=merge, items=[],
                                                   closing="- [ ] 誤字が無い"), SELF_NAME, REPO)
                self.assertEqual(parsed["errors"], [])

    def test_managing_with_zero_rows(self):
        """作業 Issue に PR を計画しない管理 Issue の計画案も書ける (見出しだけの表)。"""
        parsed = managing.parse(draft_text(merge=MERGE_HEAD.rstrip("\n")), NAME, REPO)
        self.assertEqual(parsed["errors"], [])
        self.assertEqual(parsed["merge_plan"]["rows"], [])


class ComposeTest(unittest.TestCase):

    def test_managing_wraps_existing_section_and_appends_merge_plan(self):
        new = managing.compose(TARGET_BODY, "管理 Issue", CLOSING, "MERGE")
        self.assertEqual(new, "## 問題\n\n一覧が使いにくい。\n\n## クローズ条件\n\n<!-- issue-practice:closing-conditions -->\n\n"
                              f"{CLOSING}\n\n<!-- /issue-practice:closing-conditions -->\n\n## PR マージ計画\n\n"
                              "<!-- issue-practice:merge-plan -->\n\nMERGE\n\n<!-- /issue-practice:merge-plan -->\n")
        self.assertEqual(managing.compose(new, "管理 Issue", CLOSING, "MERGE"), new, "もう一度書いても変わらない")

    def test_managing_appends_closing_section_when_missing(self):
        new = managing.compose("## 問題\n\nx\n", "管理 Issue", "C", "M")
        self.assertIn("## 問題\n\nx\n\n## クローズ条件\n\n<!-- issue-practice:closing-conditions -->\n\nC\n\n", new)

    def test_replaces_regions_and_keeps_the_rest(self):
        body = ("前\n\n## クローズ条件\n\n<!-- issue-practice:closing-conditions -->\n\n古い\n\n<!-- /issue-practice:closing-conditions -->\n\n"
                "## 経緯\n\n経緯の本文\n\n## PR マージ計画\n\n<!-- issue-practice:merge-plan -->\n\n古い表\n\n"
                "<!-- /issue-practice:merge-plan -->\n\n後ろ\n")
        new = managing.compose(body, "管理 Issue", "C", "M")
        self.assertEqual(new, body.replace("古い表", "M").replace("古い", "C"))

    def test_self_managing_section_has_no_marks(self):
        new = managing.compose(SELF_BODY, "自己管理 Issue", "- [ ] 誤字が無い\n- [ ] 検査", "M")
        self.assertIn("## クローズ条件\n\n- [ ] 誤字が無い\n- [ ] 検査\n\n## PR マージ計画\n\n<!-- issue-practice:merge-plan -->", new)
        self.assertNotIn("closing-conditions", new)
        self.assertIn("error", managing.compose_checked(
            "## クローズ条件\n\n<!-- issue-practice:closing-conditions -->\n\nx\n\n<!-- /issue-practice:closing-conditions -->\n",
            "自己管理 Issue", "C", "M"))


class ManagingCliCase(FakeGhCase):

    def write_draft(self, text, name=NAME):
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def github(self, body=TARGET_BODY, number=10, open_issues=(), relations=None, milestone=None, comments=(), extra=()):
        relations = relations or {}
        entries = list(extra) + [
            {"prefix": ["issue", "view", str(number), "-R", REPO, "--json", bodies.ISSUE_FIELDS],
             "stdout": {"number": number, "url": url(number), "state": "OPEN", "title": "対象", "body": body, "updatedAt": "x"}},
            {"prefix": ["issue", "view", str(number), "-R", REPO, "--json", closecheck.META_FIELDS],
             "stdout": {"number": number, "url": url(number), "state": "OPEN",
                        "milestone": {"number": 1, "title": milestone, "description": "", "dueOn": None} if milestone else None,
                        "blocking": {"nodes": [], "totalCount": 0}}},
            {"prefix": ["issue", "view", str(number), "-R", REPO, "--json", "number,url,state,title"],
             "stdout": {"number": number, "url": url(number), "state": "OPEN", "title": "対象"}},
            {"prefix": ["label", "list"], "stdout": [{"name": "bug"}]},
            {"prefix": ["api", f"repos/{REPO}/milestones?state=open&per_page=100"], "stdout": [[
                {"number": 1, "title": "R5 (a)", "description": url(5), "html_url": f"https://github.com/{REPO}/milestone/1",
                 "state": "open"}]]},
            {"prefix": ["api", f"repos/{REPO}/issues?state=open&per_page=100"], "stdout": [[
                {"html_url": url(n), "number": n, "title": key, "state": "open", "user": {"login": LOGIN},
                 "body": f"本文\n\n{issues.created_from_line(NAME, key)}"} for n, key in open_issues]]},
            {"prefix": ["api", "user"], "stdout": {"login": LOGIN}},
            {"prefix": ["api", f"repos/{REPO}/issues/{number}/comments"], "stdout": [list(comments)]},
            {"prefix": ["api"], "substring": "/comments", "stdout": [[]]},
            {"prefix": ["issue", "create"], "contains": ["一覧の絞り込み"], "stdout": url(21) + "\n"},
            {"prefix": ["issue", "create"], "contains": ["一覧の並べ替え"], "stdout": url(22) + "\n"},
            {"prefix": ["issue", "edit"], "stdout": ""},
            {"prefix": ["issue", "comment"], "stdout": url(number) + "#issuecomment-1\n"},
        ]
        for n, rel in relations.items():
            entries.insert(0, {"prefix": ["issue", "view", url(n)], "stdout": {
                "number": n, "url": url(n), "state": "OPEN", "milestone": rel.get("milestone"), "labels": [],
                "parent": rel.get("parent"), "blockedBy": {"nodes": [], "totalCount": 0}}})
        self.responses(entries)

    def writes(self):
        return [r for r in self.recorded_full() if r["args"][:2] in (["issue", "create"], ["issue", "edit"],
                                                                    ["issue", "comment"], ["label", "create"])]


class ManagingPlanTest(ManagingCliCase):

    def test_shows_writes_without_writing(self):
        path = self.write_draft(draft_text())
        self.github()
        code, out, err = self.cli("managing", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["body_state"], "pending")
        self.assertEqual([i["key"] for i in out["issues"]["items"]], ["a", "b"])
        self.assertIn("| 2 | ✨ feat: 一覧を並べ替えられるようにする | b 一覧の並べ替え | `feat/<番号>-sort` | main | 1 | |", out["merge_plan"]["content"])
        self.assertFalse(out["approval_recorded"])
        self.assertEqual(self.writes(), [], "示すときは書き込まない")

    def test_changed_body_is_unsatisfied(self):
        path = self.write_draft(draft_text())
        self.github(body=TARGET_BODY + "\n追記\n")
        code, out, _ = self.cli("managing", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertEqual(out["body_state"], "changed")

    def test_body_that_cannot_be_composed_is_unsatisfied(self):
        """本文が計画案を作ったときと同じでも、書き込む本文を組み立てられなければ、示すときに満たさない (#278)。"""
        body = TARGET_BODY + "\n## クローズ条件\n\n二つ目。\n"
        path = self.write_draft(draft_text(target_body=body))
        self.github(body=body)
        code, out, _ = self.cli("managing", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertEqual(out["body_state"], "pending")
        self.assertTrue(any("節「クローズ条件」が複数ある" in e["message"] for e in out["errors"]), out["errors"])

    def test_milestone_must_match_target(self):
        path = self.write_draft(draft_text())
        self.github(milestone="R5 (a)")
        code, out, _ = self.cli("managing", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertTrue(any("マイルストーン" in e["message"] for e in out["errors"]))


    def sub_issues(self, numbers):
        nodes = [{"id": f"I_{n}", "number": n, "state": "OPEN", "title": f"#{n}", "url": url(n)} for n in numbers]
        return {"prefix": ["issue", "view", "10", "-R", REPO, "--json", records.SUB_ISSUE_FIELDS],
                "stdout": {"number": 10, "url": url(10), "subIssues": {"nodes": nodes, "totalCount": len(nodes)}}}

    def test_numbered_work_issue_must_be_sub_issue(self):
        """表の列「作業 Issue」に #<番号> で書いた Issue は、管理 Issue の sub-issue でなければ誤り。"""
        merge = MERGE_HEAD + "| 1 | ✨ feat: 一覧を絞り込めるようにする | #30 既にある | `feat/30-filter` | main | なし | |"
        path = self.write_draft(draft_text(merge=merge, items=[]))
        self.github(extra=[self.sub_issues([31])])
        code, out, _ = self.cli("managing", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertTrue(any("sub-issue ではない" in e["message"] for e in out["errors"]), out["errors"])
        os.remove(self.args_file)
        self.github(extra=[self.sub_issues([30, 31])])
        code, out, err = self.cli("managing", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)


class ManagingApplyTest(ManagingCliCase):

    def test_zero_rows_writes_table_without_graph(self):
        path = self.write_draft(draft_text(merge=MERGE_HEAD.rstrip("\n")))
        self.github()
        code, out, err = self.cli("managing", "apply", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        written = [r for r in self.writes() if r["args"] == ["issue", "edit", url(10), "--body-file", "-"]][0]["stdin"]
        self.assertIn("| " + " | ".join(mergeplan.HEADER) + " |", written)
        self.assertNotIn("```mermaid", written, "表に行が無ければ図を書かない")
        self.assertEqual(mergeplan.read_region(written)["errors"], [])

    def test_creates_issues_and_writes_body(self):
        path = self.write_draft(draft_text())
        self.github()
        code, out, err = self.cli("managing", "apply", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        creates = [r for r in self.writes() if r["args"][:2] == ["issue", "create"]]
        self.assertEqual(len(creates), 2)
        body_edits = [r for r in self.writes() if r["args"] == ["issue", "edit", url(10), "--body-file", "-"]]
        self.assertEqual(len(body_edits), 1)
        written = body_edits[0]["stdin"]
        self.assertIn("<!-- issue-practice:closing-conditions -->\n\n" + CLOSING, written)
        self.assertIn("| 1 | ✨ feat: 一覧を絞り込めるようにする | #21 一覧の絞り込み | `feat/21-filter` | main | なし | |", written,
                      "キーを作った Issue の番号に、ブランチの <番号> を番号に置き換える")
        self.assertIn("| 2 | ✨ feat: 一覧を並べ替えられるようにする | #22 一覧の並べ替え | `feat/22-sort` | main | 1 | |", written)
        region = mergeplan.read_region(written)
        self.assertEqual(region["errors"], [])
        self.assertEqual(mergeplan.extract_graph(region["content"]), mergeplan.graph(region))
        comments = [r for r in self.writes() if r["args"][:2] == ["issue", "comment"]]
        self.assertEqual([c["args"][2] for c in comments], [url(21), url(22), url(10)],
                         "作った作業 Issue と、計画した Issue に approval の記録を書く")
        self.assertTrue(comments[-1]["stdin"].startswith(f"issue-practice: approval draft={NAME}\n\n"))
        self.assertEqual([d["action"] for d in out["done"] if d["action"] in ("write-body", "record-approval")],
                         ["record-approval", "record-approval", "write-body", "record-approval"])

    def test_retry_after_everything_was_written(self):
        path = self.write_draft(draft_text())
        self.github()
        self.cli("managing", "apply", path, "--repo", REPO, "--root", self.root)
        written = [r for r in self.writes() if r["args"] == ["issue", "edit", url(10), "--body-file", "-"]][0]["stdin"]
        os.remove(self.args_file)
        approval = {"id": 1, "html_url": url(10) + "#issuecomment-1", "created_at": "x", "updated_at": "x",
                    "body": f"issue-practice: approval draft={NAME}\n\n承認", "user": {"login": LOGIN}}
        work_approval = lambda n: {"prefix": ["api", f"repos/{REPO}/issues/{n}/comments"], "stdout": [[  # noqa: E731
            {**approval, "html_url": url(n) + "#issuecomment-2"}]]}
        self.github(body=written, open_issues=[(21, "a"), (22, "b")],
                    relations={21: {"parent": {"url": url(10)}}, 22: {"parent": {"url": url(10)}}},
                    comments=[approval], extra=[work_approval(21), work_approval(22)])
        code, out, err = self.cli("managing", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["body_state"], "applied")
        code, out, err = self.cli("managing", "apply", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.writes(), [], "書き込み済みなら何も書かない")

    def test_changed_body_writes_nothing(self):
        path = self.write_draft(draft_text())
        self.github(body=TARGET_BODY + "\n追記\n")
        code, out, _ = self.cli("managing", "apply", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertEqual(self.writes(), [], "本文が変わっていれば、作業 Issue も作らない")

    def test_body_that_cannot_be_composed_writes_nothing(self):
        """managing plan が満たさない本文 (見出し「## クローズ条件」が 2 つある) では、作業 Issue も作らない (#278)。"""
        body = TARGET_BODY + "\n## クローズ条件\n\n二つ目。\n"
        path = self.write_draft(draft_text(target_body=body))
        self.github(body=body)
        code, out, _ = self.cli("managing", "apply", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertEqual(out["done"], [])
        self.assertEqual(self.writes(), [], "書き込む本文を組み立てられなければ、作業 Issue も作らない")

    def test_body_changed_after_plan_reports_done(self):
        """示した後 (作業 Issue を作っている間) に本文が変わったら、作業 Issue を作った後に終了コード 3 で中断し、done に入れる。"""
        path = self.write_draft(draft_text())
        before = {"prefix": ["issue", "view", "10", "-R", REPO, "--json", bodies.ISSUE_FIELDS], "once": True,
                  "stdout": {"number": 10, "url": url(10), "state": "OPEN", "title": "対象", "body": TARGET_BODY,
                             "updatedAt": "x"}}
        self.github(body=TARGET_BODY + "\n追記\n", extra=[before])
        code, out, _ = self.cli("managing", "apply", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertTrue(any("本文が、計画案を作ったときから変わった" in e["message"] for e in out["errors"]), out["errors"])
        self.assertEqual([d["action"] for d in out["done"] if d["action"] == "create"], ["create", "create"])
        self.assertFalse([r for r in self.writes() if r["args"][:3] in (["issue", "edit", url(10)], ["issue", "comment", url(10)])],
                         "計画する Issue の本文も approval の記録も書かない")

    def test_gh_failure_stops_with_done(self):
        """本文の書き込みで gh が失敗したら終了コード 4 で中断し、それまでの書き込みを done に入れる。"""
        path = self.write_draft(draft_text())
        self.github(extra=[{"prefix": ["issue", "edit", url(10), "--body-file", "-"], "exit": 1,
                            "stderr": "HTTP 502: Bad Gateway\n"}])
        code, out, _ = self.cli("managing", "apply", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 4)
        self.assertEqual(out["gh_error"]["args"][:3], ["issue", "edit", url(10)])
        self.assertEqual([(d["action"], d["url"]) for d in out["done"]],
                         [("create", url(21)), ("set-parent", url(21)), ("record-approval", url(21)),
                          ("create", url(22)), ("set-parent", url(22)), ("record-approval", url(22))],
                         "作業 Issue の作成までを done に入れ、本文の書き込みは入れない")
        self.assertEqual([r["args"][2] for r in self.writes() if r["args"][:2] == ["issue", "comment"]], [url(21), url(22)],
                         "本文を書けなければ、計画した Issue に approval の記録を書かない")

    def test_retry_after_approval_failed(self):
        """本文を書いた後に approval の記録の書き込みで失敗したら、やり直しでは approval の記録だけを書く。"""
        path = self.write_draft(draft_text())
        self.github(extra=[{"prefix": ["issue", "comment", url(10)], "exit": 1, "stderr": "HTTP 502: Bad Gateway\n"}])
        code, out, _ = self.cli("managing", "apply", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 4)
        self.assertEqual(out["gh_error"]["args"][:3], ["issue", "comment", url(10)])
        self.assertEqual(out["done"][-1]["action"], "write-body")
        written = [r for r in self.writes() if r["args"] == ["issue", "edit", url(10), "--body-file", "-"]][0]["stdin"]
        os.remove(self.args_file)
        approval = {"id": 1, "html_url": url(10) + "#issuecomment-1", "created_at": "x", "updated_at": "x",
                    "body": f"issue-practice: approval draft={NAME}\n\n承認", "user": {"login": LOGIN}}
        work_approval = lambda n: {"prefix": ["api", f"repos/{REPO}/issues/{n}/comments"], "stdout": [[  # noqa: E731
            {**approval, "html_url": url(n) + "#issuecomment-2"}]]}
        self.github(body=written, open_issues=[(21, "a"), (22, "b")],
                    relations={21: {"parent": {"url": url(10)}}, 22: {"parent": {"url": url(10)}}},
                    extra=[work_approval(21), work_approval(22)])
        code, out, err = self.cli("managing", "apply", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["body_state"], "applied")
        self.assertEqual([d["action"] for d in out["done"]], ["record-approval"])
        self.assertEqual([r["args"][:3] for r in self.writes()], [["issue", "comment", url(10)]],
                         "作業 Issue も本文も書かず、計画した Issue の approval の記録だけを書く")

    def test_self_managing(self):
        merge = MERGE_HEAD + "| 1 | 🐛 fix: 誤字を直す | #12 誤字 | `fix/12-typo` | main | なし | |"
        path = self.write_draft(draft_text(target_body=SELF_BODY, kind="自己管理 Issue", number=12, merge=merge, items=[],
                                           closing="- [ ] 誤字が無い\n- [ ] 文書の検査が成功する"), name=SELF_NAME)
        self.github(body=SELF_BODY, number=12)
        code, out, err = self.cli("managing", "apply", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        written = [r for r in self.writes() if r["args"][:2] == ["issue", "edit"]][0]["stdin"]
        self.assertIn("## クローズ条件\n\n- [ ] 誤字が無い\n- [ ] 文書の検査が成功する\n\n## PR マージ計画", written)
        self.assertIn("| 1 | 🐛 fix: 誤字を直す | #12 誤字 | `fix/12-typo` | main | なし | |", written)
        self.assertFalse([r for r in self.writes() if r["args"][:2] == ["issue", "create"]])


class DocTest(unittest.TestCase):
    """文書 `issue-practice/skills/managing-issue-plan/references/merge-plan.md` の計画案の節が、モジュールの定数と一致すること。"""

    def test_sections_and_fields(self):
        path = os.path.join(HERE, "..", "skills", "managing-issue-plan", "references", "merge-plan.md")
        with open(path, encoding="utf-8") as f:
            doc = f.read()
        table_text = doc.split("| 節 | 書くこと |\n| --- | --- |\n")[1].split("\n\n")[0]
        self.assertEqual(tuple(line.split("|")[1].strip() for line in table_text.splitlines()), managing.SECTIONS)
        first = table_text.splitlines()[0]
        self.assertEqual(tuple(re.findall(r"項目「([^」]+)」", first)), managing.TARGET_FIELDS)
        self.assertEqual(tuple(re.findall(r"`([^`]+)`", first)), managing.KINDS)


if __name__ == "__main__":
    unittest.main()
