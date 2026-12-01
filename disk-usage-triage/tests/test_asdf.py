#!/usr/bin/env python3
"""asdf の版の参照と判定 (ファイル `disk-usage-triage/scripts/disk_usage_triage/asdf.py`) のテスト (計画
docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の U10)。

一時ディレクトリに、asdf のデータの場所 (版のディレクトリ・Go の版の bin・shim・プラグイン) とプロジェクトのディレクトリを作る。
偽のプラグインのスクリプトは、ディレクトリ `disk-usage-triage/tests/fixtures/asdf/plugins` からコピーする。

  python3 -m unittest discover -s disk-usage-triage/tests
"""

import datetime
import json
import os
import shutil
import stat
import unittest
from unittest import mock

from test_judge import FakeClock
from test_lists import ListsCase, table_rows
from test_script import FAKEBIN, ScriptCase
from triage_case import HERE, TriageCase

from disk_usage_triage import asdf, judge, lists, script  # noqa: E402

TODAY = datetime.date.today().isoformat()

PLUGIN_FIXTURES = os.path.join(HERE, "fixtures", "asdf", "plugins")


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class AsdfCase(TriageCase):
    """利用者のホームディレクトリの下に、asdf のデータの場所 ~/.asdf とプロジェクトのディレクトリ ~/workspace を作る。"""

    def setUp(self):
        super().setUp()
        saved = {name: os.environ.pop(name, None) for name in (asdf.DATA_DIR_ENV, *asdf.IGNORED_ENV)}
        for name, value in saved.items():
            if value is not None:
                self.addCleanup(os.environ.__setitem__, name, value)
            else:
                self.addCleanup(os.environ.pop, name, None)
        self.data_dir = self.make_dir("user-home", ".asdf")
        self.workspace = self.make_dir("user-home", "workspace")

    def installs(self):
        return asdf.Installs(self.user_home)

    def install(self, tool, version, data_dir=None):
        """版のディレクトリを作り、そのパスを返す。"""
        return self.make_dir(os.path.relpath(data_dir or self.data_dir, self.root), "installs", tool, version)

    def copy_plugins(self, *names):
        for name in names:
            shutil.copytree(os.path.join(PLUGIN_FIXTURES, name), os.path.join(self.data_dir, "plugins", name))

    def search(self, project_dirs=("~/workspace",), timeout=30, clock=None, environ=None):
        options = {} if clock is None else {"clock": clock}
        return asdf.search(self.installs(), home=self.user_home, project_dirs=list(project_dirs), timeout=timeout,
                           environ=environ or {}, **options)


class ToolVersionsTest(unittest.TestCase):
    """.tool-versions の読み方 (計画の R24・KTD10)。"""

    def test_versions_comments_and_special_words(self):
        text = ("# 行全体のコメント\n"
                "nodejs 22.1.0 20.11.0  # 行末のコメント\n"
                "python system 3.12.1\n"
                "golang path:/opt/go\n"
                "ruby ref:v1.2.3 ref:feature/x\n"
                "\n"
                "terraform\n")
        self.assertEqual(asdf.parse_tool_versions(text),
                         [("nodejs", "22.1.0"), ("nodejs", "20.11.0"), ("python", "3.12.1"),
                          ("ruby", "ref-v1.2.3"), ("ruby", "ref-feature")])

    def test_asdfrc(self):
        self.assertTrue(asdf._legacy_enabled("legacy_version_file = yes\n"))
        self.assertFalse(asdf._legacy_enabled("legacy_version_file = no\n"))
        self.assertFalse(asdf._legacy_enabled("# legacy_version_file = yes\n"))
        self.assertFalse(asdf._legacy_enabled("legacy_version_file = yes\nlegacy_version_file = no\n"),
                         "同じキーが複数あれば、後の行を使う")


class SearchTest(AsdfCase):
    """参照の探索 (計画の R23〜R25・KTD10)。"""

    def test_home_projects_and_parents(self):
        """~/.tool-versions・プロジェクトのディレクトリの下・プロジェクトのディレクトリの親の .tool-versions を読む。"""
        home_file = write(os.path.join(self.user_home, ".tool-versions"), "golang 1.24.5\n")
        app = write(os.path.join(self.workspace, "org", "app", ".tool-versions"), "nodejs 22.1.0\n")
        parent = write(os.path.join(self.root, "parent-only", ".tool-versions"), "python 3.12.1\n")
        project = self.make_dir("parent-only", "project")
        found = self.search(["~/workspace", project])
        self.assertEqual(found["references"], {("golang", "1.24.5"): [home_file], ("nodejs", "22.1.0"): [app],
                                               ("python", "3.12.1"): [parent]})
        self.assertTrue(asdf.complete(found["record"]))
        self.assertEqual(found["record"]["project_dirs"], ["~/workspace", project])

    def test_parents_of_symlinked_project_dir(self):
        """プロジェクトのディレクトリがシンボリックリンクなら、リンクがあるディレクトリの親と、リンク先の親の両方の .tool-versions を
        読む (計画の R23・KTD10)。"""
        link_parent = write(os.path.join(self.root, "src", ".tool-versions"), "nodejs 18.0.0\n")
        target = self.make_dir("data", "work")
        target_parent = write(os.path.join(self.root, "data", ".tool-versions"), "golang 1.24.5\n")
        os.symlink(target, os.path.join(self.root, "src", "work"))
        found = self.search([os.path.join(self.root, "src", "work")])
        self.assertEqual(found["references"], {("nodejs", "18.0.0"): [link_parent], ("golang", "1.24.5"): [target_parent]})

    def test_pruned_directories_and_app_worktrees(self):
        """.git と node_modules の下は探さず、アプリの worktree (.claude/worktrees の下) は探す。"""
        write(os.path.join(self.workspace, "app", ".git", ".tool-versions"), "nodejs 1.0.0\n")
        write(os.path.join(self.workspace, "app", "node_modules", "x", ".tool-versions"), "nodejs 2.0.0\n")
        worktree = write(os.path.join(self.workspace, "app", ".claude", "worktrees", "feature", ".tool-versions"),
                         "nodejs 3.0.0\n")
        self.assertEqual(self.search()["references"], {("nodejs", "3.0.0"): [worktree]})

    def test_same_file_twice_counts_once(self):
        """プロジェクトのディレクトリの重複と入れ子 (計画の R2) で同じファイルを 2 回見つけても、参照は 1 つ。"""
        path = write(os.path.join(self.workspace, "app", ".tool-versions"), "nodejs 22.1.0\n")
        found = self.search(["~/workspace", "~/workspace/app", "~/workspace"])
        self.assertEqual(found["references"], {("nodejs", "22.1.0"): [path]})

    def test_pyvenv_points_to_asdf_python(self):
        """pyvenv.cfg の home が asdf の Python の版を指していれば、その版を数え、仮想環境の下は探さない。"""
        version_dir = self.install("python", "3.13.3")
        venv = os.path.join(self.workspace, "app", ".venv")
        cfg = write(os.path.join(venv, "pyvenv.cfg"), f"home = {version_dir}/bin\ninclude-system-site-packages = false\n")
        write(os.path.join(venv, "lib", ".tool-versions"), "nodejs 1.0.0\n")
        other = os.path.join(self.workspace, "other", ".venv")
        write(os.path.join(other, "pyvenv.cfg"), "home = /usr/bin\n")
        self.assertEqual(self.search()["references"], {("python", "3.13.3"): [cfg]})

    def test_symlinked_directories_are_followed(self):
        """プロジェクトのディレクトリの下から別の場所のプロジェクトへリンクしていれば、リンク先の .tool-versions も数える。"""
        target = self.make_dir("elsewhere")
        write(os.path.join(target, ".tool-versions"), "nodejs 9.9.9\n")
        os.symlink(target, os.path.join(self.workspace, "link"))
        self.assertEqual(self.search()["references"],
                         {("nodejs", "9.9.9"): [os.path.join(self.workspace, "link", ".tool-versions")]})

    def test_symlink_loop_ends(self):
        """プロジェクトのディレクトリそのものへのリンクがあっても、同じディレクトリは 1 回だけ探して、探索を終了する。"""
        path = write(os.path.join(self.workspace, "app", ".tool-versions"), "nodejs 22.1.0\n")
        os.symlink(self.workspace, os.path.join(self.workspace, "app", "loop"))
        found = self.search()
        self.assertEqual(found["references"], {("nodejs", "22.1.0"): [path]})
        self.assertTrue(asdf.complete(found["record"]))

    def test_missing_project_dir_is_a_failure(self):
        """無いプロジェクトのディレクトリは、探せなかったとして、参照の探索を完了しなかったことにする。"""
        found = self.search(["~/workspace", "~/missing"])
        self.assertFalse(asdf.complete(found["record"]))
        self.assertEqual(found["record"]["failures"], ["プロジェクトのディレクトリ ~/missing が無い"])

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root はどのディレクトリも読めるため")
    def test_unreadable_directory(self):
        locked = self.make_dir("user-home", "workspace", "locked")
        os.chmod(locked, 0)
        try:
            found = self.search()
        finally:
            os.chmod(locked, stat.S_IRWXU)  # 一時ディレクトリを消せるように、tearDown の前に戻す
        self.assertEqual(found["record"]["unreadable"], [locked])
        self.assertFalse(asdf.complete(found["record"]))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root はどのファイルも読めるため")
    def test_unreadable_file(self):
        path = write(os.path.join(self.workspace, "app", ".tool-versions"), "nodejs 1.0.0\n")
        os.chmod(path, 0)
        found = self.search()
        self.assertEqual(found["record"]["unreadable"], [path])

    def test_time_limit(self):
        """探索の全体が時間の上限を超えたら、そこで止め、完了しなかったことにする (計画の R25)。"""
        for index in range(5):
            write(os.path.join(self.workspace, f"p{index}", ".tool-versions"), f"nodejs {index}.0.0\n")
        found = self.search(timeout=3, clock=FakeClock(1))
        self.assertTrue(found["record"]["timed_out"])
        self.assertFalse(asdf.complete(found["record"]))
        self.assertLess(len(found["references"]), 5)

    def test_ignored_environment_variables(self):
        found = self.search(environ={"ASDF_CONFIG_FILE": "/tmp/asdfrc", "ASDF_TOOL_VERSIONS_FILENAME": ""})
        self.assertEqual(found["record"]["ignored_env"], ["ASDF_CONFIG_FILE"])


class LegacyFileTest(AsdfCase):
    """ほかのツールの版のファイル (計画の R24・KTD10)。偽のプラグインのスクリプトで読む。"""

    def setUp(self):
        super().setUp()
        self.copy_plugins("nodejs", "ruby")
        self.nvmrc = write(os.path.join(self.workspace, "app", ".nvmrc"), "v20.11.0\n")
        self.ruby = write(os.path.join(self.workspace, "app", ".ruby-version"), "3.3.0\n")

    def test_not_read_without_asdfrc(self):
        found = self.search()
        self.assertEqual(found["references"], {})
        self.assertFalse(found["record"]["legacy"])

    def test_read_with_asdfrc(self):
        write(os.path.join(self.user_home, ".asdfrc"), "legacy_version_file = yes\n")
        home_nvmrc = write(os.path.join(self.user_home, ".node-version"), "18.0.0\n")
        found = self.search()
        self.assertEqual(found["references"], {("nodejs", "20.11.0"): [self.nvmrc], ("nodejs", "18.0.0"): [home_nvmrc],
                                               ("ruby", "3.3.0"): [self.ruby]})
        self.assertTrue(found["record"]["legacy"])
        self.assertEqual(found["record"]["legacy_filenames"], {"nodejs": [".node-version", ".nvmrc"],
                                                               "ruby": [".ruby-version"]})
        self.assertTrue(asdf.complete(found["record"]))

    def test_failed_plugin_script(self):
        """プラグインのスクリプトが失敗すると、読めなかったファイルと同じく、探索を完了しなかったことにする。"""
        self.copy_plugins("broken")
        write(os.path.join(self.user_home, ".asdfrc"), "legacy_version_file = yes\n")
        found = self.search()
        self.assertFalse(asdf.complete(found["record"]))
        self.assertEqual(len(found["record"]["failures"]), 1)
        self.assertIn("プラグイン broken の list-legacy-filenames", found["record"]["failures"][0])
        self.assertIn(("nodejs", "20.11.0"), found["references"], "ほかのプラグインのファイルは読むこと")


class PackagesTest(AsdfCase):
    """グローバルなパッケージ (計画の R26・KTD10)。"""

    def test_nodejs(self):
        version_dir = self.install("nodejs", "22.1.0")
        modules = os.path.join(version_dir, "lib", "node_modules")
        for name in ("npm", "corepack", ".package-lock.json", "typescript", "pnpm", "@scope/one", "@scope/two"):
            os.makedirs(os.path.join(modules, name))
        self.assertEqual(asdf.packages(version_dir, "nodejs"), (["@scope/one", "@scope/two", "pnpm", "typescript"], None))

    def test_golang(self):
        version_dir = self.install("golang", "1.24.5")
        for name in ("gopls", "dlv"):
            write(os.path.join(version_dir, "bin", name))
        self.assertEqual(asdf.packages(version_dir, "golang"), (["dlv", "gopls"], None))

    def test_other_tools_and_missing_directories(self):
        self.assertEqual(asdf.packages(self.install("python", "3.13.3"), "python"), ([], None))
        self.assertEqual(asdf.packages(self.install("nodejs", "20.0.0"), "nodejs"), ([], None))

    def test_texts(self):
        self.assertEqual(asdf.packages_text(["a", "b", "c", "d", "e", "f", "g"]), "a・b・c・d・e ほか 2 個")
        self.assertEqual(asdf.references_text(["/x/1", "/x/2", "/x/3", "/x/4"], lambda p: p[3:]), "1・2・3 ほか 1 件")


class JudgeTest(AsdfCase):
    """版の判定 (計画の R25〜R27)。"""

    def record(self, **changes):
        return {"timed_out": False, "unreadable": [], "failures": [], "timeout_seconds": 300, **changes}

    def item(self, references=(), tool="golang", version="1.24.5"):
        return {"tool": tool, "version": version, "references": list(references)}

    def test_unreferenced_is_deletable(self):
        result = asdf.judge_version(self.item(), self.record(), str)
        self.assertEqual(result["judgment"], "deletable")
        self.assertEqual(result["command"], {"type": "asdf", "tool": "golang", "version": "1.24.5"})

    def test_referenced_needs_review(self):
        result = asdf.judge_version(self.item(["/a", "/b", "/c", "/d"]), self.record(), str)
        self.assertEqual(result["judgment"], "review")
        self.assertEqual(result["reason"], "参照している: /a・/b・/c ほか 1 件")

    def test_incomplete_search_needs_review(self):
        for record, fragment in ((self.record(timed_out=True), "時間の上限 (300 秒)"),
                                 (self.record(unreadable=["/x"]), "読めなかったディレクトリかファイル"),
                                 (self.record(failures=["x"]), "読めなかったディレクトリかファイル")):
            result = asdf.judge_version(self.item(), record, str)
            self.assertEqual(result["judgment"], "review")
            self.assertIn(fragment, result["reason"])

    def test_names_starting_with_hyphen_are_kept(self):
        for item in (self.item(tool="-x"), self.item(version="-1.0")):
            result = asdf.judge_version(item, self.record(), str)
            self.assertEqual(result["judgment"], "keep")
            self.assertIsNone(result["command"])

    def test_modcache(self):
        path = os.path.join(self.data_dir, "installs", "golang", "1.24.5", "packages", "pkg", "mod")
        result = asdf.judge_modcache({"tool": "golang", "version": "1.24.5", "path": path})
        self.assertEqual(result["judgment"], "deletable")
        go = os.path.join(self.data_dir, "installs", "golang", "1.24.5", "go", "bin", "go")
        packages = os.path.join(self.data_dir, "installs", "golang", "1.24.5", "packages")
        self.assertEqual(result["command"], {"type": "tool", "args": [go, "clean", "-modcache"],
                                             "env": {"GOPATH": packages, "GOMODCACHE": path}},
                         "Go 1.14 までの go は GOMODCACHE を読まないので、GOPATH も版の packages にする")

    def test_modcache_directory(self):
        version_dir = self.install("golang", "1.24.5")
        self.assertIsNone(asdf.modcache(version_dir))
        mod = self.make_dir(os.path.relpath(version_dir, self.root), "packages", "pkg", "mod")
        self.assertEqual(asdf.modcache(version_dir), mod)


class InstallsTest(AsdfCase):
    """asdf の一覧を作る項目 (計画の R26・KTD5)。"""

    def test_kinds(self):
        installs = self.installs()
        version_dir = self.install("golang", "1.24.5")
        self.assertEqual(installs.kind(os.path.join(self.data_dir, "installs")), "installs")
        self.assertEqual(installs.kind(os.path.dirname(version_dir)), "tool")
        self.assertIsNone(installs.kind(version_dir))
        self.assertIsNone(installs.kind(self.data_dir))
        self.assertEqual(installs.depth(os.path.join(version_dir, "bin")), 3)

    def test_data_dir_environment_variable(self):
        other = self.make_dir("asdf-data")
        os.environ[asdf.DATA_DIR_ENV] = other
        self.install("nodejs", "22.1.0", data_dir=other)
        installs = self.installs()
        self.assertEqual(installs.kind(os.path.join(other, "installs")), "installs")
        self.assertIsNone(installs.kind(os.path.join(self.data_dir, "installs")),
                          "ASDF_DATA_DIR があれば、~/.asdf/installs は asdf の一覧にしない")


class VersionKeyTest(unittest.TestCase):
    """版の新しさ (計画の KTD10)。"""

    def test_order(self):
        names = ["1.26.4", "ref-main", "1.26.11", "1.9", "1.26.4-rc1", "latest", "2"]
        self.assertEqual(sorted(names, key=asdf.version_key),
                         ["latest", "ref-main", "1.9", "1.26.4", "1.26.4-rc1", "1.26.11", "2"])
        self.assertEqual(asdf.version_key("1.010"), asdf.version_key("1.10"), "先頭の 0 は数に影響しない")


class PinTest(AsdfCase):
    """R43 の版の指定 (計画の KTD10)。shim のファイルを作り、PATH をそのディレクトリにする。"""

    def shim(self, command, *lines):
        path = write(os.path.join(self.data_dir, "shims", command),
                     "#!/usr/bin/env bash\n" + "".join(f"# asdf-plugin: {tool} {version}\n" for tool, version in lines)
                     + 'exec asdf exec "' + command + '" "$@"\n')
        os.chmod(path, 0o755)

    def home_versions(self, text):
        write(os.path.join(self.user_home, ".tool-versions"), text)

    def pins(self, command, removed=()):
        return asdf.pins(command, self.installs(), home=self.user_home, removed=set(removed),
                         path_env=os.path.join(self.data_dir, "shims"))

    def test_single_tool_missing_from_home(self):
        for version in ("1.26.4", "1.26.11", "1.25.4"):
            self.install("golang", version)
        self.shim("go", ("golang", "1.25.4"), ("golang", "1.26.4"), ("golang", "1.26.11"))
        self.assertEqual(self.pins("go", removed=[("golang", "1.26.11")]),
                         [{"tool": "golang", "version": "1.26.4", "env": "ASDF_GOLANG_VERSION",
                           "reason": "~/.tool-versions に golang が無いため"}])

    def test_no_remaining_version(self):
        self.install("golang", "1.25.4")
        self.install("golang", "1.26.4")
        self.shim("go", ("golang", "1.25.4"), ("golang", "1.26.4"))
        [pin] = self.pins("go", removed=[("golang", "1.25.4"), ("golang", "1.26.4")])
        self.assertEqual(pin["version"], "1.26.4")
        self.assertIn("残る版が無いので、asdf uninstall する版を指定する", pin["reason"])

    def test_versions_without_directory_are_ignored(self):
        """shim の行に残った、インストールされていない版は選ばない (この Mac の shim go で見つかった)。"""
        self.install("golang", "1.24.5")
        self.shim("go", ("golang", "1.25.1"), ("golang", "1.24.5"))
        [pin] = self.pins("go")
        self.assertEqual(pin["version"], "1.24.5")
        self.home_versions("golang 1.25.1\n")
        [pin] = self.pins("go")
        self.assertEqual(pin["version"], "1.24.5", "~/.tool-versions の版がインストールされていなければ、指定する")

    def test_multiple_tools(self):
        """pnpm の shim に pnpm と nodejs の行があるとき、~/.tool-versions の版がそのツールの行に無いツールごとに指定する。"""
        for tool, version in (("pnpm", "10.0.0"), ("pnpm", "9.1.0"), ("nodejs", "22.1.0"), ("nodejs", "20.11.0")):
            self.install(tool, version)
        self.shim("pnpm", ("pnpm", "10.0.0"), ("pnpm", "9.1.0"), ("nodejs", "22.1.0"))
        self.home_versions("nodejs 22.1.0\n")
        self.assertEqual([(pin["tool"], pin["version"]) for pin in self.pins("pnpm")], [("pnpm", "10.0.0")])
        self.home_versions("nodejs 20.11.0\n")
        self.assertEqual([(pin["tool"], pin["version"]) for pin in self.pins("pnpm")],
                         [("pnpm", "10.0.0"), ("nodejs", "22.1.0")],
                         "shim の行に無い版 (そのコマンドを提供しない版) は選ばない")

    def test_home_version_not_in_shim(self):
        """yarn の shim に nodejs 22 の行だけがあり、~/.tool-versions は nodejs 24 のとき、nodejs 22 を指定する。"""
        self.install("nodejs", "22.1.0")
        self.install("nodejs", "24.0.0")
        self.shim("yarn", ("nodejs", "22.1.0"))
        self.home_versions("nodejs 24.0.0\n")
        [pin] = self.pins("yarn")
        self.assertEqual((pin["tool"], pin["version"], pin["env"]), ("nodejs", "22.1.0", "ASDF_NODEJS_VERSION"))
        self.assertIn("インストールされていないか、このコマンドを提供しない", pin["reason"])
        self.home_versions("nodejs 24.0.0 22.1.0\n")
        self.assertEqual(self.pins("yarn"), [], "~/.tool-versions の 1 行の版のどれかが shim の行にあれば、指定しない")

    def test_not_a_shim(self):
        bin_dir = self.make_dir("bin")
        path = write(os.path.join(bin_dir, "go"))
        os.chmod(path, 0o755)
        self.assertEqual(asdf.pins("go", self.installs(), home=self.user_home, removed=set(), path_env=bin_dir), [])
        self.assertEqual(self.pins("missing"), [])

    def test_env_name(self):
        self.assertEqual(asdf.env_name("cloud-sql-proxy"), "ASDF_CLOUD_SQL_PROXY_VERSION")


class AsdfListCase(ListsCase):
    """調べるディレクトリ ~/.asdf と、プロジェクトのディレクトリ ~/workspace の設定で始める。~/.asdf/installs の版は次のとおり。

    golang 1.24.5 (~/workspace/app/.tool-versions が参照する。モジュールのキャッシュと go の実行ファイルがある)・golang 1.25.4
    (参照されていない。bin に gopls がある)・nodejs 22.1.0 (参照されていない。グローバルなパッケージ typescript がある)・
    cloud-sql-proxy (版が無い)
    """

    VERSIONS = (("golang", "1.24.5", 3000), ("golang", "1.25.4", 2000), ("nodejs", "22.1.0", 1000))
    MODCACHE_KIB = 1500

    def setUp(self):
        super().setUp()
        saved = os.environ.pop(asdf.DATA_DIR_ENV, None)
        if saved is not None:
            self.addCleanup(os.environ.__setitem__, asdf.DATA_DIR_ENV, saved)
        self.data_dir = self.make_dir("user-home", ".asdf")
        self.installs = self.make_dir("user-home", ".asdf", "installs")
        self.workspace = self.make_dir("user-home", "workspace")
        self.versions = {}
        for tool, version, _ in self.VERSIONS:
            self.versions[(tool, version)] = self.make_dir("user-home", ".asdf", "installs", tool, version)
        self.make_dir("user-home", ".asdf", "installs", "cloud-sql-proxy")
        go_1245 = self.versions[("golang", "1.24.5")]
        self.mod = self.make_dir(os.path.relpath(go_1245, self.root), "packages", "pkg", "mod")
        go = write(os.path.join(go_1245, "go", "bin", "go"))
        os.chmod(go, 0o755)
        write(os.path.join(self.versions[("golang", "1.25.4")], "bin", "gopls"))
        os.makedirs(os.path.join(self.versions[("nodejs", "22.1.0")], "lib", "node_modules", "typescript"))
        self.reference = write(os.path.join(self.workspace, "app", ".tool-versions"), "golang 1.24.5\n")
        self.write_asdf_config(["~/.asdf"])

    def write_asdf_config(self, scan_dirs, project_dirs=("~/workspace",)):
        self.write_home("config.json", {"version": 1, "scan_dirs": scan_dirs, "project_dirs": list(project_dirs),
                                        "timeout_seconds": 30})

    def du_installs(self, versions=None, stderr="", exit_code=0, root=None, depth=2):
        """installs (depth が 1 なら、ツールのディレクトリ root) を調べた du の応答の指定。"""
        root = root or self.installs
        versions = self.VERSIONS if versions is None else versions
        lines, totals = [], {}
        for tool, version, kib in versions:
            lines.append(f"{kib}\t{root}/{tool}/{version}" if depth == 2 else f"{kib}\t{root}/{version}")
            totals[tool] = totals.get(tool, 0) + kib
        if depth == 2:
            lines += [f"{kib}\t{root}/{tool}" for tool, kib in totals.items()] + [f"0\t{root}/cloud-sql-proxy"]
        lines.append(f"{sum(totals.values())}\t{root}")
        return {"args": ["-k", "-d", str(depth), root], "stdout": "\n".join(lines) + "\n", "stderr": stderr,
                "exit": exit_code}

    def du_mod(self, exit_code=0):
        return {"args": ["-k", "-d", "1", self.mod], "stdout": f"{self.MODCACHE_KIB}\t{self.mod}/cache\n"
                                                                f"{self.MODCACHE_KIB}\t{self.mod}\n", "exit": exit_code}

    def asdf_list(self, *extra_responses, first=None):
        """最初の一覧 (A1 が ~/.asdf/installs) を作り、A1 を指定して asdf の一覧を作る。返り値は (ID, scan の出力)。"""
        self.du_responses([first or self.du(self.data_dir, [("installs", 6000)]), self.du_installs(), self.du_mod(),
                           *extra_responses])
        run = self.start()
        self.scan_ok(run)
        return run, self.scan_ok(run, "--item", "A1")

    def rows_by_path(self, payload):
        return {row[1]: row for row in table_rows(payload["table"])}


class AsdfListTest(AsdfListCase):
    """asdf の一覧 (計画の R25〜R27・KTD10・KTD17)。"""

    def test_list_from_installs(self):
        run, payload = self.asdf_list()
        self.assertEqual(payload["dedicated_list"], "asdf")
        self.assertEqual(payload["letter"], "B")
        self.assertEqual(payload["source"], {"kind": "asdf", "number": "A1", "path": self.installs,
                                             "display": "~/.asdf/installs"})
        self.assertEqual(payload["table"].splitlines()[0], lists.ASDF_TABLE_HEADER)
        rows = table_rows(payload["table"])
        self.assertEqual([row[1] for row in rows],
                         ["`~/.asdf/installs/golang/1.24.5`", "`~/.asdf/installs/golang/1.25.4`",
                          "`~/.asdf/installs/golang/1.24.5/packages/pkg/mod`", "`~/.asdf/installs/nodejs/22.1.0`"],
                         "版とキャッシュの項目を使用量の順に並べ、版の無いツールのディレクトリは項目にしない")
        by_path = self.rows_by_path(payload)
        referenced = by_path["`~/.asdf/installs/golang/1.24.5`"]
        self.assertEqual(referenced[3:], ["確認が要る", "参照している: `~/workspace/app/.tool-versions`", ""])
        self.assertEqual(by_path["`~/.asdf/installs/golang/1.25.4`"][3:],
                         ["消してよい", "どこからも参照されていない (探した範囲は一覧の注記)", "gopls"])
        self.assertEqual(by_path["`~/.asdf/installs/nodejs/22.1.0`"][5], "typescript")
        self.assertEqual(by_path["`~/.asdf/installs/golang/1.24.5/packages/pkg/mod`"][3:5],
                         ["消してよい", "golang 1.24.5 のモジュールのキャッシュ"])
        self.assertEqual([call["args"][:3] for call in self.du_calls()[1:]], [["-k", "-d", "2"], ["-k", "-d", "1"]])
        notes = "\n".join(payload["notes"])
        self.assertIn("参照を探した範囲: `~/.tool-versions` と、プロジェクトのディレクトリ (`~/workspace`)", notes)
        self.assertIn("`.nvmrc` などのほかのツールの版のファイルは読んでいない", notes)
        self.assertIn("Go の版の使用量は、その版のモジュールのキャッシュ (B3) を含む", notes)
        self.assertIn(lists.ASDF_ENV_NOTE, notes)
        self.assertIn(lists.DU_NOTE, notes)
        items = {item["path"]: item for item in payload["items"]}
        version = items[self.versions[("golang", "1.24.5")]]
        self.assertEqual(version["asdf"], {"kind": "version", "tool": "golang", "version": "1.24.5",
                                           "references": ["~/workspace/app/.tool-versions"], "packages": []})
        self.assertEqual(version["command_text"], "asdf uninstall golang 1.24.5")
        cache = items[self.mod]
        self.assertEqual(cache["asdf"]["kind"], "modcache")
        go = os.path.join(self.versions[("golang", "1.24.5")], "go", "bin", "go")
        self.assertEqual(cache["command"], {"type": "tool", "args": [go, "clean", "-modcache"],
                                            "env": {"GOPATH": os.path.dirname(os.path.dirname(self.mod)),
                                                    "GOMODCACHE": self.mod}})
        with open(self.list_file(run, "B"), encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(lists.list_errors(data, "B"), [])
        self.assertEqual(data["asdf"]["search"]["project_dirs"], ["~/workspace"])

    def test_list_from_tool_directory(self):
        """調べるディレクトリが installs そのものでも、ツールのディレクトリを指定すると、そのツールの asdf の一覧になる。"""
        self.write_asdf_config(["~/.asdf/installs"])
        golang = os.path.join(self.installs, "golang")
        self.du_responses([self.du(self.installs, [("golang", 5000), ("nodejs", 1000), ("cloud-sql-proxy", 0)]),
                           self.du_installs(self.VERSIONS[:2], root=golang, depth=1), self.du_mod()])
        run = self.start()
        first = self.scan_ok(run)
        self.assertEqual(first["items"][0]["judgment"], "keep")
        self.assertIn("golang の版の asdf の一覧になる", first["items"][0]["reason"])
        payload = self.scan_ok(run, "--item", "A1")
        self.assertEqual(payload["dedicated_list"], "asdf")
        self.assertEqual(len(payload["items"]), 3)
        self.assertEqual(self.du_calls()[1]["args"], ["-k", "-d", "1", golang])

    def test_references_are_stored_in_the_list(self):
        """一覧を作った後に .tool-versions を変えても、list show の判定は変わらない。「残す」の記録は判定を変える。"""
        run, _ = self.asdf_list()
        write(os.path.join(self.workspace, "other", ".tool-versions"), "golang 1.25.4\n")
        code, shown, stderr = self.cli("list", "show", "--run", run, "B")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.rows_by_path(shown)["`~/.asdf/installs/golang/1.25.4`"][3], "消してよい")
        code, payload, stderr = self.cli("records", "add", "--input-file", self.write_input({"judgment": "keep"}),
                                         "--run", run, "--item", "B2")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(payload["record"]["target"], {"kind": "asdf-version", "tool": "golang", "version": "1.25.4"})
        self.assertEqual(payload["display"], "golang 1.25.4")
        code, shown, stderr = self.cli("list", "show", "--run", run, "B")
        row = self.rows_by_path(shown)["`~/.asdf/installs/golang/1.25.4`"]
        self.assertEqual(row[3], f"残す (利用者が {TODAY} に記録)")
        self.assertEqual(row[4], f"利用者が {TODAY} に golang 1.25.4 を「残す」と記録した")

    def test_records_add_modcache_is_a_directory(self):
        run, _ = self.asdf_list()
        code, payload, stderr = self.cli("records", "add", "--input-file", self.write_input({"judgment": "keep"}),
                                         "--run", run, "--item", "B3")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(payload["record"]["target"], {"kind": "directory", "path": self.mod})

    def test_selection(self):
        """版とそのキャッシュの両方は選べない (親と子)。installs を含む親は選べない。asdf の一覧の項目に Claude の判定は記録しない。"""
        run, _ = self.asdf_list()
        code, payload, stderr = self.cli("select", "add", "--run", run, "B1", "B3")
        self.assertEqual(code, 0, stderr)
        self.assertEqual([item["number"] for item in payload["added"]], ["B1"])
        self.assertIn("親のディレクトリの B1", payload["rejected"][0]["reasons"][0])
        code, payload, stderr = self.cli("select", "add", "--run", run, "A1")
        self.assertIn("判定が「残す」", payload["rejected"][0]["reasons"][0])
        code, payload, stderr = self.cli("select", "show", "--run", run)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(payload["items"][0]["judgment"], "review")
        self.assertEqual(payload["items"][0]["asdf"]["tool"], "golang")
        code, payload, stderr = self.cli("judge", "set", "--run", run, "B2", "--input-file",
                                         self.write_input({"judgment": "keep", "reason": "x", "impact": "y",
                                                           "basis": ["z"], "command": None}))
        self.assertEqual(code, 3, stderr)
        self.assertIn("asdf の一覧の項目", payload["errors"][0])

    def test_incomplete_search(self):
        """参照の探索を完了しなかったとき (無いプロジェクトのディレクトリ)、どの版も「確認が要る」にし、キャッシュの項目を作る。"""
        self.write_asdf_config(["~/.asdf"], project_dirs=["~/workspace", "~/missing"])
        _, payload = self.asdf_list()
        judgments = {row[1]: row[3] for row in table_rows(payload["table"])}
        self.assertEqual(judgments["`~/.asdf/installs/golang/1.25.4`"], "確認が要る")
        self.assertIn("`~/.asdf/installs/golang/1.24.5/packages/pkg/mod`", judgments)
        notes = "\n".join(payload["notes"])
        self.assertIn("プロジェクトのディレクトリ ~/missing が無い", notes)
        self.assertIn("どの版も「消してよい」にせず「確認が要る」にした", notes)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root はどのディレクトリも読めるため")
    def test_unreadable_search_paths(self):
        locked = self.make_dir("user-home", "workspace", "locked")
        os.chmod(locked, 0)
        try:
            run, payload = self.asdf_list()
        finally:
            os.chmod(locked, stat.S_IRWXU)  # 一時ディレクトリを消せるように、tearDown の前に戻す
        self.assertIn("読めなかったディレクトリかファイルが 1 個ある", "\n".join(payload["notes"]))
        code, shown, stderr = self.cli("list", "show", "--run", run, "B", "--unreadable")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(shown["unreadable"]["search"], ["~/workspace/locked"])

    def test_modcache_du_failure(self):
        """キャッシュの du が失敗したら、その項目を作らずに注記に理由を示す。"""
        self.du_responses([self.du(self.data_dir, [("installs", 6000)]), self.du_installs(),
                           {"args": ["-k", "-d", "1", self.mod], "stdout": "", "stderr": "du: broken\n", "exit": 2}])
        run = self.start()
        self.scan_ok(run)
        payload = self.scan_ok(run, "--item", "A1")
        self.assertEqual(len(payload["items"]), 3)
        self.assertIn("`~/.asdf/installs/golang/1.24.5/packages/pkg/mod` (Go のモジュールのキャッシュ) は、項目にしていない",
                      "\n".join(payload["notes"]))

    def test_installs_du_failure(self):
        """installs の du が結果を出せなければ、asdf の一覧を作らない (計画の R4)。"""
        self.du_responses([self.du(self.data_dir, [("installs", 6000)]), self.du_installs(stderr="du: broken\n", exit_code=2)])
        run = self.start()
        self.scan_ok(run)
        code, payload, stderr = self.cli("scan", "--run", run, "--item", "A1")
        self.assertEqual(code, 3, stderr)
        self.assertIn("asdf の版を調べられなかったので、一覧を作らない", payload["errors"][0])
        self.assertFalse(os.path.exists(self.list_file(run, "B")))

    def test_data_dir_environment_variable(self):
        """環境変数 ASDF_DATA_DIR の場所の installs を指定すると、asdf の一覧になる。"""
        other = self.make_dir("asdf-data")
        shutil.move(self.installs, os.path.join(other, "installs"))
        self.installs = os.path.join(other, "installs")
        self.versions = {key: os.path.join(self.installs, *key) for key in self.versions}
        self.mod = os.path.join(self.versions[("golang", "1.24.5")], "packages", "pkg", "mod")
        os.environ[asdf.DATA_DIR_ENV] = other
        self.addCleanup(os.environ.pop, asdf.DATA_DIR_ENV, None)
        self.write_asdf_config([other])
        _, payload = self.asdf_list(first=self.du(other, [("installs", 6000)]))
        self.assertEqual(payload["dedicated_list"], "asdf")
        self.assertEqual(len(payload["items"]), 4)

    def test_references_are_shortened(self):
        for index in range(4):
            write(os.path.join(self.workspace, f"p{index}", ".tool-versions"), "golang 1.24.5\n")
        _, payload = self.asdf_list()
        reason = self.rows_by_path(payload)["`~/.asdf/installs/golang/1.24.5`"][4]
        self.assertTrue(reason.endswith(" ほか 2 件"), reason)
        item = next(item for item in payload["items"] if item["path"] == self.versions[("golang", "1.24.5")])
        self.assertEqual(len(item["asdf"]["references"]), 5, "すべてのパスを出力の JSON に含める")

    def test_ignored_environment_variable_note(self):
        os.environ["ASDF_CONFIG_FILE"] = "/tmp/asdfrc"
        self.addCleanup(os.environ.pop, "ASDF_CONFIG_FILE", None)
        _, payload = self.asdf_list()
        self.assertIn("環境変数 ASDF_CONFIG_FILE が設定されているが、読んでいない", "\n".join(payload["notes"]))

    def test_items_inside_a_version_are_kept(self):
        """asdf の一覧の版を指定すると、その下の階層の一覧になり、どの項目も「残す」になる。"""
        golang = self.versions[("golang", "1.25.4")]
        run, _ = self.asdf_list(self.du(golang, [("bin", 10), ("go", 1990)]))
        payload = self.scan_ok(run, "--item", "B2")
        self.assertIsNone(payload["dedicated_list"])
        self.assertEqual({item["judgment"] for item in payload["items"]}, {"keep"})
        self.assertIn("asdf がインストールした版の中の項目", payload["items"][0]["reason"])

    def test_hyphen_version_is_kept(self):
        version_dir = self.make_dir("user-home", ".asdf", "installs", "nodejs", "-1")
        self.du_responses([self.du(self.data_dir, [("installs", 6000)]),
                           self.du_installs(self.VERSIONS + (("nodejs", "-1", 10),)), self.du_mod()])
        run = self.start()
        self.scan_ok(run)
        payload = self.scan_ok(run, "--item", "A1")
        item = next(item for item in payload["items"] if item["path"] == version_dir)
        self.assertEqual(item["judgment"], "keep")
        self.assertIn("- で始まり", item["reason"])


class AsdfProtectionTest(AsdfListCase):
    """プラグインを実行している Python の asdf の版は「残す」で、選べない (計画の R14)。サブプロセスでは Python の実行ファイルを
    変えられないので、モジュール lists の関数を直接呼ぶ。"""

    VERSIONS = AsdfListCase.VERSIONS + (("python", "3.13.3", 500),)

    def test_running_python_version(self):
        python = write(os.path.join(self.versions[("python", "3.13.3")], "bin", "python3"))
        self.du_responses([self.du(self.data_dir, [("installs", 6000)]), self.du_installs(), self.du_mod()])
        with mock.patch.object(judge.sys, "executable", python):
            run = lists.run_start()["run"]
            self.assertEqual(lists.scan(run)["status"], "ok")
            payload = lists.scan(run, "A1")
            item = next(item for item in payload["items"] if item["asdf"] and item["asdf"]["tool"] == "python")
            self.assertEqual(item["judgment"], "keep")
            self.assertIn("保護の一覧にある", item["reason"])
            selected = lists.select_add(run, [item["number"]])
            self.assertIn("保護の一覧にある", selected["rejected"][0]["reasons"][0])


class AsdfScriptCase(AsdfListCase, ScriptCase):
    """asdf の一覧の項目を削除のシェルスクリプトに入れる (計画の R26・R27・R39・R43)。

    調べるディレクトリは ~/.asdf と ~/Library/Caches。最初の一覧は A1 が ~/.asdf/installs、A2 が ~/Library/Caches/go-build (判定表の
    go clean -cache)。asdf の一覧 B は、B1 golang 1.24.5 (確認が要る)・B2 golang 1.25.4・B3 golang 1.24.5 のモジュールのキャッシュ・
    B4 nodejs 22.1.0。偽の asdf (ファイル tests/fakebin/asdf) は版のディレクトリを消し、Go の版の go は偽のツールのコマンドにする。
    """

    def setUp(self):
        super().setUp()
        os.symlink(os.path.join(FAKEBIN, "asdf"), os.path.join(self.bin, "asdf"))
        self.asdf_log = os.path.join(self.root, "asdf.log")
        go = os.path.join(self.versions[("golang", "1.24.5")], "go", "bin", "go")
        os.remove(go)
        os.symlink(os.path.join(FAKEBIN, "tool"), go)
        self.write_asdf_config(["~/.asdf", "~/Library/Caches"])
        self.shims = self.make_dir("user-home", ".asdf", "shims")
        self.cli_env = {**os.environ, "PATH": f"{self.shims}:{os.environ['PATH']}"}

    def shim(self, command, *lines):
        path = write(os.path.join(self.shims, command),
                     "#!/usr/bin/env bash\n" + "".join(f"# asdf-plugin: {tool} {version}\n" for tool, version in lines))
        os.chmod(path, 0o755)

    def prepare_asdf(self, *numbers):
        """最初の一覧と asdf の一覧を作り、numbers の項目を選ぶ。返り値はトリアージの ID。"""
        self.du_responses([self.du(self.data_dir, [("installs", 6000)]), self.du(self.caches, [("go-build", 4000)]),
                           self.du_installs(), self.du_mod()])
        run = self.start()
        self.scan_ok(run)
        self.scan_ok(run, "--item", "A1")
        self.select(run, *numbers)
        return run

    def create_asdf(self, run):
        code, payload, stderr = self.cli("script", "create", "--run", run, env=self.cli_env)
        self.assertEqual(code, 0, f"{stderr}\n{json.dumps(payload, ensure_ascii=False, indent=1)}")
        return payload

    def script_env(self, **extra):
        return super().script_env(FAKE_ASDF_LOG=self.asdf_log, **extra)

    def asdf_calls(self):
        if not os.path.exists(self.asdf_log):
            return []
        with open(self.asdf_log, encoding="utf-8") as f:
            return [line.rstrip("\n").split("\t") for line in f]


class AsdfScriptTest(AsdfScriptCase):

    def test_uninstall_modcache_and_pin(self):
        """asdf uninstall は rm より後に並び、Go のモジュールのキャッシュは版の go を絶対パスで呼ぶ。shim を経由するツールの
        コマンドには、残る最も新しい版を指定する (shim に残ったインストールされていない版の行は使わない)。"""
        self.shim("go", ("golang", "1.25.1"), ("golang", "1.24.5"), ("golang", "1.25.4"))
        run = self.prepare_asdf("A2", "B2", "B3")
        payload = self.create_asdf(run)
        self.assertEqual([(item["number"], item["kind"]) for item in payload["items"]],
                         [("A2", "tool"), ("B3", "tool"), ("B2", "asdf")])
        go_build, cache, version = payload["items"]
        self.assertEqual(go_build["command_text"],
                         f"/usr/bin/env GOCACHE={self.caches}/go-build ASDF_GOLANG_VERSION=1.24.5 go clean -cache")
        self.assertEqual(go_build["asdf_pins"], [{"tool": "golang", "version": "1.24.5", "env": "ASDF_GOLANG_VERSION",
                                                  "reason": "~/.tool-versions に golang が無いため"}])
        go = os.path.join(self.versions[("golang", "1.24.5")], "go", "bin", "go")
        packages = os.path.dirname(os.path.dirname(self.mod))
        self.assertEqual(cache["command_text"], f"/usr/bin/env GOPATH={packages} GOMODCACHE={self.mod} {go} clean -modcache")
        self.assertEqual(cache["asdf_pins"], [])
        self.assertEqual(version["command_text"], "asdf uninstall golang 1.25.4")
        self.assertEqual(payload["recorded"], [], "asdf の一覧の項目は記録しない (計画の R21)")
        self.assertFalse(os.path.exists(os.path.join(self.home, "records.json")))
        text = self.script_text(run)
        self.assertLess(text.index(". ツールのコマンド ---"), text.index(". asdf uninstall ---"))
        self.assertIn("#     asdf の版の指定: golang 1.24.5 (~/.tool-versions に golang が無いため)", text)
        self.assertIn("#     消えるグローバルなパッケージ: gopls", text)
        self.assertIn(f"item B2 {self.versions[('golang', '1.25.4')]} '' 0 \\\n  asdf uninstall golang 1.25.4", text)
        with open(self.run_file(run, script.BEFORE), encoding="utf-8") as f:
            before = json.load(f)
        self.assertEqual(script.before_errors(before), [])
        self.assertEqual([item["kind"] for item in before["items"]], ["tool", "tool", "asdf"])

        code, output = self.run_terminal(run, "3")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.asdf_calls(), [["uninstall", "golang", "1.25.4"]])
        self.assertFalse(os.path.exists(self.versions[("golang", "1.25.4")]))
        calls = self.tool_calls()
        self.assertEqual([(call["name"], call["args"]) for call in calls],
                         [("go", ["clean", "-cache"]), ("go", ["clean", "-modcache"])])
        self.assertEqual(calls[1]["env"]["GOMODCACHE"], self.mod)

        # 比較 (計画の R46)。asdf uninstall で消えた版は「無い」になり、消した量に入る
        self.du_responses([self.du(os.path.join(self.caches, "go-build"), []), self.du_mod()])
        code, compared, stderr = self.cli("compare", "--run", run)
        self.assertEqual(code, 0, stderr)
        rows = {row[1]: row for row in table_rows(compared["table"])}
        self.assertEqual(rows["B2"][4:], ["無い", "成功"])
        # 偽の du は、go-build を 0、キャッシュを作った時と同じ使用量と答えるので、消した量は B2 と A2 の使用量の合計
        self.assertEqual(compared["summary"]["deleted"], (2000 + 4000) * 1024)

    def test_no_remaining_version_pins_a_removed_one(self):
        """残る版が無いときは、asdf uninstall する版のうち最も新しい版を指定し、ツールのコマンドを先に実行する。"""
        self.shim("go", ("golang", "1.25.4"))
        run = self.prepare_asdf("A2", "B2")
        payload = self.create_asdf(run)
        [pin] = payload["items"][0]["asdf_pins"]
        self.assertEqual(pin["version"], "1.25.4")
        self.assertIn("残る版が無いので、asdf uninstall する版を指定する", pin["reason"])
        self.assertEqual([item["kind"] for item in payload["items"]], ["tool", "asdf"])

    def test_home_tool_versions_needs_no_pin(self):
        self.shim("go", ("golang", "1.24.5"))
        write(os.path.join(self.user_home, ".tool-versions"), "golang 1.24.5\n")
        run = self.prepare_asdf("A2")
        self.assertEqual(self.create_asdf(run)["items"][0]["asdf_pins"], [])

    def test_missing_version_directory_is_skipped(self):
        """もう一度実行するとき、版のディレクトリが無ければ、asdf uninstall を実行せずに skipped を書く (計画の R39・R41)。"""
        run = self.prepare_asdf("B2", "B4")
        self.create_asdf(run)
        code, output = self.run_terminal(run, "2", FAKE_ASDF_EXIT="1")
        self.assertEqual(code, 1, output)
        shutil.rmtree(self.versions[("golang", "1.25.4")])
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 0, output)
        last = [row for row in self.results(run) if row[0] == "item"][-2:]
        self.assertEqual([(row[1], row[2]) for row in last], [("B2", "skipped"), ("B4", "ok")])
        self.assertEqual(last[0][5], "前の実行の後に無くなった")
        self.assertEqual(self.asdf_calls()[-1], ["uninstall", "nodejs", "22.1.0"])

    def test_recheck_of_asdf_uninstall(self):
        """asdf uninstall の再確認は、シンボリックリンクではないディレクトリであることだけ。入れ直した版 (inode 番号が違う) も
        消す (計画の R39)。"""
        run = self.prepare_asdf("B2", "B4")
        self.create_asdf(run)
        golang = self.versions[("golang", "1.25.4")]
        shutil.rmtree(golang)
        os.makedirs(golang)
        nodejs = self.versions[("nodejs", "22.1.0")]
        shutil.rmtree(nodejs)
        os.symlink(golang, nodejs)
        completed = self.dry_run(run)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("再確認に合った項目: 1・合わなかった項目: 1", completed.stdout)
        self.assertIn("B4", completed.stdout.split("再確認に合わなかった項目", 1)[1])
        self.assertIn("シンボリックリンク", completed.stdout)


if __name__ == "__main__":
    unittest.main()
