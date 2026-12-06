#!/usr/bin/env python3
"""PR マージ計画の表の解析と、表から gitGraph の図を作ることのテスト (計画の U3・KTD8)。

本文の範囲 merge-plan を読むサブコマンド (merge-plan show・merge-plan set-pr) は、偽の gh (ファイル `issue-practice/tests/fake-gh`) で
確認する。
"""

import os
import re
import unittest

from fakegh_case import HERE, FakeGhCase, fixture_json

from issue_practice import bodies, mergeplan  # noqa: E402

REPO = "o/r"
BODY_239 = fixture_json("issue-view-239")["body"]
HEADER_LINE = "| 順番 | PR の名前 (計画時の案) | 作業 Issue | ブランチ | マージ先 | 先にマージが要る PR | PR の URL |"
WORK_HEADER_LINE = "| 順番 | 作業 Issue | PR の名前 (計画時の案) | ブランチ | マージ先 | 先にマージが要る作業 Issue | PR の URL |"
DELIMITER = "| --- | --- | --- | --- | --- | --- | --- |"
LEGACY_HEADER_LINE = "| 順 | 作業 Issue | ブランチ | マージ先 | 先にマージが要る作業 Issue | PR |"
LEGACY_DELIMITER = "| --- | --- | --- | --- | --- | --- |"


def pr_name(order):
    return f"✨ feat: 機能 {order}"


def table(*rows, legacy=False):
    """表の行が作業 Issue 1 つの形 (work) か、列が 6 つの古い形 (legacy) の表。rows は列「PR の名前 (計画時の案)」を除き、
    列を 6 つにして書く。形 work の表では、列「PR の名前 (計画時の案)」を足す。"""
    if legacy:
        return "\n".join([LEGACY_HEADER_LINE, LEGACY_DELIMITER] + [f"| {' | '.join(r)} |" for r in rows])
    return "\n".join([WORK_HEADER_LINE, DELIMITER] + [f"| {' | '.join(r[:2] + (pr_name(r[0]),) + r[2:])} |" for r in rows])


def plan_text(*rows, settings=("ブランチの構成: 1", "PR をマージする人: 利用者"), legacy=False):
    return "\n".join(f"- {s}" for s in settings) + "\n\n" + table(*rows, legacy=legacy) + "\n"


def pr_table(*rows):
    """表の行が PR 1 つの形 (pr) の表。rows は列「PR の名前 (計画時の案)」を除き、順番・作業 Issue・ブランチ・マージ先・
    先にマージが要る PR・PR の URL の 6 つを書く。列「PR の名前 (計画時の案)」は、順番から作る。"""
    return "\n".join([HEADER_LINE, DELIMITER] + [f"| {' | '.join((r[0], pr_name(r[0])) + r[1:])} |" for r in rows])


def pr_plan_text(*rows, settings=("ブランチの構成: 1", "PR をマージする人: 利用者")):
    return "\n".join(f"- {s}" for s in settings) + "\n\n" + pr_table(*rows) + "\n"


THREE_ROWS = (
    ("1", "#12 一覧の絞り込み", "`feat/12-filter`", "main", "なし", ""),
    ("2", "#13 一覧の並べ替え", "`feat/13-sort`", "main", "#12", ""),
    ("3", "#14 文書", "`docs/14-guide`", "main", "なし", ""),
)

MANAGED_ROWS = (
    ("1", "#12 一覧の絞り込み", "`feat/12-filter`", "feat/10-list", "なし", ""),
    ("2", "#13 一覧の並べ替え", "`feat/13-sort`", "feat/10-list", "#12", ""),
)

# 表の行が PR 1 つの形。#12 に PR が 2 つ、#13 に PR が 1 つある
PR_ROWS = (
    ("1", "#12 一覧の絞り込み", "`refactor/12-query`", "main", "なし", ""),
    ("2", "#12 一覧の絞り込み", "`feat/12-filter`", "main", "1", ""),
    ("3", "#13 一覧の並べ替え", "`feat/13-sort`", "main", "なし", ""),
)


def managed_settings(config, pr="なし"):
    return (f"ブランチの構成: {config}", "PR をマージする人: 管理セッション", "管理 Issue のブランチ: `feat/10-list`",
            "管理 Issue のブランチのマージ先: main", f"管理 Issue の PR: {pr}", "管理 Issue の PR の名前 (計画時の案): ✨ feat: 一覧")


class ParseTest(unittest.TestCase):

    def test_reads_region_of_239(self):
        region = bodies.find_region(BODY_239, mergeplan.REGION)
        plan = mergeplan.parse(region["content"])
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["format"], "legacy", "#239 の本文は、列が 6 つの古い表")
        self.assertEqual((plan["settings"]["config"], plan["settings"]["merger"]), ("1", "利用者"))
        self.assertEqual([r["work"]["number"] for r in plan["rows"]], [266, 267, 268, 269, 270])
        second = plan["rows"][1]
        self.assertEqual((second["branch"], second["base"], [r["number"] for r in second["requires"]], second["pr"]),
                         ("feat/267-new-issue", "main", [266], None))
        self.assertEqual(second["work"]["description"], "Issue を作る (U2)")
        self.assertIsNone(second["pr_name"], "古い表には PR の名前が無い")
        self.assertTrue(any(line.startswith("- 計画:") for line in plan["prefix"]),
                        "設定の表に無い項目 (計画へのリンク) は、読まずに残す")

    def test_pr_format(self):
        plan = mergeplan.parse(pr_plan_text(*PR_ROWS))
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["format"], "pr")
        self.assertEqual([r["work"]["number"] for r in plan["rows"]], [12, 12, 13], "1 つの作業 Issue に行を複数書ける")
        self.assertEqual([r["pr_name"] for r in plan["rows"]], [pr_name("1"), pr_name("2"), pr_name("3")])
        self.assertEqual([r["requires"] for r in plan["rows"]], [[], [1], []])
        self.assertEqual([r["after"] for r in plan["rows"]], [[], [1], []])
        two = mergeplan.parse(pr_plan_text(*PR_ROWS, ("4", "#14 文書", "docs/14-guide", "main", "2, 3", "")))
        self.assertEqual(two["errors"], [])
        self.assertEqual(two["rows"][3]["requires"], [2, 3])
        managed = mergeplan.parse(pr_plan_text(*(r[:3] + ("feat/10-list",) + r[4:] for r in PR_ROWS), settings=managed_settings("3")))
        self.assertEqual(managed["errors"], [])

    def test_pr_format_without_rows(self):
        """表の行が PR 1 つの形では、見出しだけの表 (計画の時点で予定している PR が無い) を誤りにしない。"""
        plan = mergeplan.parse(pr_plan_text())
        self.assertEqual((plan["errors"], plan["format"], plan["rows"]), ([], "pr", []))
        self.assertEqual(mergeplan.parse(pr_plan_text(settings=managed_settings("2")))["errors"], [])
        self.assertIsNone(mergeplan.graph(plan), "表に行が無ければ図を作らない")
        content = mergeplan.render(plan)
        self.assertNotIn("```mermaid", content)
        self.assertIn(HEADER_LINE, content)
        self.assertEqual(mergeplan.render(mergeplan.parse(content)), content)
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                self.assertTrue(mergeplan.parse(plan_text(legacy=legacy))["errors"], "ほかの形では行が 0 個の表を誤りにする")

    def test_pr_format_errors(self):
        cases = {
            "後の行の順番": pr_plan_text(("1", "#12", "a", "main", "2", ""), ("2", "#13", "b", "main", "なし", "")),
            "無い順番": pr_plan_text(("1", "#12", "a", "main", "なし", ""), ("2", "#13", "b", "main", "5", "")),
            "自分の順番": pr_plan_text(("1", "#12", "a", "main", "1", "")),
            "作業 Issue の番号で書く": pr_plan_text(("1", "#12", "a", "main", "なし", ""), ("2", "#13", "b", "main", "#12", "")),
            "同じ順番が 2 回": pr_plan_text(("1", "#12", "a", "main", "なし", ""), ("2", "#13", "b", "main", "1, 1", "")),
            "同じブランチ": pr_plan_text(("1", "#12", "a", "main", "なし", ""), ("2", "#12", "a", "main", "なし", "")),
            "順番が連番ではない": pr_plan_text(("1", "#12", "a", "main", "なし", ""), ("3", "#12", "b", "main", "なし", "")),
            "PR の名前が空": pr_plan_text(("1", "#12", "a", "main", "なし", "")).replace(pr_name("1"), ""),
            "構成 1 でマージ先がそろわない": pr_plan_text(("1", "#12", "a", "main", "なし", ""), ("2", "#12", "b", "dev", "なし", "")),
            "構成 2 に管理 Issue の PR の名前が無い": pr_plan_text(("1", "#12", "a", "feat/10-list", "なし", ""),
                                                      settings=managed_settings("2")[:5]),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertTrue(mergeplan.parse(text)["errors"], name)

    def test_old_formats_read_as_one_pr_per_work_issue(self):
        """形 work と legacy の表は、列「先にマージが要る作業 Issue」を、その作業 Issue の行の順番として読む。"""
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                plan = mergeplan.parse(plan_text(*THREE_ROWS, ("4", "#15", "e", "main", "#13, #14", ""), legacy=legacy))
                self.assertEqual(plan["errors"], [])
                self.assertEqual([r["after"] for r in plan["rows"]], [[], [1], [], [2, 3]])

    def test_work_format(self):
        plan = mergeplan.parse(plan_text(*THREE_ROWS))
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["format"], "work")
        self.assertEqual([r["pr_name"] for r in plan["rows"]], [pr_name("1"), pr_name("2"), pr_name("3")])
        managed = mergeplan.parse(plan_text(*MANAGED_ROWS, settings=managed_settings("3")))
        self.assertEqual(managed["errors"], [])
        self.assertEqual(managed["settings"]["managing_pr_name"], "✨ feat: 一覧")

    def test_legacy_format(self):
        plan = mergeplan.parse(plan_text(*THREE_ROWS, legacy=True))
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["format"], "legacy")
        self.assertEqual([r["pr_name"] for r in plan["rows"]], [None, None, None])
        managed = mergeplan.parse(plan_text(*MANAGED_ROWS, settings=managed_settings("2")[:5], legacy=True))
        self.assertEqual(managed["errors"], [], "古い表では、設定「管理 Issue の PR の名前 (計画時の案)」が無くてもよい")
        self.assertIsNone(managed["settings"]["managing_pr_name"])

    def test_pr_cell(self):
        plan = mergeplan.parse(plan_text(("1", "#12", "feat/12-a", "main", "なし", "https://github.com/o/r/pull/15"),
                                         ("2", "#13", "feat/13-b", "main", "なし", "#16")))
        self.assertEqual(plan["errors"], [])
        self.assertEqual([r["pr"] for r in plan["rows"]], ["https://github.com/o/r/pull/15", "#16"])

    def test_errors(self):
        cases = {
            "列が足りない": "- ブランチの構成: 1\n- PR をマージする人: 利用者\n\n| 順 | 作業 Issue | ブランチ | マージ先 | PR |\n"
                       "| --- | --- | --- | --- | --- |\n| 1 | #12 | a | main | |\n",
            "先にマージが要る作業 Issue が表に無い": plan_text(("1", "#12", "a", "main", "#99", "")),
            "先にマージが要る作業 Issue が後の行": plan_text(("1", "#12", "a", "main", "#13", ""), ("2", "#13", "b", "main", "なし", "")),
            "同じブランチ": plan_text(("1", "#12", "a", "main", "なし", ""), ("2", "#13", "a", "main", "なし", "")),
            "同じ作業 Issue": plan_text(("1", "#12", "a", "main", "なし", ""), ("2", "#12", "b", "main", "なし", "")),
            "順が連番ではない": plan_text(("1", "#12", "a", "main", "なし", ""), ("3", "#13", "b", "main", "なし", "")),
            "構成 1 でマージ先がそろわない": plan_text(("1", "#12", "a", "main", "なし", ""), ("2", "#13", "b", "dev", "なし", "")),
            "構成 1 に管理 Issue のブランチ": plan_text(("1", "#12", "a", "main", "なし", ""),
                                               settings=("ブランチの構成: 1", "PR をマージする人: 利用者",
                                                         "管理 Issue のブランチ: feat/10-list")),
            "構成 2 に管理 Issue のブランチが無い": plan_text(("1", "#12", "a", "main", "なし", ""),
                                                  settings=("ブランチの構成: 2", "PR をマージする人: 利用者")),
            "構成 2 でマージ先が管理 Issue のブランチではない": plan_text(("1", "#12", "a", "main", "なし", ""),
                                                           settings=managed_settings("2")),
            "知らない構成": plan_text(("1", "#12", "a", "main", "なし", ""), settings=("ブランチの構成: 4", "PR をマージする人: 利用者")),
            "PR をマージする人の値": plan_text(("1", "#12", "a", "main", "なし", ""), settings=("ブランチの構成: 1", "PR をマージする人: 誰か")),
            "PR をマージする人が無い": plan_text(("1", "#12", "a", "main", "なし", ""), settings=("ブランチの構成: 1",)),
            "列「PR」が PR ではない": plan_text(("1", "#12", "a", "main", "なし", "https://github.com/o/r/issues/3")),
            "キーは計画案だけ": plan_text(("1", "a 一覧", "feat/<番号>-a", "main", "なし", "")),
            "表が無い": "- ブランチの構成: 1\n- PR をマージする人: 利用者\n",
            "PR の名前が空": plan_text(("1", "#12", "a", "main", "なし", "")).replace(pr_name("1"), ""),
            "古い表と今の表の見出しが混ざる": plan_text(("1", "#12", "a", "main", "なし", "")).replace("| PR の URL |", "| PR |"),
            "構成 2 に管理 Issue の PR の名前が無い": plan_text(*MANAGED_ROWS, settings=managed_settings("2")[:5]),
            "構成 1 に管理 Issue の PR の名前": plan_text(("1", "#12", "a", "main", "なし", ""),
                                                 settings=("ブランチの構成: 1", "PR をマージする人: 利用者",
                                                           "管理 Issue の PR の名前 (計画時の案): ✨ feat: x")),
        }
        for name, text in cases.items():
            with self.subTest(name):
                plan = mergeplan.parse(text)
                self.assertTrue(plan["errors"], name)

    def test_keys_in_pr_format_draft(self):
        plan = mergeplan.parse(pr_plan_text(("1", "a 一覧", "`feat/<番号>-a`", "main", "なし", ""),
                                            ("2", "a 一覧", "`feat/<番号>-b`", "main", "1", "")), allow_keys=True)
        self.assertEqual(plan["errors"], [])
        resolved = mergeplan.resolve(plan, {"a": 31})
        self.assertEqual(resolved["errors"], [])
        self.assertEqual([(r["work"]["number"], r["branch"], r["requires"]) for r in resolved["rows"]],
                         [(31, "feat/31-a", []), (31, "feat/31-b", [1])])

    def test_keys_in_draft(self):
        plan = mergeplan.parse(plan_text(("1", "a 一覧", "`feat/<番号>-a`", "main", "なし", ""),
                                         ("2", "#20 既にある", "feat/20-b", "main", "a", "")), allow_keys=True)
        self.assertEqual(plan["errors"], [])
        self.assertEqual((plan["rows"][0]["work"]["key"], plan["rows"][0]["work"]["number"]), ("a", None))
        self.assertEqual(plan["rows"][1]["requires"], [{"key": "a", "number": None}])
        resolved = mergeplan.resolve(plan, {"a": 31})
        self.assertEqual(resolved["errors"], [])
        self.assertEqual([r["work"]["number"] for r in resolved["rows"]], [31, 20])
        self.assertEqual(resolved["rows"][0]["branch"], "feat/31-a", "ブランチの <番号> を、作った Issue の番号に置き換える")
        self.assertEqual(resolved["rows"][1]["requires"], [{"key": None, "number": 31}])
        unresolved = mergeplan.resolve(plan, {})
        self.assertTrue(unresolved["errors"])


class GraphTest(unittest.TestCase):

    def test_graph_of_239_matches_the_hand_written_one(self):
        region = bodies.find_region(BODY_239, mergeplan.REGION)
        plan = mergeplan.parse(region["content"])
        self.assertEqual(mergeplan.graph(plan), mergeplan.extract_graph(region["content"]))

    def test_config_1_with_dependency(self):
        plan = mergeplan.parse(plan_text(*THREE_ROWS))
        self.assertEqual(mergeplan.graph(plan), "\n".join([
            "gitGraph",
            '  commit id: "main"',
            "  branch feat/12-filter",
            '  commit id: "12"',
            "  checkout main",
            "  branch docs/14-guide",
            '  commit id: "14"',
            "  checkout main",
            "  merge feat/12-filter",
            "  branch feat/13-sort",
            '  commit id: "13"',
            "  checkout main",
            "  merge feat/13-sort",
            "  merge docs/14-guide",
        ]) + "\n", "先にマージが要る作業 Issue が無い行は最初に分かれ、依存する行は依存先のマージの後に分かれる")

    def test_pr_format_commit_ids(self):
        """形 pr の図は、PR ごとにブランチとコミットを作り、コミットの ID は `<作業 Issue の番号>-<その作業 Issue の中での順番>`。"""
        plan = mergeplan.parse(pr_plan_text(*PR_ROWS))
        self.assertEqual(mergeplan.graph(plan), "\n".join([
            "gitGraph",
            '  commit id: "main"',
            "  branch refactor/12-query",
            '  commit id: "12-1"',
            "  checkout main",
            "  branch feat/13-sort",
            '  commit id: "13-1"',
            "  checkout main",
            "  merge refactor/12-query",
            "  branch feat/12-filter",
            '  commit id: "12-2"',
            "  checkout main",
            "  merge feat/12-filter",
            "  merge feat/13-sort",
        ]) + "\n")

    def test_config_2_goes_through_managing_branch(self):
        plan = mergeplan.parse(plan_text(*MANAGED_ROWS, settings=managed_settings("2")))
        self.assertEqual(plan["errors"], [])
        self.assertEqual(mergeplan.graph(plan), "\n".join([
            "gitGraph",
            '  commit id: "main"',
            "  branch feat/10-list",
            '  commit id: "draft PR"',
            "  branch feat/12-filter",
            '  commit id: "12"',
            "  checkout feat/10-list",
            "  merge feat/12-filter",
            "  branch feat/13-sort",
            '  commit id: "13"',
            "  checkout feat/10-list",
            "  merge feat/13-sort",
            "  checkout main",
            "  merge feat/10-list",
        ]) + "\n")

    def test_config_3_has_no_draft_commit(self):
        plan = mergeplan.parse(plan_text(*MANAGED_ROWS, settings=managed_settings("3")))
        self.assertEqual(plan["errors"], [])
        lines = mergeplan.graph(plan).splitlines()
        self.assertNotIn('  commit id: "draft PR"', lines)
        self.assertEqual(lines[2:4], ["  branch feat/10-list", "  branch feat/12-filter"])
        self.assertEqual(lines[-2:], ["  checkout main", "  merge feat/10-list"])

    def test_render_keeps_prefix_and_writes_graph(self):
        plan = mergeplan.parse(BODY_239.split("<!-- issue-practice:merge-plan -->")[1].split("<!-- /issue-practice")[0])
        content = mergeplan.render(plan)
        self.assertIn("- 計画: [docs/plans/", content)
        self.assertIn(LEGACY_HEADER_LINE, content, "古い表は、読んだ形のまま書く")
        self.assertNotIn(HEADER_LINE, content)
        self.assertNotIn(WORK_HEADER_LINE, content)
        self.assertIn("| 2 | #267 Issue を作る (U2) | `feat/267-new-issue` | main | #266 | |", content)
        self.assertEqual(mergeplan.extract_graph(content), mergeplan.graph(plan))
        self.assertEqual(mergeplan.render(mergeplan.parse(content)), content, "書いた中身を読んで書き直しても変わらない")

    def test_render_pr_format(self):
        content = mergeplan.render(mergeplan.parse(pr_plan_text(*PR_ROWS)))
        self.assertIn(HEADER_LINE, content)
        self.assertIn(f"| 2 | {pr_name('2')} | #12 一覧の絞り込み | `feat/12-filter` | main | 1 | |", content)
        self.assertEqual(mergeplan.render(mergeplan.parse(content)), content, "書いた中身を読んでもう一度書いても変わらない")

    def test_render_work_format(self):
        content = mergeplan.render(mergeplan.parse(plan_text(*THREE_ROWS)))
        self.assertIn(WORK_HEADER_LINE, content)
        self.assertNotIn(HEADER_LINE, content, "形 work の表を、形 pr に変えない")
        self.assertIn(f"| 2 | #13 一覧の並べ替え | {pr_name('2')} | `feat/13-sort` | main | #12 | |", content)
        self.assertEqual(mergeplan.render(mergeplan.parse(content)), content, "書いた中身を読んでもう一度書いても変わらない")

    def test_set_pr(self):
        plan = mergeplan.parse(plan_text(*THREE_ROWS))
        changed = mergeplan.set_pr(plan, 13, "https://github.com/o/r/pull/20")
        self.assertEqual((changed["previous"], changed["plan"]["rows"][1]["pr"]), (None, "https://github.com/o/r/pull/20"))
        self.assertIn("error", mergeplan.set_pr(plan, 99, "https://github.com/o/r/pull/20"))
        self.assertIn("error", mergeplan.set_pr(plan, 13, "https://github.com/o/r/issues/20"))

    def test_set_pr_pr_format(self):
        """形 pr の表では、PR のブランチの名前で行を決め、無ければ記録のコメント branch-name-change の planned-branch で決める。"""
        plan = mergeplan.parse(pr_plan_text(*PR_ROWS))
        url = "https://github.com/o/r/pull/20"
        changed = mergeplan.set_pr(plan, 12, url, head="feat/12-filter")
        self.assertEqual((changed["row"], changed["previous"]), (2, None))
        self.assertEqual([r["pr"] for r in changed["plan"]["rows"]], [None, url, None])
        renamed = mergeplan.set_pr(plan, 12, url, head="feat/12-filter-v2", planned_branch="feat/12-filter")
        self.assertEqual(renamed["row"], 2, "ブランチの名前が計画と違えば、記録のコメントの planned-branch で行を決める")
        self.assertEqual(renamed["plan"]["rows"][1]["branch"], "feat/12-filter", "列「ブランチ」は書き換えない")
        self.assertIn("error", mergeplan.set_pr(plan, 12, url, head="feat/12-filter-v2"), "記録のコメントが無ければ誤り")
        self.assertIn("error", mergeplan.set_pr(plan, 13, url, head="feat/12-filter"), "行の作業 Issue が違えば誤り")


    def test_set_managing_pr(self):
        plan = mergeplan.parse(plan_text(*MANAGED_ROWS, settings=managed_settings("2")))
        changed = mergeplan.set_managing_pr(plan, "https://github.com/o/r/pull/30")
        self.assertEqual(changed["previous"], None)
        self.assertIn("- 管理 Issue の PR: https://github.com/o/r/pull/30", changed["plan"]["prefix"])
        reread = mergeplan.parse(mergeplan.render(changed["plan"]))
        self.assertEqual(reread["settings"]["managing_pr"], "https://github.com/o/r/pull/30")
        no_line = mergeplan.parse(plan_text(*MANAGED_ROWS, settings=managed_settings("3")[:4]))
        self.assertIn("- 管理 Issue の PR: https://github.com/o/r/pull/30",
                      mergeplan.set_managing_pr(no_line, "https://github.com/o/r/pull/30")["plan"]["prefix"],
                      "設定の行が無ければ足す")
        self.assertIn("error", mergeplan.set_managing_pr(mergeplan.parse(plan_text(*THREE_ROWS)), "https://github.com/o/r/pull/30"),
                      "構成 1 には管理 Issue の PR が無い")

def region_body(content, before="## 問題\n\n本文\n\n## PR マージ計画\n\n"):
    return f"{before}{bodies.start_mark(mergeplan.REGION)}\n\n{content}\n\n{bodies.end_mark(mergeplan.REGION)}\n"


class MergePlanCliTest(FakeGhCase):

    def view(self, body, number=10, state="OPEN"):
        return {"prefix": ["issue", "view", str(number), "-R", REPO],
                "stdout": {"number": number, "url": f"https://github.com/{REPO}/issues/{number}", "state": state,
                           "title": "管理 Issue", "body": body, "updatedAt": "2026-11-14T00:00:00Z"}}

    def test_show(self):
        content = mergeplan.render(mergeplan.parse(plan_text(*THREE_ROWS)))
        self.responses([self.view(region_body(content))])
        code, out, err = self.cli("merge-plan", "show", "--issue", f"{REPO}#10")
        self.assertEqual(code, 0, err)
        self.assertTrue(out["graph_matches"])
        self.assertEqual(out["settings"]["config"], "1")
        self.assertEqual([r["work"]["number"] for r in out["rows"]], [12, 13, 14])
        self.assertEqual(out["rows"][0]["work"]["url"], f"https://github.com/{REPO}/issues/12")
        self.assertEqual(out["rows"][0]["pr_name"], pr_name("1"))
        self.assertEqual(out["table_format"], "work")
        self.assertEqual(out["sha256"], bodies.body_sha256(region_body(content)))

    def test_show_pr_format_without_rows(self):
        content = mergeplan.render(mergeplan.parse(pr_plan_text()))
        self.responses([self.view(region_body(content))])
        code, out, err = self.cli("merge-plan", "show", "--issue", f"{REPO}#10")
        self.assertEqual(code, 0, err)
        self.assertEqual((out["table_format"], out["rows"], out["graph"], out["graph_matches"]), ("pr", [], None, True),
                         "表に行が無く、本文に図が無ければ、誤りにしない")

    def test_show_detects_graph_that_differs_from_table(self):
        content = mergeplan.render(mergeplan.parse(plan_text(*THREE_ROWS))).replace('commit id: "14"', 'commit id: "15"')
        self.responses([self.view(region_body(content))])
        code, out, _ = self.cli("merge-plan", "show", "--issue", f"{REPO}#10")
        self.assertEqual(code, 3)
        self.assertFalse(out["graph_matches"])

    def test_show_errors(self):
        self.responses([self.view("## 問題\n\n本文\n")])
        code, out, _ = self.cli("merge-plan", "show", "--issue", f"{REPO}#10")
        self.assertEqual(code, 3)
        self.assertTrue(out["errors"])
        os.environ["FAKE_GH_MODE"] = "network"
        code, out, _ = self.cli("merge-plan", "show", "--issue", f"{REPO}#10")
        self.assertEqual(code, 4)
        self.assertEqual(out["gh_error"]["failure"], "network")

    def test_show_notice_for_config_2(self):
        content = mergeplan.render(mergeplan.parse(plan_text(*MANAGED_ROWS, settings=managed_settings("2"))))
        self.responses([self.view(region_body(content))])
        code, out, err = self.cli("merge-plan", "show", "--issue", f"{REPO}#10")
        self.assertEqual(code, 0, err)
        self.assertEqual(out["managing_pr_notice"],
                         mergeplan.DRAFT_PR_NOTICE.format(url=f"https://github.com/{REPO}/issues/10"))

    def test_set_pr(self):
        body = region_body(mergeplan.render(mergeplan.parse(plan_text(*THREE_ROWS))))
        self.responses([self.view(body), {"prefix": ["issue", "edit"], "stdout": ""}])
        sha = bodies.body_sha256(body)
        code, out, err = self.cli("merge-plan", "set-pr", "--issue", f"{REPO}#10", "--work", "#13",
                                  "--pr", "https://github.com/o/r/pull/20", "--expect-sha256", sha)
        self.assertEqual(code, 0, err)
        self.assertTrue(out["changed"])
        edits = [r for r in self.recorded_full() if r["args"][:2] == ["issue", "edit"]]
        self.assertEqual(len(edits), 1)
        self.assertEqual(edits[0]["args"], ["issue", "edit", f"https://github.com/{REPO}/issues/10", "--body-file", "-"])
        written = edits[0]["stdin"]
        self.assertIn(f"| 2 | #13 一覧の並べ替え | {pr_name('2')} | `feat/13-sort` | main | #12 | https://github.com/o/r/pull/20 |",
                      written)
        self.assertTrue(written.startswith("## 問題\n\n本文\n"), "範囲の外は変えない")
        self.assertEqual(out["sha256"], bodies.body_sha256(written))

    def test_set_pr_refuses_changed_body_and_skips_same_url(self):
        body = region_body(mergeplan.render(mergeplan.parse(plan_text(*THREE_ROWS))))
        self.responses([self.view(body), {"prefix": ["issue", "edit"], "stdout": ""}])
        code, out, _ = self.cli("merge-plan", "set-pr", "--issue", f"{REPO}#10", "--work", "#13",
                                "--pr", "https://github.com/o/r/pull/20", "--expect-sha256", "0" * 64)
        self.assertEqual(code, 3)
        self.assertIn("変わった", out["errors"][0])
        self.assertFalse([a for a in self.recorded() if a[:2] == ["issue", "edit"]], "本文が変わっていたら書かない")
        with_pr = region_body(mergeplan.render(mergeplan.set_pr(mergeplan.parse(plan_text(*THREE_ROWS)), 13,
                                                                "https://github.com/o/r/pull/20")["plan"]))
        os.remove(self.args_file)
        self.responses([self.view(with_pr), {"prefix": ["issue", "edit"], "stdout": ""}])
        code, out, err = self.cli("merge-plan", "set-pr", "--issue", f"{REPO}#10", "--work", "13",
                                  "--pr", "https://github.com/o/r/pull/20", "--expect-sha256", bodies.body_sha256(with_pr))
        self.assertEqual(code, 0, err)
        self.assertFalse(out["changed"])
        self.assertFalse([a for a in self.recorded() if a[:2] == ["issue", "edit"]], "同じ URL なら書かない")


    def pr_view(self, head, number=20):
        return {"prefix": ["pr", "view", f"https://github.com/o/r/pull/{number}", "--json", "headRefName"],
                "stdout": {"headRefName": head}}

    def test_set_pr_pr_format(self):
        body = region_body(mergeplan.render(mergeplan.parse(pr_plan_text(*PR_ROWS))))
        self.responses([self.view(body), self.pr_view("feat/12-filter"), {"prefix": ["issue", "edit"], "stdout": ""}])
        code, out, err = self.cli("merge-plan", "set-pr", "--issue", f"{REPO}#10", "--work", "#12",
                                  "--pr", "https://github.com/o/r/pull/20", "--expect-sha256", bodies.body_sha256(body))
        self.assertEqual(code, 0, err)
        written = [r for r in self.recorded_full() if r["args"][:2] == ["issue", "edit"]][0]["stdin"]
        self.assertIn(f"| 2 | {pr_name('2')} | #12 一覧の絞り込み | `feat/12-filter` | main | 1 | https://github.com/o/r/pull/20 |",
                      written)
        self.assertFalse([a for a in self.recorded() if a[:2] == ["api", "user"]], "ブランチの行があれば、記録のコメントを読まない")

    def test_set_pr_pr_format_uses_branch_name_change(self):
        body = region_body(mergeplan.render(mergeplan.parse(pr_plan_text(*PR_ROWS))))
        record = {"id": 1, "html_url": "https://github.com/o/r/issues/12#issuecomment-1", "created_at": "2026-12-06T00:00:00Z",
                  "updated_at": "2026-12-06T00:00:00Z", "user": {"login": "akm"},
                  "body": "issue-practice: branch-name-change pr=https://github.com/o/r/pull/20 planned-branch=feat/12-filter\n\n理由"}
        comments = {"prefix": ["api", "repos/o/r/issues/12/comments"], "stdout": [[record]]}
        self.responses([self.view(body), self.pr_view("feat/12-filter-v2"), {"prefix": ["api", "user"], "stdout": {"fixture": "api-user"}},
                        comments, {"prefix": ["issue", "edit"], "stdout": ""}])
        code, out, err = self.cli("merge-plan", "set-pr", "--issue", f"{REPO}#10", "--work", "#12",
                                  "--pr", "https://github.com/o/r/pull/20", "--expect-sha256", bodies.body_sha256(body))
        self.assertEqual(code, 0, err)
        written = [r for r in self.recorded_full() if r["args"][:2] == ["issue", "edit"]][0]["stdin"]
        self.assertIn("| `feat/12-filter` | main | 1 | https://github.com/o/r/pull/20 |", written)

    def test_set_pr_pr_format_errors(self):
        body = region_body(mergeplan.render(mergeplan.parse(pr_plan_text(*PR_ROWS))))
        comments = {"prefix": ["api", "repos/o/r/issues/12/comments"], "stdout": [[]]}
        self.responses([self.view(body), self.pr_view("feat/12-other"), {"prefix": ["api", "user"], "stdout": {"fixture": "api-user"}},
                        comments, {"prefix": ["issue", "edit"], "stdout": ""}])
        code, out, _ = self.cli("merge-plan", "set-pr", "--issue", f"{REPO}#10", "--work", "#12",
                                "--pr", "https://github.com/o/r/pull/20", "--expect-sha256", bodies.body_sha256(body))
        self.assertEqual(code, 3)
        self.assertIn("branch-name-change", out["errors"][0])
        self.assertFalse([a for a in self.recorded() if a[:2] == ["issue", "edit"]])

    def test_set_pr_keeps_legacy_table(self):
        body = region_body(mergeplan.render(mergeplan.parse(plan_text(*THREE_ROWS, legacy=True))))
        self.responses([self.view(body), {"prefix": ["issue", "edit"], "stdout": ""}])
        code, out, err = self.cli("merge-plan", "set-pr", "--issue", f"{REPO}#10", "--work", "#13",
                                  "--pr", "https://github.com/o/r/pull/20", "--expect-sha256", bodies.body_sha256(body))
        self.assertEqual(code, 0, err)
        written = [r for r in self.recorded_full() if r["args"][:2] == ["issue", "edit"]][0]["stdin"]
        self.assertIn(LEGACY_HEADER_LINE, written, "古い表に列を足さない")
        self.assertIn("| 2 | #13 一覧の並べ替え | `feat/13-sort` | main | #12 | https://github.com/o/r/pull/20 |", written)

    def test_set_managing_pr_cli(self):
        body = region_body(mergeplan.render(mergeplan.parse(plan_text(*MANAGED_ROWS, settings=managed_settings("2")))))
        self.responses([self.view(body), {"prefix": ["issue", "edit"], "stdout": ""}])
        code, out, err = self.cli("merge-plan", "set-pr", "--issue", f"{REPO}#10", "--pr", "https://github.com/o/r/pull/30",
                                  "--expect-sha256", bodies.body_sha256(body))
        self.assertEqual(code, 0, err)
        self.assertEqual((out["work"], out["changed"]), (None, True))
        edits = [r for r in self.recorded_full() if r["args"][:2] == ["issue", "edit"]]
        self.assertIn("- 管理 Issue の PR: https://github.com/o/r/pull/30", edits[0]["stdin"])

class DocTest(unittest.TestCase):
    """文書 `issue-practice/skills/managing-issue-plan/references/merge-plan.md` の書式が、モジュールの定数と一致すること。"""

    def setUp(self):
        path = os.path.join(HERE, "..", "skills", "managing-issue-plan", "references", "merge-plan.md")
        with open(path, encoding="utf-8") as f:
            self.doc = f.read()

    def test_settings(self):
        table_text = self.doc.split("| 項目 | 値 |\n| --- | --- |\n")[1].split("\n\n")[0]
        names = tuple(line.split("|")[1].strip() for line in table_text.splitlines())
        self.assertEqual(names, mergeplan.SETTINGS)
        self.assertEqual(tuple(re.findall(r"`([^`]+)`", table_text.splitlines()[0].split("|")[2])), mergeplan.CONFIGS)
        self.assertEqual(tuple(re.findall(r"`([^`]+)`", table_text.splitlines()[1].split("|")[2])), mergeplan.MERGERS)

    def test_header_and_marks(self):
        self.assertIn("| " + " | ".join(mergeplan.HEADER) + " |", self.doc)
        self.assertIn("| " + " | ".join(mergeplan.WORK_HEADER) + " |", self.doc)
        self.assertIn("| " + " | ".join(mergeplan.LEGACY_HEADER) + " |", self.doc)
        self.assertIn(f"`{bodies.start_mark(mergeplan.REGION)}`", self.doc)
        self.assertIn(f"`{mergeplan.DRAFT_COMMIT_ID}`", self.doc)
        self.assertIn(mergeplan.DRAFT_PR_NOTICE.format(url="<管理 Issue の URL>"), self.doc)


if __name__ == "__main__":
    unittest.main()
