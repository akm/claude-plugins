#!/usr/bin/env python3
"""設定ファイルの読み込みのテスト。

- 設定ファイルかキー issue_types が無ければ、Issue type を使わないリポジトリとして扱う
- 一部の分類だけ書いてあれば、書いた分類だけ Issue type を返し、書いていない分類は理由を返す
- 誤りのある設定は、誤りを返し、設定が無いものとしては扱わない
- 文書 `issue-practice/references/project-config.md` のキーの表が、モジュール config の定数 KEYS と一致する
"""

import json
import os
import tempfile
import unittest

from fakegh_case import HERE

from issue_practice import categories, config  # noqa: E402

DOC = os.path.join(HERE, "..", "references", "project-config.md")


class LoadTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, text):
        path = config.config_path(self.root)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def test_no_file(self):
        loaded = config.load(self.root)
        self.assertEqual(loaded["issue_types"], {})
        for ident, _ in categories.CATEGORIES:
            name, reason = config.issue_type(loaded, ident)
            self.assertIsNone(name)
            self.assertIn("設定ファイル", reason)

    def test_no_issue_types_key(self):
        self.write("{}")
        loaded = config.load(self.root)
        self.assertEqual(config.issue_type(loaded, "bug"), (None, f"設定ファイル {config.CONFIG_PATH} にキー issue_types が無い"))

    def test_partial(self):
        self.write(json.dumps({"issue_types": {"bug": "Bug", "task": "Task"}}))
        loaded = config.load(self.root)
        self.assertEqual(config.issue_type(loaded, "bug"), ("Bug", None))
        self.assertEqual(config.issue_type(loaded, "task"), ("Task", None))
        self.assertEqual(config.issue_type(loaded, "problem"), (None, "キー issue_types に、分類「問題」(problem) が無い"))

    def test_all_categories(self):
        mapping = {ident: ident.capitalize() for ident, _ in categories.CATEGORIES}
        self.write(json.dumps({"issue_types": mapping}))
        loaded = config.load(self.root)
        self.assertEqual({ident: config.issue_type(loaded, ident) for ident in mapping},
                         {ident: (name, None) for ident, name in mapping.items()})

    def test_errors(self):
        cases = {
            "JSON として読めない": ("{", "JSON として読めない"),
            "最上位がオブジェクトでない": ("[]", "最上位がオブジェクトではない"),
            "表に無いキー": ('{"issue_type": {"bug": "Bug"}}', "キー issue_type は使えない"),
            "issue_types がオブジェクトでない": ('{"issue_types": ["Bug"]}', "オブジェクトではない"),
            "知らない分類の識別子": ('{"issue_types": {"feature": "Feature"}}', "feature は分類の識別子ではない"),
            "値が文字列でない": ('{"issue_types": {"bug": 1}}', "bug の値が、空でない文字列ではない"),
            "値が空": ('{"issue_types": {"bug": ""}}', "bug の値が、空でない文字列ではない"),
            "2 つの分類に同じ Issue type": ('{"issue_types": {"bug": "Bug", "fix": "Bug"}}', "分類 bug と fix に同じ Issue type Bug"),
        }
        for label, (text, expected) in cases.items():
            with self.subTest(label):
                self.write(text)
                loaded = config.load(self.root)
                self.assertNotIn("issue_types", loaded, "誤りのある設定を、設定が無いものとして扱わないこと")
                self.assertTrue(any(expected in e for e in loaded["errors"]), loaded["errors"])


class DocTest(unittest.TestCase):

    def test_keys_table_matches_constants(self):
        with open(DOC, encoding="utf-8") as f:
            doc = f.read()
        table = doc.split("| キー | 意味 | 未設定のときの扱い |\n| --- | --- | --- |\n")[1].split("\n\n")[0]
        keys = tuple(line.split("|")[1].strip().strip("`") for line in table.splitlines())
        self.assertEqual(keys, config.KEYS, "文書のキーの表と config.KEYS が一致すること (順序も)")


if __name__ == "__main__":
    unittest.main()
