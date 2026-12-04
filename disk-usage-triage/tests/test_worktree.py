#!/usr/bin/env python3
"""git の worktree の判別と判定 (ファイル `disk-usage-triage/scripts/disk_usage_triage/worktree.py`) のテスト (計画
docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の U12)。

git のリポジトリと worktree は、実際の git で一時ディレクトリに作る (計画の U12 の Approach の 2)。git を実行するときは、環境変数
GIT_DIR などを消す。git の hook の中からテストが実行されたときに、別のリポジトリを操作しないため (ファイル
`issue-practice/tests/test_draft.py` にならう)。相対パスの worktree (`git worktree add --relative-paths`) は git 2.48 以降が要る。

  python3 -m unittest discover -s disk-usage-triage/tests
"""

import os
import shlex
import shutil
import subprocess
import unittest

from test_lists import REVIEW_INPUT, ListsCase, table_rows, user_record
from test_script import ScriptCase
from triage_case import TriageCase

from disk_usage_triage import commands, judge, worktree  # noqa: E402

GIT_KEYS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR", "GIT_PREFIX")
IDENTITY = ("-c", "user.name=disk-usage-triage-test", "-c", "user.email=test@example.com")
TIMEOUT = 30  # submodule を含むかを確認する git の時間の上限の秒数


def git(*args, cwd=None):
    """git を実行する。環境変数 GIT_DIR などは消す。"""
    env = {k: v for k, v in os.environ.items() if k not in GIT_KEYS}
    completed = subprocess.run(["git", *IDENTITY, *args], cwd=cwd, env=env, capture_output=True, text=True)
    if completed.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} が失敗した: {completed.stderr}")
    return completed.stdout


def run_argv(argv):
    """引数の配列 argv のコマンドを実行する。環境変数 GIT_DIR などは消す。返り値は subprocess.CompletedProcess。"""
    env = {k: v for k, v in os.environ.items() if k not in GIT_KEYS}
    return subprocess.run(argv, env=env, capture_output=True, text=True)


def display(path):
    """テストで使う、パスを示す文字列にする関数。"""
    return f"<{path}>"


def code(text):
    """テストで使う、コードの形にする関数。"""
    return f"`{text}`"


class GitCase(TriageCase):
    """一時ディレクトリの下のディレクトリ work に、git のリポジトリと worktree を作る。"""

    def setUp(self):
        super().setUp()
        self.work = self.make_dir("user-home", "work")

    def repository(self, name="main"):
        """コミットが 1 つあるリポジトリを作り、その絶対パスを返す。"""
        path = os.path.join(self.work, name)
        git("-c", "init.defaultBranch=main", "init", "--quiet", path)
        git("commit", "--quiet", "--allow-empty", "-m", "最初のコミット", cwd=path)
        return path

    def add_worktree(self, repo, name, *options, branch=None):
        """repo の worktree をディレクトリ work の下に作り、その絶対パスを返す。branch を省くと、ブランチ name を作る。"""
        path = os.path.join(self.work, name)
        branch_args = ["--detach"] if branch is False else ["-b", branch or name]
        git("-C", repo, "worktree", "add", "--quiet", *options, *branch_args, path)
        return path


class InspectTest(GitCase):
    """関数 worktree.inspect (計画の KTD12)。"""

    def test_worktree_add(self):
        """git worktree add で作ったディレクトリは git の worktree で、メインのリポジトリとブランチを読む。"""
        main = self.repository()
        path = self.add_worktree(main, "wt", branch="feature")
        found = worktree.inspect(path, TIMEOUT)
        self.assertEqual(found, {"path": path, "repo": main, "branch": "feature", "detached": False, "locked": False,
                                 "submodules": False})

    def test_bare_repository(self):
        """bare リポジトリ (git clone --bare で作ったもの) の worktree は、メインのリポジトリを bare リポジトリにする。"""
        main = self.repository()
        bare = os.path.join(self.work, "bare.git")
        git("clone", "--quiet", "--bare", main, bare)
        path = self.add_worktree(bare, "wt-bare")
        self.assertEqual(worktree.inspect(path, TIMEOUT)["repo"], bare)

    def test_relative_paths(self):
        """git worktree add --relative-paths で作った worktree (.git と管理のファイル gitdir に相対パスが書かれる) も判別する
        (計画の Open Questions。git 2.48 以降)。"""
        main = self.repository()
        path = self.add_worktree(main, "wt-rel", "--relative-paths")
        with open(os.path.join(path, ".git"), encoding="utf-8") as f:
            self.assertFalse(f.read().removeprefix("gitdir: ").startswith("/"), "テストの前提: 相対パスが書かれる")
        self.assertEqual(worktree.inspect(path, TIMEOUT),
                         {"path": path, "repo": main, "branch": "wt-rel", "detached": False, "locked": False,
                          "submodules": False})

    def test_detached_and_locked(self):
        """ブランチが無い (detached HEAD) worktree はブランチを None に、detached を真にし、git worktree lock で固定した
        worktree は locked を真にする。"""
        main = self.repository()
        path = self.add_worktree(main, "wt-detached", branch=False)
        git("-C", main, "worktree", "lock", path)
        found = worktree.inspect(path, TIMEOUT)
        self.assertIsNone(found["branch"])
        self.assertTrue(found["detached"])
        self.assertTrue(found["locked"])

    def test_reftable(self):
        """参照の保存形式が reftable のリポジトリの worktree は、ブランチがあっても detached HEAD でも、ブランチを None に、
        detached を偽にする (ブランチを読めない)。"""
        main = os.path.join(self.work, "main")
        git("-c", "init.defaultBranch=main", "init", "--quiet", "--ref-format=reftable", main)
        git("commit", "--quiet", "--allow-empty", "-m", "最初のコミット", cwd=main)
        for name, branch in (("wt-branch", "feature"), ("wt-detached", False)):
            path = self.add_worktree(main, name, branch=branch)
            found = worktree.inspect(path, TIMEOUT)
            self.assertIsNone(found["branch"], name)
            self.assertFalse(found["detached"], name)

    def test_submodules(self):
        """worktree で submodule を初期化すると (管理のディレクトリに modules ができる)、submodules を真にする。git は、変更が
        無くても、その worktree を git worktree remove で消さない。"""
        sub = self.repository("sub")
        main = self.repository()
        git("-c", "protocol.file.allow=always", "-C", main, "submodule", "add", "--quiet", sub, "sub")
        git("-C", main, "commit", "--quiet", "-m", "submodule を足す")
        path = self.add_worktree(main, "wt")
        self.assertFalse(worktree.inspect(path, TIMEOUT)["submodules"], "初期化する前は modules が無い")
        git("-c", "protocol.file.allow=always", "-C", path, "submodule", "update", "--init", "--quiet")
        self.assertTrue(worktree.inspect(path, TIMEOUT)["submodules"])
        self.assertEqual(git("-C", path, "status", "--porcelain"), "", "テストの前提: 変更が無い")
        completed = run_argv(commands.argv(worktree.judge(path, display, code, TIMEOUT)["command"]))
        self.assertNotEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue(os.path.isdir(path))

    def test_cloned_submodule(self):
        """submodule のパス (インデックスの gitlink) に git clone で中身を入れた worktree は (管理のディレクトリに modules が
        無い)、submodules を真にする。git は、変更が無くても、その worktree を git worktree remove で消さない。"""
        sub = self.repository("sub")
        main = self.repository()
        git("-c", "protocol.file.allow=always", "-C", main, "submodule", "add", "--quiet", sub, "sub")
        git("-C", main, "commit", "--quiet", "-m", "submodule を足す")
        path = self.add_worktree(main, "wt")
        self.assertFalse(worktree.inspect(path, TIMEOUT)["submodules"], "中身を入れる前は gitlink のパスに .git が無い")
        git("clone", "--quiet", sub, os.path.join(path, "sub"))
        found = worktree.inspect(path, TIMEOUT)
        self.assertTrue(found["submodules"])
        self.assertEqual(git("-C", path, "status", "--porcelain"), "", "テストの前提: 変更が無い")
        completed = run_argv(commands.argv(worktree.judge(path, display, code, TIMEOUT)["command"]))
        self.assertNotEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue(os.path.isdir(path))

    def test_submodules_unknown(self):
        """git ls-files が失敗したら (インデックスが壊れているなど)、submodules を None にする。"""
        main = self.repository()
        path = self.add_worktree(main, "wt")
        admin = git("-C", path, "rev-parse", "--absolute-git-dir").strip()
        with open(os.path.join(admin, "index"), "wb") as f:
            f.write(b"broken index")
        self.assertIsNone(worktree.inspect(path, TIMEOUT)["submodules"])

    def test_fsmonitor_command_is_not_run(self):
        """submodule を含むかを確認する git ls-files は、メインのリポジトリの設定 core.fsmonitor に書かれたコマンドを実行しない
        (計画の KTD12)。"""
        main = self.repository()
        path = self.add_worktree(main, "wt")
        marker = os.path.join(self.root, "fsmonitor-ran")
        git("-C", main, "config", "core.fsmonitor", f"touch {shlex.quote(marker)}; false")
        self.assertFalse(worktree.inspect(path, TIMEOUT)["submodules"])
        self.assertFalse(os.path.exists(marker))

    def test_not_worktrees(self):
        """メインのリポジトリそのものと、git の管理の外のディレクトリは、git の worktree でない。"""
        main = self.repository()
        plain = self.make_dir("user-home", "work", "plain")
        self.assertIsNone(worktree.inspect(main, TIMEOUT))
        self.assertIsNone(worktree.inspect(plain, TIMEOUT))
        self.assertIsNone(worktree.inspect(os.path.join(self.work, "missing"), TIMEOUT))

    def test_copied_worktree(self):
        """cp -r でコピーした worktree (管理のファイル gitdir が、項目の .git を指さない) は、git の worktree でない。"""
        main = self.repository()
        path = self.add_worktree(main, "wt")
        copied = os.path.join(self.work, "wt-copy")
        shutil.copytree(path, copied, symlinks=True)
        self.assertIsNotNone(worktree.inspect(path, TIMEOUT), "コピーの元は git の worktree のまま")
        self.assertIsNone(worktree.inspect(copied, TIMEOUT))

    def test_moved_worktree(self):
        """git worktree move を使わずに mv で移した worktree は、git の worktree でない。"""
        main = self.repository()
        path = self.add_worktree(main, "wt")
        moved = os.path.join(self.work, "wt-moved")
        os.rename(path, moved)
        self.assertIsNone(worktree.inspect(moved, TIMEOUT))

    def test_symlinked_git_file(self):
        """.git がシンボリックリンクのディレクトリは、git の worktree でない。"""
        main = self.repository()
        path = self.add_worktree(main, "wt")
        linked = self.make_dir("user-home", "work", "linked")
        os.symlink(os.path.join(path, ".git"), os.path.join(linked, ".git"))
        self.assertIsNone(worktree.inspect(linked, TIMEOUT))

    def test_missing_main_repository(self):
        """メインのリポジトリが無い worktree は、git の worktree でない。"""
        main = self.repository()
        path = self.add_worktree(main, "wt")
        shutil.rmtree(main)
        self.assertIsNone(worktree.inspect(path, TIMEOUT))

    def test_broken_git_file(self):
        """.git の中身が gitdir: で始まらないか、指すディレクトリにファイル commondir が無ければ、git の worktree でない。"""
        broken = self.make_dir("user-home", "work", "broken")
        git_file = os.path.join(broken, ".git")
        with open(git_file, "w", encoding="utf-8") as f:
            f.write("not a gitdir line\n")
        self.assertIsNone(worktree.inspect(broken, TIMEOUT))
        admin = self.make_dir("user-home", "work", "admin")
        with open(git_file, "w", encoding="utf-8") as f:
            f.write(f"gitdir: {admin}\n")
        self.assertIsNone(worktree.inspect(broken, TIMEOUT))


class JudgeTest(GitCase):
    """関数 worktree.judge (計画の R36)。"""

    def test_review_with_command(self):
        """git の worktree は「確認が要る」で、消すコマンドは git -C <メインのリポジトリ> worktree remove <パス>。"""
        main = self.repository()
        path = self.add_worktree(main, "wt", branch="feature")
        result = worktree.judge(path, display, code, TIMEOUT)
        self.assertEqual(result["judgment"], "review")
        self.assertEqual(result["command"], {"type": "git-worktree", "repo": main, "path": path})
        self.assertEqual(commands.argv(result["command"]),
                         ["git", "-c", "status.showUntrackedFiles=normal", "-c", "core.fsmonitor=false", "-c",
                          "core.hooksPath=/dev/null", "-C", main, "worktree", "remove", path],
                         "--force を付けない")
        self.assertEqual(result["process_names"], [])
        self.assertEqual(result["reason"], f"git の worktree (メインのリポジトリ {display(main)}・ブランチ `feature`)。"
                                           "git worktree remove で消し、git が無視するファイル (.env など) も確認されずに消える")
        self.assertEqual(result["impact"], "worktree のディレクトリと、メインのリポジトリの中の管理のファイルが消える。"
                                           "ブランチとコミットはメインのリポジトリに残る。コミットしていない変更か追跡していない"
                                           "ファイルがあるか、submodule を含むと、git が消さずに失敗する。git が無視するファイル"
                                           " (.env・node_modules など) は確認されずに消える")

    def test_reason_with_submodules(self):
        """submodule を初期化した worktree は、git が消さずに失敗することを理由に書く。"""
        sub = self.repository("sub")
        main = self.repository()
        git("-c", "protocol.file.allow=always", "-C", main, "submodule", "add", "--quiet", sub, "sub")
        git("-C", main, "commit", "--quiet", "-m", "submodule を足す")
        path = self.add_worktree(main, "wt")
        git("-c", "protocol.file.allow=always", "-C", path, "submodule", "update", "--init", "--quiet")
        reason = worktree.judge(path, display, code, TIMEOUT)["reason"]
        self.assertTrue(reason.endswith("。submodule を含むので、git が消さずに失敗する"), reason)

    def test_reason_with_submodules_unknown(self):
        """submodule を含むかを確認できなければ、そのことを理由に書く。"""
        main = self.repository()
        path = self.add_worktree(main, "wt")
        admin = git("-C", path, "rev-parse", "--absolute-git-dir").strip()
        with open(os.path.join(admin, "index"), "wb") as f:
            f.write(b"broken index")
        reason = worktree.judge(path, display, code, TIMEOUT)["reason"]
        self.assertTrue(reason.endswith("。git ls-files が失敗したので、submodule を含むか (含めば、git が消さずに失敗する) を"
                                        "確認できない"), reason)

    def test_reason_without_branch_and_locked(self):
        """detached HEAD なら「ブランチなし (detached HEAD)」と、ブランチにもタグにも無いコミットがたどれなくなることを
        書き、ロックされていれば、git が消さずに失敗することを書く。影響の文は、ブランチとコミットが残るとは書かない。"""
        main = self.repository()
        path = self.add_worktree(main, "wt", branch=False)
        git("-C", main, "worktree", "lock", path)
        result = worktree.judge(path, display, code, TIMEOUT)
        self.assertEqual(result["reason"], f"git の worktree (メインのリポジトリ {display(main)}・ブランチなし (detached HEAD))。"
                                           "git worktree remove で消し、git が無視するファイル (.env など) も確認されずに消える。"
                                           "ブランチにもタグにも無いコミットは、どこからもたどれなくなる。ロックされているので、"
                                           "git が消さずに失敗する")
        self.assertIn("ブランチにもタグにも無いコミット (detached HEAD で作ったもの) は、どこからもたどれなくなり、後で git gc "
                      "が消す。", result["impact"])
        self.assertNotIn("ブランチとコミットはメインのリポジトリに残る", result["impact"])

    def test_reason_with_reftable(self):
        """参照の保存形式が reftable のリポジトリの worktree は「ブランチを読めない」と、detached HEAD ならコミットがたどれ
        なくなることを書く。"""
        main = os.path.join(self.work, "main")
        git("-c", "init.defaultBranch=main", "init", "--quiet", "--ref-format=reftable", main)
        git("commit", "--quiet", "--allow-empty", "-m", "最初のコミット", cwd=main)
        path = self.add_worktree(main, "wt", branch="feature")
        result = worktree.judge(path, display, code, TIMEOUT)
        self.assertEqual(result["reason"], f"git の worktree (メインのリポジトリ {display(main)}・ブランチを読めない (参照の"
                                           "保存形式が reftable のリポジトリなど))。git worktree remove で消し、git が無視する"
                                           "ファイル (.env など) も確認されずに消える。detached HEAD なら、ブランチにもタグにも"
                                           "無いコミットは、どこからもたどれなくなる")
        self.assertIn("ブランチを読めないので、detached HEAD なら、ブランチにもタグにも無いコミットは、どこからもたどれなく"
                      "なり、後で git gc が消す。", result["impact"])
        self.assertNotIn("ブランチとコミットはメインのリポジトリに残る", result["impact"])

    def test_not_worktree(self):
        """git の worktree でなければ None (ほかのディレクトリと同じく判定する)。"""
        self.assertIsNone(worktree.judge(self.repository(), display, code, TIMEOUT))


class ListJudgeTest(ListsCase):
    """一覧の項目の判定で、git の worktree を使われているかどうかの判定として扱う (計画の R13・R36)。"""

    def setUp(self):
        super().setUp()
        self.work = self.make_dir("user-home", "work")
        self.write_config(["~/work"])
        self.main = os.path.join(self.work, "main")
        git("-c", "init.defaultBranch=main", "init", "--quiet", self.main)
        git("commit", "--quiet", "--allow-empty", "-m", "最初のコミット", cwd=self.main)
        self.wt = os.path.join(self.work, "wt")
        git("-C", self.main, "worktree", "add", "--quiet", "-b", "feature", self.wt)

    def first(self):
        self.du_responses([self.du(self.work, [("main", 300), ("wt", 200)])])
        run = self.start()
        return run, self.scan_ok(run)

    def test_worktree_item(self):
        """git の worktree の項目は「確認が要る」になり、理由と消すコマンドを示す。メインのリポジトリは判定なし。"""
        run, payload = self.first()
        items = {item["number"]: item for item in payload["items"]}
        self.assertEqual(items["A2"]["path"], self.wt)
        self.assertEqual(items["A2"]["judgment"], "review")
        self.assertIsNone(items["A1"]["judgment"])
        rows = table_rows(payload["table"])
        self.assertEqual(rows[1][3], "確認が要る")
        self.assertIn("git の worktree (メインのリポジトリ `~/work/main`・ブランチ `feature`)", rows[1][4])
        code_, shown, stderr = self.cli("list", "show", "--run", run, "A")
        self.assertEqual(code_, 0, stderr)
        self.assertEqual(shown["items"][1]["judgment"], "review", "一覧をもう一度示しても、同じく判定する")

    def test_keep_record_comes_first(self):
        """利用者の「残す」の記録は、git の worktree の判定より先に使い、ほかの記録は使わない (計画の R13)。"""
        self.write_records(user_record(self.wt, "keep"))
        run, payload = self.first()
        self.assertEqual(payload["items"][1]["judgment"], "keep")
        self.write_records(user_record(self.wt, "deletable"))
        code_, shown, stderr = self.cli("list", "show", "--run", run, "A")
        self.assertEqual(code_, 0, stderr)
        self.assertEqual(shown["items"][1]["judgment"], "review")

    def test_judge_set_is_refused(self):
        """git の worktree の項目は、使われているかどうかで判定が決まるので、Claude の判定 (judge set) を受け付けない。"""
        run, _ = self.first()
        self.assert_unsatisfied(self.cli("judge", "set", "--run", run, "A2", "--input-file", self.write_input(REVIEW_INPUT)),
                                "使われているかどうかで決まっている")


class WorktreeScriptCase(ScriptCase):
    """ScriptCase の 4 つの項目に加えて、調べるディレクトリ ~/Library/Developer の下に git の worktree を 2 つ作る。メインの
    リポジトリは、調べるディレクトリの外の ~/work/main。一覧 A の番号は使用量の順で、A1 go-build・A2 Homebrew・
    A3 com.example.app・A4 SPECIAL・A5 wt-big・A6 wt-small。"""

    DEVELOPER = (("wt-big", 800), ("wt-small", 600))

    def setUp(self):
        super().setUp()
        self.main = os.path.join(self.make_dir("user-home", "work"), "main")
        git("-c", "init.defaultBranch=main", "init", "--quiet", self.main)
        with open(os.path.join(self.main, "README"), "w", encoding="utf-8") as f:
            f.write("main\n")
        with open(os.path.join(self.main, ".gitignore"), "w", encoding="utf-8") as f:
            f.write(".env\n")
        git("add", "README", ".gitignore", cwd=self.main)
        git("commit", "--quiet", "-m", "最初のコミット", cwd=self.main)
        self.worktrees = {}
        for name, _ in self.DEVELOPER:
            path = os.path.join(self.developer, name)
            git("-C", self.main, "worktree", "add", "--quiet", "-b", name, path)
            self.worktrees[name] = path

    def prepare_worktrees(self, *numbers):
        return self.prepare(*numbers, developer=self.DEVELOPER)

    def script_env(self, **extra):
        """環境変数 GIT_DIR などを消す。削除のシェルスクリプトが実行する git が、別のリポジトリを操作しないため。"""
        env = super().script_env(**extra)
        return {k: v for k, v in env.items() if k not in GIT_KEYS}

    def worktree_list(self):
        return git("-C", self.main, "worktree", "list", "--porcelain")


class WorktreeScriptTest(WorktreeScriptCase):
    """削除のシェルスクリプトの git worktree remove (計画の R21・R36・R39・R43)。"""

    def test_order_and_comments(self):
        """git worktree remove はツールのコマンドと rm の間に並べ、項目のコメントに、git が無視するファイルも消えることを書く
        (計画の R36・R43)。git の worktree の項目は、利用者の「消してよい」として記録しない (計画の R21)。"""
        run = self.prepare_worktrees("A6", "A5", "A3")
        payload = self.create(run)
        self.assertEqual([(item["number"], item["kind"]) for item in payload["items"]],
                         [("A5", "git-worktree"), ("A6", "git-worktree"), ("A3", "rm")])
        big = payload["items"][0]
        self.assertEqual(big["command_text"],
                         f"git -c status.showUntrackedFiles=normal -c core.fsmonitor=false -c core.hooksPath=/dev/null "
                         f"-C {self.main} worktree remove {self.worktrees['wt-big']}")
        text = self.script_text(run)
        self.assertIn("# --- 1. git worktree remove ---", text)
        section = text[text.index("# A5 "):text.index("item A5 ")]
        self.assertIn("git が無視するファイル (.env など) も確認されずに消える", section)
        self.assertIn(big["command_text"], text)
        self.assertEqual([entry["number"] for entry in payload["recorded"]], ["A3"])
        stored = [r["target"]["path"] for r in self.read_home("records.json")["records"]]
        self.assertNotIn(self.worktrees["wt-big"], stored)

    def test_run(self):
        """消せる worktree は消え、ブランチはメインのリポジトリに残り、git が無視するファイルも消える。コミットしていない変更が
        ある worktree は git が拒否して failed になり、次の項目を続ける (計画の R36・R40)。"""
        with open(os.path.join(self.worktrees["wt-big"], "README"), "a", encoding="utf-8") as f:
            f.write("変更\n")
        with open(os.path.join(self.worktrees["wt-small"], ".env"), "w", encoding="utf-8") as f:
            f.write("SECRET=1\n")
        run = self.prepare_worktrees("A5", "A6")
        self.create(run)
        code, output = self.run_terminal(run, "2")
        self.assertEqual(code, 1, output)
        items = {line[1]: line for line in self.results(run) if line[0] == "item"}
        self.assertEqual(items["A5"][2], "failed")
        self.assertEqual(items["A6"][2:4], ["ok", "0"])
        self.assertTrue(os.path.isdir(self.worktrees["wt-big"]), "コミットしていない変更がある worktree は、git が消さない")
        self.assertFalse(os.path.exists(self.worktrees["wt-small"]))
        listed = self.worktree_list()
        self.assertIn(self.worktrees["wt-big"], listed)
        self.assertNotIn(self.worktrees["wt-small"], listed)
        self.assertIn("wt-small", git("-C", self.main, "branch", "--list", "wt-small"), "ブランチは残る")
        # 比較 (計画の R46)。消した worktree は「無い」になり、消した量に入る
        self.du_responses([self.du(self.worktrees["wt-big"], [], total=800)])
        code_, compared, stderr = self.cli("compare", "--run", run)
        self.assertEqual(code_, 0, stderr)
        rows = {row[1]: row for row in table_rows(compared["table"])}
        self.assertEqual(rows["A6"][4:], ["無い", "成功"])
        self.assertEqual(rows["A5"][5], "失敗 (終了コード 128)", "git worktree remove が拒否した")
        self.assertEqual(compared["summary"]["deleted"], 600 * 1024)

    def test_untracked_files_with_user_config(self):
        """利用者の git の設定 status.showUntrackedFiles が no でも、追跡していないファイルがある worktree は git が拒否する
        (計画の R36)。"""
        config = os.path.join(self.root, "gitconfig")
        with open(config, "w", encoding="utf-8") as f:
            f.write("[status]\n\tshowUntrackedFiles = no\n")
        memo = os.path.join(self.worktrees["wt-small"], "memo.txt")
        with open(memo, "w", encoding="utf-8") as f:
            f.write("メモ\n")
        run = self.prepare_worktrees("A6")
        self.create(run)
        code, output = self.run_terminal(run, "1", GIT_CONFIG_GLOBAL=config)
        self.assertEqual(code, 1, output)
        items = {line[1]: line for line in self.results(run) if line[0] == "item"}
        self.assertEqual(items["A6"][2], "failed")
        self.assertTrue(os.path.exists(memo))

    def test_fsmonitor_command_is_not_run(self):
        """削除のシェルスクリプトの git worktree remove は、メインのリポジトリの設定 core.fsmonitor に書かれたコマンドを
        実行しない (計画の KTD12)。"""
        marker = os.path.join(self.root, "fsmonitor-ran")
        git("-C", self.main, "config", "core.fsmonitor", f"touch {shlex.quote(marker)}; false")
        run = self.prepare_worktrees("A6")
        self.create(run)
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 0, output)
        self.assertFalse(os.path.exists(self.worktrees["wt-small"]))
        self.assertFalse(os.path.exists(marker))

    def test_hook_is_not_run(self):
        """削除のシェルスクリプトの git worktree remove は、メインのリポジトリの hook のディレクトリ (.git/hooks/) の hook
        post-index-change を実行しない (計画の KTD12)。"""
        marker = os.path.join(self.root, "hook-ran")
        hook = os.path.join(self.main, ".git", "hooks", "post-index-change")
        with open(hook, "w", encoding="utf-8") as f:
            f.write(f"#!/bin/sh\ntouch {shlex.quote(marker)}\n")
        os.chmod(hook, 0o755)
        run = self.prepare_worktrees("A6")
        self.create(run)
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 0, output)
        self.assertFalse(os.path.exists(self.worktrees["wt-small"]))
        self.assertFalse(os.path.exists(marker))

    def test_worktree_before_main_repository(self):
        """メインのリポジトリ (rm) とその worktree を両方選ぶと、git worktree remove を先に実行するので、worktree を消してから
        メインのリポジトリを消す (計画の R43)。"""
        repo = os.path.join(self.developer, "repo")
        git("-c", "init.defaultBranch=main", "init", "--quiet", repo)
        git("commit", "--quiet", "--allow-empty", "-m", "最初のコミット", cwd=repo)
        repo_worktree = os.path.join(self.developer, "repo-wt")
        git("-C", repo, "worktree", "add", "--quiet", "-b", "repo-wt", repo_worktree)
        # 一覧 A は、A5 repo・A6 wt-big・A7 repo-wt・A8 wt-small
        run = self.prepare("A5", "A7", records=[*self.default_records(), user_record(repo, "deletable")],
                           developer=(("repo", 900), ("repo-wt", 700), *self.DEVELOPER))
        payload = self.create(run)
        self.assertEqual([(item["number"], item["kind"]) for item in payload["items"]], [("A7", "git-worktree"), ("A5", "rm")])
        code, output = self.run_terminal(run, "2")
        self.assertEqual(code, 0, output)
        items = {line[1]: line for line in self.results(run) if line[0] == "item"}
        self.assertEqual(items["A7"][2:4], ["ok", "0"])
        self.assertEqual(items["A5"][2:4], ["ok", "0"])
        self.assertFalse(os.path.exists(repo_worktree))
        self.assertFalse(os.path.exists(repo))

    def test_recreated_worktree_is_not_run(self):
        """作った後に、同じパスに作り直された worktree (デバイス番号と inode 番号が違う) は実行しない (計画の R39)。"""
        run = self.prepare_worktrees("A6")
        self.create(run)
        # 元の worktree を残したまま移し、同じパスに作り直すので、inode 番号は違う
        git("-C", self.main, "worktree", "move", self.worktrees["wt-small"], os.path.join(self.root, "old-wt-small"))
        git("-C", self.main, "worktree", "add", "--quiet", "-b", "recreated", self.worktrees["wt-small"])
        completed = self.dry_run(run)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("再確認に合った項目: 0・合わなかった項目: 1", completed.stdout)
        self.assertIn("inode", completed.stdout)


class AppWorktreeGuideTest(ListsCase):
    """アプリの worktree を選ぼうとしたときに、案内の対象であることを示す (計画の R34)。調べるディレクトリ ~/work の下に、
    アプリの worktree を持つリポジトリ repo と、ほかのディレクトリ plain を作る。"""

    def setUp(self):
        super().setUp()
        self.work = self.make_dir("user-home", "work")
        self.repo = self.make_dir("user-home", "work", "repo")
        self.claude = self.make_dir("user-home", "work", "repo", ".claude")
        self.worktrees = self.make_dir("user-home", "work", "repo", ".claude", "worktrees")
        self.feature = self.make_dir("user-home", "work", "repo", ".claude", "worktrees", "feature")
        self.make_dir("user-home", "work", "repo", ".claude", "worktrees", "feature", "node_modules")
        self.plain = self.make_dir("user-home", "work", "plain")
        self.write_records(user_record(self.repo, "deletable"), user_record(self.plain, "deletable"))
        self.write_config(["~/work"])
        self.du_responses([self.du(self.work, [("repo", 300), ("plain", 100)])])
        self.run_id = self.start()
        self.scan_ok(self.run_id)

    def select(self, *numbers):
        code, payload, stderr = self.cli("select", "add", "--run", self.run_id, *numbers)
        self.assertEqual(code, 0, stderr)
        return payload

    def rejected(self, number):
        payload = self.select(number)
        self.assertEqual(payload["added"], [])
        [rejected] = payload["rejected"]
        return rejected

    def test_screen(self):
        """案内する画面は、U12 で利用者が日本語の表示で確認したもの (計画の R34)。"""
        self.assertEqual(judge.APP_WORKTREE_SCREEN, "Claude Desktop の設定の画面 (設定 › デスクトップアプリ › ストレージ。"
                                                    "/storage で開く) の Clean up inactive sessions")

    def test_parent_of_app_worktrees(self):
        """下に .claude/worktrees がある親を選ぼうとすると、案内の対象であることを示す。"""
        rejected = self.rejected("A1")
        self.assertTrue(rejected["app_worktree"])
        self.assertEqual(rejected["reasons"], [f"下に、アプリの worktree のディレクトリ ({self.worktrees}) がある。アプリの "
                                               f"worktree は、{judge.APP_WORKTREE_SCREEN} で消す"])

    def test_app_worktrees_directory(self):
        """.claude/worktrees を選ぼうとすると、案内の対象であることを示す。表の理由にも同じ文が出る。"""
        self.du_responses([self.du(self.repo, [(".claude", 300)]), self.du(self.claude, [("worktrees", 300)])])
        self.scan_ok(self.run_id, "--item", "A1")
        listed = self.scan_ok(self.run_id, "--item", "B1")
        reason = f"アプリの worktree の親のディレクトリ ({self.worktrees})。アプリの worktree は、{judge.APP_WORKTREE_SCREEN} で消す"
        self.assertEqual(table_rows(listed["table"])[0][4], reason)
        rejected = self.rejected("C1")
        self.assertTrue(rejected["app_worktree"])
        self.assertEqual(rejected["reasons"], [reason])

    def test_app_worktree_and_below(self):
        """アプリの worktree とその下を選ぼうとすると、案内の対象であることを示す。調べるディレクトリをアプリの worktree に
        して、その下の項目を作る。"""
        self.write_config(["~/work/repo/.claude/worktrees/feature"])
        self.du_responses([self.du(self.feature, [("node_modules", 200)])])
        run = self.start_another()
        self.scan_ok(run)
        code, payload, stderr = self.cli("select", "add", "--run", run, "A1")
        self.assertEqual(code, 0, stderr)
        [rejected] = payload["rejected"]
        self.assertTrue(rejected["app_worktree"])
        self.assertEqual(rejected["reasons"], [f"アプリの worktree ({self.feature})。Claude は消さない。"
                                               f"{judge.APP_WORKTREE_SCREEN} で消す"])

    def test_other_reasons(self):
        """ほかの理由で選ばなかった項目は、案内の対象でない。"""
        self.write_records(user_record(self.repo, "deletable"), user_record(self.plain, "keep"))
        rejected = self.rejected("A2")
        self.assertFalse(rejected["app_worktree"])

    def test_script_create_excludes(self):
        """選んだ後に、下に .claude/worktrees ができた項目は、削除のシェルスクリプトに入れず、案内の対象であることを示す。"""
        self.assertEqual(len(self.select("A2")["added"]), 1)
        self.make_dir("user-home", "work", "plain", "other", ".claude", "worktrees")
        code, payload, stderr = self.cli("script", "create", "--run", self.run_id)
        self.assertEqual(code, 3, stderr)
        [excluded] = payload["excluded"]
        self.assertTrue(excluded["app_worktree"])


if __name__ == "__main__":
    unittest.main()
