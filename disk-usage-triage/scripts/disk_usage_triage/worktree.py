"""git の worktree の判別と判定 (計画 docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の R36・KTD12)。

項目のディレクトリのファイル `.git` と、その中身が指す管理のディレクトリ (worktree ごとに git が作るディレクトリ。メインの
リポジトリの `.git/worktrees/<名前>`) のファイルを読んで判別し、判定する。git のコマンドは実行しない (計画の KTD12)。
判定の順 (計画の R13) と、一覧に示すことは、モジュール judge と lists が行う。アプリの worktree (パスに `/.claude/worktrees/`
を含むもの) は、モジュール judge が保護の一覧で先に「残す」にするので、このモジュールでは判定しない。

`.git` と、管理のディレクトリの中のファイル `commondir`・`gitdir`・`HEAD` は、git と同じ読み方で読む。中身の末尾の改行を
除き、相対パスは、`.git` の中身なら項目のディレクトリから、`commondir` と `gitdir` の中身なら管理のディレクトリから解決する。
"""

import os
import re
import stat

GIT_FILE = ".git"
COMMAND_TYPE = "git-worktree"  # 消すコマンドの種類 (計画の R43。モジュール commands と script)
_GITDIR_PREFIX = "gitdir: "
_BRANCH_PREFIX = "ref: refs/heads/"
# 参照の保存形式が reftable のリポジトリで、git が worktree の管理のファイル HEAD に書くブランチの名前。ブランチを指すときも
# detached HEAD のときも、この名前になる (git 2.56.1 で確認した)
_REFTABLE_BRANCH = ".invalid"
_COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")  # SHA-1 と SHA-256 のコミットの ID

# 消したときの影響 (計画の R36)。コミットについての文は、ブランチの有無で変わる
_IMPACT_REMOVED = "worktree のディレクトリと、メインのリポジトリの中の管理のファイルが消える。"
_IMPACT_BRANCH = "ブランチとコミットはメインのリポジトリに残る。"
_IMPACT_DETACHED = ("ブランチにもタグにも無いコミット (detached HEAD で作ったもの) は、どこからもたどれなくなり、後で git gc が"
                    "消す。")
_IMPACT_UNREADABLE = ("ブランチを読めないので、detached HEAD なら、ブランチにもタグにも無いコミットは、どこからもたどれなくなり、"
                      "後で git gc が消す。")
_IMPACT_FAILS = ("コミットしていない変更か追跡していないファイルがあるか、submodule を含むと、git が消さずに失敗する。git が無視する"
                 "ファイル (.env・node_modules など) は確認されずに消える")


def _read(path):
    """ファイル path の中身から、末尾の改行を除いた文字列。無いか読めないか空なら None。"""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
    except (OSError, UnicodeError):
        return None
    text = text.rstrip("\r\n")
    return text or None


def _resolve(base, value):
    """value が相対パスなら base から解決し、シンボリックリンクを解決したパスにする。"""
    return os.path.realpath(os.path.join(base, value))


def _identity(path):
    """デバイス番号と inode 番号の組。シンボリックリンクはたどる。無いか読めなければ None。"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def inspect(path):
    """path が git の worktree なら {path, repo (メインのリポジトリ), branch, detached, locked, submodules}、そうでなければ
    None (計画の KTD12)。branch はブランチの名前で、detached HEAD と、ブランチを読めないとき (参照の保存形式が reftable の
    リポジトリ・管理のファイル HEAD を読めない) は None。detached は、管理のファイル HEAD がコミットの ID か。submodules は
    submodule を含むかで、管理のディレクトリにディレクトリ `modules` (worktree で submodule を初期化すると git が作る) が
    あれば真にする。git は、これに当たる worktree を `git worktree remove` で消さない (git 2.56.1 で確認した)。submodule の
    パスに git clone などで中身を入れただけの worktree も git は消さないが、インデックスを読まないと分からないので、ここでは
    確認しない (計画の KTD12)。

    git の worktree とするのは、次のすべてに当てはまるもの。合わないもの (`cp -r` でコピーしたもの・`git worktree move` を
    使わずに `mv` で移したもの・メインのリポジトリが無いもの) に、失敗する `git worktree remove` を作らないため。

    - path の `.git` が、シンボリックリンクでない通常のファイルで、中身が `gitdir: <管理のディレクトリ>` である。
    - 管理のディレクトリに、ファイル `commondir` (共通のディレクトリのパス) がある。共通のディレクトリ (worktree が共有する
      リポジトリのデータのディレクトリ。git の用語では common dir) があり、メインのリポジトリは、その名前が `.git` ならその親、
      そうでなければ (bare リポジトリ) 共通のディレクトリそのもの。
    - 管理のディレクトリのファイル `gitdir` (worktree の `.git` のパス) が、path の `.git` を指す。
    """
    git_file = os.path.join(path, GIT_FILE)
    try:
        st = os.lstat(git_file)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    content = _read(git_file)
    if content is None or not content.startswith(_GITDIR_PREFIX):
        return None
    admin = _resolve(path, content[len(_GITDIR_PREFIX):])
    common_value = _read(os.path.join(admin, "commondir"))
    back_value = _read(os.path.join(admin, "gitdir"))
    if common_value is None or back_value is None:
        return None
    common = _resolve(admin, common_value)
    if not os.path.isdir(common):
        return None
    if _identity(_resolve(admin, back_value)) != (st.st_dev, st.st_ino):
        return None
    repo = os.path.dirname(common) if os.path.basename(common) == GIT_FILE else common
    head = _read(os.path.join(admin, "HEAD")) or ""
    branch = head[len(_BRANCH_PREFIX):] if head.startswith(_BRANCH_PREFIX) else None
    if branch == _REFTABLE_BRANCH:
        branch = None
    return {"path": path, "repo": repo, "branch": branch, "detached": _COMMIT_ID.fullmatch(head) is not None,
            "locked": os.path.lexists(os.path.join(admin, "locked")),
            "submodules": os.path.isdir(os.path.join(admin, "modules"))}


def judge(path, display, code):
    """path が git の worktree なら、使われているかどうかによる判定 ({judgment, reason, impact, command, process_names})、
    そうでなければ None (計画の R36)。display はパスを示す文字列にする関数、code は文字列をコードの形にする関数。

    「確認が要る」にし、`git worktree remove` (`--force` を付けない) で消す。`--force` を付けなくても、git が無視するファイルは
    確認されずに消えるので、理由と影響に書く。detached HEAD の worktree を消すと、ブランチにもタグにも無いコミットは
    どこからもたどれなくなるので、ブランチの無い worktree と、ブランチを読めない worktree では、それも理由と影響に書く。
    """
    found = inspect(path)
    if found is None:
        return None
    if found["branch"] is not None:
        head, commits = f"ブランチ {code(found['branch'])}", _IMPACT_BRANCH
    elif found["detached"]:
        head, commits = "ブランチなし (detached HEAD)", _IMPACT_DETACHED
    else:
        head, commits = "ブランチを読めない (参照の保存形式が reftable のリポジトリなど)", _IMPACT_UNREADABLE
    reason = (f"git の worktree (メインのリポジトリ {display(found['repo'])}・{head})。git worktree remove で消し、"
              "git が無視するファイル (.env など) も確認されずに消える")
    if found["detached"]:
        reason += "。ブランチにもタグにも無いコミットは、どこからもたどれなくなる"
    elif found["branch"] is None:
        reason += "。detached HEAD なら、ブランチにもタグにも無いコミットは、どこからもたどれなくなる"
    if found["submodules"]:
        reason += "。submodule を含むので、git が消さずに失敗する"
    if found["locked"]:
        reason += "。ロックされているので、git が消さずに失敗する"
    return {"judgment": "review", "reason": reason, "impact": _IMPACT_REMOVED + commits + _IMPACT_FAILS,
            "command": {"type": COMMAND_TYPE, "repo": found["repo"], "path": path}, "process_names": []}
