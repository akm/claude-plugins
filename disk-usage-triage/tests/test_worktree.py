#!/usr/bin/env python3
"""git の worktree の判別と判定 (ファイル `disk-usage-triage/scripts/disk_usage_triage/worktree.py`) のテスト (計画
docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の U12)。

git のリポジトリと worktree は、実際の git で一時ディレクトリに作る (計画の U12 の Approach の 2)。git を実行するときは、環境変数
GIT_DIR などを消す。git の hook の中からテストが実行されたときに、別のリポジトリを操作しないため (ファイル
`issue-practice/tests/test_draft.py` にならう)。相対パスの worktree (`git worktree add --relative-paths`) は git 2.48 以降が要る。

  python3 -m unittest discover -s disk-usage-triage/tests
"""

import os
import shutil
import subprocess
import unittest

from test_lists import REVIEW_INPUT, ListsCase, table_rows, user_record
from triage_case import TriageCase

from disk_usage_triage import commands, worktree  # noqa: E402

GIT_KEYS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR", "GIT_PREFIX")
IDENTITY = ("-c", "user.name=disk-usage-triage-test", "-c", "user.email=test@example.com")


def git(*args, cwd=None):
    """git を実行する。環境変数 GIT_DIR などは消す。"""
    env = {k: v for k, v in os.environ.items() if k not in GIT_KEYS}
    completed = subprocess.run(["git", *IDENTITY, *args], cwd=cwd, env=env, capture_output=True, text=True)
    if completed.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} が失敗した: {completed.stderr}")
    return completed.stdout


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
        found = worktree.inspect(path)
        self.assertEqual(found, {"path": path, "repo": main, "branch": "feature", "locked": False})

    def test_bare_repository(self):
        """bare リポジトリ (git clone --bare で作ったもの) の worktree は、メインのリポジトリを bare リポジトリにする。"""
        main = self.repository()
        bare = os.path.join(self.work, "bare.git")
        git("clone", "--quiet", "--bare", main, bare)
        path = self.add_worktree(bare, "wt-bare")
        self.assertEqual(worktree.inspect(path)["repo"], bare)

    def test_relative_paths(self):
        """git worktree add --relative-paths で作った worktree (.git と管理のファイル gitdir に相対パスが書かれる) も判別する
        (計画の Open Questions。git 2.48 以降)。"""
        main = self.repository()
        path = self.add_worktree(main, "wt-rel", "--relative-paths")
        with open(os.path.join(path, ".git"), encoding="utf-8") as f:
            self.assertFalse(f.read().removeprefix("gitdir: ").startswith("/"), "テストの前提: 相対パスが書かれる")
        self.assertEqual(worktree.inspect(path), {"path": path, "repo": main, "branch": "wt-rel", "locked": False})

    def test_detached_and_locked(self):
        """ブランチが無い (detached HEAD) worktree はブランチを None にし、git worktree lock で固定した worktree は locked を
        真にする。"""
        main = self.repository()
        path = self.add_worktree(main, "wt-detached", branch=False)
        git("-C", main, "worktree", "lock", path)
        found = worktree.inspect(path)
        self.assertIsNone(found["branch"])
        self.assertTrue(found["locked"])

    def test_not_worktrees(self):
        """メインのリポジトリそのものと、git の管理の外のディレクトリは、git の worktree でない。"""
        main = self.repository()
        plain = self.make_dir("user-home", "work", "plain")
        self.assertIsNone(worktree.inspect(main))
        self.assertIsNone(worktree.inspect(plain))
        self.assertIsNone(worktree.inspect(os.path.join(self.work, "missing")))

    def test_copied_worktree(self):
        """cp -r でコピーした worktree (管理のファイル gitdir が、項目の .git を指さない) は、git の worktree でない。"""
        main = self.repository()
        path = self.add_worktree(main, "wt")
        copied = os.path.join(self.work, "wt-copy")
        shutil.copytree(path, copied, symlinks=True)
        self.assertIsNotNone(worktree.inspect(path), "コピーの元は git の worktree のまま")
        self.assertIsNone(worktree.inspect(copied))

    def test_moved_worktree(self):
        """git worktree move を使わずに mv で移した worktree は、git の worktree でない。"""
        main = self.repository()
        path = self.add_worktree(main, "wt")
        moved = os.path.join(self.work, "wt-moved")
        os.rename(path, moved)
        self.assertIsNone(worktree.inspect(moved))

    def test_symlinked_git_file(self):
        """.git がシンボリックリンクのディレクトリは、git の worktree でない。"""
        main = self.repository()
        path = self.add_worktree(main, "wt")
        linked = self.make_dir("user-home", "work", "linked")
        os.symlink(os.path.join(path, ".git"), os.path.join(linked, ".git"))
        self.assertIsNone(worktree.inspect(linked))

    def test_missing_main_repository(self):
        """メインのリポジトリが無い worktree は、git の worktree でない。"""
        main = self.repository()
        path = self.add_worktree(main, "wt")
        shutil.rmtree(main)
        self.assertIsNone(worktree.inspect(path))

    def test_broken_git_file(self):
        """.git の中身が gitdir: で始まらないか、指すディレクトリにファイル commondir が無ければ、git の worktree でない。"""
        broken = self.make_dir("user-home", "work", "broken")
        git_file = os.path.join(broken, ".git")
        with open(git_file, "w", encoding="utf-8") as f:
            f.write("not a gitdir line\n")
        self.assertIsNone(worktree.inspect(broken))
        admin = self.make_dir("user-home", "work", "admin")
        with open(git_file, "w", encoding="utf-8") as f:
            f.write(f"gitdir: {admin}\n")
        self.assertIsNone(worktree.inspect(broken))


class JudgeTest(GitCase):
    """関数 worktree.judge (計画の R36)。"""

    def test_review_with_command(self):
        """git の worktree は「確認が要る」で、消すコマンドは git -C <メインのリポジトリ> worktree remove <パス>。"""
        main = self.repository()
        path = self.add_worktree(main, "wt", branch="feature")
        result = worktree.judge(path, display, code)
        self.assertEqual(result["judgment"], "review")
        self.assertEqual(result["command"], {"type": "git-worktree", "repo": main, "path": path})
        self.assertEqual(commands.argv(result["command"]), ["git", "-C", main, "worktree", "remove", path],
                         "--force を付けない")
        self.assertEqual(result["process_names"], [])
        self.assertEqual(result["reason"], f"git の worktree (メインのリポジトリ {display(main)}・ブランチ `feature`)。"
                                           "git worktree remove で消し、git が無視するファイル (.env など) も確認されずに消える")
        self.assertEqual(result["impact"], "worktree のディレクトリと、メインのリポジトリの中の管理のファイルが消える。"
                                           "ブランチとコミットはメインのリポジトリに残る。コミットしていない変更か追跡していない"
                                           "ファイルがあると、git が消さずに失敗する。git が無視するファイル (.env・node_modules"
                                           " など) は確認されずに消える")

    def test_reason_without_branch_and_locked(self):
        """ブランチが無ければ「ブランチなし」と書き、ロックされていれば、git が消さずに失敗することを書く。"""
        main = self.repository()
        path = self.add_worktree(main, "wt", branch=False)
        git("-C", main, "worktree", "lock", path)
        reason = worktree.judge(path, display, code)["reason"]
        self.assertTrue(reason.startswith(f"git の worktree (メインのリポジトリ {display(main)}・ブランチなし)。"), reason)
        self.assertTrue(reason.endswith("。ロックされているので、git が消さずに失敗する"), reason)

    def test_not_worktree(self):
        """git の worktree でなければ None (ほかのディレクトリと同じく判定する)。"""
        self.assertIsNone(worktree.judge(self.repository(), display, code))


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


if __name__ == "__main__":
    unittest.main()
