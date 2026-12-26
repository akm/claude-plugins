#!/usr/bin/env python3
"""文書とコードの定数・入口の --help が一致することのテスト。

- 文書 `issue-practice/references/record-comments.md` の種類とキーの表が、モジュール records の定数と一致する (計画の KTD4)
- 文書 `issue-practice/references/closing-conditions.md` の範囲の名前とチェックボックスの状態が、モジュール bodies と
  checkboxes の定数と一致する
- 文書 `issue-practice/references/draft-plan.md` の書式の行が、モジュール draft の定数と一致する
- 文書 `issue-practice/references/terms.md` が、計画の R1 の用語をすべて定義している
- ファイル `issue-practice/README.md` のスキルの表と、文書 `issue-practice/references/workflow.md` の呼び出しの表が、
  ディレクトリ `issue-practice/skills/` のスキルをすべて挙げている (計画の U5)
- 入口 (ファイル `issue-practice/scripts/issue_practice.py`) の docstring のサブコマンドの一覧と、サブコマンドごとの --help が、
  引数・出力・終了コードを示す (計画の KTD2・KTD10)
- スキルと文書と --help に、インストールした利用者が内容を調べられない番号 (計画の番号と、リポジトリの分からない #344) が無い
"""

import os
import re
import subprocess
import sys
import unittest

from fakegh_case import ENTRY, HERE

from issue_practice import bodies, checkboxes, draft, records  # noqa: E402

REFERENCES = os.path.join(HERE, "..", "references")


def read_reference(name):
    with open(os.path.join(REFERENCES, name), encoding="utf-8") as f:
        return f.read()


def table_rows(text, header):
    """見出し行が header で始まる Markdown の表の、データの行 (セルの配列) を返す。"""
    rows, inside = [], False
    for line in text.splitlines():
        if line.startswith(header):
            inside = True
            continue
        if inside:
            if not line.startswith("|"):
                inside = False
                continue
            if set(line.replace("|", "").strip()) <= {"-", " "}:
                continue
            rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    return rows


def keys_in(cell):
    return tuple(re.findall(r"`([a-z-]+)`", cell)) if cell != "なし" else ()


class RecordCommentsDocTest(unittest.TestCase):

    def setUp(self):
        self.doc = read_reference("record-comments.md")

    def test_kinds_table_matches_constants(self):
        rows = table_rows(self.doc, "| 種類 | 必須のキー | 任意のキー |")
        documented = {}
        for cells in rows:
            kind = re.fullmatch(r"`([a-z-]+)`", cells[0]).group(1)
            self.assertNotIn(kind, documented, f"種類 {kind} が表に 2 回ある")
            documented[kind] = {"required": keys_in(cells[1]), "optional": keys_in(cells[2])}
        expected = {kind: {"required": spec["required"], "optional": spec["optional"]} for kind, spec in records.KINDS.items()}
        self.assertEqual(documented, expected, "文書の種類の表と records.KINDS が一致すること (キーの順序も)")

    def test_keys_table_matches_constants(self):
        rows = table_rows(self.doc, "| キー | 値 |")
        documented = [re.fullmatch(r"`([a-z-]+)`", cells[0]).group(1) for cells in rows]
        self.assertEqual(sorted(documented), sorted(records.KEYS), "文書のキーの表と records.KEYS が一致すること")
        values = dict(zip(documented, (cells[1] for cells in rows)))
        for name, allowed in (("role", records.ROLES), ("type", records.REPORT_TYPES), ("result", records.RESULTS)):
            with self.subTest(key=name):
                self.assertEqual(tuple(re.findall(r"`([a-z-]+)`", values[name])), allowed, f"キー {name} の値の一覧")

    def test_legacy_report_types_match_constants(self):
        rows = table_rows(self.doc, "| 既にある記録の報告の種類 | 同じ意味の報告の種類 |")
        documented = {re.fullmatch(r"`([a-z-]+)`", c[0]).group(1): re.fullmatch(r"`([a-z-]+)`", c[1]).group(1) for c in rows}
        self.assertEqual(documented, records.LEGACY_REPORT_TYPES, "文書の表と records.LEGACY_REPORT_TYPES が一致すること")

    def test_prefix_and_body_line(self):
        self.assertIn(f"{records.PREFIX} <種類> <キー>=<値>", self.doc)
        self.assertIn(f"{records.PREFIX} created-from draft=<計画案のファイル名> key=<計画案の中のキー>", self.doc)
        body_kinds = [k for k, spec in records.KINDS.items() if spec["where"] == "body"]
        self.assertEqual(body_kinds, ["created-from"])


class ClosingConditionsDocTest(unittest.TestCase):

    def setUp(self):
        self.doc = read_reference("closing-conditions.md")

    def test_regions(self):
        for name in bodies.REGIONS:
            with self.subTest(name=name):
                self.assertIn(f"`{bodies.start_mark(name)}`", self.doc)
                self.assertIn(f"`{bodies.end_mark(name)}`", self.doc)
        names = re.findall(r"`<!-- issue-practice:([a-z-]+) -->`", self.doc)
        self.assertEqual(sorted(set(names)), sorted(bodies.REGIONS), "文書に書いた範囲の名前が bodies.REGIONS と一致すること")

    def test_states(self):
        rows = table_rows(self.doc, "| 状態 | 項目の形 | 満たすか |")
        documented = {re.fullmatch(r"`([a-z_]+)`", cells[0]).group(1): cells[2] for cells in rows}
        self.assertEqual(list(documented), list(checkboxes.STATES))
        self.assertEqual([s for s, v in documented.items() if v == "満たす"], list(checkboxes.SATISFIED))

    def test_link_forms(self):
        self.assertIn("`(根拠: <URL>)`", self.doc)
        self.assertIn("`(切り出し: <URL>)`", self.doc)
        self.assertIn(f"## {checkboxes.SECTION_TITLE}", self.doc)


class DraftPlanDocTest(unittest.TestCase):

    def test_format_lines(self):
        doc = read_reference("draft-plan.md")
        self.assertIn(f"`{draft.DRAFT_DIR}/`", doc)
        self.assertIn(f"## {draft.SOURCES_HEADING}", doc)
        self.assertIn(f"{draft.NONE_ITEM}", doc)
        self.assertIn("本文の SHA-256: <64 桁の 16 進数>", doc)
        self.assertIn("# 計画案: <題>", doc)


class TermsDocTest(unittest.TestCase):

    # 計画 docs/plans/2026-11-13-2156-feat-issue-practice-plugin-plan.md の R1 の用語
    R1_TERMS = ("管理 Issue", "作業 Issue", "管理セッション", "作業セッション", "自己管理 Issue", "リリース計画 Issue",
                "リリース Issue", "リリース対象", "計画案", "記録のコメント", "最初の指示")

    def test_r1_terms_are_defined(self):
        rows = table_rows(read_reference("terms.md"), "| 語 | 意味 |")
        defined = [re.sub(r" \(.*\)$", "", cells[0]) for cells in rows]
        for term in self.R1_TERMS:
            with self.subTest(term=term):
                self.assertIn(term, defined)
        self.assertEqual(len(defined), len(set(defined)), "同じ語を 2 回定義しないこと")


SKILLS = os.path.join(HERE, "..", "skills")
README = os.path.join(HERE, "..", "README.md")


class SkillListingDocTest(unittest.TestCase):
    """スキルを足したときに、README と全体の流れの文書に書き損ねないこと。"""

    def setUp(self):
        self.skills = sorted(name for name in os.listdir(SKILLS)
                             if os.path.isfile(os.path.join(SKILLS, name, "SKILL.md")))

    def test_readme_lists_every_skill(self):
        with open(README, encoding="utf-8") as f:
            rows = table_rows(f.read(), "| スキル | すること |")
        listed = sorted(re.match(r"\[([a-z-]+)\]", cells[0]).group(1) for cells in rows)
        self.assertEqual(listed, self.skills)

    def test_workflow_lists_every_skill(self):
        rows = table_rows(read_reference("workflow.md"), "| スキル | 呼び出すセッション | きっかけ |")
        listed = sorted(name for cells in rows for name in re.findall(r"`([a-z-]+)`", cells[0]))
        self.assertEqual(listed, self.skills)


def entry_subcommands():
    """入口の docstring の「サブコマンドの一覧」に書いた (グループ, コマンド) の配列。"""
    with open(ENTRY, encoding="utf-8") as f:
        text = f.read()
    doc = text.split('"""')[1]
    listing = doc.split("サブコマンドの一覧:\n", 1)[1].split("\n\n", 1)[0]
    return [tuple(line.split()[:2]) for line in listing.splitlines() if line.startswith("  ")]


def run_entry(*args):
    return subprocess.run([sys.executable, ENTRY, *args], capture_output=True, text=True)


# 計画の番号と、リンクの無い #344。計画の文書は、インストールしたプラグインに入らない。#344 は、スキルを実行したリポジトリの Issue と
# 読める。R52 のような単独の番号は、リリースの例の番号 (R285 など) と区別できないので対象にしない
UNRESOLVABLE_REF = re.compile(r"計画の (?:R|U)[0-9]|(?<![A-Za-z0-9])KT?D[0-9]|(?<!Issue )#344(?![0-9])")


class UnresolvableRefTest(unittest.TestCase):

    def assert_no_refs(self, name, text):
        found = [f"{name}:{n}: {line.strip()}" for n, line in enumerate(text.splitlines(), 1)
                 if UNRESOLVABLE_REF.search(line)]
        self.assertEqual(found, [], "番号の代わりに、必要な理由を文で書くこと")

    def test_skills_and_references(self):
        root = os.path.join(HERE, "..")
        paths = [os.path.join(directory, name)
                 for top in ("skills", "references")
                 for directory, _, names in os.walk(os.path.join(root, top))
                 for name in names if name.endswith(".md")]
        self.assertTrue(paths)
        for path in sorted(paths):
            with self.subTest(path=os.path.relpath(path, root)), open(path, encoding="utf-8") as f:
                self.assert_no_refs(os.path.relpath(path, root), f.read())

    def test_help(self):
        self.assert_no_refs("--help", run_entry("--help").stdout)
        for group, command in entry_subcommands():
            with self.subTest(command=f"{group} {command}"):
                self.assert_no_refs(f"{group} {command} --help", run_entry(group, command, "--help").stdout)


class EntryHelpTest(unittest.TestCase):

    def test_docstring_lists_every_subcommand(self):
        listed = entry_subcommands()
        self.assertTrue(listed)
        groups = sorted({group for group, _ in listed})
        top = run_entry("--help").stdout
        for group in groups:
            with self.subTest(group=group):
                self.assertIn(group, top)
                help_text = run_entry(group, "--help").stdout
                choices = re.search(r"\{([a-z,-]+)\}", help_text).group(1).split(",")
                self.assertEqual(sorted(choices), sorted(cmd for g, cmd in listed if g == group),
                                 f"docstring の一覧と argparse のサブコマンドが一致すること ({group})")

    def test_each_help_shows_arguments_output_and_exit_codes(self):
        for group, command in entry_subcommands():
            with self.subTest(command=f"{group} {command}"):
                completed = run_entry(group, command, "--help")
                self.assertEqual(completed.returncode, 0)
                text = completed.stdout
                self.assertIn("usage:", text)
                self.assertIn("出力 (標準出力の JSON):", text)
                self.assertIn("終了コード:", text)
                codes = re.findall(r"^  ([0-9])  ", text.split("終了コード:", 1)[1], re.MULTILINE)
                self.assertEqual(codes, ["0", "3", "4"], "終了コードは 0・3・4 の 3 つを示すこと")

    def test_docstring_exit_codes(self):
        with open(ENTRY, encoding="utf-8") as f:
            doc = f.read().split('"""')[1]
        exit_section = doc.split("終了コード:\n", 1)[1]
        self.assertEqual(re.findall(r"^  ([0-9])  ", exit_section, re.MULTILINE), ["0", "3", "4"])

    def test_argument_error_is_exit_2(self):
        self.assertEqual(run_entry("records", "list").returncode, 2, "引数の誤りは argparse の 2 のまま")
        self.assertEqual(run_entry("no-such").returncode, 2)


if __name__ == "__main__":
    unittest.main()
