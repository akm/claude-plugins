#!/usr/bin/env python3
"""計画案の節「作る Issue」の解析と、Issue を作る「示す」(issues plan) と「実行する」(issues create) のテスト (計画の U2)。

偽の gh (ファイル `issue-practice/tests/fake-gh`) で、リポジトリのラベル・マイルストーン・Issue を返す。
"""

import json
import os
import re
import unittest

from fakegh_case import HERE, FakeGhCase, fixture, fixture_json

from issue_practice import bodies, categories, config, gh, issues  # noqa: E402

REPO = "o/r"
LOGIN = "akm"
DRAFT_NAME = "20261114-1200-new-issue-carve-out.md"


def url(number):
    return f"https://github.com/{REPO}/issues/{number}"


TASK_BODY = "## 行う作業\n\n作業する。\n\n## 動機\n\n- #239\n\n## クローズ条件\n\n- [ ] 作業を終えている"
BUG_BODY = ("## 今の状態\n\n1 円少ない。\n\n## 誰がどの場面で困るか\n\n経理の担当者が困る。\n\n## 根拠\n\n仕様と違う。\n\n"
            "## 誤っているもの\n\n実装\n\n## クローズ条件\n\n- [ ] 一致している")


def item(key, title, parent="なし", blocked="なし", milestone="なし", labels="なし", body=TASK_BODY,
         category="タスク", blocking="なし"):
    return (f"### {key}: {title}\n\n- 分類: {category}\n- 親 Issue: {parent}\n- 依存先の Issue: {blocked}\n"
            f"- この Issue を依存先とする Issue: {blocking}\n- マイルストーン: {milestone}\n"
            f"- ラベル: {labels}\n\n~~~markdown\n{body}\n~~~\n")


def draft_text(*items, sources="- なし"):
    return "# 計画案: 切り出し\n\n## 元にした Issue\n\n" + sources + "\n\n## 作る Issue\n\n" + "\n".join(items)


THREE = [
    item("a", "一つ目", parent="#239", blocked="#12", milestone="R5 (確認用のリリース)", labels="bug", category="バグ",
         body=BUG_BODY),
    item("b", "二つ目", parent="#239", body="## 行う作業\n\n```sh\necho x\n```\n\n## 動機\n\n- #239\n\n"
                                         "## 依存先\n\n- https://github.com/o/r/pull/7 のマージ\n\n"
                                         "## クローズ条件\n\n- [ ] 作業を終えている"),
    item("c", "三つ目", labels="no-release"),
]


class ParseItemsTest(unittest.TestCase):

    def test_reads_items(self):
        parsed = issues.parse_items(draft_text(*THREE), REPO)
        self.assertEqual(parsed["errors"], [])
        a, b, c = parsed["items"]
        self.assertEqual((a["key"], a["title"], a["parent"]["key"], [r["key"] for r in a["blocked_by"]], a["milestone"],
                          a["labels"]), ("a", "一つ目", "o/r#239", ["o/r#12"], "R5 (確認用のリリース)", ["bug"]))
        self.assertIn("## 依存先", b["body"], "本文の中の見出しは、計画案の節の区切りとして扱わない")
        self.assertIn("```sh", b["body"])
        self.assertEqual((c["parent"], c["blocked_by"], c["milestone"], c["labels"]), (None, [], None, ["no-release"]))
        self.assertEqual([i["category"] for i in parsed["items"]], ["bug", "task", "task"])
        self.assertEqual([i["blocking"] for i in parsed["items"]], [[], [], []])

    def test_reads_blocking(self):
        parsed = issues.parse_items(draft_text(item("a", "x", blocked="#12", blocking="#20, o/r#21")), REPO)
        self.assertEqual(parsed["errors"], [])
        self.assertEqual([r["key"] for r in parsed["items"][0]["blocking"]], ["o/r#20", "o/r#21"])

    def test_errors_have_line_numbers(self):
        fields = "- 分類: タスク\n- 親 Issue: なし\n- 依存先の Issue: なし\n- この Issue を依存先とする Issue: なし\n" \
                 "- マイルストーン: なし\n- ラベル: なし\n"
        cases = {
            "項目が足りない": "### a: x\n\n- 分類: タスク\n- 親 Issue: なし\n\n~~~markdown\nb\n~~~\n",
            "項目の順序が違う": "### a: x\n\n- 親 Issue: なし\n- 分類: タスク\n- 依存先の Issue: なし\n"
                                "- この Issue を依存先とする Issue: なし\n- マイルストーン: なし\n- ラベル: なし\n\n~~~markdown\nb\n~~~\n",
            "本文が閉じていない": f"### a: x\n\n{fields}\n~~~markdown\nb\n",
            "本文が無い": f"### a: x\n\n{fields}",
            "0.7.0 までの形 (分類が無い)": "### a: x\n\n- 親 Issue: なし\n- 依存先の Issue: なし\n- マイルストーン: なし\n"
                                         "- ラベル: なし\n\n~~~markdown\nb\n~~~\n",
            "分類の名前ではない": item("a", "x", category="不具合"),
            "分類がなし": item("a", "x", category="なし"),
            "依存先とする Issue が PR": item("a", "x", blocking="https://github.com/o/r/pull/7"),
            "依存先とする Issue が 2 回": item("a", "x", blocking="#20, #20"),
            "依存先と依存先とする Issue の両方": item("a", "x", blocked="#20", blocking="#20"),
            "同じキー": item("a", "x") + item("a", "y"),
            "依存先が PR": item("a", "x", blocked="https://github.com/o/r/pull/7"),
            "マイルストーンと no-release": item("a", "x", milestone="R5 (a)", labels="no-release"),
            "見出しの形が違う": "### 題名だけ\n",
        }
        for name, section in cases.items():
            with self.subTest(name):
                parsed = issues.parse_items(draft_text(section), REPO)
                self.assertTrue(parsed["errors"])
                self.assertTrue(all(e["line"] for e in parsed["errors"]), parsed["errors"])

    def test_body_of_each_category(self):
        for ident, name in categories.CATEGORIES:
            if ident == "release":
                continue
            with self.subTest(name):
                body = "\n\n".join(f"## {title}\n\n- [ ] x" if title == "クローズ条件" else f"## {title}\n\nx"
                                   for title in categories.REQUIRED_SECTIONS[ident])
                body += "\n\n## 書けるなら書く節ではない節\n\n検査しない。"
                parsed = issues.parse_items(draft_text(item("a", "x", category=name, body=body)), REPO)
                self.assertEqual(parsed["errors"], [])

    def test_body_errors(self):
        # 行番号は計画案の 1 行目から数える。item の見出しが 9 行目、本文の 1 行目が 19 行目
        cases = {
            "必ず書く節が無い": (item("a", "x", category="バグ", body=TASK_BODY), 9, "必ず書く節「今の状態」が本文に無い"),
            "コードブロックの中の見出しは数えない": (
                item("a", "x", body="## 行う作業\n\nx\n\n```\n## 動機\n```\n\n## クローズ条件\n\n- [ ] x"), 9,
                "必ず書く節「動機」が本文に無い"),
            "チェックボックスが無い": (item("a", "x", body="## 行う作業\n\nx\n\n## 動機\n\nx\n\n## クローズ条件\n\n決まっていない。"),
                                       27, "節「クローズ条件」にチェックボックスが無い"),
            "記録にクローズ条件": (item("a", "x", category="記録",
                                       body="## 記録すること\n\nx\n\n## 経緯\n\nx\n\n## クローズ条件\n\n- [ ] x"),
                                  27, "節「クローズ条件」を書かない"),
        }
        for name, (section, line, message) in cases.items():
            with self.subTest(name):
                parsed = issues.parse_items(draft_text(section), REPO)
                self.assertTrue(parsed["errors"])
                self.assertEqual({e["line"] for e in parsed["errors"]}, {line}, parsed["errors"])
                self.assertTrue(any(message in e["message"] for e in parsed["errors"]), parsed["errors"])

    def test_release_category(self):
        # 行番号は計画案の 1 行目から数える。項目「分類」が 11 行目
        parsed = issues.parse_items(draft_text(item("a", "x", category="リリース")), REPO)
        self.assertEqual([e["line"] for e in parsed["errors"]], [11], parsed["errors"])
        self.assertIn("release-plan", parsed["errors"][0]["message"])

    def test_missing_section(self):
        parsed = issues.parse_items("# 計画案: x\n\n## 元にした Issue\n\n- なし\n", REPO)
        self.assertEqual(parsed["errors"][0]["line"], None)

    def test_created_from(self):
        line = issues.created_from_line(DRAFT_NAME, "a")
        self.assertEqual(line, f"issue-practice: created-from draft={DRAFT_NAME} key=a")
        self.assertEqual(issues.created_from(f"本文\n\n{line}\n"), {"draft": DRAFT_NAME, "key": "a"})
        self.assertIsNone(issues.created_from(f"{line}\n\n後ろに行がある"))
        self.assertIsNone(issues.created_from(None))


class IssuesCliCase(FakeGhCase):

    def write_draft(self, text, name=DRAFT_NAME):
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def write_config(self, issue_types=None, text=None):
        """リポジトリのルート (self.root) に設定ファイルを書く。text を渡せば、その文字列をそのまま書く。"""
        path = config.config_path(self.root)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text if text is not None else json.dumps({"issue_types": issue_types}))

    def github(self, open_issues=(), relations=None, labels=("bug", "enhancement"), extra=(), issue_types=()):
        """リポジトリの今の状態を返す応答を設定する。open_issues は作り済みの Issue (番号, キー) の配列、
        relations は作り済みの Issue の番号から関係 (milestone・labels・parent・blockedBy・issueType) への辞書。
        extra は先頭に足す応答。issue_types はリポジトリで使える Issue type の名前。"""
        relations = relations or {}
        entries = list(extra)
        entries.append({"prefix": ["api", "graphql"], "substring": "RepositoryIssueTypes", "stdout": {
            "data": {"repository": {"issueTypes": {"totalCount": len(issue_types),
                                                    "nodes": [{"name": n, "isEnabled": True} for n in issue_types]}}}}})
        entries += [
            {"prefix": ["label", "list"], "stdout": [{"name": n} for n in labels]},
            {"prefix": ["api", f"repos/{REPO}/milestones?state=open&per_page=100"], "stdout": [[
                {"number": 1, "title": "R5 (確認用のリリース)", "description": url(5), "html_url": f"https://github.com/{REPO}/milestone/1",
                 "state": "open"}]]},
            {"prefix": ["api", f"repos/{REPO}/issues?state=open&per_page=100"], "stdout": [[
                {"html_url": url(n), "number": n, "title": key, "state": "open", "user": {"login": LOGIN},
                 "body": f"本文\n\n{issues.created_from_line(DRAFT_NAME, key)}"} for n, key in open_issues]
                + [{"html_url": f"https://github.com/{REPO}/pull/7", "number": 7, "title": "PR", "state": "open",
                    "body": "", "pull_request": {"html_url": f"https://github.com/{REPO}/pull/7"}}]]},
            {"prefix": ["api", "user"], "stdout": {"login": LOGIN}},
        ]
        for n, rel in relations.items():
            entries.append({"prefix": ["issue", "view", url(n)], "stdout": {
                "number": n, "url": url(n), "state": "OPEN", "milestone": rel.get("milestone"),
                "labels": [{"name": l} for l in rel.get("labels", [])], "parent": rel.get("parent"),
                "blockedBy": {"nodes": [{"url": u} for u in rel.get("blockedBy", [])], "totalCount": 0},
                "issueType": {"name": rel["issueType"]} if rel.get("issueType") else None}})
        for n, state in ((239, "OPEN"), (12, "OPEN"), (13, "CLOSED")):
            entries.append({"prefix": ["issue", "view", str(n), "-R", REPO],
                            "stdout": {"number": n, "url": url(n), "state": state, "title": f"#{n}"}})
        entries.append({"prefix": ["issue", "view", "7", "-R", REPO],
                        "stdout": {"number": 7, "url": f"https://github.com/{REPO}/pull/7", "state": "OPEN", "title": "PR"}})
        entries.append({"prefix": ["label", "create"], "stdout": ""})
        entries.append({"prefix": ["issue", "edit"], "stdout": ""})
        entries.append({"prefix": ["issue", "comment"], "stdout": "https://github.com/o/r/issues/1#issuecomment-1\n"})
        self.responses(entries)

    def creates(self):
        return [a for a in self.recorded() if a[:2] == ["issue", "create"]]

    def edits(self):
        return [a for a in self.recorded() if a[:2] == ["issue", "edit"]]

    def create_ok(self, title, number, once=True):
        return {"prefix": ["issue", "create"], "contains": [title], "stdout": url(number) + "\n", "once": once}


class IssuesPlanTest(IssuesCliCase):

    def test_three_items(self):
        path = self.write_draft(draft_text(*THREE))
        self.github(labels=("bug",))
        code, out, err = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["errors"], [])
        self.assertEqual([i["key"] for i in out["items"]], ["a", "b", "c"])
        actions = {i["key"]: [a["action"] for a in i["actions"]] for i in out["items"]}
        self.assertEqual(actions, {"a": ["create", "set-parent", "add-blocked-by"], "b": ["create", "set-parent"],
                                   "c": ["create"]})
        a = out["items"][0]["actions"]
        self.assertEqual((a[0]["milestone"], a[0]["labels"], a[1]["parent"], a[2]["issues"]),
                         ("R5 (確認用のリリース)", ["bug"], url(239), [url(12)]))
        self.assertEqual(out["labels_to_create"],
                         [{"name": "no-release", "color": "cfd3d7", "description": "どのリリースにも入れない Issue (issue-practice)"}],
                         "リポジトリに無いラベル no-release は、作るラベルとして示す")
        self.assertFalse([a for a in self.recorded() if a[:2] in (["issue", "create"], ["issue", "edit"], ["label", "create"])],
                         "示すときは書き込まない")

    def test_pull_request_dependency_is_only_in_body(self):
        path = self.write_draft(draft_text(THREE[1]))
        self.github()
        code, out, err = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertNotIn("add-blocked-by", [a["action"] for a in out["items"][0]["actions"]],
                         "依存先が PR なら blocked by を設定しない (本文の節「依存先」だけに書く)")

    def test_github_state_errors(self):
        cases = {
            "クローズした依存先": item("a", "x", blocked="#13"),
            "番号が PR の依存先": item("a", "x", blocked="#7"),
            "無いマイルストーン": item("a", "x", milestone="R99 (無い)"),
            "無いラベル": item("a", "x", labels="無いラベル"),
        }
        for name, section in cases.items():
            with self.subTest(name):
                path = self.write_draft(draft_text(section))
                self.github()
                code, out, _ = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
                self.assertEqual(code, 3)
                self.assertEqual(out["errors"][0]["line"], 9, "誤りに、計画案の Issue の見出しの行番号を付ける")

    def test_form_error_runs_no_gh(self):
        path = self.write_draft(draft_text("### a: x\n\n- 分類: タスク\n- 親 Issue: なし\n"))
        code, out, _ = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertTrue(out["errors"])
        self.assertTrue(all(e["line"] for e in out["errors"]))
        self.assertEqual(self.recorded(), [], "計画案の形が違えば gh を実行しない")
        code, out, _ = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertEqual(self.recorded(), [], "実行するときも、形が違えば何も作らない")

    def test_existing_issue_with_other_parent_is_error(self):
        path = self.write_draft(draft_text(THREE[1]))
        self.github(open_issues=[(101, "b")], relations={101: {"parent": {"url": url(300)}}})
        code, out, _ = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertIn("別の親 Issue", out["errors"][0]["message"])

    def test_gh_failure(self):
        path = self.write_draft(draft_text(*THREE))
        os.environ["FAKE_GH_MODE"] = "auth_expired"
        code, out, _ = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 4)
        self.assertEqual(out["gh_error"]["failure"], "auth")


class IssuesCreateTest(IssuesCliCase):

    def test_creates_and_sets_relations(self):
        path = self.write_draft(draft_text(*THREE))
        self.github(labels=("bug",), extra=[self.create_ok("一つ目", 101), self.create_ok("二つ目", 102),
                                            self.create_ok("三つ目", 103)])
        code, out, err = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["issues"], [{"key": "a", "url": url(101)}, {"key": "b", "url": url(102)},
                                         {"key": "c", "url": url(103)}])
        label_create = [a for a in self.recorded() if a[:2] == ["label", "create"]]
        self.assertEqual(label_create, [["label", "create", "no-release", "-R", REPO, "--color", "cfd3d7", "--description",
                                         "どのリリースにも入れない Issue (issue-practice)"]])
        first = self.recorded_full()
        create_a = next(r for r in first if r["args"][:2] == ["issue", "create"] and "一つ目" in r["args"])
        self.assertIn("--milestone", create_a["args"])
        self.assertTrue(create_a["stdin"].rstrip("\n").endswith(issues.created_from_line(DRAFT_NAME, "a")),
                        "本文の最後の行に created-from の行を書く")
        self.assertNotIn("--parent", create_a["args"], "親と blocked by は Issue を作るコマンドに付けない")
        self.assertEqual(self.edits(), [["issue", "edit", url(101), "--parent", url(239)],
                                        ["issue", "edit", url(101), "--add-blocked-by", url(12)],
                                        ["issue", "edit", url(102), "--parent", url(239)]])

    def test_retry_after_failure_creates_only_the_rest(self):
        path = self.write_draft(draft_text(*THREE))
        failing = {"prefix": ["issue", "create"], "contains": ["三つ目"], "exit": 1, "stderr": "HTTP 502: Bad Gateway\n",
                   "once": True}
        self.github(extra=[self.create_ok("一つ目", 101), self.create_ok("二つ目", 102), failing],
                    labels=("bug", "no-release"))
        code, out, _ = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 4)
        self.assertEqual([d["key"] for d in out["done"] if d["action"] == "create"], ["a", "b"])
        self.assertEqual(len(self.creates()), 3)
        # 2 件が作られた後の GitHub の状態でやり直す
        os.remove(self.args_file)
        self.github(open_issues=[(101, "a"), (102, "b")],
                    relations={101: {"milestone": {"title": "R5 (確認用のリリース)"}, "labels": ["bug"],
                                     "parent": {"url": url(239)}, "blockedBy": [url(12)]},
                               102: {"parent": {"url": url(239)}}},
                    extra=[self.create_ok("三つ目", 103)], labels=("bug", "no-release"))
        code, out, err = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.creates()), 1, "やり直しでは、作り済みの 2 件を作らない")
        self.assertIn("三つ目", self.creates()[0])
        self.assertEqual(self.edits(), [], "作り済みの Issue に足りない設定は無い")
        self.assertEqual([i["url"] for i in out["issues"]], [url(101), url(102), url(103)])

    def test_retry_after_parent_failure_sets_only_parent(self):
        path = self.write_draft(draft_text(THREE[1]))
        self.github(extra=[self.create_ok("二つ目", 102),
                           {"prefix": ["issue", "edit"], "contains": ["--parent"], "exit": 1,
                            "stderr": "GraphQL: Something went wrong\n", "once": True}])
        code, out, _ = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 4)
        os.remove(self.args_file)
        self.github(open_issues=[(102, "b")], relations={102: {}})
        code, out, err = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.creates(), [], "Issue は作らない")
        self.assertEqual(self.edits(), [["issue", "edit", url(102), "--parent", url(239)]], "親 Issue だけを設定する")

    def test_existing_issue_gets_missing_settings(self):
        path = self.write_draft(draft_text(THREE[0]))
        self.github(open_issues=[(101, "a")], relations={101: {"labels": [], "parent": {"url": url(239)}}})
        code, out, err = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.edits(), [["issue", "edit", url(101), "--milestone", "R5 (確認用のリリース)"],
                                        ["issue", "edit", url(101), "--add-label", "bug"],
                                        ["issue", "edit", url(101), "--add-blocked-by", url(12)]])

    def test_record_approval_once(self):
        path = self.write_draft(draft_text(THREE[2]))
        approval = f"issue-practice: approval draft={DRAFT_NAME}"
        self.github(extra=[self.create_ok("三つ目", 103),
                           {"prefix": ["api", f"repos/{REPO}/issues/103/comments"], "stdout": [[]], "once": True},
                           {"prefix": ["api", f"repos/{REPO}/issues/103/comments"], "stdout": [[
                               {"id": 1, "html_url": url(103) + "#issuecomment-1", "created_at": "x", "updated_at": "x",
                                "body": approval + "\n\n本文", "user": {"login": LOGIN}}]]}],
                    labels=("no-release",))
        code, out, err = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root, "--record-approval")
        self.assertEqual(code, 0, err)
        comments = [r for r in self.recorded_full() if r["args"][:2] == ["issue", "comment"]]
        self.assertEqual(len(comments), 1)
        self.assertTrue(comments[0]["stdin"].startswith(approval + "\n\n"))
        os.remove(self.args_file)
        # 作り済みとして読ませて、もう一度実行する
        self.github(open_issues=[(103, "c")], relations={103: {"labels": ["no-release"]}},
                    extra=[{"prefix": ["api", f"repos/{REPO}/issues/103/comments"], "stdout": [[
                        {"id": 1, "html_url": url(103) + "#issuecomment-1", "created_at": "x", "updated_at": "x",
                         "body": approval + "\n\n本文", "user": {"login": LOGIN}}]]}], labels=("no-release",))
        code, out, err = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root, "--record-approval")
        self.assertEqual(code, 0, err)
        self.assertFalse([a for a in self.recorded() if a[:2] == ["issue", "comment"]], "approval の記録を二重に書かない")


class IssuesIssueTypeTest(IssuesCliCase):
    """設定ファイルから分類の Issue type を引き、作るときに設定すること (#344)。"""

    def graphql_calls(self):
        return [a for a in self.recorded() if a[:2] == ["api", "graphql"]]

    def test_plan_shows_issue_type(self):
        self.write_config({"bug": "Bug"})
        path = self.write_draft(draft_text(*THREE))
        self.github(labels=("bug", "no-release"), issue_types=("Bug", "Task"))
        code, out, err = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        types = {i["key"]: i["issue_type"] for i in out["items"]}
        self.assertEqual(types["a"], {"name": "Bug", "reason": None})
        self.assertEqual(types["b"]["name"], None)
        self.assertIn("分類「タスク」(task) が無い", types["b"]["reason"], "対応が無ければ設定せず、理由を出す")
        self.assertEqual([i["actions"][0]["type"] for i in out["items"]], ["Bug", None, None])

    def test_unconfigured_reads_no_issue_types(self):
        path = self.write_draft(draft_text(THREE[0]))
        self.github()
        code, out, err = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["items"][0]["issue_type"]["name"], None)
        self.assertIn("設定ファイル", out["items"][0]["issue_type"]["reason"])
        self.assertEqual(self.graphql_calls(), [], "Issue type を設定しないなら、使える Issue type を読まない")

    def test_unusable_issue_type_is_error(self):
        self.write_config({"bug": "Bug"})
        path = self.write_draft(draft_text(THREE[0]))
        self.github(issue_types=("Task",))
        code, out, _ = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertEqual(out["errors"][0]["line"], 9)
        self.assertIn("Issue type 'Bug' が、リポジトリで使えない", out["errors"][0]["message"])

    def test_config_error_runs_no_gh(self):
        self.write_config(text="{")
        path = self.write_draft(draft_text(THREE[0]))
        for command in ("plan", "create"):
            with self.subTest(command):
                code, out, _ = self.cli("issues", command, path, "--repo", REPO, "--root", self.root)
                self.assertEqual(code, 3)
                self.assertEqual(out["errors"][0]["line"], None)
                self.assertIn("JSON として読めない", out["errors"][0]["message"])
                self.assertEqual(self.recorded(), [], "設定ファイルに誤りがあれば gh を実行しない")

    def test_create_with_type(self):
        self.write_config({"bug": "Bug"})
        path = self.write_draft(draft_text(THREE[0], THREE[1]))
        self.github(issue_types=("Bug",), extra=[self.create_ok("一つ目", 101), self.create_ok("二つ目", 102)])
        code, out, err = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        creates = self.creates()
        self.assertEqual(creates[0][creates[0].index("--type"):][:2], ["--type", "Bug"], "作るときに --type を付ける")
        self.assertNotIn("--type", creates[1], "対応が無い分類では --type を付けない")
        self.assertFalse([e for e in self.edits() if "--type" in e])

    def test_create_type_failure_is_gh_failure(self):
        self.write_config({"bug": "Bug"})
        path = self.write_draft(draft_text(THREE[0]))
        failing = {"prefix": ["issue", "create"], "exit": 1, "stdout": {"fixture": "sandbox2-issue-create-type-missing"},
                   "stderr": fixture("sandbox2-issue-create-type-missing", "stderr")}
        self.github(issue_types=("Bug",), extra=[failing])
        code, out, _ = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 4)
        self.assertEqual(out["done"], [], "失敗した gh issue create の出力からは URL を読めないので、done に残らない")

    def test_existing_issue_gets_missing_type(self):
        self.write_config({"bug": "Bug"})
        path = self.write_draft(draft_text(THREE[0]))
        self.github(open_issues=[(101, "a")], issue_types=("Bug",),
                    relations={101: {"milestone": {"title": "R5 (確認用のリリース)"}, "labels": [],
                                     "parent": {"url": url(239)}, "blockedBy": [url(12)]}})
        code, out, err = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.edits(), [["issue", "edit", url(101), "--add-label", "bug"],
                                        ["issue", "edit", url(101), "--type", "Bug"]])

    def test_existing_issue_type(self):
        cases = {"同じ Issue type": ("Bug", 0), "別の Issue type": ("Task", 3)}
        for name, (now, code_expected) in cases.items():
            with self.subTest(name):
                self.write_config({"bug": "Bug"})
                path = self.write_draft(draft_text(THREE[0]))
                self.github(open_issues=[(101, "a")], issue_types=("Bug", "Task"),
                            relations={101: {"milestone": {"title": "R5 (確認用のリリース)"}, "labels": ["bug"],
                                             "parent": {"url": url(239)}, "blockedBy": [url(12)], "issueType": now}})
                code, out, _ = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
                self.assertEqual(code, code_expected)
                self.assertEqual(out["items"][0]["actions"], [], "Issue type を上書きしない")
                if code_expected:
                    self.assertIn("別の Issue type 'Task'", out["errors"][0]["message"])


DEP_BODY = "## 行う作業\n\n後で行う作業。\n\n## 動機\n\n- #239\n\n## クローズ条件\n\n- [ ] 終えている\n"


def dep_source(number=50, body=DEP_BODY):
    return f"- {url(number)} 本文の SHA-256: {bodies.body_sha256(body)}"


class AddDependenciesTest(unittest.TestCase):
    """既にある Issue の本文の節「依存先」に、作った Issue の行を足すこと (#344)。"""

    def test_places(self):
        cases = {
            "節「依存先」の最後の項目の後": (
                "## 行う作業\n\nx\n\n## 依存先\n\n- #12 の修正を待つ\n    - 補足\n\n## クローズ条件\n\n- [ ] y\n",
                "## 行う作業\n\nx\n\n## 依存先\n\n- #12 の修正を待つ\n    - 補足\n- U1\n- U2\n\n## クローズ条件\n\n- [ ] y\n"),
            "空の節「依存先」": ("## 依存先\n\n## クローズ条件\n\n- [ ] y\n",
                                "## 依存先\n\n- U1\n- U2\n\n## クローズ条件\n\n- [ ] y\n"),
            "節「クローズ条件」の前に作る": ("## 行う作業\n\nx\n\n## クローズ条件\n\n- [ ] y\n",
                                            "## 行う作業\n\nx\n\n## 依存先\n\n- U1\n- U2\n\n## クローズ条件\n\n- [ ] y\n"),
            "本文の最後に作る": ("## 記録すること\n\nx\n\n", "## 記録すること\n\nx\n\n## 依存先\n\n- U1\n- U2\n"),
            "コードブロックの中の見出しは数えない": (
                "```\n## 依存先\n```\n\n## クローズ条件\n\n- [ ] y\n",
                "```\n## 依存先\n```\n\n## 依存先\n\n- U1\n- U2\n\n## クローズ条件\n\n- [ ] y\n"),
        }
        for name, (body, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(issues.add_dependencies(body, ["U1", "U2"]), {"body": expected})
                self.assertTrue(issues.has_dependency(expected, "U2"))
                self.assertFalse(issues.has_dependency(body, "U2"))

    def test_place_is_ambiguous(self):
        for body in ("## 依存先\n\n- a\n\n## 依存先\n\n- b\n", "## クローズ条件\n\n- [ ] a\n\n## クローズ条件\n\n- [ ] b\n"):
            with self.subTest(body):
                self.assertIn("複数ある", issues.add_dependencies(body, ["U1"])["error"])


class IssuesDependentsTest(IssuesCliCase):
    """項目「この Issue を依存先とする Issue」に書いた既にある Issue への書き込み (#344)。"""

    def existing(self, number=50, body=DEP_BODY, state="OPEN", blocked_by=(), later_body=None):
        """既にある Issue の本文と blocked by を返す応答。later_body を渡すと、2 回目からはその本文を返す。"""
        issue_url = f"https://github.com/{REPO}/pull/{number}" if number == 7 else url(number)
        view = {"number": number, "url": issue_url, "state": state, "title": "既にある", "body": body, "updatedAt": "x"}
        entries = [{"prefix": ["issue", "view", str(number), "-R", REPO, "--json", bodies.ISSUE_FIELDS], "stdout": view,
                    "once": later_body is not None}]
        if later_body is not None:
            entries.append({"prefix": ["issue", "view", str(number), "-R", REPO, "--json", bodies.ISSUE_FIELDS],
                            "stdout": {**view, "body": later_body}})
        entries.append({"prefix": ["issue", "view", issue_url], "stdout": {
            "number": number, "url": issue_url, "state": state, "milestone": None, "labels": [], "parent": None,
            "blockedBy": {"nodes": [{"url": u} for u in blocked_by], "totalCount": len(blocked_by)}, "issueType": None}})
        return entries

    def two_items(self):
        return [item("a", "一つ目", blocking="#50"), item("b", "二つ目", blocking="#50"), item("c", "三つ目")]

    def body_writes(self):
        return [r for r in self.recorded_full() if r["args"][:2] == ["issue", "edit"] and "--body-file" in r["args"]]

    def test_plan_writes_each_existing_issue_once(self):
        path = self.write_draft(draft_text(*self.two_items(), sources=dep_source()))
        self.github(extra=self.existing())
        code, out, err = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual([(d["url"], d["actions"]) for d in out["dependents"]],
                         [(url(50), [{"action": "add-blocked-by", "keys": ["a", "b"]},
                                     {"action": "add-dependencies", "keys": ["a", "b"]}])])
        self.assertEqual(self.edits(), [], "示すときは書き込まない")

    def test_create_writes_after_all_issues(self):
        path = self.write_draft(draft_text(*self.two_items(), sources=dep_source()))
        self.github(labels=("bug",), extra=self.existing() + [self.create_ok("一つ目", 101), self.create_ok("二つ目", 102),
                                                              self.create_ok("三つ目", 103)])
        code, out, err = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 0, err)
        args = self.recorded()
        last_create = max(i for i, a in enumerate(args) if a[:2] == ["issue", "create"])
        first_write = min(i for i, a in enumerate(args) if a[:3] == ["issue", "edit", url(50)])
        self.assertLess(last_create, first_write, "既にある Issue には、すべての Issue を作った後に書く")
        self.assertEqual([a for a in self.edits() if a[2] == url(50) and "--body-file" not in a],
                         [["issue", "edit", url(50), "--add-blocked-by", url(101)],
                          ["issue", "edit", url(50), "--add-blocked-by", url(102)]])
        writes = self.body_writes()
        self.assertEqual(len(writes), 1, "本文は 1 回だけ書く")
        self.assertEqual(writes[0]["stdin"], DEP_BODY.replace(
            "## クローズ条件", f"## 依存先\n\n- {url(101)}\n- {url(102)}\n\n## クローズ条件"))
        self.assertEqual([d["action"] for d in out["done"] if d["key"] is None],
                         ["add-blocked-by", "add-blocked-by", "add-dependencies"])

    def test_retry(self):
        linked = issues.add_dependencies(DEP_BODY, [url(101), url(102)])["body"]
        half = issues.add_dependencies(DEP_BODY, [url(101)])["body"]
        cases = {
            "すべて書き込み済み": (linked, (url(101), url(102)), 0, []),
            "本文だけが残っている": (DEP_BODY, (url(101), url(102)), 0, [{"action": "add-dependencies", "keys": ["a", "b"]}]),
            "blocked by だけが残っている": (linked, (url(101),), 0, [{"action": "add-blocked-by", "keys": ["b"]}]),
            "行が一部だけある": (half, (url(101), url(102)), 3, []),
        }
        for name, (body, blocked_by, code_expected, actions) in cases.items():
            with self.subTest(name):
                path = self.write_draft(draft_text(*self.two_items(), sources=dep_source()))
                self.github(open_issues=[(101, "a"), (102, "b"), (103, "c")],
                            relations={101: {}, 102: {}, 103: {}}, extra=self.existing(body=body, blocked_by=blocked_by))
                code, out, _ = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
                self.assertEqual(code, code_expected, out["errors"])
                self.assertEqual(out["dependents"][0]["actions"], actions)
                if code_expected:
                    self.assertIn("一部だけある", out["errors"][0]["message"])

    def test_errors(self):
        changed = DEP_BODY + "\n追記\n"
        cases = {
            "節「元にした Issue」に無い": (item("a", "x", blocking="#50"), "- なし", self.existing(), 9, "元にした Issue」に無い"),
            "PR": (item("a", "x", blocking="#7"), dep_source(7), self.existing(number=7), 9, "PR"),
            "クローズされている": (item("a", "x", blocking="#50"), dep_source(), self.existing(state="CLOSED"), 9, "クローズされている"),
            "本文が変わった": (item("a", "x", blocking="#50"), dep_source(), self.existing(body=changed), 5, "変わった"),
            "書く場所が決まらない": (item("a", "x", blocking="#50"), dep_source(body="## 依存先\n\n## 依存先\n"),
                                     self.existing(body="## 依存先\n\n## 依存先\n"), 5, "書き込めない"),
        }
        for name, (section, sources, existing, line, message) in cases.items():
            with self.subTest(name):
                path = self.write_draft(draft_text(section, sources=sources))
                self.github(extra=existing)
                code, out, _ = self.cli("issues", "plan", path, "--repo", REPO, "--root", self.root)
                self.assertEqual(code, 3)
                self.assertEqual(out["errors"][0]["line"], line, out["errors"])
                self.assertIn(message, out["errors"][0]["message"])

    def test_body_changed_after_plan(self):
        path = self.write_draft(draft_text(item("a", "一つ目", blocking="#50"), sources=dep_source()))
        self.github(extra=self.existing(later_body=DEP_BODY + "\n追記\n") + [self.create_ok("一つ目", 101)])
        code, out, _ = self.cli("issues", "create", path, "--repo", REPO, "--root", self.root)
        self.assertEqual(code, 3)
        self.assertIn("変わった", out["errors"][0]["message"])
        self.assertEqual([d["action"] for d in out["done"]], ["create", "add-blocked-by"],
                         "本文を書く直前に変わったと分かれば、本文は書かずに止める")
        self.assertEqual(self.body_writes(), [])


class IssueTypeReadTest(FakeGhCase):
    """リポジトリで使える Issue type と、作り済みの Issue の Issue type を読むこと。"""

    def issue_types(self, stdout):
        self.responses([{"prefix": ["api", "graphql"], "substring": "RepositoryIssueTypes", "stdout": stdout}])

    def test_reads_enabled_issue_types(self):
        self.issue_types({"fixture": "sandbox2-issue-types"})
        names, failure = issues.fetch_issue_types("akm/issue-practice-sandbox2")
        self.assertIsNone(failure)
        self.assertEqual(names, {"Task", "Bug", "Feature", "Problem", "Request", "Question", "Research", "Maintenance",
                                 "Fix", "Release", "Plan", "Record"})
        body = json.loads(self.recorded_full()[0]["stdin"])
        self.assertEqual(body["variables"], {"owner": "akm", "name": "issue-practice-sandbox2"})

    def test_disabled_issue_type_is_not_usable(self):
        self.issue_types({"data": {"repository": {"issueTypes": {"totalCount": 2, "nodes": [
            {"name": "Bug", "isEnabled": True}, {"name": "Plan", "isEnabled": False}]}}}})
        names, failure = issues.fetch_issue_types(REPO)
        self.assertIsNone(failure)
        self.assertEqual(names, {"Bug"})

    def test_partial_list_is_failure(self):
        self.issue_types({"data": {"repository": {"issueTypes": {"totalCount": 101, "nodes": [
            {"name": "Bug", "isEnabled": True}]}}}})
        names, failure = issues.fetch_issue_types(REPO)
        self.assertIsNone(names)
        self.assertIn("すべては読めていない", failure["json_error"])

    def test_gh_failure(self):
        os.environ["FAKE_GH_MODE"] = "network"
        names, failure = issues.fetch_issue_types(REPO)
        self.assertIsNone(names)
        self.assertTrue(gh.failed(failure))

    def test_relations_issue_type(self):
        for name, expected in (("sandbox2-issue-view-type", "Request"), ("sandbox2-issue-view-no-type", None)):
            with self.subTest(name):
                self.responses([{"prefix": ["issue", "view"], "stdout": {"fixture": name}}])
                relations, failure = issues.fetch_relations("https://github.com/akm/issue-practice-sandbox2/issues/3")
                self.assertIsNone(failure)
                self.assertEqual(relations["issue_type"], expected)

class SandboxFixtureTest(unittest.TestCase):
    """確認用のリポジトリで取った固定データの形が、モジュールが読む形と合うこと。"""

    def test_issue_create_output(self):
        self.assertEqual(fixture("sandbox-issue-create").strip(), "https://github.com/akm/issue-practice-sandbox/issues/2")

    def test_relations_shape(self):
        data = fixture_json("sandbox-issue-view-relations")
        # この固定データは、RELATION_FIELDS に issueType を足す前に取った。issueType の形は、クラス IssueTypeReadTest が
        # 固定データ sandbox2-issue-view-type で確認する
        self.assertEqual([f for f in issues.RELATION_FIELDS.split(",") if f != "issueType"],
                         [k for k in ("number", "url", "state", "milestone", "labels", "parent", "blockedBy") if k in data])
        self.assertEqual(data["parent"]["url"], "https://github.com/akm/issue-practice-sandbox/issues/1")
        self.assertEqual([n["url"] for n in data["blockedBy"]["nodes"]], ["https://github.com/akm/issue-practice-sandbox/issues/4"])

    def test_issue_type_write_outputs(self):
        sandbox2 = "https://github.com/akm/issue-practice-sandbox2/issues"
        self.assertEqual(fixture("sandbox2-issue-create-type").strip(), f"{sandbox2}/36")
        self.assertEqual(fixture("sandbox2-issue-create-type-missing"), "", "無い Issue type では、作った Issue の URL を出さない")
        self.assertTrue(fixture("sandbox2-issue-create-type-missing", "stderr").startswith('type "無い名前" not found'))
        for name in ("sandbox2-issue-edit-type", "sandbox2-issue-edit-type-replace"):
            self.assertEqual(fixture(name).strip(), f"{sandbox2}/3", name)
        self.assertEqual(fixture("sandbox2-issue-edit-type-missing", "stderr"),
                         fixture("sandbox2-issue-create-type-missing", "stderr"))

    def test_open_issues_shape(self):
        pages = fixture_json("sandbox-issues-open")
        self.assertTrue(all("html_url" in i and "body" in i for page in pages for i in page))


class DocTest(unittest.TestCase):
    """文書 `issue-practice/references/issue-bodies.md` の書式とラベルの表が、モジュールの定数と一致すること。"""

    def setUp(self):
        with open(os.path.join(HERE, "..", "references", "issue-bodies.md"), encoding="utf-8") as f:
            self.doc = f.read()

    def test_fields(self):
        table = self.doc.split("| 項目 | 値 |\n| --- | --- |\n")[1].split("\n\n")[0]
        names = tuple(line.split("|")[1].strip() for line in table.splitlines())
        self.assertEqual(names, issues.FIELDS, "文書の項目の表と issues.FIELDS が一致すること (順序も)")
        self.assertIn(f"`## {issues.SECTION_TITLE}`", self.doc)
        self.assertIn(f"`{issues.BODY_OPEN}`", self.doc)
        self.assertIn(f"`{issues.NONE_VALUE}`", self.doc)

    def test_labels_table(self):
        table = self.doc.split("| ラベル | 色 | 説明 |")[1]
        rows = re.findall(r"^\| `([^`]+)` \| `([0-9a-f]{6})` \| (.+) \|$", table, re.MULTILINE)
        documented = {name: (color, description) for name, color, description in rows}
        expected = dict(issues.LABELS)
        expected["release-target:<名前>"] = (issues.TARGET_LABEL_COLOR, issues.TARGET_LABEL_DESCRIPTION.format(name="<名前>"))
        self.assertEqual(documented, expected)
        self.assertEqual(issues.managed_label("release-target:api"),
                         (issues.TARGET_LABEL_COLOR, "リリース対象 api のリリース計画 Issue とリリース Issue (issue-practice)"))
        self.assertIsNone(issues.managed_label("bug"))


if __name__ == "__main__":
    unittest.main()
