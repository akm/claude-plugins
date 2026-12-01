#!/usr/bin/env python3
"""asdf の版の参照と判定 (ファイル `disk-usage-triage/scripts/disk_usage_triage/asdf.py`) のテスト (計画
docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の U10)。

一時ディレクトリに、asdf のデータの場所 (版のディレクトリ・Go の版の bin・shim・プラグイン) とプロジェクトのディレクトリを作る。
偽のプラグインのスクリプトは、ディレクトリ `disk-usage-triage/tests/fixtures/asdf/plugins` からコピーする。

  python3 -m unittest discover -s disk-usage-triage/tests
"""

import os
import shutil
import stat
import unittest

from test_judge import FakeClock
from triage_case import HERE, TriageCase

from disk_usage_triage import asdf  # noqa: E402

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

    def test_symlinked_directories_are_not_followed(self):
        target = self.make_dir("elsewhere")
        write(os.path.join(target, ".tool-versions"), "nodejs 9.9.9\n")
        os.symlink(target, os.path.join(self.workspace, "link"))
        self.assertEqual(self.search()["references"], {})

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
        self.assertEqual(result["command"], {"type": "tool", "args": [go, "clean", "-modcache"], "env": {"GOMODCACHE": path}})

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


if __name__ == "__main__":
    unittest.main()
