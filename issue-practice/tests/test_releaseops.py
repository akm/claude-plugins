#!/usr/bin/env python3
"""リリース計画の計画案を GitHub に書く「示す」(release plan) と「実行する」(release apply) のテスト
(計画の U4・R38・R39・R40・KTD3・KTD5)。

状態を持つ偽の GitHub (ファイル `issue-practice/tests/fakegithub.py`) で、関数 `gh.run` を差し替える。途中で失敗させてから
同じ計画案でやり直し、済んでいない書き込みだけを行うことを確認する。
"""

import datetime
import json
import os
import re
import tempfile
import unittest
from unittest import mock

from fakegh_case import HERE, FakeGhCase
from fakegithub import FakeGitHub

from issue_practice import bodies, config, gh, releaseops, releaseplan  # noqa: E402

REPO = "o/r"
NAME = "20261114-1200-release-plan-next.md"
NAME2 = "20261115-1200-release-plan-next.md"


def draft_text(rows, dests="なし", cancels="なし", kind="新しい計画", current=None, target="なし"):
    """rows は (#番号 かキー, 主題) の配列。current は (URL, 本文) か None。"""
    sources = f"- {current[0]} 本文の SHA-256: {bodies.body_sha256(current[1])}" if current else "- なし"
    table = "\n".join(f"| {i} | {ref} | {subject} |" for i, (ref, subject) in enumerate(rows, start=1))
    return (f"# 計画案: 次のリリース\n\n## 元にした Issue\n\n{sources}\n\n"
            f"## 対象\n\n- 種類: {kind}\n- リリース対象: {target}\n- 今の計画: {current[0] if current else 'なし'}\n\n"
            f"## リリースの順番\n\n| 順 | リリース Issue | 主題 |\n| --- | --- | --- |\n{table}\n\n"
            f"## Issue の入れ先\n\n{dests}\n\n## 取りやめるリリース\n\n{cancels}\n")


def dest_table(*pairs):
    return "| Issue | 入れるリリース |\n| --- | --- |\n" + "\n".join(f"| {a} | {b} |" for a, b in pairs)


def cancel_table(*rows):
    return "| リリース Issue | 理由 | メモの移し先 |\n| --- | --- | --- |\n" + "\n".join(f"| {a} | {b} | {c} |" for a, b, c in rows)


class ParseTest(unittest.TestCase):

    def parse(self, text, name=NAME):
        return releaseops.parse_plan(text, name, REPO)

    def test_reads_draft(self):
        parsed = self.parse(draft_text([("#3", "既存"), ("a", "新しい")], dests=dest_table(("#5", "a"), ("#6", "未定"))))
        self.assertEqual(parsed["errors"], [])
        self.assertEqual(parsed["kind"], "新しい計画")
        self.assertEqual([(r["number"], r["key"]) for r in parsed["rows"]], [(3, None), (None, "a")])
        self.assertEqual([(d["number"], d["value"]) for d in parsed["dests"]], [(5, "a"), (6, "未定")])

    def test_errors(self):
        url = "https://github.com/o/r/issues/30"
        cases = {
            "知らない種類": draft_text([("a", "x")], kind="大きな計画"),
            "入れ先が表に無い": draft_text([("a", "x")], dests=dest_table(("#5", "b"))),
            "入れ先がリリース Issue": draft_text([("#3", "x")], dests=dest_table(("#3", "#3"))),
            "キー plan": draft_text([("plan", "x")]),
            "急ぎで今の計画が無い": draft_text([("a", "x")], kind="急ぎのリリースの追加"),
            "急ぎで取りやめる": draft_text([("#3", "x"), ("a", "y")], kind="急ぎのリリースの追加", current=(url, "b"),
                                    cancels=cancel_table(("#4", "理由", "なし"))),
            "急ぎでキーが無い": draft_text([("#3", "x")], kind="急ぎのリリースの追加", current=(url, "b")),
            "取りやめるのが表にもある": draft_text([("#3", "x")], cancels=cancel_table(("#3", "理由", "なし"))),
            "今の計画が元にした Issue に無い": draft_text([("a", "x")]).replace("- 今の計画: なし", f"- 今の計画: {url}"),
            "節の順序": draft_text([("a", "x")]).replace("## Issue の入れ先", "## 入れ先"),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertTrue(self.parse(text)["errors"], name)


class ReleaseOpsCase(unittest.TestCase):

    def setUp(self):
        self.gh = FakeGitHub(REPO)
        patcher = mock.patch.object(gh, "run", self.gh.run)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(releaseops, "today", lambda: datetime.date(2026, 11, 14))
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name  # リポジトリのルート。設定ファイルを書かなければ、設定ファイルが無いものとして扱う

    def write_config(self, issue_types=None, text=None):
        """リポジトリのルート (self.root) に設定ファイルを書く。text を渡せば、その文字列をそのまま書く。"""
        path = config.config_path(self.root)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text if text is not None else json.dumps({"issue_types": issue_types}))

    def write_draft(self, text, name=NAME):
        path = os.path.join(self._tmp.name, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def writes(self):
        reads = (["api", "user"], ["label", "list"], ["issue", "list"], ["issue", "view"], ["pr", "view"])
        return [c for c in self.gh.calls if c["args"][:2] not in reads
                and not (c["args"][0] == "api" and "-X" not in c["args"])]

    def find(self, pattern):
        return [n for n, i in self.gh.issues.items() if re.search(pattern, i["title"])]

    def released(self, subject, done=False):
        """主題 subject のリリース Issue とマイルストーンを、前もって作っておく。"""
        number = self.gh.add_issue("仮")
        self.gh.issues[number]["title"] = releaseplan.release_title(number, subject, draft=not done)
        milestone = self.gh.add_milestone(releaseplan.milestone_title(number, subject), f"リリース Issue: {self.gh.url(number)}")
        self.gh.issues[number]["body"] = f"## 参照\n\n- リリースマイルストーン: {self.gh.milestones[milestone]['html_url']}\n"
        return number, milestone

    def current_plan(self, rows, date="20261101"):
        body = "## リリースの順番\n\n" + releaseplan.render_table([{"number": n, "subject": s} for n, s in rows]) + "\n"
        self.gh.add_label("current")
        number = self.gh.add_issue(releaseplan.plan_title(date), body=body, labels=["current"])
        return number, body


class FirstPlanTest(ReleaseOpsCase):

    def setUp(self):
        super().setUp()
        self.gh.add_issue("要望 1")  # #1
        self.gh.add_issue("要望 2")  # #2
        self.path = self.write_draft(draft_text([("a", "バックアップ"), ("b", "絞り込み")],
                                                dests=dest_table(("#1", "a"), ("#2", "b"))))

    def test_plan_shows_steps_without_writing(self):
        result = releaseops.plan(self.path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(self.writes(), [], "示すときは書き込まない")
        self.assertEqual([l["name"] for l in result["labels_to_create"]], ["current"])
        self.assertEqual([(a["step"], a["action"]) for a in result["actions"]], [
            (0, "create-label"), (1, "create-plan"), (1, "record-approval"),
            (2, "create-release"), (2, "set-release-number"), (2, "create-milestone"), (2, "write-release-body"),
            (2, "create-release"), (2, "set-release-number"), (2, "create-milestone"), (2, "write-release-body"),
            (2, "set-milestone"), (2, "set-milestone"), (2, "write-plan-table"), (3, "add-current"),
            (5, "record-current-swap")], "古い計画が無いので、手順 4 と 6 は行わない")

    def test_apply_writes_first_plan(self):
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        plan = self.find("^📅 リリース計画 20261114$")
        self.assertEqual(len(plan), 1)
        plan = self.gh.issues[plan[0]]
        self.assertEqual(plan["labels"], ["current"])
        releases = self.find("🔖 リリース")
        self.assertEqual([self.gh.issues[n]["title"] for n in releases],
                         [f"[DRAFT] 🔖 リリース R{releases[0]} (バックアップ)", f"[DRAFT] 🔖 リリース R{releases[1]} (絞り込み)"],
                         "題名に番号を書き足す")
        for number in releases:
            milestone = next(m for m in self.gh.milestones.values() if m["title"].startswith(f"R{number} "))
            self.assertIn(self.gh.url(number), milestone["description"], "マイルストーンの説明にリリース Issue の URL")
            self.assertIn(milestone["html_url"], self.gh.issues[number]["body"], "リリース Issue の本文にマイルストーンの URL")
        self.assertEqual(self.gh.milestones[self.gh.issues[1]["milestone"]]["title"], f"R{releases[0]} (バックアップ)")
        self.assertEqual(self.gh.milestones[self.gh.issues[2]["milestone"]]["title"], f"R{releases[1]} (絞り込み)")
        rows = releaseplan.parse_table(plan["body"])["rows"]
        self.assertEqual([r["number"] for r in rows], releases)
        kinds = [c["body"].split("\n")[0] for c in self.gh.comments[plan["number"]]]
        self.assertEqual(kinds, [f"issue-practice: approval draft={NAME}", "issue-practice: current-swap date=2026-11-14"])
        # やり直しても、何も書かない
        before = len(self.writes())
        again = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(again["status"], "ok", again["errors"])
        self.assertEqual(again["done"], [])
        self.assertEqual(len(self.writes()), before)
        decided = releaseplan.current_and_next(REPO)
        self.assertEqual(decided["errors"], [], "作った計画から、今のリリースと次のリリースを決められる")
        self.assertEqual((decided["current"], decided["next"]["number"]), (None, releases[0]))

    def test_retry_after_failure_in_step_2(self):
        """手順 1・2 の途中 (2 つ目のマイルストーンを作るところ) で失敗させ、やり直すと、作り済みのものは作らない。"""
        created = []

        def fail(args):
            if args[:2] == ["api", f"repos/{REPO}/milestones"] and "POST" in args:
                created.append(args)
                return len(created) == 2
            return False
        self.gh.fail_when = fail
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "gh_failed")
        self.assertEqual(result["done"][-1]["action"], "set-release-number")
        self.assertNotIn("current", sum((i["labels"] for i in self.gh.issues.values() if "リリース計画" in i["title"]), []),
                         "途中では、新しい計画に current が無い")
        shown = releaseops.plan(self.path, REPO, self.root)
        self.assertEqual(shown["status"], "ok", shown["errors"])
        self.assertEqual([a["action"] for a in shown["actions"]][:2], ["create-milestone", "write-release-body"],
                         "作り済みのリリース Issue は作らず、残りから行う")
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(len(self.find("リリース計画")), 1)
        self.assertEqual(len(self.find("🔖 リリース")), 2)
        self.assertEqual(len(self.gh.milestones), 2)


class SecondPlanTest(ReleaseOpsCase):

    def setUp(self):
        super().setUp()
        self.r1, self.m1 = self.released("バックアップ", done=True)
        self.gh.add_comment(self.r1, f"issue-practice: draft-removed date=2026-11-01\n\n承認した。")
        self.r2, self.m2 = self.released("取りやめる")
        self.gh.add_comment(self.r2, "入れたいこと: 一覧の CSV 出力")
        self.old, self.old_body = self.current_plan([(self.r1, "バックアップ"), (self.r2, "取りやめる")])
        self.gh.add_issue("要望", milestone=self.m2)  # 取りやめるリリースのマイルストーンにある Issue
        self.wish = max(self.gh.issues)
        self.path = self.write_draft(draft_text(
            [(f"#{self.r1}", "バックアップ"), ("c", "まとめ")], dests=dest_table((f"#{self.wish}", "c")),
            cancels=cancel_table((f"#{self.r2}", "c にまとめた", "c")),
            current=(self.gh.url(self.old), self.old_body)), name=NAME2)

    def test_retry_after_interruption_in_step_4(self):
        """手順 3 の後 (ラベル current が 2 つ) で中断し、やり直すと、手順 4・5・6 と取りやめだけを行う。"""
        self.gh.fail_when = lambda args: args[:2] == ["issue", "edit"] and "--remove-label" in args
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "gh_failed")
        self.assertEqual(result["done"][-1]["action"], "add-current")
        current = releaseplan.current_and_next(REPO)
        self.assertTrue(current["swapping"], "current の付いた計画が 2 つあるのは付け替えの途中")
        shown = releaseops.plan(self.path, REPO, self.root)
        self.assertEqual(shown["status"], "ok", shown["errors"])
        self.assertEqual([(a["step"], a["action"]) for a in shown["actions"]], [
            (4, "remove-current"), (5, "record-current-swap"), (6, "close-old-plan"), (7, "copy-memo"),
            (7, "record-cancel"), (7, "close-cancelled-release"), (7, "close-cancelled-milestone")])
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        old = self.gh.issues[self.old]
        self.assertEqual((old["state"], old["labels"]), ("CLOSED", []))
        new = self.find("リリース計画 20261114")[0]
        swap = self.gh.comments[new][-1]["body"]
        self.assertTrue(swap.startswith(f"issue-practice: current-swap date=2026-11-14 old=#{self.old}\n"), swap)
        c = self.find(r"\(まとめ\)")[0]
        self.assertEqual(self.gh.milestones[self.gh.issues[self.wish]["milestone"]]["title"], f"R{c} (まとめ)",
                         "取りやめたリリースの Issue を、入れ先に移す")
        cancelled = self.gh.issues[self.r2]
        self.assertEqual((cancelled["state"], cancelled["state_reason"]), ("CLOSED", "not planned"))
        self.assertEqual(self.gh.milestones[self.m2]["state"], "closed")
        self.assertTrue(self.gh.comments[self.r2][-1]["body"].startswith(f"issue-practice: plan-change draft={NAME2}\n"))
        copied = [x["body"] for x in self.gh.comments[c]]
        self.assertEqual(len(copied), 1)
        self.assertIn(self.gh.comments[self.r2][0]["html_url"], copied[0])
        self.assertIn("入れたいこと: 一覧の CSV 出力", copied[0])
        self.assertEqual(releaseops.plan(self.path, REPO, self.root)["actions"], [], "書き終えた後は、行う書き込みが無い")

    def test_old_plan_changed_is_unsatisfied(self):
        self.gh.issues[self.old]["body"] += "\n追記\n"
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertEqual(self.writes(), [])

    def test_missing_cancellation_is_unsatisfied(self):
        path = self.write_draft(draft_text([(f"#{self.r1}", "バックアップ")], current=(self.gh.url(self.old), self.old_body)),
                                name="20261115-1300-release-plan-next.md")
        result = releaseops.plan(path, REPO, self.root)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertTrue(any(f"#{self.r2}" in e["message"] for e in result["errors"]), result["errors"])

    def test_issue_left_in_cancelled_milestone_is_unsatisfied(self):
        path = self.write_draft(draft_text([(f"#{self.r1}", "バックアップ")], cancels=cancel_table((f"#{self.r2}", "理由", "なし")),
                                           current=(self.gh.url(self.old), self.old_body)), name="20261115-1300-release-plan-next.md")
        result = releaseops.plan(path, REPO, self.root)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertTrue(any(f"#{self.wish}" in e["message"] for e in result["errors"]), result["errors"])


class UrgentTest(ReleaseOpsCase):

    def test_adds_row_to_current_plan(self):
        r1, _ = self.released("バックアップ")
        old, body = self.current_plan([(r1, "バックアップ")])
        path = self.write_draft(draft_text([("hotfix", "急ぎの修正"), (f"#{r1}", "バックアップ")], kind="急ぎのリリースの追加",
                                           current=(self.gh.url(old), body)))
        result = releaseops.apply(path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(len(self.find("リリース計画")), 1, "新しい計画を作らない")
        hotfix = self.find("急ぎの修正")[0]
        rows = releaseplan.parse_table(self.gh.issues[old]["body"])["rows"]
        self.assertEqual([r["number"] for r in rows], [hotfix, r1])
        self.assertEqual(self.gh.issues[old]["labels"], ["current"])
        kinds = [c["body"].split("\n")[0] for c in self.gh.comments[old]]
        self.assertEqual(kinds, [f"issue-practice: approval draft={NAME}", f"issue-practice: plan-change draft={NAME}"])
        again = releaseops.apply(path, REPO, self.root)
        self.assertEqual((again["status"], again["done"]), ("ok", []), again["errors"])


def add_target_text(current=None, new="mobile", existing="platform", extra=""):
    """種類「リリース対象の追加」の計画案。current は (URL, 本文) か None。"""
    sources = f"- {current[0]} 本文の SHA-256: {bodies.body_sha256(current[1])}" if current else "- なし"
    return (f"# 計画案: リリース対象 {new} を足す\n\n## 元にした Issue\n\n{sources}\n\n"
            f"## 対象\n\n- 種類: リリース対象の追加\n- リリース対象: {new}\n- 今の計画: {current[0] if current else 'なし'}\n"
            f"- 既にあるリリース対象: {existing}\n{extra}")


ADD_NAME = "20261115-1300-release-plan-add-mobile.md"


class AddTargetParseTest(unittest.TestCase):

    def parse(self, text):
        return releaseops.parse_plan(text, ADD_NAME, REPO)

    def test_reads_draft(self):
        parsed = self.parse(add_target_text())
        self.assertEqual(parsed["errors"], [])
        self.assertEqual((parsed["kind"], parsed["target"], parsed["existing_target"]), ("リリース対象の追加", "mobile", "platform"))
        self.assertEqual((parsed["rows"], parsed["dests"], parsed["cancels"]), ([], [], []))

    def test_errors(self):
        cases = {
            "既にあるリリース対象が無い": add_target_text().replace("- 既にあるリリース対象: platform\n", ""),
            "足すリリース対象と同じ名前": add_target_text(existing="mobile"),
            "名前の形ではない": add_target_text(existing="プラットフォーム"),
            "足すリリース対象が無い": add_target_text(new="なし"),
            "ほかの節がある": add_target_text(extra="\n## リリースの順番\n\nなし\n"),
            "ほかの種類で節が対象だけ": add_target_text().replace("リリース対象の追加", "新しい計画"),
            "ほかの種類に既にあるリリース対象": draft_text([("a", "x")]).replace("- 今の計画: なし\n",
                                                                         "- 今の計画: なし\n- 既にあるリリース対象: platform\n"),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertTrue(self.parse(text)["errors"], name)


class AddTargetTest(ReleaseOpsCase):
    """リリース対象が 1 つのリポジトリに、2 つ目のリリース対象 mobile を足し、既にあるリリース対象に名前 platform を付ける (R41)。"""

    def setUp(self):
        super().setUp()
        self.old_plan = self.gh.add_issue(releaseplan.plan_title("20261001"), state="CLOSED")  # 表に無いクローズした計画
        self.r0, self.m0 = self.released("前の計画でクローズした", done=True)  # 今の計画の表に無いクローズしたリリース
        self.gh.issues[self.r0]["state"] = "CLOSED"
        self.gh.milestones[self.m0]["state"] = "closed"
        self.r1, self.m1 = self.released("バックアップ", done=True)
        self.gh.add_comment(self.r1, "issue-practice: draft-removed date=2026-11-01\n\n承認した。")
        self.gh.issues[self.r1]["state"] = "CLOSED"
        self.gh.milestones[self.m1]["state"] = "closed"
        self.r2, self.m2 = self.released("絞り込み")
        self.wish = self.gh.add_issue("要望", milestone=self.m2)
        self.plan, self.plan_body = self.current_plan([(self.r1, "バックアップ"), (self.r2, "絞り込み")])
        self.path = self.write_draft(add_target_text(current=(self.gh.url(self.plan), self.plan_body)), name=ADD_NAME)

    def test_plan_shows_labels_titles_and_milestones(self):
        result = releaseops.plan(self.path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(self.writes(), [], "示すときは書き込まない")
        self.assertEqual((result["kind"], result["target"], result["existing_target"]), ("リリース対象の追加", "mobile", "platform"))
        self.assertEqual([l["name"] for l in result["labels_to_create"]], ["release-target:platform", "release-target:mobile"])
        label = "release-target:platform"
        expected = [
            (0, "create-label", "release-target:platform"), (0, "create-label", "release-target:mobile"),
            (1, "record-approval", self.gh.url(self.plan)),
            (2, "add-label", self.gh.url(self.r1)),
            (2, "rename-issue", f"🔖 リリース R{self.r1} platform (バックアップ)"),
            (2, "add-label", self.gh.url(self.r2)),
            (2, "rename-issue", f"[DRAFT] 🔖 リリース R{self.r2} platform (絞り込み)"),
            (2, "add-label", self.gh.url(self.plan)),
            (2, "rename-issue", "📅 リリース計画 platform 20261101"),
            (2, "rename-milestone", f"R{self.r1} platform (バックアップ)"),
            (2, "rename-milestone", f"R{self.r2} platform (絞り込み)"),
            (3, "record-plan-change", self.gh.url(self.plan)),
        ]
        self.assertEqual([(a["step"], a["action"], a.get("title") or a.get("label") if a["action"] in ("rename-issue", "rename-milestone", "create-label")
                           else a["url"]) for a in result["actions"]], expected)
        self.assertTrue(all(a["label"] == label for a in result["actions"] if a["action"] == "add-label"))

    def test_apply_names_existing_target(self):
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        label = "release-target:platform"
        plan = self.gh.issues[self.plan]
        self.assertEqual((plan["title"], plan["labels"]), ("📅 リリース計画 platform 20261101", ["current", label]))
        self.assertEqual(self.gh.issues[self.r1]["title"], f"🔖 リリース R{self.r1} platform (バックアップ)", "表のクローズしたリリースも変える")
        self.assertEqual(self.gh.issues[self.r2]["title"], f"[DRAFT] 🔖 リリース R{self.r2} platform (絞り込み)")
        for number in (self.r1, self.r2):
            self.assertEqual(self.gh.issues[number]["labels"], [label])
        self.assertEqual(self.gh.milestones[self.m1]["title"], f"R{self.r1} platform (バックアップ)")
        self.assertEqual(self.gh.milestones[self.m2]["title"], f"R{self.r2} platform (絞り込み)")
        self.assertEqual(self.gh.issues[self.wish]["milestone"], self.m2, "マイルストーンの名前を変えても、Issue の設定は残る")
        # 表に無いクローズした Issue とマイルストーンは変えない
        self.assertEqual((self.gh.issues[self.old_plan]["title"], self.gh.issues[self.old_plan]["labels"]),
                         (releaseplan.plan_title("20261001"), []))
        self.assertEqual(self.gh.issues[self.r0]["title"], releaseplan.release_title(self.r0, "前の計画でクローズした", draft=False))
        self.assertEqual(self.gh.milestones[self.m0]["title"], releaseplan.milestone_title(self.r0, "前の計画でクローズした"))
        comments = [c["body"] for c in self.gh.comments[self.plan]]
        self.assertEqual([c.split("\n")[0] for c in comments],
                         [f"issue-practice: approval draft={ADD_NAME}", f"issue-practice: plan-change draft={ADD_NAME}"])
        self.assertIn(f"#{self.r1} 🔖 リリース R{self.r1} platform (バックアップ)", comments[1])
        self.assertIn(f"R{self.r2} platform (絞り込み)", comments[1])
        # やり直しても、何も書かない
        again = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual((again["status"], again["done"]), ("ok", []), again["errors"])
        # 名前を付けた後は、リリース対象ごとに今と次を決められ、見直しも形どおり
        decided = releaseplan.current_and_next(REPO, target="platform")
        self.assertEqual(decided["errors"], [])
        self.assertEqual(decided["next"]["number"], self.r2)
        self.assertEqual(releaseplan.current_and_next(REPO)["status"], "unsatisfied", "リリース対象の指定が要る")
        self.assertEqual(releaseops.review(REPO, target="platform")["errors"], [])
        self.assertEqual(releaseops.review(REPO, target="mobile")["errors"], [])

    def test_first_plan_of_new_target_after_naming(self):
        """名前を付けた後に、足すリリース対象の最初の計画を、種類「新しい計画」で立てられる。"""
        self.assertEqual(releaseops.apply(self.path, REPO, self.root)["status"], "ok")
        path = self.write_draft(draft_text([("app", "アプリ")], target="mobile"), name="20261115-1400-release-plan-mobile.md")
        result = releaseops.apply(path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        plan = self.gh.issues[self.find("^📅 リリース計画 mobile 20261114$")[0]]
        self.assertEqual(sorted(plan["labels"]), ["current", "release-target:mobile"])
        app = self.find("アプリ")[0]
        self.assertEqual(self.gh.issues[app]["title"], f"[DRAFT] 🔖 リリース R{app} mobile (アプリ)")
        self.assertEqual(releaseops.review(REPO, target="mobile")["errors"], [])
        self.assertEqual(releaseops.review(REPO, target="platform")["errors"], [])
        # 足すリリース対象の計画があっても、名前を付ける計画案をやり直せる (足すリリース対象のものは変えない)
        again = releaseops.plan(self.path, REPO, self.root)
        self.assertEqual((again["status"], again["actions"]), ("ok", []), again["errors"])

    def test_third_target_needs_no_naming(self):
        """3 つ目のリリース対象は、種類「新しい計画」の計画案だけで足せる。"""
        self.assertEqual(releaseops.apply(self.path, REPO, self.root)["status"], "ok")
        path = self.write_draft(draft_text([("web", "ウェブ")], target="web"), name="20261115-1400-release-plan-web.md")
        result = releaseops.apply(path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(releaseplan.fetch_targets(REPO)[0], ["mobile", "platform", "web"])

    def test_retry_after_failure(self):
        """マイルストーンの名前を変えるところで失敗させ、同じ計画案でやり直すと、残りだけを行う。"""
        self.gh.fail_when = lambda args: args[0] == "api" and "PATCH" in args and f"milestones/{self.m2}" in args[1]
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "gh_failed")
        self.assertEqual(result["done"][-1]["action"], "rename-milestone")
        shown = releaseops.plan(self.path, REPO, self.root)
        self.assertEqual(shown["status"], "ok", shown["errors"])
        self.assertEqual([(a["action"], a.get("title")) for a in shown["actions"]],
                         [("rename-milestone", f"R{self.r2} platform (絞り込み)"), ("record-plan-change", None)],
                         "名前を付け終えたものは、名前を付けたものとして扱う")
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(self.gh.milestones[self.m2]["title"], f"R{self.r2} platform (絞り込み)")
        self.assertIn(f"#{self.r1} 🔖 リリース R{self.r1} platform (バックアップ)", self.gh.comments[self.plan][-1]["body"],
                      "やり直した後の記録にも、前の実行で名前を変えたものを書く")

    def test_new_target_plan_without_naming_is_unsatisfied(self):
        path = self.write_draft(draft_text([("app", "アプリ")], target="mobile"), name="20261115-1400-release-plan-mobile.md")
        result = releaseops.plan(path, REPO, self.root)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertTrue(any("リリース対象の追加" in e["message"] and f"#{self.plan}" in e["message"] for e in result["errors"]),
                        result["errors"])

    def test_state_errors(self):
        """示すときに、書き込む内容の誤りをすべて見つけ、何も書き込まない。"""
        self.gh.add_label("release-target:web")  # ほかのリリース対象
        self.gh.issues[self.plan]["body"] += "\n追記\n"  # 計画案を作った後に本文が変わった
        pending = self.gh.add_issue(releaseplan.release_title(None, "番号の前"))  # 番号を書き足す前のリリース Issue
        self.gh.milestones[self.m2]["title"] = "名前の形ではない"  # マイルストーンが見つからない
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertEqual(self.writes(), [])
        messages = "\n".join(e["message"] for e in result["errors"])
        for expected in ("release-target:web", "本文が、計画案を作ったときから変わった", f"#{pending}",
                         f"リリース Issue #{self.r2} のリリースマイルストーンが 0 つ"):
            self.assertIn(expected, messages)

    def test_current_plan_mismatch(self):
        path = self.write_draft(add_target_text(), name="20261115-1400-release-plan-add-mobile.md")
        result = releaseops.plan(path, REPO, self.root)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertTrue(any(f"#{self.plan}" in e["message"] for e in result["errors"]), result["errors"])
        self.current_plan([], date="20261102")
        result = releaseops.plan(self.path, REPO, self.root)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertTrue(any("2 つある" in e["message"] for e in result["errors"]), result["errors"])


class IssueTypeTest(ReleaseOpsCase):
    """作るリリース計画 Issue とリリース Issue に、設定ファイルの対応で Issue type を設定する (#344)。"""

    TYPES = {"plan": "Plan", "release": "Release"}

    def setUp(self):
        super().setUp()
        self.gh.issue_types = {"Plan": True, "Release": True, "Task": True}
        self.gh.add_issue("要望 1")  # #1
        self.path = self.write_draft(draft_text([("a", "バックアップ"), ("b", "絞り込み")], dests=dest_table(("#1", "a"))))

    def issue_type_of(self, pattern):
        return [self.gh.issues[n]["issue_type"] for n in self.find(pattern)]

    def test_sets_types_when_creating(self):
        self.write_config(self.TYPES)
        shown = releaseops.plan(self.path, REPO, self.root)
        self.assertEqual(shown["status"], "ok", shown["errors"])
        self.assertEqual(shown["issue_types"], {"plan": {"name": "Plan", "reason": None},
                                                "release": {"name": "Release", "reason": None}})
        self.assertEqual([(a["action"], a["type"]) for a in shown["actions"] if a["action"].startswith("create-") and "type" in a],
                         [("create-plan", "Plan"), ("create-release", "Release"), ("create-release", "Release")])
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(self.issue_type_of("リリース計画"), ["Plan"])
        self.assertEqual(self.issue_type_of("🔖 リリース"), ["Release", "Release"])
        self.assertEqual(self.gh.issues[1]["issue_type"], None, "入れ先の Issue の Issue type は変えない")
        again = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual((again["status"], again["done"]), ("ok", []), again["errors"])

    def test_without_config_creates_without_type(self):
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual({k: v["name"] for k, v in result["issue_types"].items()}, {"plan": None, "release": None})
        self.assertIn("設定ファイル", result["issue_types"]["plan"]["reason"])
        self.assertFalse([c for c in self.gh.calls if "--type" in c["args"] or c["args"][:2] == ["api", "graphql"]],
                         "設定する Issue type が無ければ、--type を付けず、使える Issue type も読まない")
        self.assertEqual(self.issue_type_of("リリース計画") + self.issue_type_of("🔖 リリース"), [None, None, None])

    def test_sets_missing_type_on_created_issues(self):
        """設定ファイルを書く前に作った Issue には、やり直しで Issue type だけを設定する。"""
        first = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(first["status"], "ok", first["errors"])
        self.write_config(self.TYPES)
        shown = releaseops.plan(self.path, REPO, self.root)
        self.assertEqual(shown["status"], "ok", shown["errors"])
        self.assertEqual([(a["step"], a["action"], a["type"]) for a in shown["actions"]],
                         [(1, "set-type", "Plan"), (2, "set-type", "Release"), (2, "set-type", "Release")])
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(self.issue_type_of("リリース計画") + self.issue_type_of("🔖 リリース"), ["Plan", "Release", "Release"])

    def test_retry_after_type_failed_on_create(self):
        """--type の設定に失敗しても Issue は作られる。やり直すと、作り済みの Issue に Issue type だけを設定する。"""
        self.write_config(self.TYPES)

        def disable(args):
            # リリース計画 Issue を作った後に、Issue type Release を使えなくする (示した後に変わった場合)
            if args[:2] == ["issue", "create"] and "Plan" in args:
                self.gh.issue_types["Release"] = False
            return False
        self.gh.fail_when = disable
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "gh_failed")
        self.assertIn('type "Release" not found', result["gh_error"]["stderr_tail"])
        self.assertEqual(self.issue_type_of("🔖 リリース"), [None], "Issue type の無いリリース Issue が作られている")
        self.gh.fail_when = None
        self.gh.issue_types["Release"] = True
        shown = releaseops.plan(self.path, REPO, self.root)
        self.assertEqual(shown["status"], "ok", shown["errors"])
        self.assertEqual([a["action"] for a in shown["actions"]][:2], ["set-type", "set-release-number"],
                         "作り済みのリリース Issue は作らず、Issue type を設定してから続ける")
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(self.issue_type_of("リリース計画") + self.issue_type_of("🔖 リリース"), ["Plan", "Release", "Release"])

    def test_other_type_on_created_issue_is_unsatisfied(self):
        self.write_config(self.TYPES)
        self.assertEqual(releaseops.apply(self.path, REPO, self.root)["status"], "ok")
        self.write_config({"plan": "Plan", "release": "Task"})
        before = len(self.writes())
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "unsatisfied")
        with open(self.path, encoding="utf-8") as f:
            lines = f.read().split("\n")
        rows = [n for n, line in enumerate(lines, start=1) if line.startswith(("| 1 |", "| 2 |"))]
        self.assertEqual([(e["line"], "別の Issue type 'Release'" in e["message"]) for e in result["errors"]],
                         [(rows[0], True), (rows[1], True)])
        self.assertEqual(len(self.writes()), before, "上書きしない")

    def test_unusable_type_is_unsatisfied(self):
        self.write_config({"plan": "Plan", "release": "無い名前"})
        result = releaseops.apply(self.path, REPO, self.root)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertEqual([e["message"] for e in result["errors"]],
                         ["分類「リリース」の Issue type '無い名前' が、リポジトリで使えない (無いか、有効ではない)"])
        self.assertEqual(self.writes(), [])

    def test_config_error_runs_no_gh(self):
        self.write_config(text="{")
        for run in (releaseops.plan, releaseops.apply):
            result = run(self.path, REPO, self.root)
            self.assertEqual(result["status"], "unsatisfied")
            self.assertIn("JSON として読めない", result["errors"][0]["message"])
        self.assertEqual(self.gh.calls, [], "設定ファイルに誤りがあれば gh を実行しない")

    def test_urgent_sets_release_type_only(self):
        self.write_config(self.TYPES)
        r1, _ = self.released("バックアップ")
        old, body = self.current_plan([(r1, "バックアップ")])
        path = self.write_draft(draft_text([("hotfix", "急ぎの修正"), (f"#{r1}", "バックアップ")], kind="急ぎのリリースの追加",
                                           current=(self.gh.url(old), body)), name=NAME2)
        result = releaseops.apply(path, REPO, self.root)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(list(result["issue_types"]), ["release"], "新しい計画を作らないので、分類「計画」は引かない")
        self.assertEqual(self.issue_type_of("急ぎの修正"), ["Release"])
        self.assertEqual(self.gh.issues[r1]["issue_type"], None, "表の #番号 のリリース Issue の Issue type は変えない")
        self.assertEqual(self.gh.issues[old]["issue_type"], None, "今の計画の Issue type は変えない")


class StateErrorTest(ReleaseOpsCase):

    def test_other_current_plan_is_unsatisfied(self):
        self.current_plan([])
        path = self.write_draft(draft_text([("a", "x")]))
        result = releaseops.plan(path, REPO, self.root)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertTrue(any("ラベル current" in e["message"] for e in result["errors"]), result["errors"])


class ReviewTest(ReleaseOpsCase):

    def test_no_plan(self):
        result = releaseops.review(REPO)
        self.assertEqual((result["status"], result["plan"], result["releases"]), ("ok", None, []))

    def test_malformed_states(self):
        r1, m1 = self.released("一つ目")
        self.gh.issues[r1]["title"] = releaseplan.release_title(r1, "一つ目", draft=False)  # draft-removed の記録が無い
        r2, m2 = self.released("二つ目")
        self.gh.milestones[m2]["description"] = "説明"  # お互いの URL が無い
        self.current_plan([(r1, "一つ目"), (r2, "二つ目")])
        result = releaseops.review(REPO)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertTrue(any("draft-removed が無い" in e for e in result["errors"]), result["errors"])
        self.assertTrue(any("リリース Issue の URL" in e for e in result["errors"]), result["errors"])
        self.assertEqual([bool(r["errors"]) for r in result["releases"]], [True, True])

    def test_three_current_plans(self):
        for date in ("20261101", "20261102", "20261103"):
            self.current_plan([], date=date)
        result = releaseops.review(REPO)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertTrue(any("3 つある" in e for e in result["errors"]), result["errors"])

    def test_counts_current_per_target(self):
        """リリース対象が 2 つのとき、release-target:<名前> ごとに current を数える。"""
        self.gh.add_label("release-target:app")
        self.gh.add_label("release-target:api")
        self.gh.add_label("current")
        for target in ("app", "api"):
            self.gh.add_issue(releaseplan.plan_title("20261101", target), body="## リリースの順番\n\n"
                              + releaseplan.render_table([]) + "\n", labels=["current", f"release-target:{target}"])
        self.assertEqual(releaseops.review(REPO)["status"], "unsatisfied", "リリース対象を指定しなければ満たさない")
        result = releaseops.review(REPO, target="app")
        self.assertEqual([p["title"] for p in result["plans"]], ["📅 リリース計画 app 20261101"])
        self.assertFalse(result["swapping"])

    def test_unassigned_excludes_plans_releases_and_no_release(self):
        self.released("一つ目")
        self.current_plan([])
        self.gh.add_label("no-release")
        self.gh.add_issue("入れない", labels=["no-release"])
        wish = self.gh.add_issue("要望")
        result = releaseops.review(REPO)
        self.assertEqual([u["number"] for u in result["unassigned"]], [wish])

    def test_dependencies_left_after_blocker_closed(self):
        blocker = self.gh.add_issue("依存先", state="CLOSED")
        other = self.gh.add_issue("別の依存先")
        waiting = self.gh.add_issue("依存先の完了待ち", body=f"## 問題\n\nx\n\n## 依存先\n\n- #{blocker} (完了待ち)\n- #{other}\n")
        self.gh.issues[waiting]["blocked_by"] = [blocker, other]
        result = releaseops.review(REPO)
        self.assertEqual([(d["number"], [r["number"] for r in d["resolved"]]) for d in result["dependencies"]],
                         [(waiting, [blocker])])


class ShowTest(ReleaseOpsCase):

    def test_shows_memos_and_records(self):
        r1, _ = self.released("一つ目")
        self.gh.add_comment(r1, "入れたいこと")
        self.gh.add_comment(r1, "issue-practice: release-start\n\n始めた。")
        self.gh.issues[r1]["body"] += "- PR: https://github.com/o/r/pull/9\n"
        result = releaseops.show(releaseplan.refs.parse_ref(self.gh.url(r1)))
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(result["subject"], "一つ目")
        self.assertTrue(result["draft"])
        self.assertTrue(result["running"])
        self.assertEqual([m["first_line"] for m in result["memos"]], ["入れたいこと"])
        self.assertEqual(result["prs"], ["https://github.com/o/r/pull/9"])
        self.assertIsNone(result["pr_name"], "PR の名前を書く前に計画したリリース Issue も、誤りにしない")

    def test_shows_pr_name(self):
        r1, _ = self.released("一つ目")
        self.gh.issues[r1]["body"] += "- PR の名前 (計画時の案): 🔖 一つ目をリリースする\n"
        result = releaseops.show(releaseplan.refs.parse_ref(self.gh.url(r1)))
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(result["pr_name"], "🔖 一つ目をリリースする")
        self.gh.issues[r1]["body"] += "- PR の名前 (計画時の案): 別の名前\n"
        result = releaseops.show(releaseplan.refs.parse_ref(self.gh.url(r1)))
        self.assertEqual(result["status"], "unsatisfied", "PR の名前が 2 つあると、どちらで PR を作るか分からない")
        self.assertIsNone(result["pr_name"])


COMMIT = "0123456789abcdef0123456789abcdef01234567"
ISSUE_NAME = "20261114-1300-release-issue-plan-1.md"


def issue_draft(url, body, milestone_url, change=None, steps=None, done="- [ ] 本番で一覧が表示される", references_extra=""):
    steps = steps or (f"- 手順の文書: https://github.com/o/r/blob/{COMMIT}/docs/release.md\n\n"
                      "| 手順 | 行う / 省く | 理由 |\n| --- | --- | --- |\n| タグを打つ | 行う | 版を上げる |\n"
                      "| 告知する | 省く | 内部向けの変更だけ |")
    change_section = f"## 変えたこと\n\n{change}\n\n" if change else ""
    return (f"# 計画案: リリース Issue の計画\n\n## 元にした Issue\n\n- {url} 本文の SHA-256: {bodies.body_sha256(body)}\n\n"
            f"## 対象\n\n- リリース Issue: {url}\n\n{change_section}"
            f"## 参照\n\n- リリースマイルストーン: {milestone_url}\n{references_extra}\n## 目的\n\n一覧を絞り込める。\n\n"
            "## 範囲の判断\n\n絞り込みだけを含める。\n\n## 順序\n\n| 順 | Issue | 理由 |\n| --- | --- | --- |\n| 1 | #5 | 先に要る |\n\n"
            "## メモの扱い\n\nメモは無い。\n\n"
            f"## リリースの手順\n\n{steps}\n\n## 完了の条件\n\n{done}\n")


class IssuePlanTest(ReleaseOpsCase):

    def setUp(self):
        super().setUp()
        self.r, self.m = self.released("絞り込み")
        self.gh.issues[self.r]["body"] += "\nissue-practice: created-from draft=20261101-1200-release-plan-next.md key=a\n"
        self.url = self.gh.url(self.r)
        self.ms_url = self.gh.milestones[self.m]["html_url"]

    def write_issue_draft(self, **kwargs):
        return self.write_draft(issue_draft(self.url, self.gh.issues[self.r]["body"], self.ms_url, **kwargs), name=ISSUE_NAME)

    def test_approve_writes_body_record_and_title(self):
        path = self.write_issue_draft()
        shown = releaseops.issue_plan(path)
        self.assertEqual(shown["status"], "ok", shown["errors"])
        self.assertEqual((shown["mode"], shown["body_state"]), ("approve", "pending"))
        self.assertEqual([a["action"] for a in shown["actions"]], ["write-body", "record-draft-removed", "remove-draft-title"])
        self.assertEqual(self.writes(), [])
        result = releaseops.issue_apply(path)
        self.assertEqual(result["status"], "ok", result["errors"])
        issue = self.gh.issues[self.r]
        self.assertEqual(issue["title"], f"🔖 リリース R{self.r} (絞り込み)")
        self.assertTrue(issue["body"].startswith("## 参照\n\n- リリースマイルストーン: "))
        self.assertTrue(issue["body"].rstrip().endswith("key=a"), "created-from の行を残す")
        self.assertEqual(self.gh.comments[self.r][-1]["body"].split("\n")[0],
                         f"issue-practice: draft-removed date=2026-11-14 draft={ISSUE_NAME}")
        self.assertEqual(releaseops.show(releaseplan.refs.parse_ref(self.url))["errors"], [])
        again = releaseops.issue_apply(path)
        self.assertEqual((again["status"], again["body_state"], again["done"]), ("ok", "applied", []))

    def test_approve_writes_pr_name(self):
        path = self.write_issue_draft(references_extra="- PR の名前 (計画時の案): 🔖 絞り込みをリリースする\n")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(releaseops.parse_issue_plan(f.read(), ISSUE_NAME)["pr_name"], "🔖 絞り込みをリリースする")
        result = releaseops.issue_apply(path)
        self.assertEqual(result["status"], "ok", result["errors"])
        shown = releaseops.show(releaseplan.refs.parse_ref(self.url))
        self.assertEqual((shown["errors"], shown["pr_name"]), ([], "🔖 絞り込みをリリースする"))

    def test_retry_after_title_failed(self):
        path = self.write_issue_draft()
        self.gh.fail_when = lambda args: args[:2] == ["issue", "edit"] and "--title" in args
        self.assertEqual(releaseops.issue_apply(path)["status"], "gh_failed")
        shown = releaseops.issue_plan(path)
        self.assertEqual(shown["status"], "ok", shown["errors"])
        self.assertEqual([a["action"] for a in shown["actions"]], ["remove-draft-title"],
                         "本文と draft-removed の記録は書き済みなので、題名だけを書き換える")

    def test_change_after_approval(self):
        releaseops.issue_apply(self.write_issue_draft())
        edited = self.write_issue_draft(done="- [ ] 本番で一覧が表示される\n- [ ] 告知した")
        self.assertEqual(releaseops.issue_plan(edited)["status"], "unsatisfied",
                         "承認に使った計画案を直して、もう一度書くことはできない (変更の記録が残らないため)")
        name = "20261115-1300-release-issue-plan-1.md"
        text = issue_draft(self.url, self.gh.issues[self.r]["body"], self.ms_url, done="- [ ] 本番で一覧が表示される\n- [ ] 告知した")
        self.assertEqual(releaseops.issue_plan(self.write_draft(text, name=name))["status"], "unsatisfied",
                         "承認の後は節「変えたこと」が要る")
        path = self.write_draft(issue_draft(self.url, self.gh.issues[self.r]["body"], self.ms_url,
                                            done="- [ ] 本番で一覧が表示される\n- [ ] 告知した",
                                            change="完了の条件に告知を足した。理由: 利用者が告知すると決めた。決めた人: 利用者"),
                                name=name)
        result = releaseops.issue_apply(path)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual([d["action"] for d in result["done"]], ["write-body", "record-plan-change"])
        self.assertNotIn("[DRAFT]", self.gh.issues[self.r]["title"], "承認の後の変更でも [DRAFT] を付け直さない")

    def test_errors(self):
        cases = {
            "手順の文書がコミットの URL ではない": dict(steps="- 手順の文書: https://github.com/o/r/blob/main/docs/release.md\n\n"
                                                    "| 手順 | 行う / 省く | 理由 |\n| --- | --- | --- |\n| a | 行う | b |"),
            "行う / 省く 以外": dict(steps=f"- 手順の文書: https://github.com/o/r/blob/{COMMIT}/d.md\n\n"
                                        "| 手順 | 行う / 省く | 理由 |\n| --- | --- | --- |\n| a | たぶん | b |"),
            "手順の文書が無いのに手順が無い": dict(steps="- 手順の文書: なし"),
            "完了の条件がチェックボックスではない": dict(done="本番で確認する"),
            "PR の名前が 2 つある": dict(references_extra="- PR の名前 (計画時の案): a\n- PR の名前 (計画時の案): b\n"),
            "PR の名前が空": dict(references_extra="- PR の名前 (計画時の案):\n"),
        }
        for name, kwargs in cases.items():
            with self.subTest(name):
                text = issue_draft(self.url, self.gh.issues[self.r]["body"], self.ms_url, **kwargs)
                self.assertTrue(releaseops.parse_issue_plan(text, ISSUE_NAME)["errors"], name)
        self.assertEqual(releaseops.parse_issue_plan(issue_draft(self.url, "b", self.ms_url, steps="- 手順の文書: なし\n\n1. タグを打つ",
                                                                 done="- なし"), ISSUE_NAME)["errors"], [])

    def test_state_errors(self):
        path = self.write_draft(issue_draft(self.url, self.gh.issues[self.r]["body"], "https://github.com/o/r/milestone/99"),
                                name=ISSUE_NAME)
        self.assertEqual(releaseops.issue_plan(path)["status"], "unsatisfied", "マイルストーンの URL が違う")
        path = self.write_issue_draft()
        self.gh.issues[self.r]["body"] += "追記\n"
        result = releaseops.issue_apply(path)
        self.assertEqual((result["status"], result["body_state"]), ("unsatisfied", "changed"))
        self.assertEqual(self.writes(), [])


class CloseTest(ReleaseOpsCase):

    def setUp(self):
        super().setUp()
        self.r, self.m = self.released("絞り込み", done=True)
        self.url = self.gh.url(self.r)
        self.pr = self.gh.add_pr(body=f"リリース Issue: {self.url}")
        self.gh.issues[self.r]["body"] += (f"- PR: {self.gh.url(self.pr, 'pull')}\n\n## 完了の条件\n\n"
                                           "- [x] 本番で一覧が表示される (根拠: https://github.com/o/r/issues/1#issuecomment-9)\n")
        self.gh.add_comment(self.r, "issue-practice: draft-removed date=2026-11-10\n\n承認")
        self.gh.add_comment(self.r, "issue-practice: release-start\n\n始めた")
        self.work = self.gh.add_issue("作業", milestone=self.m, state="CLOSED")
        self.ref = releaseplan.refs.parse_ref(self.url)

    def test_satisfied_and_closes_both(self):
        shown = releaseops.close_plan(self.ref)
        self.assertEqual(shown["status"], "ok", (shown["unsatisfied"], shown["errors"]))
        self.assertEqual(shown["issues_total"], 1)
        self.assertEqual([a["action"] for a in shown["actions"]], ["record-close-check", "close-release", "close-milestone"])
        self.assertEqual(self.writes(), [])
        result = releaseops.close_apply(self.ref, "手順はすべて行った (実行の記録: https://github.com/o/r/pull/9#issuecomment-1)。"
                                                  "切り出した問題は無い。")
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(self.gh.issues[self.r]["state"], "CLOSED")
        self.assertEqual(self.gh.milestones[self.m]["state"], "closed")
        record = self.gh.comments[self.r][-1]["body"]
        self.assertTrue(record.startswith("issue-practice: close-check result=pass\n"), record)
        self.assertIn("## 会話で確認したこと\n\n手順はすべて行った", record)

    def test_satisfied_with_pr_name_of_plan(self):
        """計画の PR の名前を書き換えずに残したままクローズできる。検査のスクリプトは、実際の PR の題名と比べない。"""
        body = self.gh.issues[self.r]["body"]
        self.gh.issues[self.r]["body"] = body.replace("- PR: ", "- PR の名前 (計画時の案): 🔖 計画の名前\n- PR: ", 1)
        self.assertEqual(releaseops.show(self.ref)["pr_name"], "🔖 計画の名前")
        shown = releaseops.close_plan(self.ref)
        self.assertEqual(shown["status"], "ok", (shown["unsatisfied"], shown["errors"]))

    def test_retry_after_only_issue_closed(self):
        self.gh.fail_when = lambda args: args[0] == "api" and "state=closed" in args
        self.assertEqual(releaseops.close_apply(self.ref, "確認した")["status"], "gh_failed")
        self.assertEqual((self.gh.issues[self.r]["state"], self.gh.milestones[self.m]["state"]), ("CLOSED", "open"))
        result = releaseops.close_apply(self.ref, "")
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual([d["action"] for d in result["done"]], ["close-milestone"], "残りだけをクローズする")

    def test_unsatisfied(self):
        self.gh.add_issue("残り", milestone=self.m)
        self.gh.prs[self.pr]["state"] = "OPEN"
        self.gh.prs[self.pr]["body"] = "本文"
        self.gh.issues[self.r]["body"] = self.gh.issues[self.r]["body"].replace("- [x] 本番で一覧が表示される (根拠: https://github.com/o/r/issues/1#issuecomment-9)",
                                                                              "- [ ] 本番で一覧が表示される")
        result = releaseops.close_apply(self.ref, "確認した")
        self.assertEqual(result["status"], "unsatisfied")
        self.assertEqual(sorted(u["kind"] for u in result["unsatisfied"]), ["checkbox", "milestone-issue", "pr", "pr-link"])
        self.assertEqual(self.writes(), [], "満たさなければ何も書かない")

    def test_zero_issues_and_no_pr(self):
        self.gh.issues[self.work]["milestone"] = None
        self.gh.issues[self.r]["body"] = self.gh.issues[self.r]["body"].replace(f"- PR: {self.gh.url(self.pr, 'pull')}\n", "")
        result = releaseops.close_plan(self.ref)
        self.assertEqual(result["status"], "ok", (result["unsatisfied"], result["errors"]))
        self.assertEqual((result["issues_total"], result["prs"]), (0, []), "含める Issue が 0 件であることを返す")

    def test_check_done_condition_with_cli_function(self):
        """リリース Issue の項目「完了の条件」にも、checkboxes check と同じ形でチェックと根拠を入れられる。"""
        from issue_practice import checkboxes
        body = "## 参照\n\nx\n\n## 完了の条件\n\n- [ ] 告知した\n"
        parsed = checkboxes.parse(body, "完了の条件")
        self.assertEqual([i["line"] for i in parsed["items"]], [7])
        checked = checkboxes.check_line(body, 7, evidence="https://github.com/o/r/issues/1#issuecomment-2", section="完了の条件")
        self.assertIn("- [x] 告知した (根拠: https://github.com/o/r/issues/1#issuecomment-2)", checked["body"])
        self.assertIn("error", checkboxes.check_line(body, 7, evidence="https://x.example/a"), "クローズ条件の節は無い")

    def test_notes_required(self):
        result = releaseops.close_apply(self.ref, " ")
        self.assertEqual(result["status"], "unsatisfied")
        self.assertEqual(self.writes(), [])


class CliTest(FakeGhCase):
    """入口 (issue_practice.py) の終了コード。書き込みの中身は、上のテストで関数を直接呼んで確認する。"""

    def test_malformed_draft_exits_3_without_gh(self):
        path = os.path.join(self.root, NAME)
        with open(path, "w", encoding="utf-8") as f:
            f.write(draft_text([("a", "x")], kind="大きな計画"))
        for command in ("plan", "apply"):
            code, out, _ = self.cli("release", command, path, "--repo", REPO, "--root", self.root)
            self.assertEqual(code, 3)
            self.assertTrue(out["errors"])
        self.assertEqual(self.recorded(), [], "計画案の形が違えば gh を実行しない")

    def test_gh_failure_exits_4(self):
        self.responses([{"prefix": ["api", "user"], "exit": 1, "stderr": "HTTP 502: Bad Gateway"}])
        code, out, _ = self.cli("release", "review", "--repo", REPO)
        self.assertEqual(code, 4)
        self.assertEqual(out["gh_error"]["args"][:2], ["api", "user"])


class DocTest(unittest.TestCase):
    """文書 `issue-practice/skills/release-plan/references/release-plan-issue.md` の計画案の書式が、定数と一致すること。"""

    def test_sections_and_fields(self):
        path = os.path.join(HERE, "..", "skills", "release-plan", "references", "release-plan-issue.md")
        with open(path, encoding="utf-8") as f:
            doc = f.read()
        table_text = doc.split("| 節 | 書くこと |\n| --- | --- |\n")[1].split("\n\n")[0]
        self.assertEqual(tuple(line.split("|")[1].strip() for line in table_text.splitlines()), releaseops.PLAN_SECTIONS)
        first = table_text.splitlines()[0]
        self.assertEqual(tuple(re.findall(r"項目「([^」]+)」", first)), releaseops.TARGET_FIELDS)
        self.assertEqual(tuple(re.findall(r"`([^`]+)`", first)), releaseops.KINDS)
        self.assertIn(f"`| {' | '.join(releaseops.DEST_HEADER)} |`", doc)
        self.assertIn(f"`| {' | '.join(releaseops.CANCEL_HEADER)} |`", doc)
        self.assertIn(f"`{releaseplan.plan_title('YYYYMMDD')}`", doc)
        add_target = doc.split("\n## リリース対象を足すとき\n")[1].split("\n## 記録のコメント\n")[0]
        self.assertIn(f"- 種類: {releaseops.ADD_TARGET}\n", add_target)
        self.assertIn(f"- {releaseops.EXISTING_TARGET_FIELD}: ", add_target)
        self.assertIn(f"項目「{releaseops.EXISTING_TARGET_FIELD}」", add_target)
        self.assertIn(f"`{releaseplan.release_title('<番号>', '主題')}`", doc)

    def test_release_issue_sections(self):
        path = os.path.join(HERE, "..", "skills", "release-issue-plan", "references", "release-issue.md")
        with open(path, encoding="utf-8") as f:
            doc = f.read()
        table_text = doc.split("| 節 | 書くこと |\n| --- | --- |\n")[1].split("\n\n")[0]
        self.assertEqual(tuple(line.split("|")[1].strip() for line in table_text.splitlines()),
                         releaseops.ISSUE_SECTIONS[:1] + (releaseops.CHANGE_SECTION,) + releaseops.ISSUE_SECTIONS[1:])
        self.assertIn(f"項目「{releaseops.ISSUE_TARGET_FIELD}」", table_text)
        items = doc.split("| 項目 | 書くこと |\n| --- | --- |\n")[1].split("\n\n")[0]
        self.assertEqual(tuple(line.split("|")[1].strip() for line in items.splitlines()), releaseops.ISSUE_SECTIONS[1:])
        self.assertIn(f"`| {' | '.join(releaseops.STEPS_HEADER)} |`", doc)


if __name__ == "__main__":
    unittest.main()
