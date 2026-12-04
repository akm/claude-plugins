"""トリアージ・一覧・選んだ項目 (計画 docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の R4〜R13・R20・R25〜R27・KD15・
KTD3・KTD4・KTD10・KTD15・KTD17)。

調べるディレクトリと一覧の項目をモジュール scan で調べ、英字と番号の付いた一覧にして、トリアージのディレクトリに保存する。
一覧の項目から、消す項目を選ぶ。ファイルの様式の SSOT は、文書 `disk-usage-triage/references/files.md` の節
「トリアージのディレクトリ (`runs/<ID>/`)」。

- 一覧のファイルには、項目の番号・パス・使用量・読めなかったパスを保存し、判定は保存しない。判定は、一覧を示すたびに、その時の
  設定・記録・判定表からモジュール judge で求める (KTD17)。
- asdf の一覧 (計画の R26) は、asdf のデータの場所の installs か、その下のツールのディレクトリを指定したときに作る。一覧の
  ファイルには、参照の探索の結果 (モジュール asdf の関数 search) も、du の使用量と同じく測ったときの値として保存し、判定は、
  保存した結果と、その時の保護の一覧・記録から求める (計画の R25・KTD17)。
- Docker の一覧 (計画の R28〜R32) は、判定表の Docker Desktop の行の項目を指定したときに作る。項目はパスを持たず、モジュール
  docker が調べた量・使っているコンテナの数・ラベルなどを保存し、判定は、その時の記録から求める (計画の KTD17)。選んだ項目に
  入れられる Docker の項目は、1 つの Docker の一覧のものだけ (計画の R10)。
- 一覧の表 (Markdown) と注記の文は、このモジュールが作る。スキルは、出力の表と注記をそのまま示す (KTD17)。
- 選んだ項目は、パスで区別する。親と子の両方を選ぶと、親だけを残す (R10)。
- 出力に、トリアージのディレクトリのパスを含めない。Claude がそのパスをコマンドに書くと、hook が拒否するため (KTD17)。
"""

import datetime
import os
import re
import shlex
import time

from . import asdf, commands, config, docker, judge, records, scan as du_scan, store, worktree

RUNS = "runs"
LISTS = "lists"
SELECTION = "selection.json"
SHOWN = 30  # 表に示す項目の数。残りはその他の行にまとめる (R7)
GB = 1_000_000_000  # R8
MB = 1_000_000
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"  # 1 つのトリアージで作れる一覧は 26 個まで (R9)

LIST_KEYS = ("version", "letter", "created_at", "source", "dirs", "items")  # files.md の一覧のキーの表と同じ順序
ASDF_LIST_KEYS = LIST_KEYS + ("asdf",)  # asdf の一覧のキー
DOCKER_LIST_KEYS = LIST_KEYS + ("docker",)  # Docker の一覧のキー (項目のキーは、モジュール docker の定数 ITEM_EXTRA_KEYS)
DIR_KEYS = ("requested", "path", "status", "bytes", "error", "unreadable")
ITEM_KEYS = ("number", "path", "bytes", "unreadable")
ASDF_ITEM_KEYS = ITEM_KEYS + ("kind", "tool", "version", "references", "packages")  # asdf の一覧の項目のキー
SOURCE_KINDS = {"scan_dirs": (), "item": ("number", "path"), "asdf": ("number", "path"), "docker": ("number", "path")}
# asdf の一覧のキー asdf と、その search のキー (files.md の節「asdf の一覧」の表と同じ順序)
ASDF_KEYS = ("data_dir", "search", "modcache_errors", "package_errors")
SEARCH_KEYS = ("project_dirs", "legacy", "legacy_filenames", "ignored_env", "timeout_seconds", "timed_out", "unreadable",
               "failures")
PATH_ERROR_KEYS = ("path", "error")
SELECTION_KEYS = ("version", "items")
SELECTED_KEYS = ("number", "path", "bytes")
SELECTED_DOCKER_KEYS = ("number", "docker", "bytes")  # 選んだ項目の Docker の項目のキー (計画の KTD17)
SELECTED_DOCKER_REF_KEYS = ("kind", "key")  # 選んだ項目の Docker の項目のキー docker の中身
TABLE_HEADER = "| 番号 | パス | 使用量 | 判定 | 理由 |"
ASDF_TABLE_HEADER = "| 番号 | パス | 使用量 | 判定 | 理由 | グローバルなパッケージ |"  # 計画の R26
DOCKER_TABLE_HEADER = "| 番号 | 種類 | 名前 | Compose のプロジェクト | Docker の中の量 | 判定 | 理由 |"  # 計画の R28
UNKNOWN_SIZE = "不明"  # 量が不明の image の量の表示 (計画の R29)
DOCKER_NOTE = ("Docker の中の量は、docker system df が示す量 (有効数字 4 桁ほど) で、Docker Desktop の仮想マシンの中の量。"
               "Docker の項目を消して macOS で空く量は、Docker の中の量より少ないことがある (領域を確保しただけで書き込んで"
               "いない部分を、Docker は量に数えるため)。")  # 計画の R10・KTD13

_RUN_ID = re.compile(r"[0-9]{8}-[0-9]{6}\Z")
_NUMBER = re.compile(r"([A-Z])([1-9][0-9]*)\Z")
_LETTER = re.compile(r"[A-Z]\Z")
_RESTART = "このトリアージは使わずに、run start で新しいトリアージを始めて調べ直す"
DU_NOTE = "使用量は du で測った値で、APFS のクローンとハードリンクのために、消して空く量と一致しないことがある。"
ASDF_ENV_NOTE = ("シェルの環境変数 ASDF_<TOOL>_VERSION で指定した版は、参照として数えていない (シェルごとに違い、調べられない"
                 "ため)。")


class Rejected(Exception):
    """入力の誤りか、ファイルが無いか壊れている。errors は利用者に示す理由の配列。"""

    def __init__(self, errors):
        super().__init__("。".join(errors))
        self.errors = list(errors)


# --- 表示 -----------------------------------------------------------------------------------------------------------

def format_size(value):
    """使用量 (バイト) の表示。1 GB (1,000,000,000 バイト) 以上は GB、未満は MB で、どちらも小数 1 桁 (R8)。"""
    if value >= GB:
        return f"{value / GB:.1f} GB"
    return f"{value / MB:.1f} MB"


def display_path(path):
    """パスの表示。ホームディレクトリの下なら ~ で始まる形にし、UTF-8 として読めないバイトは \\xff の形にする (R6・KTD2)。"""
    text = records.display({"kind": "directory", "path": path})
    return text.encode("utf-8", errors="surrogateescape").decode("utf-8", errors="backslashreplace")


def code_span(text):
    """Markdown のコードの形。text の中のバッククォートより長いバッククォートで囲む。"""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * (longest + 1)
    padded = f" {text} " if text.startswith("`") or text.endswith("`") else text
    return f"{fence}{padded}{fence}"


def table_cell(text):
    """表のセルの文字列。| をエスケープし、改行を空白にする。"""
    return (text or "").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def judgment_label(result):
    """表に示す判定 (R6・R20)。判定の無い項目は「判定なし」。記録で決まった判定には、だれが決めたかと日付を添える。"""
    if result["judgment"] is None:
        return "判定なし"
    label = judge.JUDGMENT_LABELS[result["judgment"]]
    record = result["record"]
    if result["source"] == "record" and record is not None and record["judgment"] == result["judgment"]:
        who = judge.DECIDER_LABELS[record["decided_by"]]
        space = " " if who.isascii() else ""
        verb = "判定" if record["decided_by"] == "claude" else "記録"
        label += f" ({who}{space}が {record['decided_on']} に{verb})"
    return label


def command_text(command):
    """消すコマンドの表示。削除のシェルスクリプトで実行する形 (関数 commands.argv) を、引数ごとにシェルのクォートを付けて並べる
    (計画の KTD7)。UTF-8 として読めないバイトは \\xff の形にする。

    名前を 2 つ以上並べる docker volume rm (匿名ボリュームのまとまり) は、名前を並べずに数と行の数で示す (計画の R43)。
    """
    if command is None:
        return None
    if commands.is_batched(command):
        count, lines = len(command["names"]), len(commands.argv_lines(command))
        if lines == 1:
            return f"docker volume rm <名前 {count:,} 個>"
        return f"docker volume rm <名前 {count:,} 個を {commands.DOCKER_VOLUME_BATCH} 個ずつ {lines} 回>"
    text = " ".join(shlex.quote(word) for word in commands.argv(command))
    return text.encode("utf-8", errors="surrogateescape").decode("utf-8", errors="backslashreplace")


# --- トリアージ -----------------------------------------------------------------------------------------------------

def run_file(run, *parts):
    """保存先のディレクトリからの、トリアージのファイルの相対パス (store.read と Transaction.write に渡す)。"""
    return os.path.join(RUNS, run, *parts)


def check_run(run):
    """トリアージの ID の形と、トリアージのディレクトリがあることを確認する。合わなければ Rejected。"""
    if not isinstance(run, str) or not _RUN_ID.match(run):
        raise Rejected([f"トリアージの ID ({run!r}) が YYYYMMDD-HHMMSS の形でない"])
    if not os.path.isdir(os.path.join(store.home(), run_file(run))):
        raise Rejected([f"トリアージ {run} が無い (run start が出力したトリアージの ID を指定する)"])


def load_config():
    """設定を読む。返り値は (設定, 誤りの配列)。設定が無いか壊れていれば、設定は None で、誤りの配列にその理由を入れる。"""
    try:
        current = config.load()
    except store.Corrupt as e:
        return None, [str(e)]
    if current is None:
        return None, [f"設定 ({config.path()}) が無い。先に設定を作る"]
    return current, []


class Context:
    """判定に使う、設定・保護の一覧・判定表・記録。関数 load_context が作る。"""

    def __init__(self, current, records_):
        self.config = current
        self.timeout = current["timeout_seconds"]
        self.env = judge.environment(current)
        self.rows = judge.load_table()
        self.records = judge.DirectoryRecords(records_)
        self.all_records = list(records_)

    def judge_item(self, data, item):
        """一覧 data の項目 item の判定。asdf の一覧の項目は、一覧のファイルに保存した参照の探索の結果で判定する
        (計画の R25〜R27・KTD17)。Docker の一覧の項目は、モジュール docker が、保存した値とその時の記録から判定する
        (計画の R28〜R31)。ほかの一覧の項目は、git の worktree なら、モジュール worktree がその時のファイルと git ls-files の
        出力から判定する (計画の R36・KTD12)。"""
        if data["source"]["kind"] == "docker":
            return docker.judge_item(item, data["docker"], self.all_records)
        if data["source"]["kind"] == "asdf":
            def usage(_path):
                return self._asdf_usage(data, item)
        else:
            def usage(path):
                return worktree.judge(path, lambda shown: code_span(display_path(shown)), code_span, self.timeout)
        return judge.judge(item["path"], self.env, self.rows, self.records, usage)

    def _asdf_usage(self, data, item):
        """asdf の一覧の項目の判定。版は、ツールと版の組の「残す」の記録があれば「残す」にし (計画の KTD3)、無ければ参照の
        有無で決める。保護の一覧とディレクトリの記録の「残す」は、関数 judge.judge が先に調べる (計画の R13)。"""
        if item["kind"] == asdf.MODCACHE:
            return asdf.judge_modcache(item)
        target = {"kind": "asdf-version", "tool": item["tool"], "version": item["version"]}
        record = records.find(self.all_records, target)
        if record is not None and record["judgment"] == "keep":
            who = judge.DECIDER_LABELS[record["decided_by"]]
            reason = record["reason"] or f"{who}が {record['decided_on']} に {records.display(target)} を「残す」と記録した"
            return {"judgment": "keep", "reason": reason, "impact": None, "command": None, "process_names": [],
                    "source": "record", "record": {"path": item["path"], "decided_by": record["decided_by"],
                                                   "decided_on": record["decided_on"], "judgment": "keep"}}
        return asdf.judge_version(item, data["asdf"]["search"], lambda path: code_span(display_path(path)))


def load_context():
    """設定と記録を読む。無いか壊れていれば Rejected (設定と記録の誤りを一緒に示す)。"""
    current, errors = load_config()
    try:
        loaded = records.load()
    except store.Corrupt as e:
        errors.append(str(e))
    if errors:
        raise Rejected(errors)
    return Context(current, loaded)


def run_start(*, now=None):
    """サブコマンド run start。トリアージのディレクトリを作り、トリアージの ID を返す (KTD17)。"""
    _, errors = load_config()
    if errors:
        return {"status": "unsatisfied", "run": None, "created_at": None, "errors": errors}
    moment = now or datetime.datetime.now().astimezone()
    run = moment.strftime("%Y%m%d-%H%M%S")
    with store.transaction():
        os.makedirs(os.path.join(store.home(), RUNS), exist_ok=True)
        try:
            os.mkdir(os.path.join(store.home(), run_file(run)))
        except FileExistsError:
            return {"status": "unsatisfied", "run": None, "created_at": None,
                    "errors": [f"同じ秒に始めたトリアージ {run} がある。少し待ってから、もう一度 run start を実行する"]}
    return {"status": "ok", "run": run, "created_at": moment.isoformat(timespec="seconds"), "errors": []}


# --- 一覧のファイル -------------------------------------------------------------------------------------------------

def _paths_error(value, key):
    if not isinstance(value, list) or not all(isinstance(p, str) and os.path.isabs(p) for p in value):
        return f"{key} が、絶対パスの配列でない"
    return None


def _bytes_ok(value):
    return type(value) is int and value >= 0  # 真偽値 (int の派生) は誤りにする


def _dir_errors(index, value):
    where = f"dirs[{index}]"
    if not isinstance(value, dict) or set(value) != set(DIR_KEYS):
        return [f"{where} が、キー {'・'.join(DIR_KEYS)} だけを持つオブジェクトでない"]
    errors = []
    if not isinstance(value["requested"], str) or not isinstance(value["path"], str) or not os.path.isabs(value["path"]):
        errors.append(f"{where} の requested が文字列でないか、path が絶対パスでない")
    status = value["status"]
    if status == du_scan.STATUS_OK:
        if not _bytes_ok(value["bytes"]) or value["error"] is not None:
            errors.append(f"{where} の status が ok なのに、bytes が 0 以上の整数でないか、error が null でない")
    elif status in (du_scan.STATUS_TIMED_OUT, du_scan.STATUS_FAILED):
        if value["bytes"] is not None or not isinstance(value["error"], str) or value["unreadable"] != []:
            errors.append(f"{where} の status が {status} なのに、bytes が null でないか、error が文字列でないか、"
                          "unreadable が空でない")
    else:
        errors.append(f"{where} の status が ok・timed_out・failed のどれでもない")
    error = _paths_error(value["unreadable"], f"{where} の unreadable")
    if error:
        errors.append(error)
    return errors


def _is_name(value):
    return isinstance(value, str) and value != "" and "/" not in value and value not in (".", "..")


def _strings(value):
    return isinstance(value, list) and all(isinstance(text, str) for text in value)


def _asdf_item_errors(where, item):
    """asdf の一覧の項目の、ITEM_KEYS のほかのキーの誤りの配列 (files.md の節「asdf の一覧」)。"""
    errors = []
    if item["kind"] not in asdf.ITEM_KINDS:
        errors.append(f"{where} の kind が {'・'.join(asdf.ITEM_KINDS)} のどれでもない")
    if not _is_name(item["tool"]) or not _is_name(item["version"]):
        errors.append(f"{where} の tool か version が、/ を含まない空でない名前でない")
    error = _paths_error(item["references"], f"{where} の references")
    if error:
        errors.append(error)
    if not _strings(item["packages"]):
        errors.append(f"{where} の packages が、文字列の配列でない")
    return errors


def _path_errors_errors(value, key):
    if not isinstance(value, list) or not all(
            isinstance(entry, dict) and set(entry) == set(PATH_ERROR_KEYS) and isinstance(entry["path"], str)
            and os.path.isabs(entry["path"]) and isinstance(entry["error"], str) for entry in value):
        return [f"asdf の {key} が、キー path (絶対パス) と error (文字列) だけを持つオブジェクトの配列でない"]
    return []


def _asdf_errors(section):
    """asdf の一覧のキー asdf の中身の形の誤りの配列 (files.md の節「asdf の一覧」)。"""
    if not isinstance(section, dict) or set(section) != set(ASDF_KEYS):
        return [f"asdf が、キー {'・'.join(ASDF_KEYS)} だけを持つオブジェクトでない"]
    errors = []
    if not isinstance(section["data_dir"], str) or section["data_dir"] == "":
        errors.append("asdf の data_dir が空でない文字列でない")
    search = section["search"]
    if not isinstance(search, dict) or set(search) != set(SEARCH_KEYS):
        errors.append(f"asdf の search が、キー {'・'.join(SEARCH_KEYS)} だけを持つオブジェクトでない")
    else:
        if not _strings(search["project_dirs"]) or not _strings(search["ignored_env"]) or not _strings(search["failures"]):
            errors.append("asdf の search の project_dirs・ignored_env・failures が、文字列の配列でない")
        filenames = search["legacy_filenames"]
        if not isinstance(filenames, dict) or not all(_strings(names) for names in filenames.values()):
            errors.append("asdf の search の legacy_filenames が、文字列の配列を値に持つオブジェクトでない")
        if not isinstance(search["legacy"], bool) or not isinstance(search["timed_out"], bool):
            errors.append("asdf の search の legacy か timed_out が、真偽値でない")
        if type(search["timeout_seconds"]) is not int or search["timeout_seconds"] < 1:
            errors.append("asdf の search の timeout_seconds が、1 以上の整数でない")
        error = _paths_error(search["unreadable"], "asdf の search の unreadable")
        if error:
            errors.append(error)
    errors += _path_errors_errors(section["modcache_errors"], "modcache_errors")
    errors += _path_errors_errors(section["package_errors"], "package_errors")
    return errors


def is_docker_list(data):
    """一覧 data (一覧のファイルの中身) が Docker の一覧か。"""
    return data["source"]["kind"] == "docker"


def _docker_items_errors(items):
    """Docker の一覧の項目の配列の誤りの配列 (files.md の節「Docker の一覧」)。"""
    errors = []
    for index, item in enumerate(items):
        where = f"items[{index}]"
        errors += docker.item_errors(where, item)
        if isinstance(item, dict) and (type(item.get("number")) is not int or item["number"] != index + 1):
            errors.append(f"{where} の number が {index + 1} でない (番号は 1 から順に付ける)")
    return errors


def list_errors(data, letter=None):
    """一覧のファイルの中身の形の誤りの配列 (files.md の節「`lists/<英字>.json`」「asdf の一覧」「Docker の一覧」)。letter は
    ファイル名の英字。"""
    if not isinstance(data, dict):
        return ["JSON のオブジェクトでない"]
    source = data.get("source")
    is_asdf = isinstance(source, dict) and source.get("kind") == "asdf"
    is_docker = isinstance(source, dict) and source.get("kind") == "docker"
    keys = ASDF_LIST_KEYS if is_asdf else DOCKER_LIST_KEYS if is_docker else LIST_KEYS
    if set(data) != set(keys):
        return [f"キーが {'・'.join(keys)} でない"]
    errors = []
    if not isinstance(data["letter"], str) or not _LETTER.match(data["letter"]):
        errors.append("letter が A〜Z の 1 文字でない")
    elif letter is not None and data["letter"] != letter:
        errors.append(f"letter ({data['letter']}) が、ファイル名の英字 ({letter}) と違う")
    if not isinstance(data["created_at"], str):
        errors.append("created_at が文字列でない")
    else:
        try:
            datetime.datetime.fromisoformat(data["created_at"])
        except ValueError:
            errors.append("created_at が ISO 8601 の時刻でない")
    kind = source.get("kind") if isinstance(source, dict) else None
    if not isinstance(kind, str) or kind not in SOURCE_KINDS or set(source) != {"kind", *SOURCE_KINDS[kind]}:
        errors.append("source が、{\"kind\": \"scan_dirs\"} か、{\"kind\": \"item\" か \"asdf\" か \"docker\", \"number\", "
                      "\"path\"} の形でない")
    elif kind != "scan_dirs" and (not isinstance(source["number"], str) or not _NUMBER.match(source["number"])
                                  or not isinstance(source["path"], str) or not os.path.isabs(source["path"])):
        errors.append("source の number が番号の形でないか、path が絶対パスでない")
    if is_asdf:
        errors += _asdf_errors(data["asdf"])
    dirs = data["dirs"]
    if is_docker:
        errors += docker.section_errors(data["docker"])
        if dirs != []:
            errors.append("Docker の一覧の dirs が、空の配列でない")
        if not isinstance(data["items"], list):
            return errors + ["items が配列でない"]
        return errors + _docker_items_errors(data["items"])
    if not isinstance(dirs, list) or not dirs:
        errors.append("dirs が、1 つ以上の要素を持つ配列でない")
    else:
        for index, value in enumerate(dirs):
            errors += _dir_errors(index, value)
    items = data["items"]
    if not isinstance(items, list):
        return errors + ["items が配列でない"]
    paths = set()
    item_keys = ASDF_ITEM_KEYS if is_asdf else ITEM_KEYS
    for index, item in enumerate(items):
        where = f"items[{index}]"
        if not isinstance(item, dict) or set(item) != set(item_keys):
            errors.append(f"{where} が、キー {'・'.join(item_keys)} だけを持つオブジェクトでない")
            continue
        if is_asdf:
            errors += _asdf_item_errors(where, item)
        if type(item["number"]) is not int or item["number"] != index + 1:
            errors.append(f"{where} の number が {index + 1} でない (番号は 1 から順に付ける)")
        if not isinstance(item["path"], str) or not os.path.isabs(item["path"]):
            errors.append(f"{where} の path が絶対パスでない")
        elif item["path"] in paths:
            errors.append(f"{where} の path が、ほかの項目と同じ")
        else:
            paths.add(item["path"])
        if not _bytes_ok(item["bytes"]):
            errors.append(f"{where} の bytes が 0 以上の整数でない")
        error = _paths_error(item["unreadable"], f"{where} の unreadable")
        if error:
            errors.append(error)
    return errors


def _list_file(run, letter):
    return os.path.join(store.home(), run_file(run, LISTS, f"{letter}.json"))


def _load_list(run, letter):
    """一覧のファイルを読む。無ければ Rejected、壊れていれば新しいトリアージで調べ直すよう示す Rejected。"""
    try:
        data = store.read(run_file(run, LISTS, f"{letter}.json"))
    except store.Corrupt as e:
        raise Rejected([f"一覧 {letter} のファイルが壊れている ({e.reason})。{_RESTART}"]) from None
    if data is None:
        raise Rejected([f"トリアージ {run} に、一覧 {letter} は無い"])
    errors = list_errors(data, letter)
    if errors:
        raise Rejected([f"一覧 {letter} のファイルが壊れている ({'。'.join(errors)})。{_RESTART}"])
    return data


def _existing_letters(run):
    directory = os.path.join(store.home(), run_file(run, LISTS))
    try:
        names = os.listdir(directory)
    except FileNotFoundError:
        return []
    return sorted(name[0] for name in names if len(name) == 6 and name.endswith(".json") and _LETTER.match(name[0]))


def _next_letter(run):
    """次の一覧の英字。26 個 (A〜Z) を作り終えていれば Rejected (R9)。"""
    letters = _existing_letters(run)
    index = LETTERS.index(letters[-1]) + 1 if letters else 0
    if index >= len(LETTERS):
        raise Rejected([f"トリアージ {run} では、一覧を 26 個 (A〜Z) 作り終えたので、これ以上作らない。{_RESTART}"
                         "。今の選んだ項目は、新しいトリアージに引き継がない"])
    return LETTERS[index]


def _parse_number(text):
    match = _NUMBER.match(text) if isinstance(text, str) else None
    if not match:
        raise Rejected([f"番号 ({text!r}) が、大文字の英字 1 つと、先頭に 0 を付けない 1 以上の整数の形 (例: A3) でない"])
    return match[1], int(match[2])


class Lists:
    """1 つのトリアージの一覧のファイルを、必要になったときに 1 回だけ読む。"""

    def __init__(self, run):
        self.run = run
        self._loaded = {}

    def get(self, letter):
        if letter not in self._loaded:
            self._loaded[letter] = _load_list(self.run, letter)
        return self._loaded[letter]

    def resolve(self, numbers):
        """番号の配列を、(番号, 一覧の項目) の配列にする。形の誤りか存在しない番号が 1 つでもあれば、すべてを示す Rejected。"""
        resolved, errors = [], []
        for text in numbers:
            try:
                letter, number = _parse_number(text)
                items = self.get(letter)["items"]
            except Rejected as e:
                errors += e.errors
                continue
            if number > len(items):
                errors.append(f"番号 {text} は無い (一覧 {letter} は {letter}1〜{letter}{len(items)})" if items
                              else f"番号 {text} は無い (一覧 {letter} に項目は無い)")
                continue
            resolved.append((text, items[number - 1]))
        if errors:
            raise Rejected(list(dict.fromkeys(errors)))
        return resolved

    def judge(self, ctx, number, item):
        """番号 number の項目 item (関数 resolve か entry の返り値) の判定。項目の一覧のファイルを使う (asdf の一覧のため)。"""
        return ctx.judge_item(self.get(number[0]), item)

    def entry(self, number, path):
        """選んだ項目 (番号とパス) の、一覧の項目。番号の項目のパスが違えば Rejected (選んだ項目のファイルが壊れている)。"""
        letter, index = _parse_number(number)
        items = self.get(letter)["items"]
        if index > len(items) or items[index - 1].get("path") != path:
            raise Rejected([f"選んだ項目 {number} ({display_path(path)}) が、一覧 {letter} の項目と合わない。{_RESTART}"])
        return items[index - 1]

    def selected_entry(self, selected):
        """選んだ項目のファイルの要素 selected の、一覧の項目。Docker の項目は、種類と名前か ID で、ほかは パスで、一覧の項目と
        合うかを確認する。合わなければ Rejected (選んだ項目のファイルが壊れている)。"""
        if "docker" not in selected:
            return self.entry(selected["number"], selected["path"])
        number, ref = selected["number"], selected["docker"]
        letter, index = _parse_number(number)
        data = self.get(letter)
        items = data["items"]
        if (not is_docker_list(data) or index > len(items) or items[index - 1]["kind"] != ref["kind"]
                or docker.selection_key(items[index - 1]) != ref["key"]):
            raise Rejected([f"選んだ項目 {number} が、一覧 {letter} の Docker の項目と合わない。{_RESTART}"])
        return items[index - 1]

    def section(self, number):
        """番号 number の一覧が Docker の一覧なら、そのキー docker の中身。そうでなければ None。"""
        data = self.get(number[0])
        return data["docker"] if is_docker_list(data) else None


# --- 一覧を作る・示す -----------------------------------------------------------------------------------------------

def _dir_record(result):
    return {key: result[key] for key in DIR_KEYS}


def _create_list(run, source, results, now, items=None, section=None):
    """調べた結果から一覧を作って保存し、その中身を返す。項目は使用量の多い順、同じ使用量はパスの順 (R5)。

    items を省くと、結果の項目を一覧の項目にする。asdf の一覧は、版とキャッシュの項目を items に、キー asdf の中身を section
    に渡す。
    """
    if items is None:
        items = [item for result in results if result["status"] == du_scan.STATUS_OK for item in result["items"]]
    items = sorted(items, key=lambda item: (-item["bytes"], item["path"]))
    keys = ITEM_KEYS if section is None else ASDF_ITEM_KEYS
    moment = now or datetime.datetime.now().astimezone()
    with store.transaction() as tx:
        letter = _next_letter(run)  # du を実行している間に、ほかのプロセスが一覧を作ったことがあるので、ロックを取ってから決める
        data = {"version": store.VERSION, "letter": letter, "created_at": moment.isoformat(timespec="seconds"),
                "source": source, "dirs": [_dir_record(result) for result in results],
                "items": [{"number": index, **{key: item[key] for key in keys[1:]}, "unreadable": list(item["unreadable"])}
                          for index, item in enumerate(items, start=1)]}
        if section is not None:
            data["asdf"] = section
        tx.write(run_file(run, LISTS, f"{letter}.json"), data)
    return data


def _version_item(item, tool, version, references, packages):
    return {"path": item["path"], "bytes": item["bytes"], "unreadable": list(item["unreadable"]), "kind": asdf.VERSION,
            "tool": tool, "version": version, "references": references, "packages": packages}


def _create_asdf_list(run, ctx, number, entry, kind, now, clock):
    """asdf の一覧を作って保存し、その中身を返す (計画の R25〜R27・KTD10)。kind は、指定した項目の種類 ("installs" か "tool")。

    版の使用量を du で測り (installs は 2 つ下の階層、ツールのディレクトリは 1 つ下の階層)、参照を探し、判定が「消してよい」で
    ない Go の版に、モジュールのキャッシュの項目を足す。du が結果を出せなければ、一覧を作らない (計画の R4)。
    """
    scanned = du_scan.scan_directory(entry["path"], timeout=ctx.timeout, depth=2 if kind == "installs" else 1)
    if scanned["status"] != du_scan.STATUS_OK:
        raise Rejected([f"{number} ({display_path(entry['path'])}) の asdf の版を調べられなかったので、一覧を作らない "
                        f"({scanned['error']})"])
    found = asdf.search(ctx.env.asdf, home=ctx.env.home, project_dirs=ctx.config["project_dirs"], timeout=ctx.timeout,
                        clock=clock)
    section = {"data_dir": ctx.env.asdf.data_dir, "search": found["record"], "modcache_errors": [], "package_errors": []}
    versions = []
    for item in scanned["items"]:
        tool, version = os.path.basename(os.path.dirname(item["path"])), os.path.basename(item["path"])
        names, error = asdf.packages(item["path"], tool)
        if error:
            section["package_errors"].append({"path": item["path"], "error": error})
        versions.append(_version_item(item, tool, version, found["references"].get((tool, version), []), names))
    source = {"kind": "asdf", "number": number, "path": entry["path"]}
    provisional = {"source": source, "asdf": section}
    caches = []
    for item in versions:
        if item["tool"] != asdf.GOLANG or ctx.judge_item(provisional, item)["judgment"] == "deletable":
            continue
        path = asdf.modcache(item["path"])
        if path is None:
            continue
        go = asdf.go_executable(item["path"])
        if not os.path.isfile(go) or not os.access(go, os.X_OK):
            section["modcache_errors"].append({"path": path, "error": f"版の go の実行ファイル ({display_path(go)}) が無い"})
            continue
        measured = du_scan.scan_directory(path, timeout=ctx.timeout)
        if measured["status"] != du_scan.STATUS_OK:
            section["modcache_errors"].append({"path": path, "error": measured["error"]})
            continue
        unreadable = [p for child in measured["items"] for p in child["unreadable"]] + measured["unreadable"]
        caches.append({"path": measured["path"], "bytes": measured["bytes"], "unreadable": unreadable,
                       "kind": asdf.MODCACHE, "tool": item["tool"], "version": item["version"], "references": [],
                       "packages": []})
    return _create_list(run, source, [scanned], now, items=versions + caches, section=section)


def _create_docker_list(run, ctx, number, entry, now, clock):
    """Docker の一覧を作って保存し、その中身を返す (計画の R28〜R32・KTD11・KTD17)。項目は Docker の中の量の多い順で、量が
    不明の image は最後 (計画の R29)。Docker を調べられなければ、モジュール docker の Unavailable か Failed を送出する。"""
    section, items = docker.survey(timeout=ctx.timeout, clock=clock, all_records=ctx.all_records)
    items = sorted(items, key=docker.sort_key)
    source = {"kind": "docker", "number": number, "path": entry["path"]}
    moment = now or datetime.datetime.now().astimezone()
    with store.transaction() as tx:
        letter = _next_letter(run)  # 調べている間に、ほかのプロセスが一覧を作ったことがあるので、ロックを取ってから決める
        data = {"version": store.VERSION, "letter": letter, "created_at": moment.isoformat(timespec="seconds"),
                "source": source, "dirs": [], "items": [{"number": index, **item} for index, item in enumerate(items, 1)],
                "docker": section}
        tx.write(run_file(run, LISTS, f"{letter}.json"), data)
    return data


def _number(letter, item):
    return f"{letter}{item['number']}"


def size_text(value):
    """量の表示。量が不明 (None。計画の R29) なら「不明」。"""
    return UNKNOWN_SIZE if value is None else format_size(value)


def known_bytes(items):
    """項目の量の合計。量が不明の項目 (計画の R29) は入れない。"""
    return sum(item["bytes"] for item in items if item["bytes"] is not None)


def _docker_view(item, section):
    """Docker の項目の、種類・名前・ID・タグ・Compose のプロジェクトなど (計画の R28)。匿名ボリュームのまとまりは、中の名前を
    含めず、数だけを示す。名前を出力するたびに、会話に入る量が多くなるため。"""
    view = {"kind": item["kind"], "kind_label": docker.kind_label(item), "name": docker.name_text(item, section)}
    view.update({key: item[key] for key in docker.ITEM_EXTRA_KEYS[item["kind"]] if key != "members"})
    if item["kind"] == docker.ANONYMOUS_VOLUMES:
        view["count"] = len(item["members"])
    return view


def docker_item_view(number, item, result, section):
    """出力の Docker の項目。パスの代わりに、項目を示す文字列 (display) と Docker の項目の中身 (docker) を含める。"""
    return {"number": number, "path": None, "display": docker.display(item, section), "bytes": item["bytes"],
            "size": size_text(item["bytes"]), "judgment": result["judgment"], "judgment_label": judgment_label(result),
            "reason": result["reason"], "record": result["record"], "impact": result["impact"],
            "command": result["command"], "command_text": command_text(result["command"]), "process_names": [],
            "dedicated_list": None, "asdf": None, "docker": _docker_view(item, section), "unreadable_count": 0}


def any_item_view(data, number, item, result):
    """一覧 data の項目の、出力の項目。Docker の一覧なら関数 docker_item_view、ほかは関数 item_view。"""
    if is_docker_list(data):
        return docker_item_view(number, item, result, data["docker"])
    return item_view(number, item, result)


def item_view(number, item, result):
    """出力の項目。表に出さない影響と消すコマンドも含める (R6)。"""
    return {"number": number, "path": item["path"], "display": display_path(item["path"]), "bytes": item["bytes"],
            "size": format_size(item["bytes"]), "judgment": result["judgment"], "judgment_label": judgment_label(result),
            "reason": result["reason"], "record": result["record"], "impact": result["impact"],
            "command": result["command"], "command_text": command_text(result["command"]),
            "process_names": list(result["process_names"]), "dedicated_list": result["dedicated_list"],
            "asdf": _asdf_view(item), "docker": None, "unreadable_count": len(item["unreadable"])}


def _asdf_view(item):
    """asdf の一覧の項目の、種類・ツール・版・参照しているファイルのすべてのパス・グローバルなパッケージのすべての名前
    (計画の R26)。asdf の一覧の項目でなければ None。"""
    if "kind" not in item:
        return None
    return {"kind": item["kind"], "tool": item["tool"], "version": item["version"],
            "references": [display_path(path) for path in item["references"]], "packages": list(item["packages"])}


def _table(letter, shown, others, *, packages=False):
    """一覧の表。packages が真なら、asdf の一覧の表として、列「グローバルなパッケージ」を足す (計画の R26)。"""
    lines = [ASDF_TABLE_HEADER if packages else TABLE_HEADER, "| --- " * (6 if packages else 5) + "|"]
    for item, result in shown:
        extra = f" {table_cell(asdf.packages_text(item['packages']))} |" if packages else ""
        lines.append(f"| {_number(letter, item)} | {table_cell(code_span(display_path(item['path'])))} | {format_size(item['bytes'])} | "
                     f"{table_cell(judgment_label(result))} | {table_cell(result['reason'])} |{extra}")
    if others:
        total = sum(item["bytes"] for item, _ in others)
        lines.append(f"| | その他 {len(others)} 項目 | 合計 {format_size(total)} | | |" + (" |" if packages else ""))
    return "\n".join(lines)


def _dir_notes(data):
    """調べたディレクトリごとの注記。使用量と、項目に入らない使用量 (直下のファイルなど。R5)、結果を出せなかった理由 (R4)。"""
    notes = []
    for result in data["dirs"]:
        shown = code_span(display_path(result["path"]))
        if result["status"] != du_scan.STATUS_OK:
            notes.append(f"{shown} は一覧に入れていない ({result['error']})。")
            continue
        prefix = result["path"].rstrip("/") + "/"
        inside = sum(item["bytes"] for item in data["items"]
                     if item["path"].startswith(prefix) and "/" not in item["path"][len(prefix):])
        note = f"{shown} は {format_size(result['bytes'])}。"
        rest = max(0, result["bytes"] - inside)
        if format_size(rest) != format_size(0):  # 0.0 MB と示すだけの差 (ディレクトリ自身の大きさなど) は示さない
            note += f"うち {format_size(rest)} は項目に入らない (直下のファイルなど。du -d 1 はディレクトリだけを項目にするため)。"
        notes.append(note)
    return notes


def _unreadable_notes(letter, data, shown, others):
    """読めなかったディレクトリの注記 (KTD4)。読めなかったパスそのものは示さない。"""
    notes = []
    numbers = [_number(letter, item) for item, _ in shown if item["unreadable"]]
    hidden = sum(1 for item, _ in others if item["unreadable"])
    if numbers or hidden:
        if numbers:
            text = f"読めなかったディレクトリを含む項目: {'・'.join(numbers)}。"
            if hidden:
                text += f"その他の行にも {hidden} 項目ある。"
        else:
            text = f"その他の行の {hidden} 項目は、読めなかったディレクトリを含む。"
        notes.append(text + "これらの項目の使用量は、実際より少ない。読めなかったパスは、依頼すると示す。")
    unmapped = sum(len(result["unreadable"]) for result in data["dirs"])
    if unmapped:
        notes.append(f"どの項目にも入らない読めなかったディレクトリが {unmapped} 個ある。使用量を測れないので、表にも、"
                     "調べたディレクトリの使用量にも入っていない。")
    return notes


def _asdf_scope_note(search):
    """参照を探した範囲の注記 (計画の R23・R24)。"""
    dirs = "・".join(code_span(value) for value in search["project_dirs"])
    text = (f"参照を探した範囲: {code_span('~/.tool-versions')} と、プロジェクトのディレクトリ ({dirs}) の下とその親の "
            f"{code_span('.tool-versions')}、プロジェクトのディレクトリの下の {code_span('pyvenv.cfg')} (ディレクトリ "
            f"{code_span('.git')}・{code_span('node_modules')} と、Python の仮想環境の下は探していない)。")
    names = sorted({name for values in search["legacy_filenames"].values() for name in values})
    if not search["legacy"]:
        text += (f"{code_span('~/.asdfrc')} に {code_span('legacy_version_file = yes')} が無いので、{code_span('.nvmrc')} "
                 "などのほかのツールの版のファイルは読んでいない。")
    elif names:
        text += f"ほかのツールの版のファイル ({'・'.join(code_span(name) for name in names)}) も、同じ範囲で読んだ。"
    else:
        text += ("ほかのツールの版のファイルを読む設定だが、ファイルの名前を挙げたプラグインは無かった。")
    return text


def _asdf_notes(data):
    """asdf の一覧の注記 (計画の KTD10)。参照を探した範囲・探索を完了しなかったこと・キャッシュ・読んでいない環境変数。"""
    section = data["asdf"]
    search = section["search"]
    notes = [f"{code_span(display_path(result['path']))} は {format_size(result['bytes'])}。" for result in data["dirs"]
             if result["status"] == du_scan.STATUS_OK]
    notes.append(_asdf_scope_note(search))
    incomplete = "どの版も「消してよい」にせず「確認が要る」にした。"
    if search["timed_out"]:
        notes.append(f"参照の探索が、時間の上限 ({search['timeout_seconds']} 秒) までに完了しなかった。{incomplete}")
    if search["unreadable"]:
        notes.append(f"参照の探索で、読めなかったディレクトリかファイルが {len(search['unreadable'])} 個ある。{incomplete}"
                     "読めなかったパスは、依頼すると示す。")
    if search["failures"]:
        notes.append(f"参照の探索で、次のものを読めなかった。{incomplete}" + "".join(f" {text}。" for text in search["failures"]))
    caches = [item for item in data["items"] if item["kind"] == asdf.MODCACHE]
    if caches:
        numbers = "・".join(_number(data["letter"], item) for item in caches)
        notes.append(f"Go の版の使用量は、その版のモジュールのキャッシュ ({numbers}) を含む。版とキャッシュの両方は選べない "
                     "(キャッシュは版の下のディレクトリのため)。")
    for entry in section["modcache_errors"]:
        notes.append(f"{code_span(display_path(entry['path']))} (Go のモジュールのキャッシュ) は、項目にしていない ({entry['error']})。")
    for entry in section["package_errors"]:
        notes.append(f"{code_span(display_path(entry['path']))} のグローバルなパッケージを読めなかった ({entry['error']})。"
                     "表のグローバルなパッケージは空になっている。")
    for name in search["ignored_env"]:
        notes.append(f"環境変数 {name} が設定されているが、読んでいない ({code_span('~/.asdfrc')} と "
                     f"{code_span('.tool-versions')} だけを読む)。")
    notes.append(ASDF_ENV_NOTE)
    return notes


def _deletable(judged):
    return [(item, result) for item, result in judged if result["judgment"] == "deletable"]


def _deletable_note(letter, judged, all_items):
    """「消してよい」の項目をすべて選ぶ選び方の注記 (R11)。

    まとめて選ぶのは番号が 1〜30 の項目 (--all を付けない表の項目) の「消してよい」で、31 番目以降 (その他の行の項目) は、
    そのことも依頼されたときだけ選ぶ (関数 select_add の範囲)。表示している項目では数えない。--all で 31 項目以上を示すと、
    表にその他の行が無く、表の項目と選ぶ範囲が違うため。そのときは、範囲を番号で書く。
    """
    visible, hidden = _deletable(judged[:SHOWN]), _deletable(judged[SHOWN:])
    if not visible and not hidden:
        return []
    if all_items and len(judged) > SHOWN:
        first, rest = f" {letter}1〜{letter}{SHOWN} の", f"{letter}{SHOWN + 1} 以降の"  # 英数字の前に空白を入れる
    else:
        first, rest = "表の", "その他の行の"
    text = ""
    if visible:
        text = (f"一覧 {letter} の{first}「消してよい」の項目 ({_count_text([item for item, _ in visible])}) は、"
                "依頼すればまとめて選べる。")
    if hidden:
        text += (f"{rest}「消してよい」の項目 ({_count_text([item for item, _ in hidden])}) は、そのことも依頼したとき"
                 "だけ選ぶ。")
    return [text]


def _count_text(items):
    """項目の数と合計の文字列。量が不明の項目 (計画の R29) は合計に入れず、その数を添える。"""
    unknown = sum(1 for item in items if item["bytes"] is None)
    text = f"{len(items)} 項目・合計 {format_size(known_bytes(items))}"
    return text + (f"。うち {unknown} 項目は量が不明で、合計に入れていない" if unknown else "")


def _unreadable_view(letter, data, shown):
    """読めなかったパス (KTD4)。search は、asdf の一覧の参照の探索で読めなかったディレクトリとファイル (計画の KTD10)。"""
    search = data["asdf"]["search"]["unreadable"] if "asdf" in data else []
    return {"items": [{"number": _number(letter, item), "display": display_path(item["path"]),
                       "paths": [display_path(path) for path in item["unreadable"]]}
                      for item, _ in shown if item["unreadable"]],
            "unmapped": [display_path(path) for result in data["dirs"] for path in result["unreadable"]],
            "search": [display_path(path) for path in search]}


def _source_view(source):
    if source["kind"] != "scan_dirs":
        return {**source, "display": display_path(source["path"])}
    return dict(source)


_EMPTY_VIEW = {"letter": None, "created_at": None, "source": None, "table": None, "notes": [], "items": [], "others": None,
               "unreadable": None}


def _docker_table(letter, section, shown, others):
    """Docker の一覧の表 (計画の R28)。列は、番号・種類・名前・Compose のプロジェクト・Docker の中の量・判定・理由。"""
    lines = [DOCKER_TABLE_HEADER, "| --- " * 7 + "|"]
    for item, result in shown:
        name = docker.name_text(item, section)
        if item["kind"] in (docker.VOLUME, docker.IMAGE, docker.CONTAINER):
            name = code_span(name)
        cells = [_number(letter, item), docker.kind_label(item), name, docker.project_text(item), size_text(item["bytes"]),
                 judgment_label(result), result["reason"]]
        lines.append("| " + " | ".join(table_cell(cell) for cell in cells) + " |")
    if others:
        items = [item for item, _ in others]
        unknown = sum(1 for item in items if item["bytes"] is None)
        total = f"合計 {format_size(known_bytes(items))}" + (f" (ほかに量が不明 {unknown} 項目)" if unknown else "")
        lines.append(f"| | その他 {len(others)} 項目 | | | {total} | | |")
    return "\n".join(lines)


def _project_note(data):
    """Compose のプロジェクトごとの、使われていない名前付きのボリュームと停止しているコンテナの数と合計の注記 (計画の R28)。"""
    groups = {}
    for item in data["items"]:
        unused_named = item["kind"] == docker.VOLUME and not item["anonymous"] and item["links"] == 0
        stopped = item["kind"] == docker.CONTAINER and item["state"] in docker.STOPPED_STATES
        if not unused_named and not stopped:
            continue
        entry = groups.setdefault(item["project"], [0, 0])
        entry[0] += 1
        entry[1] += item["bytes"]
    if not groups:
        return []
    ordered = sorted(groups.items(), key=lambda pair: (-pair[1][1], pair[0] is None, pair[0] or ""))
    parts = [f"{code_span(project) if project else docker.NO_PROJECT} ({count} 項目・{format_size(total)})"
             for project, (count, total) in ordered]
    return ["Compose のプロジェクトごとの、使われていない名前付きのボリュームと停止しているコンテナ: " + "・".join(parts) + "。"]


def _docker_notes(data, judged):
    """Docker の一覧の注記 (計画の R10・R28〜R30・KTD11)。"""
    letter, section = data["letter"], data["docker"]
    notes = [DOCKER_NOTE]
    unknown = [_number(letter, item) for item, _ in judged if item["bytes"] is None]
    if unknown:
        notes.append(f"image の {'・'.join(unknown)} は、量が不明 (Docker が示した、その image だけが使っている量が負"
                     "だったため)。並べ方では最後にし、合計に入れていない。")
    for item, _ in judged:
        if item["kind"] == docker.ANONYMOUS_VOLUMES:
            notes.append(f"{_number(letter, item)} は、一覧を作った時に使われていなかった匿名ボリューム "
                         f"{len(item['members']):,} 個のまとまり。一部だけは選べない。中の名前は、削除のシェルスクリプトに書く。")
        if item["kind"] == docker.BUILD_CACHE:
            notes.append(f"{_number(letter, item)} の量は、builder {code_span(section['context'])} のビルドキャッシュのうち、"
                         "使われていないものの合計。--all を付けずに消すので、空く量はこれより少ないことがある。")
    return notes + _project_note(data)


def _view(data, ctx, *, all_items=False, unreadable=False):
    """一覧の出力。判定は、その時の設定・記録・判定表から求める (KTD17)。"""
    letter = data["letter"]
    judged = [(item, ctx.judge_item(data, item)) for item in data["items"]]
    shown, others = (judged, []) if all_items else (judged[:SHOWN], judged[SHOWN:])
    hidden_deletable = _deletable(others)
    if is_docker_list(data):
        notes = _docker_notes(data, judged) + _deletable_note(letter, judged, all_items)
        table = _docker_table(letter, data["docker"], shown, others)
        unreadable_view = {"items": [], "unmapped": [], "search": []}
    else:
        is_asdf = data["source"]["kind"] == "asdf"
        head = _asdf_notes(data) if is_asdf else _dir_notes(data)
        notes = head + _unreadable_notes(letter, data, shown, others) + [DU_NOTE] + _deletable_note(letter, judged, all_items)
        table = _table(letter, shown, others, packages=is_asdf)
        unreadable_view = _unreadable_view(letter, data, shown) if unreadable else None
    return {"letter": letter, "created_at": data["created_at"], "source": _source_view(data["source"]),
            "table": table, "notes": notes,
            "items": [any_item_view(data, _number(letter, item), item, result) for item, result in shown],
            "others": {"count": len(others), "bytes": known_bytes([item for item, _ in others]),
                       "size": format_size(known_bytes([item for item, _ in others])),
                       "unknown_count": sum(1 for item, _ in others if item["bytes"] is None),
                       "deletable_count": len(hidden_deletable),
                       "deletable_bytes": known_bytes([item for item, _ in hidden_deletable]),
                       "unreadable_count": sum(1 for item, _ in others if item.get("unreadable"))} if others else None,
            "unreadable": unreadable_view if unreadable else None}


def scan(run, item=None, *, now=None, clock=time.monotonic):
    """サブコマンド scan。item (番号) が無ければ、設定の調べるディレクトリを調べて最初の一覧を作る。item があれば、その項目の
    1 つ下の階層を調べて一覧を作る。asdf のデータの場所の installs かツールのディレクトリなら、asdf の一覧を作る (計画の R26)。
    判定表の Docker Desktop の行の項目なら、Docker の一覧を作る (計画の R28〜R32)。ほかの専用の一覧の項目 (KTD5) なら、一覧を
    作らずに専用の一覧の種類を返す (アプリの worktree は、スキルが MCP ツールで案内する。計画の R34)。clock は、asdf の参照の探索と Docker の調査の時間の上限に使う時計。

    Docker Desktop が起動していないときと、Docker Desktop ではない Docker Engine のときは、一覧を作らずに docker_unavailable に
    理由を入れ、status を ok にする (計画の R32)。

    同じものをもう一度調べると、そのたびに新しい一覧を作る (R5)。結果を出せた調べるディレクトリが無いときと、項目の下の階層を
    調べて結果を出せなかったときは、一覧を作らない (R4)。
    """
    base = {"run": run, "dedicated_list": None, "item": None, "docker_unavailable": None}
    try:
        check_run(run)
        ctx = load_context()
        if item is None:
            _next_letter(run)  # du を実行する前に、一覧を作れるかを確かめる
            results = du_scan.scan_directories(ctx.config["scan_dirs"], timeout=ctx.timeout)
            if not any(result["status"] == du_scan.STATUS_OK for result in results):
                raise Rejected(["どの調べるディレクトリも結果を出せなかったので、一覧を作らない"]
                                + [f"{display_path(result['path'])}: {result['error']}" for result in results])
            source = {"kind": "scan_dirs"}
        else:
            lists = Lists(run)
            [(number, entry)] = lists.resolve([item])
            if lists.section(number) is not None:
                raise Rejected([f"{number} は Docker の一覧の項目で、下の階層は無い"])
            result = lists.judge(ctx, number, entry)
            base["item"] = item_view(number, entry, result)
            if result["dedicated_list"] == "docker":
                _next_letter(run)
                try:
                    data = _create_docker_list(run, ctx, number, entry, now, clock)
                except docker.Unavailable as e:
                    return {"status": "ok", **base, "dedicated_list": "docker", **_EMPTY_VIEW,
                            "docker_unavailable": f"{e}。Docker の一覧は作らない", "errors": []}
                except docker.Failed as e:
                    raise Rejected([f"{number} ({display_path(entry['path'])}) の Docker の中身を調べられなかったので、"
                                    f"一覧を作らない ({e})"]) from None
                return {"status": "ok", **base, "dedicated_list": "docker", **_view(data, ctx), "errors": []}
            kind = ctx.env.asdf.kind(os.path.realpath(entry["path"]))
            if result["dedicated_list"] == "asdf" and kind is not None:
                _next_letter(run)
                data = _create_asdf_list(run, ctx, number, entry, kind, now, clock)
                return {"status": "ok", **base, "dedicated_list": "asdf", **_view(data, ctx), "errors": []}
            if result["dedicated_list"] is not None:
                return {"status": "ok", **base, "dedicated_list": result["dedicated_list"], **_EMPTY_VIEW, "errors": []}
            _next_letter(run)
            scanned = du_scan.scan_directory(entry["path"], timeout=ctx.timeout)
            if scanned["status"] != du_scan.STATUS_OK:
                raise Rejected([f"{number} ({display_path(entry['path'])}) の下の階層を調べられなかったので、一覧を作らない "
                                 f"({scanned['error']})"])
            results = [scanned]
            source = {"kind": "item", "number": number, "path": entry["path"]}
        data = _create_list(run, source, results, now)
        return {"status": "ok", **base, **_view(data, ctx), "errors": []}
    except Rejected as e:
        return {"status": "unsatisfied", **base, **_EMPTY_VIEW, "errors": e.errors}


def show(run, letter, *, all_items=False, unreadable=False):
    """サブコマンド list show。一覧を、その時の判定と一緒に示す。all_items が真ならその他の行にまとめずにすべての項目を、
    unreadable が真なら読めなかったパスも出力する (R7・KTD4)。"""
    try:
        check_run(run)
        if not isinstance(letter, str) or not _LETTER.match(letter):
            raise Rejected([f"一覧の英字 ({letter!r}) が、大文字の英字 1 つでない"])
        ctx = load_context()
        data = _load_list(run, letter)
        return {"status": "ok", "run": run, **_view(data, ctx, all_items=all_items, unreadable=unreadable), "errors": []}
    except Rejected as e:
        return {"status": "unsatisfied", "run": run, **_EMPTY_VIEW, "errors": e.errors}


# --- 選んだ項目 -----------------------------------------------------------------------------------------------------

def _docker_selected_errors(where, item):
    """選んだ項目の Docker の項目の誤りの配列 (files.md の節「`selection.json`」)。"""
    errors = []
    ref = item["docker"]
    if (not isinstance(ref, dict) or set(ref) != set(SELECTED_DOCKER_REF_KEYS) or ref["kind"] not in docker.ITEM_KINDS
            or not isinstance(ref["key"], str)):
        errors.append(f"{where} の docker が、キー kind (Docker の項目の種類) と key (文字列) だけを持つオブジェクトでない")
    if item["bytes"] is not None and not _bytes_ok(item["bytes"]):
        errors.append(f"{where} の bytes が 0 以上の整数か null でない")
    return errors


def selection_errors(data):
    """選んだ項目のファイルの中身の形の誤りの配列 (files.md の節「`selection.json`」)。

    ディレクトリの項目は、キー number・path・bytes を持ち、パスで区別する。Docker の項目は、キー number・docker・bytes を持ち、
    番号で区別する。Docker の項目は、どれも同じ Docker の一覧のもの (計画の R10)。
    """
    if not isinstance(data, dict) or set(data) != set(SELECTION_KEYS):
        return [f"キーが {'・'.join(SELECTION_KEYS)} のオブジェクトでない"]
    items = data["items"]
    if not isinstance(items, list):
        return ["items が配列でない"]
    errors, paths, numbers, letters = [], [], set(), set()
    for index, item in enumerate(items):
        where = f"items[{index}]"
        is_docker = isinstance(item, dict) and "docker" in item
        keys = SELECTED_DOCKER_KEYS if is_docker else SELECTED_KEYS
        if not isinstance(item, dict) or set(item) != set(keys):
            errors.append(f"{where} が、キー {'・'.join(SELECTED_KEYS)} か、キー {'・'.join(SELECTED_DOCKER_KEYS)} だけを"
                          "持つオブジェクトでない")
            continue
        if not isinstance(item["number"], str) or not _NUMBER.match(item["number"]):
            errors.append(f"{where} の number が番号の形でない")
            continue
        if is_docker:
            errors += _docker_selected_errors(where, item)
            if item["number"] in numbers:
                errors.append(f"{where} の number が、ほかの項目と同じ")
            numbers.add(item["number"])
            letters.add(item["number"][0])
            continue
        if not isinstance(item["path"], str) or not os.path.isabs(item["path"]):
            errors.append(f"{where} の path が絶対パスでない")
            continue
        if not _bytes_ok(item["bytes"]):
            errors.append(f"{where} の bytes が 0 以上の整数でない")
        for other in paths:
            if other == item["path"]:
                errors.append(f"{where} の path が、ほかの項目と同じ")
            elif _is_under(item["path"], other) or _is_under(other, item["path"]):
                errors.append(f"{where} の path が、ほかの項目の親か子")
        paths.append(item["path"])
    if len(letters) > 1:
        errors.append(f"Docker の項目が、2 つ以上の一覧 ({'・'.join(sorted(letters))}) のもの")
    return errors


def _check_selection(data):
    """store が読んだ選んだ項目のファイルを確認し、項目の配列を返す。無ければ空の配列。壊れていれば Rejected。"""
    if data is None:
        return []
    errors = selection_errors(data)
    if errors:
        raise Rejected([f"選んだ項目のファイルが壊れている ({'。'.join(errors)})。{_RESTART}"])
    return data["items"]


def read_selection(run, tx=None):
    try:
        data = tx.read(run_file(run, SELECTION)) if tx is not None else store.read(run_file(run, SELECTION))
    except store.Corrupt as e:
        raise Rejected([f"選んだ項目のファイルが壊れている ({e.reason})。{_RESTART}"]) from None
    return _check_selection(data)


def _is_under(child, parent):
    """パス child が parent より下にあるか (パスの文字列で比べる。一覧の項目は du が出したパスなので、同じ形で比べられる)。"""
    return child.startswith(parent.rstrip("/") + "/")


def is_docker_selected(selected):
    """選んだ項目のファイルの要素 selected が、Docker の項目か。"""
    return "docker" in selected


def _summary(items):
    """選んだ項目の数と合計。Docker の項目は入れない (計画の R10。Docker の項目は関数 docker_summary)。"""
    items = [item for item in items if not is_docker_selected(item)]
    total = sum(item["bytes"] for item in items)
    return {"count": len(items), "bytes": total, "size": format_size(total)}


def docker_summary(items):
    """選んだ項目のうち、Docker の項目の数と Docker の中の量の合計と注記 (計画の R10)。量が不明の image は、合計に入れずに数を
    示す (計画の R29)。Docker の項目が無ければ None。"""
    items = [item for item in items if is_docker_selected(item)]
    if not items:
        return None
    total = known_bytes(items)
    return {"count": len(items), "bytes": total, "size": format_size(total),
            "unknown_count": sum(1 for item in items if item["bytes"] is None), "note": DOCKER_NOTE}


def _short(number, path):
    return {"number": number, "display": display_path(path)}


def blockers_without_search(path, result, ctx):
    """選べない理由のうち、下の探索 (関数 judge.below_blockers) のほかのものの配列 (R12・KTD5)。保護の一覧の項目・判定が
    「残す」・判定なし・保護の一覧の場所を含む・「残す」の項目を含む、の順に調べ、前の理由があれば後の理由は調べない。
    時間がかからないので、script create がロックの中でもう一度行う。"""
    found = judge.protected_blockers(path, ctx.env)
    if found:
        return found
    if result["judgment"] == "keep":
        return [{"kind": "keep", "path": path, "reason": f"判定が「残す」({result['reason']})"}]
    if result["judgment"] is None:
        return [{"kind": "unjudged", "path": path,
                 "reason": "判定なし (Claude が調べて判定を記録してから選ぶ。消すコマンドが決まっていないため)"}]
    return judge.contained_blockers(path, ctx.env) or judge.keep_blockers(path, ctx.env, ctx.rows, ctx.records)


def app_worktree_blocked(found):
    """選べない理由の配列 found に、アプリの worktree の案内 (計画の R34) の対象になる理由があるか。"""
    return any(blocker["kind"] in judge.APP_WORKTREE_BLOCKERS for blocker in found)


def rejected_item(short, reasons, app_worktree=False):
    """出力の、選ばなかった項目 (select add の rejected) と入れなかった項目 (script create の excluded) の要素。
    app_worktree は、アプリの worktree の案内の対象か。スクリプトは MCP ツールを呼び出さないので、スキルが案内を始める
    (計画の R34・KTD12)。"""
    return {**short, "reasons": reasons, "app_worktree": app_worktree}


def blockers(path, result, ctx, clock):
    """選べない理由の配列 (R12・KTD5)。関数 blockers_without_search の理由が無ければ、最後に下を探す (時間がかかるため)。"""
    return blockers_without_search(path, result, ctx) or judge.below_blockers(path, timeout=ctx.timeout, clock=clock)


def docker_blockers(result):
    """Docker の項目を選べない理由の配列 (計画の R12)。判定が「残す」のときだけ選べない。パスが無いので、親子の関係・保護の
    一覧の場所を含むか・下の探索は調べない。"""
    if result["judgment"] == "keep":
        return [{"kind": "keep", "path": None, "reason": f"判定が「残す」({result['reason']})"}]
    return []


def _docker_conflict(selected, number):
    """Docker の項目 number を選ぶときに、ほかの Docker の一覧の項目を選んでいれば、それらの番号の配列 (計画の R10)。"""
    return [s["number"] for s in selected if is_docker_selected(s) and s["number"][0] != number[0]]


def _conflict_reason(conflict):
    letter = conflict[0][0]
    return (f"ほかの Docker の一覧 {letter} の項目 ({'・'.join(conflict)}) を選んでいる。選んだ項目に入れられる Docker の項目は、"
            "1 つの Docker の一覧のものだけ。この一覧から選ぶなら、先に select remove でそれらを外す")


def _parent(path, selected):
    """選んだ項目のうち、パス path の親のディレクトリの項目。無ければ None。Docker の項目は親にならない。"""
    return next((s for s in selected if not is_docker_selected(s) and _is_under(path, s["path"])), None)


def _same(selected, number, item):
    """選んだ項目のファイルの要素 selected が、番号 number の一覧の項目 item と同じ項目か。Docker の項目は番号で、ディレクトリの
    項目はパスで比べる (Docker の項目は 1 つの Docker の一覧のものだけなので、番号で区別できる)。"""
    if is_docker_selected(selected):
        return "path" not in item and selected["number"] == number
    return "path" in item and selected["path"] == item["path"]


def _stored(number, item):
    """選んだ項目のファイルの要素。"""
    if "path" not in item:
        return {"number": number, "docker": {"kind": item["kind"], "key": docker.selection_key(item)},
                "bytes": item["bytes"]}
    return {"number": number, "path": item["path"], "bytes": item["bytes"]}


def _short_of(lists, number, item):
    """出力の、番号と項目を示す文字列の組。"""
    section = lists.section(number)
    if section is not None:
        return {"number": number, "display": docker.display(item, section)}
    return _short(number, item["path"])


def _drop_script(tx, run):
    """選んだ項目を変えたときに、通常の実行をする前 (結果のファイルが無い間) の削除のシェルスクリプトと before.json を消す
    (計画の R10)。前に示した実行のコマンドで、選ぶのをやめた項目を消さないようにするため。消したら True を返す。

    選んだ項目のファイルを書く前に呼ぶ。消すのが失敗しても、選んだ項目は変わらず、古い削除のシェルスクリプトと組のまま
    残る。選んだ項目を書いてから消すと、選ぶのをやめた項目を含む古い削除のシェルスクリプトだけが残ることがある。
    削除のシェルスクリプトを消した後に、通常の実行が始まっていないかをもう一度確認し、始まっていれば before.json を
    消さない。before.json は、その実行の結果と組になるため (計画の KTD13)。
    """
    from . import script as deletion  # モジュール script は、このモジュールを読み込むので、ここで読み込む
    if os.path.exists(os.path.join(store.home(), run_file(run, deletion.RESULTS))):
        return False
    existed = os.path.exists(os.path.join(store.home(), run_file(run, deletion.SCRIPT)))
    tx.remove(run_file(run, deletion.SCRIPT))
    if os.path.exists(os.path.join(store.home(), run_file(run, deletion.RESULTS))):
        return existed
    tx.remove(run_file(run, deletion.BEFORE))
    return existed


def select_add(run, numbers=(), *, all_deletable=None, include_others=False, clock=time.monotonic):
    """サブコマンド select add。番号の項目か、一覧 all_deletable の「消してよい」の項目を選ぶ (R10〜R12)。

    all_deletable は、番号が 1〜30 の項目 (--all を付けない list show の表の項目。R7) だけから選び、include_others が真なら
    31 番目以降の項目 (その他の行の項目) からも選ぶ (R11)。選べない項目は
    選ばずに理由を返し、選べる項目は選ぶ。形の誤りか存在しない番号が 1 つでもあれば、何も選ばない (R12)。
    Docker の項目は、ほかの Docker の一覧の項目を選んでいれば選ばない (計画の R10)。
    """
    base = {"run": run, "added": [], "already": [], "replaced": [], "rejected": [], "others_deletable": None,
            "script_removed": False, "selection": None, "docker_selection": None}
    try:
        check_run(run)
        ctx = load_context()
        lists = Lists(run)
        if all_deletable is not None:
            if not isinstance(all_deletable, str) or not _LETTER.match(all_deletable):
                raise Rejected([f"一覧の英字 ({all_deletable!r}) が、大文字の英字 1 つでない"])
            data = lists.get(all_deletable)
            judged = [(item, ctx.judge_item(data, item)) for item in data["items"]]
            scope = judged if include_others else judged[:SHOWN]
            candidates = [(_number(all_deletable, item), item) for item, _ in _deletable(scope)]
            if not include_others:
                hidden = _deletable(judged[SHOWN:])
                total = known_bytes([item for item, _ in hidden])
                base["others_deletable"] = {"count": len(hidden), "bytes": total, "size": format_size(total)}
        else:
            candidates = lists.resolve(numbers)
        snapshot = read_selection(run)
        accepted, seen = [], set()
        for number, item in candidates:
            ident = item.get("path") or ("docker", number)
            if ident in seen:
                continue
            seen.add(ident)
            short = _short_of(lists, number, item)
            if any(_same(selected, number, item) for selected in snapshot):
                base["already"].append(short)
                continue
            if "path" not in item:
                conflict = _docker_conflict(snapshot, number)
                if conflict:
                    base["rejected"].append(rejected_item(short, [_conflict_reason(conflict)]))
                    continue
                result = lists.judge(ctx, number, item)
                reasons = docker_blockers(result)
            else:
                parent = _parent(item["path"], snapshot)
                if parent is not None:  # 時間のかかる下の探索の前に除く。最後の判断は、ロックを取ってから行う
                    base["rejected"].append(rejected_item(short, [
                        f"親のディレクトリの {parent['number']} ({display_path(parent['path'])}) を選んでいる"]))
                    continue
                result = lists.judge(ctx, number, item)
                reasons = blockers(item["path"], result, ctx, clock)
            if reasons:
                base["rejected"].append(rejected_item(short, [r["reason"] for r in reasons], app_worktree_blocked(reasons)))
            else:
                accepted.append((number, item, result))
        with store.transaction() as tx:
            current = list(read_selection(run, tx))
            for number, item, result in accepted:
                short = _short_of(lists, number, item)
                if any(_same(selected, number, item) for selected in current):
                    base["already"].append(short)
                    continue
                if "path" not in item:
                    conflict = _docker_conflict(current, number)
                    if conflict:
                        base["rejected"].append(rejected_item(short, [_conflict_reason(conflict)]))
                        continue
                else:
                    path = item["path"]
                    parent = _parent(path, current)
                    if parent is not None:
                        base["rejected"].append(rejected_item(short, [
                            f"親のディレクトリの {parent['number']} ({display_path(parent['path'])}) を選んでいる"]))
                        continue
                    children = [s for s in current if not is_docker_selected(s) and _is_under(s["path"], path)]
                    current = [s for s in current if s not in children]
                    base["replaced"] += [{**_short(child["number"], child["path"]), "parent": number} for child in children]
                current.append(_stored(number, item))
                base["added"].append(any_item_view(lists.get(number[0]), number, item, result))
            if base["added"]:
                base["script_removed"] = _drop_script(tx, run)  # 選んだ項目を書く前に消す (関数 _drop_script の docstring)
                tx.write(run_file(run, SELECTION), {"version": store.VERSION, "items": current})
        base["selection"] = _summary(current)
        base["docker_selection"] = docker_summary(current)
        return {"status": "ok", **base, "errors": []}
    except Rejected as e:
        return {"status": "unsatisfied", **base, "added": [], "already": [], "replaced": [], "rejected": [],
                "errors": e.errors}


def select_remove(run, numbers):
    """サブコマンド select remove。番号の項目を、選んだ項目から外す。選んでいない項目は、何もせずにそのことを返す。"""
    base = {"run": run, "removed": [], "not_selected": [], "script_removed": False, "selection": None,
            "docker_selection": None}
    try:
        check_run(run)
        lists = Lists(run)
        targets = lists.resolve(numbers)
        read_selection(run)  # 壊れていれば、ロックを取る前に示す
        with store.transaction() as tx:
            current = list(read_selection(run, tx))
            removed = False
            for number, item in targets:
                short = _short_of(lists, number, item)
                match = next((s for s in current if _same(s, number, item)), None)
                if match is None:
                    parent = _parent(item["path"], current) if "path" in item else None
                    reason = (f"選んでいない (親のディレクトリの {parent['number']} ({display_path(parent['path'])}) を選んでいる)"
                              if parent is not None else "選んでいない")
                    if not any(entry["number"] == number for entry in base["not_selected"]):
                        base["not_selected"].append({**short, "reason": reason})
                    continue
                current = [s for s in current if s is not match]
                display = short["display"] if is_docker_selected(match) else display_path(match["path"])
                base["removed"].append({"number": match["number"], "display": display, "size": size_text(match["bytes"])})
                removed = True
            if removed:
                base["script_removed"] = _drop_script(tx, run)  # 選んだ項目を書く前に消す (関数 _drop_script の docstring)
                tx.write(run_file(run, SELECTION), {"version": store.VERSION, "items": current})
        base["selection"] = _summary(current)
        base["docker_selection"] = docker_summary(current)
        return {"status": "ok", **base, "errors": []}
    except Rejected as e:
        return {"status": "unsatisfied", **base, "removed": [], "not_selected": [], "errors": e.errors}


def select_show(run):
    """サブコマンド select show。選んだ項目を、その時の判定と一緒に示す。"""
    base = {"run": run, "items": [], "table": None, "selection": None, "docker_selection": None}
    try:
        check_run(run)
        ctx = load_context()
        selected = read_selection(run)
        lists = Lists(run)
        views = []
        lines = ["| 番号 | パス | 使用量 | 判定 |", "| --- | --- | --- | --- |"]
        for entry in selected:
            listed = lists.selected_entry(entry)
            result = lists.judge(ctx, entry["number"], listed)
            data = lists.get(entry["number"][0])
            if is_docker_selected(entry):
                view = docker_item_view(entry["number"], {**listed, "bytes": entry["bytes"]}, result, data["docker"])
                shown = view["display"]
            else:
                view = item_view(entry["number"], {**listed, "bytes": entry["bytes"], "unreadable": []}, result)
                shown = code_span(display_path(entry["path"]))
            views.append(view)
            lines.append(f"| {entry['number']} | {table_cell(shown)} | {size_text(entry['bytes'])} | "
                         f"{table_cell(judgment_label(result))} |")
        for view in views:
            view.pop("unreadable_count")
        return {"status": "ok", **base, "items": views, "table": "\n".join(lines) if selected else None,
                "selection": _summary(selected), "docker_selection": docker_summary(selected), "errors": []}
    except Rejected as e:
        return {"status": "unsatisfied", **base, "errors": e.errors}


# --- 判定の記録 -----------------------------------------------------------------------------------------------------

def _same_directory(left, right):
    if left == right:
        return True
    try:
        a, b = os.stat(left), os.stat(right)
    except OSError:
        return False
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def _judge_set_error(number, path, result):
    """judge set を受け付けない理由。受け付けるなら None (R20)。判定の無い項目と、項目そのものの Claude の記録で判定が
    決まった項目 (調べ直し) だけを受け付ける。"""
    if result["judgment"] is None:
        return None
    source, record = result["source"], result["record"]
    if source == "record" and record["decided_by"] == "claude" and _same_directory(record["path"], os.path.realpath(path)):
        return None
    where = f"{number} ({display_path(path)}) の判定は"
    if source == "protected":
        why = "保護の一覧で決まっている"
    elif source == "table":
        why = f"判定表の行 ({result['pattern']}) で決まっている"
    elif source == "usage":
        why = "使われているかどうかで決まっている"
    elif record["decided_by"] == "user" and _same_directory(record["path"], os.path.realpath(path)):
        why = f"利用者の記録 ({record['decided_on']}) で決まっている (調べ直すときは、利用者が先に記録を消す)"
    else:
        why = f"親のディレクトリ {display_path(record['path'])} の記録で決まっている"
    return f"{where}{why}ので、Claude の判定を記録しない"


def judge_set(run, number, input_file, *, today=None):
    """サブコマンド judge set。番号の項目に、入力のファイルの Claude の判定を記録する (R20)。一覧のファイルは変えない (KTD17)。"""
    base = {"run": run, "item": None, "record": None, "previous": None}
    try:
        check_run(run)
        ctx = load_context()
        lists = Lists(run)
        [(text, item)] = lists.resolve([number])
        if lists.get(text[0])["source"]["kind"] == "asdf":
            raise Rejected([f"{text} ({display_path(item['path'])}) は asdf の一覧の項目で、判定は参照の有無で決まっているので、"
                            "Claude の判定を記録しない"])
        section = lists.section(text)
        if section is not None:
            raise Rejected([f"{text} ({docker.display(item, section)}) は Docker の一覧の項目で、判定は使われているかで決まって"
                            "いるので、Claude の判定を記録しない"])
        result = lists.judge(ctx, text, item)
        error = _judge_set_error(text, item["path"], result)
        if error:
            raise Rejected([error])
        data, errors = records.read_input(input_file)
        if errors:
            raise Rejected(errors)
        recorded = records.add_claude(item["path"], data, env=ctx.env, today=today)
        if recorded["status"] != "ok":
            raise Rejected(recorded["errors"])
        after = load_context()
        return {"status": "ok", **base, "item": item_view(text, item, lists.judge(after, text, item)),
                "record": recorded["record"], "previous": recorded["previous"], "errors": []}
    except Rejected as e:
        return {"status": "unsatisfied", **base, "errors": e.errors}


def add_keep(run, number, input_file):
    """サブコマンド records add に引数 --run と --item を付けたとき。番号の項目を、利用者の「残す」として記録する (KTD3)。

    asdf の一覧の版の項目は、ツールと版の組 (対象の種類 asdf-version) として記録し、ほかの項目 (Go のモジュールのキャッシュの
    項目を含む) は、ディレクトリとして記録する (計画の KTD3)。Docker の一覧の項目は、関数 _docker_target の対象を記録する。
    """
    try:
        check_run(run)
        lists = Lists(run)
        [(text, item)] = lists.resolve([number])
        is_asdf = lists.get(text[0])["source"]["kind"] == "asdf"
        section = lists.section(text)
        if section is not None:
            return records.add_from_file(input_file, item_target=_docker_target(text, item, section))
    except Rejected as e:
        return {"status": "unsatisfied", "record": None, "previous": None, "path": records.path(), "errors": e.errors,
                "display": None}
    if is_asdf and item["kind"] == asdf.VERSION:
        target = {"kind": "asdf-version", "tool": item["tool"], "version": item["version"]}
    else:
        target = {"kind": "directory", "path": item["path"]}
    return records.add_from_file(input_file, item_target=target)


def _docker_target(number, item, section):
    """Docker の一覧の項目を「残す」と記録するときの対象 (計画の KTD3)。ボリュームの項目はボリュームの名前、リポジトリが 1 つの
    image はそのリポジトリ。ほかは、記録しない理由の Rejected。"""
    shown = f"{number} ({docker.display(item, section)})"
    if item["kind"] == docker.VOLUME:
        return {"kind": "docker-volume", "name": item["name"]}
    if item["kind"] == docker.IMAGE:
        names = docker.repositories(item)
        if len(names) == 1:
            return {"kind": "docker-image-repository", "name": names[0]}
        if not names:
            raise Rejected([f"{shown} はタグの無い image で、記録の対象 (リポジトリ) が無いので、記録しない"])
        raise Rejected([f"{shown} はリポジトリが {len(names)} つある image ({'・'.join(names)}) なので、番号では記録しない。"
                        "残すリポジトリを、入力のファイルの target に書いて記録する"])
    what = {docker.ANONYMOUS_VOLUMES: "匿名ボリュームのまとまり", docker.CONTAINER: "コンテナ",
            docker.BUILD_CACHE: "ビルドキャッシュ"}[item["kind"]]
    raise Rejected([f"{shown} は{what}で、記録の対象 (ボリュームの名前・Compose のプロジェクト・image のリポジトリ) が無いので、"
                    "記録しない。Compose のプロジェクトを残すなら、入力のファイルの target に書いて記録する"])
