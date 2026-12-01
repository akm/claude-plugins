"""asdf の版の参照と判定 (計画 docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の R23〜R27・R43・KTD5・KTD10)。

asdf のデータの場所 (環境変数 ASDF_DATA_DIR、無ければ ~/.asdf) のファイルを読み、asdf の一覧 (計画の R26) と、削除の
シェルスクリプトの版の指定 (計画の R43) に使う値を求める。asdf のコマンドは実行しない。ほかのツールの版のファイルを読むときだけ、
asdf と同じく、プラグインのスクリプトを実行する (計画の KTD10)。一覧のファイルに保存すること・判定の順・削除のシェルスクリプトに
書くことは、モジュール lists・judge・script が行う。

- asdf の一覧を作る項目 (クラス Installs): データの場所の installs と、その下のツールのディレクトリ (計画の KTD5)
- 参照の探索 (関数 search): ~/.tool-versions・プロジェクトのディレクトリの下とその親の .tool-versions・pyvenv.cfg・ほかの
  ツールの版のファイル (計画の R23〜R25)
- 版の判定 (関数 judge_version・judge_modcache): 参照の探索の結果から決める (計画の R25〜R27)
- グローバルなパッケージ (関数 packages) と、Go のモジュールのキャッシュ (関数 modcache)
- 版の新しさ (関数 version_key) と、R43 の版の指定 (関数 pins)
"""

import os
import re
import shutil
import time

from . import proc

DATA_DIR_ENV = "ASDF_DATA_DIR"
# 読まない asdf の環境変数。設定されていれば、読んでいないことを注記に書く (計画の R23)
IGNORED_ENV = ("ASDF_CONFIG_FILE", "ASDF_TOOL_VERSIONS_FILENAME", "ASDF_DEFAULT_TOOL_VERSIONS_FILENAME")
TOOL_VERSIONS = ".tool-versions"
PYVENV = "pyvenv.cfg"
ASDFRC = ".asdfrc"
PRUNED = (".git", "node_modules")  # 参照の探索で、下を探さないディレクトリの名前 (計画の R23)
NODE_EXCLUDED = ("npm", "corepack")  # Node.js に同梱されるパッケージ。グローバルなパッケージに含めない (計画の KTD10)
GOLANG = "golang"
NODEJS = "nodejs"
SHOWN_REFERENCES = 3  # 理由に書く、参照しているファイルのパスの数 (計画の R26)
SHOWN_PACKAGES = 5  # 表に書く、グローバルなパッケージの名前の数 (計画の R26)
VERSION = "version"  # asdf の一覧の項目の種類。版
MODCACHE = "modcache"  # asdf の一覧の項目の種類。Go のモジュールのキャッシュ (計画の R27)
ITEM_KINDS = (VERSION, MODCACHE)

_SHIM_LINE = re.compile(r"# asdf-plugin: (\S+) (\S+)\Z")
_RUN = re.compile(r"[0-9]+|[^0-9]+")
_DIGITS = "0123456789"


def _identity(path):
    """デバイス番号と inode 番号の組。シンボリックリンクはたどる。無いか読めなければ None。"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


class Installs:
    """asdf のデータの場所の installs (計画の KTD10)。

    パスは、シンボリックリンクを解決したパスの文字列と、デバイス番号と inode 番号の組の両方で比べ、どちらかが同じなら同じ
    ディレクトリとする。保護の一覧 (モジュール judge) と同じく、大文字と小文字だけが違う書き方も同じディレクトリとして扱うため。
    """

    def __init__(self, home, environ=None):
        environ = os.environ if environ is None else environ
        self.data_dir = environ.get(DATA_DIR_ENV) or os.path.join(home, ".asdf")
        self.path = os.path.join(self.data_dir, "installs")
        self.real = os.path.realpath(self.path)
        self.identity = _identity(self.real)
        self.shims = os.path.join(self.data_dir, "shims")

    def same(self, real):
        """実パス real が installs と同じディレクトリか。"""
        return real == self.real or (self.identity is not None and _identity(real) == self.identity)

    def depth(self, real):
        """実パス real が installs から何階層下か (installs そのものは 0)。installs の下でなければ None。"""
        current, depth = real, 0
        while True:
            if self.same(current):
                return depth
            parent = os.path.dirname(current)
            if parent == current:
                return None
            current, depth = parent, depth + 1

    def kind(self, real):
        """実パス real が asdf の一覧を作る項目なら、その種類 (installs そのものは "installs"、ツールのディレクトリは
        "tool")。そうでなければ None (計画の R26・KTD5)。"""
        depth = self.depth(real)
        if depth == 0:
            return "installs"
        if depth == 1 and os.path.isdir(real) and not os.path.islink(real):
            return "tool"
        return None

    def version_dir(self, tool, version):
        return os.path.join(self.path, tool, version)

    def installed(self, tool, version):
        """版のディレクトリ (installs/<ツール>/<版>) があるか。"""
        return os.path.isdir(self.version_dir(tool, version))


# --- .tool-versions -------------------------------------------------------------------------------------------------

def version_dir_name(word):
    """.tool-versions の版の語を、版のディレクトリの名前にする。参照として数えない語 (system・path:<ディレクトリ>) は None
    (計画の R24・KTD10)。

    ref:<git の参照> は ref-<git の参照> にし、git の参照に / があれば、最初の / より前の部分だけにする。asdf は / のある参照を
    2 階層のディレクトリにするはずで、参照されていないと誤って判定しないように、最初の階層のディレクトリを数えるため。
    """
    if word == "system" or word.startswith("path:"):
        return None
    if word.startswith("ref:"):
        return "ref-" + word[len("ref:"):].split("/", 1)[0]
    return word


def parse_tool_versions(text):
    """.tool-versions の中身を、(ツール, 版のディレクトリの名前) の配列にする (計画の R24・KTD10)。

    # から行末はコメント。行の最初の語がツールで、残りの語がすべて版 (1 行に複数の版があれば、すべてを数える)。
    """
    result = []
    for line in text.split("\n"):
        words = line.split("#", 1)[0].split()
        for word in words[1:]:
            name = version_dir_name(word)
            if name is not None:
                result.append((words[0], name))
    return result


def _read_text(path):
    """ファイルを UTF-8 で読む。無ければ None、読めなければ OSError を送出する。"""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            return f.read()
    except (FileNotFoundError, NotADirectoryError):
        return None


def _legacy_enabled(text):
    """~/.asdfrc の中身に legacy_version_file = yes があるか (計画の R24)。同じキーが複数あれば、後の行を使う。"""
    enabled = False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith(("#", ";")):
            continue
        key, sep, value = stripped.partition("=")
        if sep and key.strip() == "legacy_version_file":
            enabled = value.strip() == "yes"
    return enabled


# --- 参照の探索 -----------------------------------------------------------------------------------------------------

class _Search:
    """参照の探索の途中の状態。関数 search が使う。"""

    def __init__(self, installs, timeout, clock):
        self.installs = installs
        self.timeout = timeout
        self.clock = clock
        self.deadline = clock() + timeout
        self.references = {}
        self.seen = set()
        self.unreadable = []
        self.failures = []
        self.timed_out = False
        self.legacy_names = {}  # ファイル名 → そのファイル名を挙げたプラグインの配列
        self.visited = set()  # 探したディレクトリの実パス。シンボリックリンクをたどるので、同じディレクトリを 2 回探さない
        self.parsers = {}  # プラグイン → parse-legacy-file のパス (無ければ None)
        python_dir = os.path.join(installs.real, "python")
        self.python_dir = python_dir
        self.python_identity = _identity(python_dir)

    def remaining(self):
        """残りの時間 (秒)。時間の上限を超えていれば、そのことを記録して 0 を返す。"""
        left = self.deadline - self.clock()
        if left <= 0:
            self.timed_out = True
            return 0
        return left

    def add(self, tool, version, path):
        self.references.setdefault((tool, version), set()).add(path)

    def _once(self, key):
        if key in self.seen:
            return False
        self.seen.add(key)
        return True

    def _read(self, path):
        try:
            return _read_text(path)
        except OSError:
            self.unreadable.append(path)
            return None

    def tool_versions(self, path):
        if not self._once((TOOL_VERSIONS, os.path.realpath(path))):
            return
        text = self._read(path)
        if text is not None:
            for tool, version in parse_tool_versions(text):
                self.add(tool, version, path)

    def pyvenv(self, path):
        """pyvenv.cfg のキー home が asdf の Python の版を指していれば、その版を参照として数える (計画の R24・KTD10)。"""
        if not self._once((PYVENV, os.path.realpath(path))):
            return
        text = self._read(path)
        if text is None:
            return
        for line in text.split("\n"):
            key, sep, value = line.partition("=")
            if sep and key.strip() == "home":
                version = self.python_version(value.strip())
                if version is not None:
                    self.add("python", version, path)

    def python_version(self, value):
        """パス value が installs/python/<版>/ の下にあれば、その版の名前。比べ方は、プラグインを実行している Python の版の
        保護 (モジュール judge の関数 _python_version_dir) と同じく、パスの文字列と、デバイス番号と inode 番号の組を使う。"""
        if not value or not os.path.isabs(value):
            return None
        current = os.path.realpath(value)
        while True:
            parent = os.path.dirname(current)
            if parent == current:
                return None
            if parent == self.python_dir or (self.python_identity is not None and _identity(parent) == self.python_identity):
                return os.path.basename(current)
            current = parent

    def legacy(self, path, name):
        """ほかのツールの版のファイルを、そのファイル名を挙げたプラグインごとに読む (計画の R24・KTD10)。"""
        for plugin in self.legacy_names.get(name, ()):
            if not self._once((plugin, os.path.realpath(path))):
                continue
            parser = self.parsers.get(plugin)
            if parser is None:
                text = self._read(path)
                words = [] if text is None else text.split()
            else:
                output = self.script(parser, [path], f"プラグイン {plugin} の parse-legacy-file ({path})")
                if output is None:
                    continue
                words = output.split()
            for word in words:
                version = version_dir_name(word)
                if version is not None:
                    self.add(plugin, version, path)

    def script(self, script, args, label):
        """プラグインのスクリプトを、標準入力を空にし、参照の探索の残りの時間を上限にして実行する。標準出力を返す。失敗するか
        時間の上限を超えたら、理由を記録して None を返す (計画の KTD10)。"""
        left = self.remaining()
        if left == 0:
            self.failures.append(f"{label}: 時間の上限までに実行できなかった")
            return None
        run = proc.run([script, *args], timeout=left)
        if run["start_error"]:
            self.failures.append(f"{label}: {run['start_error']}")
            return None
        if run["timed_out"]:
            self.timed_out = True
            self.failures.append(f"{label}: 時間の上限までに終了しなかった")
            return None
        if run["exit_code"] != 0:
            self.failures.append(f"{label}: 終了コード {run['exit_code']} で終了した")
            return None
        return run["stdout"]

    def directory_files(self, directory, names):
        """ディレクトリ directory のファイル names から、.tool-versions とほかのツールの版のファイルを読む。"""
        if TOOL_VERSIONS in names:
            self.tool_versions(os.path.join(directory, TOOL_VERSIONS))
        for name in sorted(set(names) & set(self.legacy_names)):
            self.legacy(os.path.join(directory, name), name)

    def files_in(self, directory):
        """ディレクトリ directory にある、.tool-versions とほかのツールの版のファイルの名前 (下の階層は探さない)。"""
        return [name for name in (TOOL_VERSIONS, *self.legacy_names) if os.path.isfile(os.path.join(directory, name))]


def _plugins(installs, state):
    """ほかのツールの版のファイルの名前を、各プラグインの bin/list-legacy-filenames で求める (計画の KTD10)。"""
    plugins_dir = os.path.join(installs.data_dir, "plugins")
    try:
        names = sorted(os.listdir(plugins_dir))
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except OSError as e:
        state.failures.append(f"プラグインのディレクトリ {plugins_dir} を読めない ({e.strerror})")
        return {}
    filenames = {}
    for plugin in names:
        bin_dir = os.path.join(plugins_dir, plugin, "bin")
        lister = os.path.join(bin_dir, "list-legacy-filenames")
        if not os.path.isfile(lister):
            continue
        output = state.script(lister, [], f"プラグイン {plugin} の list-legacy-filenames")
        if output is None:
            continue
        filenames[plugin] = sorted(set(output.split()))
        parser = os.path.join(bin_dir, "parse-legacy-file")
        state.parsers[plugin] = parser if os.path.isfile(parser) else None
        for name in filenames[plugin]:
            state.legacy_names.setdefault(name, []).append(plugin)
    return filenames


def _ancestors(path):
    """path の親のディレクトリを、近い順にルートまで並べた配列 (path そのものは含めない)。"""
    result = []
    current = path
    while os.path.dirname(current) != current:
        current = os.path.dirname(current)
        result.append(current)
    return result


def search(installs, *, home, project_dirs, timeout, clock=time.monotonic, environ=None):
    """参照の探索 (計画の R23〜R25・KTD10)。

    installs は Installs、home はホームディレクトリ、project_dirs は設定のプロジェクトのディレクトリ (`~` で始まる値も書いた
    とおりに受け取る)、timeout は探索の全体の時間の上限 (秒)。

    返り値は {"references": {(ツール, 版のディレクトリの名前): 参照しているファイルのパスの配列 (パスの順)}, "record": 一覧の
    ファイルに保存する探索の結果 (文書 references/files.md の節「asdf の一覧」の search)}。
    """
    environ = os.environ if environ is None else environ
    state = _Search(installs, timeout, clock)
    legacy = False
    filenames = {}
    asdfrc = os.path.join(home, ASDFRC)
    try:
        text = _read_text(asdfrc)
    except OSError:
        state.unreadable.append(asdfrc)
        text = None
    if text is not None:
        legacy = _legacy_enabled(text)
    if legacy:
        filenames = _plugins(installs, state)

    def walk_error(error):
        if not isinstance(error, (FileNotFoundError, NotADirectoryError)):  # 名前を読んだ後に消えたものは除く
            state.unreadable.append(error.filename)

    state.directory_files(home, state.files_in(home))
    for value in project_dirs:
        top = os.path.abspath(os.path.expanduser(value))
        if state.remaining() == 0:
            break
        if not os.path.isdir(top):
            state.failures.append(f"プロジェクトのディレクトリ {value} が無い")
            continue
        # 親は、書いたとおりのパスと、シンボリックリンクを解決したパスの両方からたどる。asdf はシェルの作業ディレクトリ
        # (シンボリックリンクを解決しないパス) から親をたどるが、リンク先で作業することもあるため (計画の R23・KTD10)
        for parent in dict.fromkeys(_ancestors(top) + _ancestors(os.path.realpath(top))):
            if state.remaining() == 0:
                break
            state.directory_files(parent, state.files_in(parent))
        # シンボリックリンクのディレクトリもたどる。別の場所のプロジェクトへのリンクの .tool-versions も参照として数えるため。
        # 同じディレクトリは 1 回だけ探すので、リンクが循環しても探索を終了する (計画の KTD10)
        for directory, names, files in os.walk(top, onerror=walk_error, followlinks=True):
            if state.remaining() == 0:
                break
            real = os.path.realpath(directory)
            if real in state.visited:
                names[:] = []
                continue
            state.visited.add(real)
            names[:] = sorted(name for name in names if name not in PRUNED)
            if PYVENV in files:
                state.pyvenv(os.path.join(directory, PYVENV))
                names[:] = []  # Python の仮想環境の下は探さない
            state.directory_files(directory, files)
        if state.timed_out:
            break
    references = {key: sorted(paths) for key, paths in state.references.items()}
    record = {"project_dirs": list(project_dirs), "legacy": legacy, "legacy_filenames": filenames,
              "ignored_env": [name for name in IGNORED_ENV if environ.get(name)], "timeout_seconds": timeout,
              "timed_out": state.timed_out, "unreadable": sorted(set(state.unreadable)), "failures": state.failures}
    return {"references": references, "record": record}


def complete(record):
    """参照の探索が完了し、読めなかったディレクトリとファイルも、失敗したスクリプトも無いか (計画の R25)。"""
    return not record["timed_out"] and not record["unreadable"] and not record["failures"]


# --- 版の判定 -------------------------------------------------------------------------------------------------------

def _shortened(values, shown, unit):
    head = values[:shown]
    text = "・".join(head)
    if len(values) > shown:
        text += f" ほか {len(values) - shown} {unit}"
    return text


def references_text(paths, display):
    """理由に書く、参照しているファイルのパス。3 つまで書き、残りは「ほか N 件」にする (計画の R26)。"""
    return _shortened([display(path) for path in paths], SHOWN_REFERENCES, "件")


def packages_text(names):
    """表に書く、グローバルなパッケージの名前。5 つまで書き、残りは「ほか N 個」にする (計画の R26)。"""
    return _shortened(list(names), SHOWN_PACKAGES, "個")


def uninstall_command(tool, version):
    """版を消すコマンド (計画の R26)。モジュール commands の関数 argv が、削除のシェルスクリプトで実行する形にする。"""
    return {"type": "asdf", "tool": tool, "version": version}


def judge_version(item, record, display):
    """asdf の一覧の版の項目の、参照の有無による判定 (計画の R25・R26)。item は一覧の項目、record は一覧のファイルに保存した
    探索の結果、display はパスを示す文字列にする関数。返り値は {judgment, reason, impact, command, process_names}。

    保護の一覧と記録の「残す」は、モジュール judge と lists が先に調べる (計画の R13)。
    """
    tool, version = item["tool"], item["version"]
    impact = (f"{tool} {version} と、そのグローバルなパッケージが消える。参照しているプロジェクトでは、asdf install で"
              "入れ直すまで、そのツールのコマンドが失敗する")
    result = {"impact": impact, "command": uninstall_command(tool, version), "process_names": []}
    if tool.startswith("-") or version.startswith("-"):
        return {**result, "judgment": "keep", "command": None,
                "reason": "ツールか版の名前が - で始まり、asdf uninstall が引数をオプションとして読むので、消すコマンドを作れない"}
    if item["references"]:
        return {**result, "judgment": "review", "reason": "参照している: " + references_text(item["references"], display)}
    if not complete(record):
        causes = []
        if record["timed_out"]:
            causes.append(f"参照の探索が時間の上限 ({record['timeout_seconds']} 秒) までに完了しなかった")
        if record["unreadable"] or record["failures"]:
            causes.append("参照の探索で読めなかったディレクトリかファイルがある")
        return {**result, "judgment": "review",
                "reason": "。".join(causes) + "ので、参照されていないとは言えない (一覧の注記)"}
    return {**result, "judgment": "deletable", "reason": "どこからも参照されていない (探した範囲は一覧の注記)"}


def go_executable(version_dir):
    """Go の版の go の実行ファイル (計画の R27)。asdf の Go のプラグインは、版のディレクトリの下の go/bin に置く。"""
    return os.path.join(version_dir, "go", "bin", "go")


def modcache_command(path):
    """Go のモジュールのキャッシュ path を消すコマンド (計画の R27)。その版の go を絶対パスで呼ぶ。

    環境変数 GOMODCACHE に加えて、GOPATH も path の 2 つ上 (版のディレクトリの下の packages) にする。Go 1.14 までの go は
    GOMODCACHE を読まず、GOPATH の pkg/mod を消すため。
    """
    packages = os.path.dirname(os.path.dirname(path))
    version_dir = os.path.dirname(packages)
    return {"type": "tool", "args": [go_executable(version_dir), "clean", "-modcache"],
            "env": {"GOPATH": packages, "GOMODCACHE": path}}


def judge_modcache(item):
    """asdf の一覧の Go のモジュールのキャッシュの項目の判定 (計画の R27)。"""
    return {"judgment": "deletable", "reason": f"{item['tool']} {item['version']} のモジュールのキャッシュ",
            "impact": "Go のモジュールのキャッシュが消える。次のビルドで、モジュールをダウンロードし直す",
            "command": modcache_command(item["path"]), "process_names": []}


# --- 版のディレクトリの中 -------------------------------------------------------------------------------------------

def _names(directory):
    """ディレクトリの中の名前 (. で始まる名前を除く)。返り値は (名前の配列, 誤りの文か None)。無ければ空の配列。"""
    try:
        names = os.listdir(directory)
    except (FileNotFoundError, NotADirectoryError):
        return [], None
    except OSError as e:
        return [], f"{directory} を読めない ({e.strerror})"
    return sorted(name for name in names if not name.startswith(".")), None


def packages(version_dir, tool):
    """版を消すと消えるグローバルなパッケージの名前 (計画の R26・KTD10)。返り値は (名前の配列, 誤りの文か None)。

    Node.js は lib/node_modules の下 (npm・corepack を除く。@ で始まるディレクトリ (scope) は、その下の名前と合わせて
    @scope/name にする)、Go は版のディレクトリの下の bin。ほかのツールは調べず、空にする。
    """
    if tool == GOLANG:
        return _names(os.path.join(version_dir, "bin"))
    if tool != NODEJS:
        return [], None
    base = os.path.join(version_dir, "lib", "node_modules")
    names, error = _names(base)
    result = []
    for name in names:
        if name in NODE_EXCLUDED:
            continue
        if name.startswith("@"):
            scoped, scoped_error = _names(os.path.join(base, name))
            error = error or scoped_error
            result += [f"{name}/{child}" for child in scoped]
        else:
            result.append(name)
    return result, error


def modcache(version_dir):
    """Go の版のモジュールのキャッシュのディレクトリ (packages/pkg/mod)。シンボリックリンクではないディレクトリが無ければ None
    (計画の R27)。asdf の Go のプラグインは、環境変数 GOPATH が未設定のとき、版のディレクトリの下の packages を GOPATH にする。"""
    path = os.path.join(version_dir, "packages", "pkg", "mod")
    if os.path.isdir(path) and not os.path.islink(path) and os.path.realpath(path) == path:
        return path
    return None


# --- 版の指定 (計画の R43) ------------------------------------------------------------------------------------------

def version_key(name):
    """版の新しさを比べるキー。大きいほど新しい (計画の KTD10)。

    版の名前を、数字が続く部分とそれ以外の文字が続く部分に分け、先頭から順に、数字は数として、ほかは文字列として比べる
    (1.26.11 は 1.26.4 より新しい)。数字で始まらない名前 (ref-… など) は、数字で始まる名前より古いとする。数字は、int に
    変換せず、先頭の 0 を除いた桁数と文字列で比べる (桁の多い数でも変換で失敗しないため)。
    """
    parts = []
    for run in _RUN.findall(name):
        if run[0] in _DIGITS:
            digits = run.lstrip("0") or "0"
            parts.append((0, len(digits), digits))
        else:
            parts.append((1, 0, run))
    return (1 if name[:1] in _DIGITS and name else 0, parts)


def env_name(tool):
    """版を指定する環境変数の名前 (計画の KTD10)。ツールの名前を大文字にし、- を _ にする。"""
    return f"ASDF_{tool.upper().replace('-', '_')}_VERSION"


def shim_versions(path, installs):
    """shim のファイルの # asdf-plugin: <ツール> <版> の行から、ツールごとの版の配列 (行の順) を求める。版のディレクトリが無い
    版は含めない (計画の KTD10)。読めなければ None。"""
    try:
        text = _read_text(path)
    except OSError:
        return None
    if text is None:
        return None
    result = {}
    for line in text.split("\n"):
        match = _SHIM_LINE.fullmatch(line.strip())
        if match:
            tool, version = match[1], match[2]
            versions = result.setdefault(tool, [])
            if version not in versions and installs.installed(tool, version):
                versions.append(version)
    return result


def _home_versions(home):
    try:
        text = _read_text(os.path.join(home, TOOL_VERSIONS))
    except OSError:
        text = None
    result = {}
    for tool, version in parse_tool_versions(text or ""):
        result.setdefault(tool, []).append(version)
    return result


def pins(executable, installs, *, home, removed, path_env):
    """ツールのコマンドの実行ファイル executable に付ける、版の指定の配列 (計画の R43・KTD10)。要素は {tool, version, env, reason}。

    path_env は、実行ファイルを探す環境変数 PATH の値。見つけた実行ファイルが asdf の shim (データの場所の shims の下) でなければ、
    空の配列。removed は、削除のシェルスクリプトで asdf uninstall する (ツール, 版) の集合。
    """
    found = shutil.which(executable, path=path_env)
    if found is None:
        return []
    if os.path.realpath(os.path.dirname(os.path.abspath(found))) != os.path.realpath(installs.shims):
        return []
    provided = shim_versions(found, installs)
    if not provided:
        return []
    current = _home_versions(home)
    result = []
    for tool, versions in provided.items():
        listed = current.get(tool, [])
        if not versions or any(version in versions for version in listed):
            continue
        remaining = [version for version in versions if (tool, version) not in removed]
        version = max(remaining or versions, key=version_key)
        if listed:
            reason = (f"~/.tool-versions の {tool} の版 ({'・'.join(listed)}) は、インストールされていないか、このコマンドを"
                      "提供しないため")
        else:
            reason = f"~/.tool-versions に {tool} が無いため"
        if not remaining:
            reason += "。残る版が無いので、asdf uninstall する版を指定する"
        result.append({"tool": tool, "version": version, "env": env_name(tool), "reason": reason})
    return result
