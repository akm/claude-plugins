"""削除のシェルスクリプト (計画 docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の R10・R12・R15〜R17・R20・R21・
R26・R27・R36〜R44・KD1・KD13・KTD6・KTD7・KTD10・KTD12・KTD13・KTD15・KTD17)。

選んだ項目から削除のシェルスクリプト (ファイル `disk-usage-triage-delete.sh`) を作り、トリアージのディレクトリに書く。利用者が
中身を確認してから端末で実行し、Claude は実行しない (計画の KD1)。ファイルの様式と削除のシェルスクリプトの振る舞いの SSOT は、
文書 `disk-usage-triage/references/files.md` の節「削除のシェルスクリプト (`disk-usage-triage-delete.sh`)」「`script create` の
記録」「`before.json`」「`results.tsv`」「`log.txt`」。

- 選んだ項目のファイルは判定を持たないので、項目ごとに判定を求め直し、項目を選ぶときと同じ選べない理由の検査
  (関数 lists.blockers) をもう一度行う。入れられない項目は、入れずに理由を返す (計画の R12)。
- 作るときの確認の後に、ほかのプロセスが記録と設定を変えたことがあるので、ロックの中で記録と設定を再度読み込み、下を探す検査の
  ほかの検査 (関数 lists.blockers_without_search) をもう一度行う。下を探す検査は時間がかかるので、もう一度行わない (計画の R12)。
- 削除のシェルスクリプトは、macOS の /bin/bash (版 3.2) で動き、プラグインのファイルに依存しない (計画の R44)。
- 出力には、利用者に実行してもらうために、削除のシェルスクリプトの絶対パスを含める (計画の KTD17)。
- git の worktree は git worktree remove で消す。実行の直前に、rm と同じく、作った時と同じディレクトリかを確認する (計画の
  R36・R39・KTD12)。
- asdf の一覧の版は asdf uninstall で消し、asdf の shim を経由するツールのコマンドには、版を環境変数で指定する (計画の R43。
  決め方は、モジュール asdf の関数 pins)。
- Docker の項目は、コンテナ → ボリューム → image → ビルドキャッシュの順に、ほかの種類の後に並べる (計画の R43)。実行の直前に、
  Docker Engine の ID と、image のタグ・ボリュームの作られた時刻が、Docker の一覧を作った時と同じかを確認する (計画の R39)。
  匿名ボリュームのまとまりは、100 個ずつの行をすべて実行する関数にする (計画の R43・KTD11)。Docker の項目を入れたときは、
  Docker.raw の du を before.json に書く (計画の KTD11・KTD13)。
- 削除のシェルスクリプトには、作るたびに変わる ID を書く。削除のシェルスクリプトは、作った後の変更の検査 (選んだ項目・記録・
  設定が作った時のコピーと同じか、トリアージのディレクトリの削除のシェルスクリプトに同じ ID が書いてあるか) を行う
  (計画の R10。行う時点は、計画の R38・R39)。
"""

import datetime
import os
import re
import secrets
import shlex
import stat
import time

from . import asdf, commands, config, docker, judge, lists, records, store

SCRIPT = "disk-usage-triage-delete.sh"
BEFORE = "before.json"
RESULTS = "results.tsv"
LOG = "log.txt"
SNAPSHOT = "snapshot"  # 作った時の選んだ項目・記録・設定のコピーを書く、トリアージのディレクトリの下のディレクトリ (計画の R10)
# Docker の種類。位置ではなく名前で定義する。KINDS の途中に種類を足しても、ほかの種類が入らないようにするため
DOCKER_KINDS = ("docker-container", "docker-volume", "docker-image", "docker-build-cache")
# 実行する種類の順 (計画の R43)。git-worktree を rm より前にするのは、メインのリポジトリとその worktree を両方選んだときに、
# メインのリポジトリがあるうちに git worktree remove を実行するため。git が消さずに失敗した worktree は、その後の rm で
# メインのリポジトリが消えると、git の情報を失って残る
KINDS = ("tool", "git-worktree", "rm", "asdf") + DOCKER_KINDS
KIND_LABELS = {"tool": "ツールのコマンド", "rm": "rm", "git-worktree": "git worktree remove", "asdf": "asdf uninstall",
               "docker-container": "docker container rm", "docker-volume": "docker volume rm",
               "docker-image": "docker image rm", "docker-build-cache": "docker buildx prune"}
MAX_AGE_SECONDS = 86_400  # 作った時刻からの経過がこれを超えると、何も消さずに終了する (計画の R38)
RESULT_LINE_KINDS = ("run-start", "item", "run-end", "interrupted")  # files.md の results.tsv の表と同じ順序
ITEM_RESULTS = ("ok", "failed", "skipped")
SCRIPT_EXIT_CODES = {0: "失敗した項目が無い", 1: "失敗した項目がある", 2: "冒頭の検査・全項目の再確認・端末からの入力・引数の誤りで終了した",
                     130: "中断した"}
BEFORE_KEYS = ("version", "created_at", "items")  # files.md の before.json のキーの表と同じ順序
DOCKER_BEFORE_KEYS = BEFORE_KEYS + ("docker_raw",)  # Docker の項目を入れたときの before.json のキー (計画の KTD13)
BEFORE_ITEM_KEYS = ("id", "path", "bytes", "measured_at", "kind")
DOCKER_BEFORE_ITEM_KEYS = BEFORE_ITEM_KEYS + ("label",)  # before.json の Docker の項目のキー
RAW_KEYS = ("path", "bytes", "error")  # before.json の docker_raw のキー
TABLE_HEADER = "| 順 | 番号 | パス | 使用量 | 判定 | 消し方 |"

_ESCAPES = {"\n": "\\n", "\t": "\\t", "\r": "\\r"}
_NUMBER = re.compile(r"[A-Z][1-9][0-9]*\Z")  # 選んだ項目の番号 (計画の R9)


def printable(text):
    """削除のシェルスクリプトのコメントと表示に書く文字列。

    制御文字を `\\n`・`\\t`・`\\r`・`\\x7f` の形に、UTF-8 として読めないバイト (surrogate のコードポイント) を `\\xff` の形にする。
    名前や理由に改行があると、コメントの次の行がコマンドとして実行されるため (計画の KTD7)。
    """
    out = []
    for ch in text:
        code = ord(ch)
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif code < 32 or code == 127:
            out.append(f"\\x{code:02x}")
        elif 0xDC80 <= code <= 0xDCFF:  # Python が、UTF-8 として読めないバイトを残すために使う文字
            out.append(f"\\x{code - 0xDC00:02x}")
        elif 0xD800 <= code <= 0xDFFF:
            out.append(f"\\u{code:04x}")
        else:
            out.append(ch)
    return "".join(out)


def _quote(word):
    return shlex.quote(word)


def path(run, name=SCRIPT):
    """トリアージ run のファイル name の絶対パス。"""
    return os.path.join(store.home(), lists.run_file(run, name))


# --- 作るときの確認 -------------------------------------------------------------------------------------------------

def _identity(item_path):
    """作った時点の確認 (計画の KTD7)。返り値は (デバイス番号:inode 番号, 入れない理由の配列)。"""
    try:
        st = os.lstat(item_path)
    except (FileNotFoundError, NotADirectoryError):
        return None, ["パスが無い (選んだ後に消えた)"]
    except OSError as e:
        return None, [f"パスを確認できない ({e.strerror})"]
    if stat.S_ISLNK(st.st_mode):
        return None, ["パスがシンボリックリンクに置き換わった"]
    if not stat.S_ISDIR(st.st_mode):
        return None, ["パスがディレクトリでない"]
    if os.path.realpath(item_path) != item_path:
        return None, ["パスの途中に、シンボリックリンクがある"]
    return f"{st.st_dev}:{st.st_ino}", []


def _claude_record(item_path, result, ctx):
    """項目の消すコマンドが、記録の Claude が書いたツールのコマンドなら、その記録。そうでなければ None。

    records.json の command は、Claude の判定の入力 (judge set) でだけ書かれる。利用者の記録で置き換えた後も残る (計画の R21)。
    """
    if result["source"] != "record":
        return None
    nearest = ctx.records.nearest(os.path.realpath(item_path))
    if nearest is None:
        return None
    depth, record = nearest
    if depth != 0 or record["command"] is None or record["command"]["type"] != "tool":
        return None
    return record


def _prepare(selected, ctx, listed, clock, *, search=True):
    """選んだ項目 1 つを、削除のシェルスクリプトに入れる形にする。返り値は (項目, 入れない理由の配列, アプリの worktree の
    案内の対象か)。案内の対象になるのは、選べない理由 (関数 lists.blockers) にアプリの worktree があるとき (計画の R34)。

    search が偽なら、選べない理由のうち、下を探す検査をしない (関数 lists.blockers_without_search)。関数 create がロックの中で
    もう一度確認するときに使う。
    """
    if lists.is_docker_selected(selected):
        return _prepare_docker(selected, ctx, listed)
    number, item_path = selected["number"], selected["path"]
    identity, reasons = _identity(item_path)
    if reasons:
        return None, reasons, False
    listed_item = listed.entry(number, item_path)
    result = listed.judge(ctx, number, listed_item)
    found = (lists.blockers(item_path, result, ctx, clock) if search
             else lists.blockers_without_search(item_path, result, ctx))
    if found:
        return None, [blocker["reason"] for blocker in found], lists.app_worktree_blocked(found)
    command = result["command"]
    if command is None:
        return None, ["消すコマンドが決まっていない"], False
    claude = _claude_record(item_path, result, ctx)
    if claude is not None:
        errors = commands.command_errors(claude["command"])
        if errors:
            return None, [f"Claude が書いたコマンドが、今の版の検査に合わない ({'。'.join(errors)})"], False
    names = result["process_names"]
    # 判定表と Claude の判定の入力は形に合わない名前を受け付けないが、前の版で書いた記録にはありうる (計画の R17)
    errors = [error for error in map(judge.process_name_error, names) if error]
    if errors:
        return None, [f"{errors[0]}。pgrep -x が名前そのものに一致せず、アプリが起動していても消すため、入れない"], False
    return {"number": number, "path": item_path, "bytes": selected["bytes"], "result": result,
            "kind": command["type"], "command": command, "claude": claude, "identity": identity,
            "measured_at": listed.get(number[0])["created_at"], "packages": list(listed_item.get("packages", [])),
            "pins": [], "selected": selected, "docker": None}, [], False


def _prepare_docker(selected, ctx, listed):
    """選んだ Docker の項目 1 つを、削除のシェルスクリプトに入れる形にする (計画の R12・R28〜R31・R39)。返り値は関数 _prepare
    と同じ。判定が「残す」の項目は入れない。"""
    number = selected["number"]
    listed_item = listed.selected_entry(selected)
    section = listed.section(number)
    result = listed.judge(ctx, number, listed_item)
    reasons = [blocker["reason"] for blocker in lists.docker_blockers(result)]
    if reasons:
        return None, reasons, False
    command = result["command"]
    return {"number": number, "path": None, "bytes": selected["bytes"], "result": result, "kind": command["type"],
            "command": command, "claude": None, "identity": None, "measured_at": listed.get(number[0])["created_at"],
            "packages": [], "pins": [], "selected": selected,
            "docker": {"item": listed_item, "section": section, "label": docker.display(listed_item, section)}}, [], False


def _display(entry):
    """項目を示す文字列。Docker の項目は種類と名前、ほかは ~ で始まるパス。"""
    if entry["docker"] is not None:
        return entry["docker"]["label"]
    return lists.display_path(entry["path"])


def _sort_key(entry):
    """実行する順 (計画の R43)。種類の順、同じ種類の中は使用量の多い順で、同じ使用量はパスの順。Docker の項目は、量が不明の
    image を最後にし、同じ量は名前 (コンテナは名前、image は ID) の順。"""
    if entry["docker"] is not None:
        return (KINDS.index(entry["kind"]), *docker.sort_key({**entry["docker"]["item"], "bytes": entry["bytes"]}))
    return (KINDS.index(entry["kind"]), False, -entry["bytes"], entry["path"])


def _pin(entries, ctx):
    """asdf の shim を経由するツールのコマンドに、版の指定を足す (計画の R43・KTD10)。entries は削除のシェルスクリプトに
    入れる項目で、asdf uninstall する版は、残る版から除く。実行ファイルは、script create を実行した環境の PATH で探す。"""
    removed = {(entry["command"]["tool"], entry["command"]["version"]) for entry in entries if entry["kind"] == "asdf"}
    for entry in entries:
        if entry["kind"] != "tool":
            continue
        pins = asdf.pins(entry["command"]["args"][0], ctx.env.asdf, home=ctx.env.home, removed=removed,
                         path_env=os.environ.get("PATH"))
        if pins:
            command = entry["command"]
            entry["command"] = {**command, "env": {**command.get("env", {}), **{pin["env"]: pin["version"] for pin in pins}}}
            entry["pins"] = pins


def _check_not_run(run):
    if os.path.exists(path(run, RESULTS)):
        raise lists.Rejected([f"トリアージ {run} の削除のシェルスクリプトは、もう実行した (結果のファイルがある) ので、作り直さない。"
                              "新しいトリアージ (run start) で調べ直す"])


# --- 削除のシェルスクリプトの中身 -----------------------------------------------------------------------------------

_HEADER = """#!/bin/bash
# disk-usage-triage が作った削除のシェルスクリプト (トリアージ @RUN@・@COUNT@ 項目)。
# 利用者が中身を確認してから、端末で実行する。Claude は実行しない。
#   確認だけ (何も消さない): /bin/bash <このファイル> --dry-run
#   実行:                    /bin/bash <このファイル>
# 作ってから 24 時間を過ぎるか、作った後に選んだ項目・記録・設定が変わると、何も消さずに終了する。
# 消す前に全項目を再確認し、合わない項目が 1 つでもあれば、何も消さずに終了する。消し始めた後も、項目ごとに
# 実行の直前に再確認し、合わなければ実行しない。
# 結果は results.tsv に、コマンドの出力は log.txt に書く (どちらも、このファイルと同じディレクトリ)。

if [ -z "${BASH_VERSION:-}" ]; then
  echo 'disk-usage-triage: bash で実行してください (/bin/bash <このファイル>)。何も消さずに終了します。' >&2
  exit 2
fi
"""

# 冒頭の検査・関数の定義。計画の R38〜R42・KTD7 と、files.md の節「削除のシェルスクリプト」の「実行の流れ」
_BODY = r"""
refuse() {
  printf 'disk-usage-triage: %s\n' "$1" >&2
  exit 2
}

# --- 冒頭の検査 (計画の R38) ---
# id は PATH で探す (テストで偽物に置き換えるため)。id が失敗しても root を見落とさないように、bash の変数 EUID も見る
if [ "${EUID:-}" = 0 ] || [ "$(id -u 2>/dev/null)" = 0 ]; then
  refuse 'root で実行されたので、何も消さずに終了します。sudo を付けずに、利用者として実行してください。'
fi
if [ "${CLAUDECODE:-}" = 1 ]; then
  refuse 'Claude Code の中から実行されたので、何も消さずに終了します。削除のシェルスクリプトは、利用者が端末で実行するものです。'
fi
NOW=$(date +%s 2>/dev/null)
case "$NOW" in
  ''|*[!0-9]*) refuse '今の時刻を読めなかったので、何も消さずに終了します。' ;;
esac
if [ $((NOW - CREATED_AT)) -gt "$MAX_AGE" ]; then
  refuse '作ってから 24 時間を過ぎたので、何も消さずに終了します。Claude に、削除のシェルスクリプトを作り直すよう依頼してください。'
fi

DRY_RUN=0
if [ "$#" -gt 1 ]; then
  refuse '引数が多すぎます。使える引数は --dry-run だけです。何も消さずに終了します。'
fi
case "${1:-}" in
  '') ;;
  --dry-run) DRY_RUN=1 ;;
  *) refuse "知らない引数 ($1) です。使える引数は --dry-run だけです。何も消さずに終了します。" ;;
esac

# 作った後に、選んだ項目・記録・設定が変わっていれば、消してよいかが変わった項目があるかもしれないので、何も消さない
# (計画の R10)。作った時のコピーと比べる。どちらも無いときは、同じとする
same_file() {
  if [ -e "$2" ]; then
    /usr/bin/cmp -s "$1" "$2"
  else
    [ ! -e "$1" ]
  fi
}
# トリアージのディレクトリの削除のシェルスクリプトのファイルに、実行中の削除のシェルスクリプトと同じ ID が書いてあるか。
# ファイルが無いか、ID が違えば、削除のシェルスクリプトが消されたか作り直されている (計画の R10)。外部のコマンドを足さない
# ように、bash の組み込みのコマンドだけで読む (計画の KTD7)
same_script() {
  local line
  { while IFS= read -r line || [ -n "$line" ]; do
      case "$line" in
        SCRIPT_ID=*) [ "$line" = "SCRIPT_ID=$SCRIPT_ID" ]; return ;;
      esac
    done < "$SELF"; } 2>/dev/null
  return 1
}

# 作った後の変更の検査 (計画の R10)。行う時点は、計画の R38・R39。合わなければ、変わったものを変数 CHANGE に入れて失敗する
unchanged() {
  CHANGE=''
  if ! same_script; then
    CHANGE='削除のシェルスクリプトが、消されたか作り直された'
  elif ! inputs_unchanged; then
    CHANGE='作った後に、選んだ項目・記録・設定が変わった'
  fi
  [ -z "$CHANGE" ]
}

# 作った後の変更の検査に合わないことを示して、何も消さずに終了する
refuse_changed() {
  if [ -e "$RESULTS" ]; then
    refuse "${CHANGE}ので、何も消さずに終了します。実行した後なので、作り直せません。Claude に、新しいトリアージで調べ直すよう依頼してください。"
  fi
  refuse "${CHANGE}ので、何も消さずに終了します。Claude に、削除のシェルスクリプトを作り直すよう依頼してください。"
}

if ! unchanged; then
  refuse_changed
fi

if [ -z "${HOME:-}" ] || ! cd "$HOME"; then
  refuse 'ホームディレクトリに移動できなかったので、何も消さずに終了します。'
fi

# デバイス番号と inode 番号を読む。stat は GNU と BSD で引数が違い、GNU coreutils の stat が PATH で先に見つかることがあるので、
# /usr/bin/stat を絶対パスで呼ぶ (計画の KTD7)
if [ "$(/usr/bin/uname)" = Darwin ]; then
  STAT_FLAG=-f
else
  STAT_FLAG=-c
fi
identity() {
  /usr/bin/stat "$STAT_FLAG" '%d:%i' "$1" 2>/dev/null
}

# ディスクの空き (バイト)。読めなければ空にする
disk_free() {
  local available
  available=$(/bin/df -P -k "$HOME" 2>/dev/null | { read -r _; read -r _ _ _ available _; printf '%s' "$available"; })
  case "$available" in
    ''|*[!0-9]*) ;;
    *) printf '%s' "$((available * 1024))" ;;
  esac
}

OK_COUNT=0
FAILED_COUNT=0
SKIPPED_COUNT=0
RUN_COUNT=0
FAILED_LINES=''
SKIPPED_LINES=''
# 全項目の再確認 (計画の R38) の結果。実行する項目・前の実行で消したか前の実行の後に無くなった項目・再確認に合わない項目
TARGET_COUNT=0
TARGET_LINES=''
DONE_LINES=''
PROBLEM_COUNT=0
PROBLEM_LINES=''

on_interrupt() {
  # 中断の行を書く間は、もう一度の中断を無視する。無視は子のプロセス (date・df) にも引き継がれるので、もう一度の中断で、時刻と
  # ディスクの空きのコマンド置換が空になることは無い (計画の KTD13)
  trap '' INT TERM
  printf 'interrupted\t%s\t%s\n' "$(date +%s)" "$(disk_free)" >> "$RESULTS"
  echo
  printf 'disk-usage-triage: 中断しました。ここまでの結果は %s にあります。\n' "$RESULTS" >&2
  exit 130
}

# 前の実行で、項目を消したか (results.tsv に、その項目の ok の行があるか。計画の R41)。引数は、番号
done_before() {
  local kind id result rest
  [ -f "$RESULTS" ] || return 1
  while IFS=$'\t' read -r kind id result rest; do
    if [ "$kind" = item ] && [ "$id" = "$1" ] && [ "$result" = ok ]; then
      return 0
    fi
  done < "$RESULTS"
  return 1
}

# 結果のファイルの項目の行の時刻は、printf の引数のコマンド置換ではなく、行を書く前の代入で読む。読んでいる間に中断が届くと
# コマンド置換は空になるが、trap の on_interrupt が代入の後に実行されて終了するので、時刻が空の行を書かない (計画の KTD13)

# 実行しなかった項目。引数は、番号・理由
skip() {
  local now
  SKIPPED_COUNT=$((SKIPPED_COUNT + 1))
  SKIPPED_LINES="$SKIPPED_LINES  $1  $(item_label "$1"): $2"$'\n'
  if [ "$MODE" = dry ]; then
    printf '実行しない  %s  %s (%s)\n' "$1" "$(item_label "$1")" "$2"
  else
    now=$(date +%s)
    printf 'skipped  %s  %s (%s)\n' "$1" "$(item_label "$1")" "$2"
    printf 'item\t%s\tskipped\t\t%s\t%s\n' "$1" "$now" "$2" >> "$RESULTS"
  fi
}

# 実行した項目。引数は、番号・終了コード
finish() {
  local result now
  now=$(date +%s)  # 数を数えて端末に表示する前に読む。中断したときは、どれにもこの項目を入れない
  if [ "$2" -eq 0 ]; then
    result=ok
    OK_COUNT=$((OK_COUNT + 1))
    printf 'ok       %s  %s\n' "$1" "$(item_label "$1")"
  else
    result=failed
    FAILED_COUNT=$((FAILED_COUNT + 1))
    FAILED_LINES="$FAILED_LINES  $1  $(item_label "$1") (終了コード $2)"$'\n'
    printf 'failed   %s  %s (終了コード %s)\n' "$1" "$(item_label "$1")" "$2"
  fi
  printf 'item\t%s\t%s\t%s\t%s\t\n' "$1" "$result" "$2" "$now" >> "$RESULTS"
}

# 項目を 1 つ処理する。再確認をし (計画の R39)、変数 MODE で決まることを行う。check は全項目の再確認 (計画の R38) で、
# 結果を集めるだけ。dry は --dry-run で、結果を表示するだけ。run は実行で、合えばコマンドを実行する。引数は、番号・パス・
# 作った時点のデバイス番号と inode 番号・アプリのプロセス名の数・プロセス名・実行するコマンド。デバイス番号と inode 番号が
# 空 (asdf uninstall の項目) なら、それは確認しない。asdf uninstall はツールと版の名前で消すため (計画の R39)
item() {
  local id="$1" path="$2" expected="$3" count="$4" reason='' previous=0 actual name code
  shift 4
  if done_before "$id"; then
    previous=1
    reason='前の実行で消した'
  elif [ -L "$path" ]; then
    reason='シンボリックリンクに置き換わった'
  elif [ ! -e "$path" ]; then
    # もう一度実行するときは、中断した項目・失敗したコマンドが消した項目・利用者が手で消した項目で、ok の行が無くても
    # 消す対象が無いので、前の実行で消した項目と同じく飛ばす (計画の R38)
    if [ "$RERUN" -eq 1 ]; then
      previous=1
      reason='前の実行の後に無くなった'
    else
      reason='パスが無い'
    fi
  elif [ ! -d "$path" ]; then
    reason='ディレクトリでない'
  elif [ -n "$expected" ]; then
    actual=$(identity "$path")
    if [ -z "$actual" ]; then
      reason='デバイス番号と inode 番号を読めなかった'
    elif [ "$actual" != "$expected" ]; then
      reason='作った後に、別のディレクトリに置き換わった。デバイス番号と inode 番号が違う'
    fi
  fi
  while [ "$count" -gt 0 ]; do
    name="$1"
    shift
    count=$((count - 1))
    if [ -n "$reason" ]; then
      continue
    fi
    pgrep -x "$name" > /dev/null 2>&1
    code=$?
    if [ "$code" -eq 0 ]; then
      reason="アプリ $name が起動している。アプリを終了してから、もう一度実行する"
    elif [ "$code" -ne 1 ]; then
      reason="アプリ $name が起動しているかを確認できなかった。pgrep の終了コードは $code"
    fi
  done
  settle "$id" "$previous" "$reason" "$@"
}

# 再確認の結果で、変数 MODE で決まることを行う。引数は、番号・前の実行で消したか前の実行の後に無くなったか (1 か 0)・再確認に
# 合わない理由 (合えば空)・実行するコマンド
settle() {
  local id="$1" previous="$2" reason="$3"
  shift 3
  # 作った後の変更の検査 (計画の R10・R39)。消し始めた後に変わると、残りの項目はどれも合わなくなり、実行しない
  if [ -z "$reason" ] && ! unchanged; then
    reason="$CHANGE"
  fi
  if [ "$MODE" = check ]; then
    if [ "$previous" -eq 1 ]; then
      DONE_LINES="$DONE_LINES  $id  $(item_label "$id"): $reason"$'\n'
    elif [ -n "$reason" ]; then
      PROBLEM_COUNT=$((PROBLEM_COUNT + 1))
      PROBLEM_LINES="$PROBLEM_LINES  $id  $(item_label "$id"): $reason"$'\n'
    else
      TARGET_COUNT=$((TARGET_COUNT + 1))
      TARGET_LINES="$TARGET_LINES  $id  $(item_label "$id")"$'\n'"      $(item_command "$id")"$'\n'
    fi
    return
  fi
  if [ -n "$reason" ]; then
    skip "$id" "$reason"
    return
  fi
  if [ "$MODE" = dry ]; then
    RUN_COUNT=$((RUN_COUNT + 1))
    printf '実行する    %s  %s\n            %s\n' "$id" "$(item_label "$id")" "$(item_command "$id")"
    return
  fi
  printf '=== %s %s %s\n' "$(date +%s)" "$id" "$(item_command "$id")" >> "$LOG"
  "$@" < /dev/null >> "$LOG" 2>&1
  finish "$id" "$?"
}

# Docker の項目の再確認 (計画の R39)。引数は、確認の種類 (image・volume・container・volumes・none) と確認の引数。合わなければ
# 変数 DOCKER_REASON に理由を入れ、項目が無ければ変数 DOCKER_GONE を 1 にする。docker は PATH で探す (計画の KTD11)
docker_check() {
  local kind="$1" actual ref expected found=0
  shift
  DOCKER_REASON=''
  DOCKER_GONE=0
  actual=$(docker info --format '{{.ID}}' < /dev/null 2>/dev/null)
  if [ -z "$actual" ]; then
    DOCKER_REASON='Docker Engine に接続できなかった (Docker Desktop が起動していないことがある)'
    return
  fi
  if [ "$actual" != "$DOCKER_ENGINE_ID" ]; then
    DOCKER_REASON='Docker Engine が、Docker の一覧を作った時と違う (コンテキストを切り替えたか、Docker Desktop を初期化した)'
    return
  fi
  case "$kind" in
    image)
      # タグが別の image に付け替わると、docker image rm <リポジトリ>:<タグ> が別の image を消すため、ID を確認する
      expected="$1"
      shift
      if [ -z "$(docker image inspect --format '{{.Id}}' "$expected" < /dev/null 2>/dev/null)" ]; then
        DOCKER_GONE=1
        return
      fi
      for ref in "$@"; do
        actual=$(docker image inspect --format '{{.Id}}' "$ref" < /dev/null 2>/dev/null)
        if [ -z "$actual" ]; then
          # もう一度実行するときは、無いタグを前の実行が外したものとして扱う。最後のタグの削除を Docker が拒否した後に、
          # 残りのタグで消せるようにするため (計画の R39)
          if [ "$RERUN" -eq 1 ]; then
            continue
          fi
          DOCKER_REASON="タグ $ref が無い (Docker の一覧を作った後に外された)"
          return
        fi
        if [ "$actual" != "$expected" ]; then
          DOCKER_REASON="タグ $ref が、Docker の一覧を作った後に、別の image に付け替わった"
          return
        fi
        found=1
      done
      if [ "$#" -gt 0 ] && [ "$found" -eq 0 ]; then
        DOCKER_REASON='どのタグも無い (Docker の一覧を作った後に外された)'
      fi
      ;;
    volume)
      actual=$(docker volume inspect --format '{{.CreatedAt}}' "$1" < /dev/null 2>/dev/null)
      if [ -z "$actual" ]; then
        DOCKER_GONE=1
      elif [ "$actual" != "$2" ]; then
        DOCKER_REASON='Docker の一覧を作った後に、同じ名前のボリュームが作り直された (作られた時刻が違う)'
      fi
      ;;
    container)
      if [ -z "$(docker container inspect --format '{{.Id}}' "$1" < /dev/null 2>/dev/null)" ]; then
        DOCKER_GONE=1
      fi
      ;;
    volumes)
      # 匿名ボリュームのまとまり。引数は、まとまりの名前を持つ関数の名前。どの名前も無ければ無いとし、一部が無いことは合わない
      # 理由にしない。実行するときは、今もある名前だけを消す (関数 volume_rm_existing。計画の R39)
      "$1" volumes_missing
      case $? in
        0) DOCKER_GONE=1 ;;
        1) ;;
        *) DOCKER_REASON='ボリュームの一覧を取れなかった (docker volume ls が失敗した)' ;;
      esac
      ;;
  esac
}

# 匿名ボリュームのまとまりの名前のうち、どれも無ければ 0、1 つでもあれば 1、ボリュームの一覧を取れなければ 2 を返す
# (計画の R39)
volumes_missing() {
  local existing name
  existing=$(docker volume ls --format '{{.Name}}' < /dev/null 2>/dev/null) || return 2
  for name in "$@"; do
    if printf '%s\n' "$existing" | grep -Fxq -- "$name"; then
      return 1
    fi
  done
  return 0
}

# 匿名ボリュームのまとまりの名前のうち、今もあるものだけを docker volume rm に渡す。どれも無ければ何もせずに成功する。一部だけを
# 消して失敗した後に、もう一度実行して残りを消せるようにするため (計画の R39・R43)
volume_rm_existing() {
  local existing name names=()
  existing=$(docker volume ls --format '{{.Name}}' < /dev/null) || return
  for name in "$@"; do
    if printf '%s\n' "$existing" | grep -Fxq -- "$name"; then
      names[${#names[@]}]="$name"
    fi
  done
  if [ "${#names[@]}" -eq 0 ]; then
    return 0
  fi
  docker volume rm "${names[@]}"
}

# image のタグ (タグの無い image は ID) のうち、今もあるものだけを docker image rm に渡す。もう一度実行するときに、前の実行が
# 外したタグを渡さないため (計画の R39)
image_rm_existing() {
  local ref refs=()
  for ref in "$@"; do
    if [ -n "$(docker image inspect --format '{{.Id}}' "$ref" < /dev/null 2>/dev/null)" ]; then
      refs[${#refs[@]}]="$ref"
    fi
  done
  if [ "${#refs[@]}" -eq 0 ]; then
    return 0
  fi
  docker image rm "${refs[@]}"
}

# Docker の項目を 1 つ処理する。再確認をし (計画の R39)、変数 MODE で決まることを行う。引数は、番号・確認の種類・確認の引数の
# 数・確認の引数・実行するコマンド。Docker のコマンドには -f・--force を付けず、使われているものは Docker の拒否に任せる
docker_item() {
  local id="$1" check="$2" count="$3" reason='' previous=0
  local checks=()
  shift 3
  while [ "$count" -gt 0 ]; do
    checks[${#checks[@]}]="$1"
    shift
    count=$((count - 1))
  done
  if done_before "$id"; then
    previous=1
    reason='前の実行で消した'
  else
    docker_check "$check" ${checks[@]+"${checks[@]}"}
    if [ "$DOCKER_GONE" -eq 1 ]; then
      # もう一度実行するときは、ディレクトリの項目のパスが無いときと同じく飛ばす (計画の R38・R39)
      if [ "$RERUN" -eq 1 ]; then
        previous=1
        reason='前の実行の後に無くなった'
      else
        reason='無い (Docker の一覧を作った後に消えた)'
      fi
    else
      reason="$DOCKER_REASON"
    fi
  fi
  settle "$id" "$previous" "$reason" "$@"
}
"""

_FOOTER = r"""
# もう一度実行するときか (前の実行の結果のファイルがある。計画の R41)。結果のファイルは開始の行を書く前に見る
RERUN=0
if [ -f "$RESULTS" ]; then
  RERUN=1
fi

# --- --dry-run (計画の R42)。再確認の結果と実行するコマンドを表示し、合わない項目があっても 0 で終了する ---
if [ "$DRY_RUN" -eq 1 ]; then
  echo '確認だけを行います (--dry-run)。何も消さず、結果のファイルにも書きません。'
  MODE=dry
  items
  printf '\n再確認に合った項目: %s・合わなかった項目: %s\n' "$RUN_COUNT" "$SKIPPED_COUNT"
  if [ -n "$SKIPPED_LINES" ]; then
    printf '再確認に合わなかった項目 (実行しない):\n%s' "$SKIPPED_LINES"
  fi
  exit 0
fi

# --- 全項目の再確認 (計画の R38)。前の実行で消したか無くなった項目のほかに、合わない項目が 1 つでもあれば、何も消さない ---
MODE=check
items
if [ -n "$DONE_LINES" ]; then
  printf '前の実行で消したか、前の実行の後に無くなった項目 (実行しない):\n%s' "$DONE_LINES"
fi
if [ "$PROBLEM_COUNT" -gt 0 ]; then
  printf '再確認に合わない項目:\n%s' "$PROBLEM_LINES"
  refuse '再確認に合わない項目があるので、何も消さずに終了します。アプリが起動しているなら、アプリを終了してから、もう一度実行してください。ほかの理由なら、Claude に相談してください。'
fi
if [ "$TARGET_COUNT" -eq 0 ]; then
  echo '前の実行で消したか無くなった項目のほかに、実行する項目はありません。何も消していません。'
  exit 0
fi

# --- 端末からの入力 (計画の R38) ---
printf '次の %s 項目を消します。\n%s' "$TARGET_COUNT" "$TARGET_LINES"
printf '消すなら、項目の数 (%s) を入力して Enter を押してください。中止するときは、何も入力せずに Enter を押してください: ' "$TARGET_COUNT"
ANSWER=''
if ! { read -r ANSWER < /dev/tty; } 2>/dev/null; then
  echo
  refuse '端末から入力を読めなかったので、何も消さずに終了します。端末で実行してください。'
fi
if [ -z "$ANSWER" ]; then
  refuse '中止しました。何も消していません。'
fi
if [ "$ANSWER" != "$TARGET_COUNT" ]; then
  refuse "入力 ($ANSWER) が項目の数 ($TARGET_COUNT) と違うので、何も消さずに終了します。"
fi
# 入力待ちの間に、選んだ項目・記録・設定が変わるか、削除のシェルスクリプトが消されるか作り直されることがあるので、作った後の
# 変更の検査をもう一度行う (計画の R10・R38)。results.tsv に何も書かずに終了するので、通常の実行の前なら作り直せる
if ! unchanged; then
  refuse_changed
fi

# --- 実行 (計画の R39〜R41)。項目ごとに、実行の直前にもう一度再確認する ---
# この実行が results.tsv を作るか。変数 RERUN は端末からの入力の前に決めたので、開始の行を書く直前にもう一度見る
NEW_RESULTS=1
if [ -e "$RESULTS" ]; then
  NEW_RESULTS=0
fi
# 開始の行を書く直前から下の検査を終えるまでは、INT と TERM を無視する。検査を終える前に中断すると、消すはずの results.tsv が
# 残るため (計画の KTD7)
trap '' INT TERM
if ! printf 'run-start\t%s\t%s\n' "$(date +%s)" "$(disk_free)" >> "$RESULTS"; then
  refuse "結果のファイル ($RESULTS) に書けなかったので、何も消さずに終了します。"
fi
# この実行が results.tsv を作ったときは、開始の行を書いた後にも、作った後の変更の検査を行う (計画の R38)。サブコマンドは、削除の
# シェルスクリプトを消してから results.tsv を確認するので、上の検査の後、開始の行を書く前に消されると、どちらも相手を見つけない
# (計画の KTD13)。合わなければ、書いた results.tsv を消して終了するので、作り直せる。results.tsv が前からあるときは、サブコマンドは
# 削除のシェルスクリプトを消さないので、行わない
if [ "$NEW_RESULTS" -eq 1 ] && ! unchanged; then
  /bin/rm -f -- "$RESULTS"
  refuse_changed
fi
trap on_interrupt INT TERM
MODE=run
items

# --- 集計 (計画の R40) ---
# 終了の行を書き終えるまでは、INT と TERM を無視する。書く間に中断すると、終了の行も中断の行も書かれず、比較がディスクの空きを
# 比べられなくなるため (計画の R41・R46)
trap '' INT TERM
printf 'run-end\t%s\t%s\n' "$(date +%s)" "$(disk_free)" >> "$RESULTS"
trap - INT TERM
printf '\n成功: %s・失敗: %s・実行しなかった: %s\n' "$OK_COUNT" "$FAILED_COUNT" "$SKIPPED_COUNT"
if [ -n "$FAILED_LINES" ]; then
  printf '失敗した項目 (コマンドの出力は %s にあります):\n%s' "$LOG" "$FAILED_LINES"
fi
if [ -n "$SKIPPED_LINES" ]; then
  printf '実行しなかった項目:\n%s' "$SKIPPED_LINES"
fi
if [ "$FAILED_COUNT" -gt 0 ]; then
  exit 1
fi
exit 0
"""


def _label(entry):
    if entry["docker"] is not None:
        return f"{printable(_display(entry))}  {lists.size_text(entry['bytes'])} (Docker の中の量)"
    return f"{printable(lists.display_path(entry['path']))}  {lists.format_size(entry['bytes'])}"


def _command_text(entry):
    """実行するコマンドの表示。匿名ボリュームのまとまりは、名前を並べずに数と行の数で示す (計画の R43)。"""
    return printable(lists.command_text(entry["command"]))


def _batch_function(entry):
    """匿名ボリュームのまとまりの名前を持つ関数の名前。まとまりでなければ None (計画の R39・R43)。"""
    if entry["docker"] is None or entry["docker"]["item"]["kind"] != docker.ANONYMOUS_VOLUMES:
        return None
    return f"docker_volumes_{entry['number']}"


def _batch_definition(entry):
    """匿名ボリュームのまとまりの関数の定義。100 個ずつの行ごとに、引数のコマンド (再確認の volumes_missing か、実行の
    volume_rm_existing) に名前を渡してすべての行を実行し、最初に 0 でなかった行の終了コードを返す (計画の R39・R43)。"""
    lines = [f"{_batch_function(entry)}() {{", "  local code first=0"]
    for argv in commands.argv_lines(entry["command"]):
        lines.append('  "$@" ' + " ".join(_quote(word) for word in argv[3:]))  # argv は docker volume rm <名前>...
        lines.append('  code=$?; if [ "$first" -eq 0 ]; then first=$code; fi')
    lines += ['  return "$first"', "}"]
    return "\n".join(lines)


def _case_function(name, entries, value):
    lines = [f"{name}() {{", '  case "$1" in']
    lines += [f"    {entry['number']}) printf '%s' {_quote(value(entry))} ;;" for entry in entries]
    lines += ["  esac", "}"]
    return "\n".join(lines)


def _comments(entry):
    """項目の説明のコメントの行 (計画の R16・KTD7)。"""
    result = entry["result"]
    lines = [f"# {entry['number']}  {_label(entry)}  {printable(lists.judgment_label(result))}"]
    if result["reason"]:
        lines.append(f"#     理由: {printable(result['reason'])}")
    if result["impact"]:
        lines.append(f"#     影響: {printable(result['impact'])}")
    if result["process_names"]:
        names = "・".join(printable(name) for name in result["process_names"])
        lines.append(f"#     アプリ: {names} (起動していれば実行しない)")
    claude = entry["claude"]
    if claude is not None:
        basis = "・".join(printable(text) for text in claude["basis"])
        lines.append(f"#     Claude が調べて書いたコマンド (記録した日: {claude['decided_on']}。根拠: {basis})")
    if _batch_function(entry):
        lines.append(f"#     匿名ボリューム {len(entry['command']['names']):,} 個。名前は、関数 {_batch_function(entry)} にある")
    if entry["kind"] == "asdf" and entry["packages"]:
        lines.append(f"#     消えるグローバルなパッケージ: {'・'.join(printable(name) for name in entry['packages'])}")
    for pin in entry["pins"]:
        lines.append(f"#     asdf の版の指定: {printable(pin['tool'])} {printable(pin['version'])} ({printable(pin['reason'])})")
    return lines


def _docker_call(entry):
    """Docker の項目の、関数 docker_item の呼び出しの引数。匿名ボリュームのまとまりは、名前を持つ関数で確認して消し、image
    は今もあるタグだけを消す。一部だけを消して失敗した後に、もう一度実行して残りを消せるようにするため (計画の R39)。"""
    check, args = docker.check(entry["docker"]["item"])
    function = _batch_function(entry)
    if function:
        return [check, [function], [function, "volume_rm_existing"]]
    argv = commands.argv(entry["command"])
    if entry["command"]["type"] == "docker-image":
        return [check, args, ["image_rm_existing", *argv[3:]]]  # argv は docker image rm <参照>...
    return [check, args, argv]


def _call(entry):
    if entry["docker"] is not None:
        check, args, command = _docker_call(entry)
        head = ["docker_item", entry["number"], check, str(len(args)), *args]
        return " ".join(_quote(word) for word in head) + " \\\n  " + " ".join(_quote(w) for w in command)
    names = entry["result"]["process_names"]
    identity = "" if entry["kind"] == "asdf" else entry["identity"]  # asdf uninstall は確認しない (計画の R39)
    head = ["item", entry["number"], entry["path"], identity, str(len(names)), *names]
    return " ".join(_quote(word) for word in head) + " \\\n  " + " ".join(_quote(w) for w in commands.argv(entry["command"]))


def _inputs(run):
    """削除のシェルスクリプトが実行の時に比べるファイルの組 (今のファイル, 作った時のコピー) の配列。どちらも、保存先の
    ディレクトリからの相対パス (計画の R10)。"""
    return [(name, lists.run_file(run, SNAPSHOT, os.path.basename(name)))
            for name in (lists.run_file(run, lists.SELECTION), records.RECORDS, config.CONFIG)]


def _inputs_function(run):
    """関数 inputs_unchanged の定義。今のファイルと作った時のコピーが、どれも同じなら成功する。"""
    home = store.home()
    checks = [f"same_file {_quote(os.path.join(home, live))} {_quote(os.path.join(home, copy))}"
              for live, copy in _inputs(run)]
    return "inputs_unchanged() {\n  " + " &&\n    ".join(checks) + "\n}"


def render(run, entries, created_at, script_id):
    """削除のシェルスクリプトの中身。entries は実行する順の項目、created_at は作った時刻 (datetime)、script_id は作るたびに
    変わる ID。作り直すと作った時のコピーも置き換わり、コピーとの比較では作り直す前の削除のシェルスクリプトを区別できない
    ので、この ID で区別する (計画の R10)。"""
    head = _HEADER.replace("@RUN@", run).replace("@COUNT@", str(len(entries)))
    variables = [
        f"SCRIPT_ID={script_id}",
        f"CREATED_AT={int(created_at.timestamp())}",
        f"MAX_AGE={MAX_AGE_SECONDS}",
        f"RUN_ID={_quote(run)}",
        f"ITEM_COUNT={len(entries)}",
        f"ITEM_IDS={_quote(' '.join(entry['number'] for entry in entries))}",
        f"RUN_DIR={_quote(os.path.dirname(path(run)))}",
        f'SELF="$RUN_DIR/{SCRIPT}"',
        f'RESULTS="$RUN_DIR/{RESULTS}"',
        f'LOG="$RUN_DIR/{LOG}"',
    ]
    sections = {entry["docker"]["section"]["engine_id"] for entry in entries if entry["docker"] is not None}
    if sections:
        # 選んだ項目の Docker の項目は、1 つの Docker の一覧のものだけ (計画の R10) なので、Docker Engine の ID は 1 つ
        [engine_id] = sections
        variables.append(f"DOCKER_ENGINE_ID={_quote(engine_id)}  # Docker の一覧を作った時の Docker Engine の ID (計画の R39)")
    batches = [_batch_definition(entry) for entry in entries if _batch_function(entry)]
    parts = [head, "\n".join(variables), "",
             "# 項目の表示 (端末からの入力の前・--dry-run・結果の表示に使う)",
             _case_function("item_label", entries, _label), "",
             _case_function("item_command", entries, _command_text), "",
             "# 作った時の選んだ項目・記録・設定と、今のファイルを比べる (計画の R10)",
             _inputs_function(run),
             _BODY.rstrip("\n"), ""]
    if batches:
        parts += ["# 匿名ボリュームのまとまりの名前。100 個ずつの行ごとに、引数のコマンド (volumes_missing か volume_rm_existing) を",
                  "# 実行し、最初に 0 でなかった行の終了コードを返す (計画の R39・R43・KTD11)", "\n\n".join(batches), ""]
    parts += ["# --- 項目 (計画の R43 の順)。全項目の再確認・--dry-run・実行の 3 つの場面で呼ぶ (計画の KTD7) ---",
              "items() {"]
    for index, kind in enumerate(kind for kind in KINDS if any(entry["kind"] == kind for entry in entries)):
        parts += ["", f"# --- {index + 1}. {KIND_LABELS[kind]} ---"]
        for entry in (entry for entry in entries if entry["kind"] == kind):
            parts += [""] + _comments(entry) + [_call(entry)]
    # 項目の呼び出しは字下げしない。パスに改行があると、引用符の中の行頭に空白が入り、別のパスになるため
    return "\n".join(parts + ["}"]) + "\n" + _FOOTER


# --- before.json ----------------------------------------------------------------------------------------------------

def _raw_errors(raw):
    if (not isinstance(raw, dict) or list(raw) != list(RAW_KEYS) or not isinstance(raw["path"], str)
            or not os.path.isabs(raw["path"])):
        return ["docker_raw が、キー path (絶対パス)・bytes・error を持つオブジェクトでない"]
    measured = type(raw["bytes"]) is int and raw["bytes"] >= 0 and raw["error"] is None
    unmeasured = raw["bytes"] is None and isinstance(raw["error"], str)
    return [] if measured or unmeasured else ["docker_raw の bytes が 0 以上の整数で error が null か、bytes が null で error が"
                                              "文字列か、のどちらでもない"]


def _before_item_errors(where, item):
    """before.json の項目の誤りの配列。Docker の項目は path が null で、label を持ち、bytes は null (量が不明の image) でもよい。"""
    is_docker = isinstance(item, dict) and item.get("kind") in DOCKER_KINDS
    keys = DOCKER_BEFORE_ITEM_KEYS if is_docker else BEFORE_ITEM_KEYS
    if not isinstance(item, dict) or list(item) != list(keys):
        return [f"{where} が、キー {'・'.join(BEFORE_ITEM_KEYS)} (Docker の項目は、それと label) だけを持つオブジェクトでない"]
    errors = []
    if not isinstance(item["id"], str) or not _NUMBER.match(item["id"]):
        errors.append(f"{where} の id が番号の形でない")
    if is_docker:
        if item["path"] is not None or not isinstance(item["label"], str):
            errors.append(f"{where} の path が null でないか、label が文字列でない")
    elif not isinstance(item["path"], str) or not os.path.isabs(item["path"]):
        errors.append(f"{where} の path が絶対パスでない")
    if not (type(item["bytes"]) is int and item["bytes"] >= 0) and not (is_docker and item["bytes"] is None):
        errors.append(f"{where} の bytes が 0 以上の整数でない")
    try:
        datetime.datetime.fromisoformat(item["measured_at"])
    except (TypeError, ValueError):
        errors.append(f"{where} の measured_at が ISO 8601 の時刻でない")
    if item["kind"] not in KINDS:
        errors.append(f"{where} の kind が {'・'.join(KINDS)} のどれでもない")
    return errors


def before_errors(data):
    """before.json の中身の形の誤りの配列 (files.md の節「`before.json`」)。Docker の項目を入れたときは、キー docker_raw も持つ。"""
    if not isinstance(data, dict) or list(data) not in (list(BEFORE_KEYS), list(DOCKER_BEFORE_KEYS)):
        return [f"キーが {'・'.join(BEFORE_KEYS)} (Docker の項目を入れたときは、それと docker_raw) のオブジェクトでない"]
    errors = _raw_errors(data["docker_raw"]) if "docker_raw" in data else []
    try:
        datetime.datetime.fromisoformat(data["created_at"])
    except (TypeError, ValueError):
        errors.append("created_at が ISO 8601 の時刻でない")
    if not isinstance(data["items"], list):
        return errors + ["items が配列でない"]
    for index, item in enumerate(data["items"]):
        errors += _before_item_errors(f"items[{index}]", item)
    if any(isinstance(item, dict) and item.get("kind") in DOCKER_KINDS for item in data["items"]) != ("docker_raw" in data):
        errors.append("Docker の項目があるのに docker_raw が無いか、Docker の項目が無いのに docker_raw がある")
    return errors


def _before(entries, created_at, raw):
    """before.json の中身。raw は Docker.raw の du (モジュール docker の関数 raw_usage の返り値)。Docker の項目が無ければ None
    で、キー docker_raw を書かない (計画の KTD11・KTD13)。"""
    items = []
    for entry in entries:
        item = {"id": entry["number"], "path": entry["path"], "bytes": entry["bytes"], "measured_at": entry["measured_at"],
                "kind": entry["kind"]}
        if entry["docker"] is not None:
            item["label"] = entry["docker"]["label"]
        items.append(item)
    data = {"version": store.VERSION, "created_at": created_at.isoformat(timespec="seconds"), "items": items}
    if raw is not None:
        data["docker_raw"] = {key: raw[key] for key in RAW_KEYS}
    return data


# --- 出力 -----------------------------------------------------------------------------------------------------------

def _item_view(order, entry):
    result = entry["result"]
    return {"order": order, "number": entry["number"], "path": entry["path"],
            "display": _display(entry), "bytes": entry["bytes"],
            "size": lists.size_text(entry["bytes"]), "judgment": result["judgment"],
            "judgment_label": lists.judgment_label(result), "reason": result["reason"], "kind": entry["kind"],
            "command_text": lists.command_text(entry["command"]), "impact": result["impact"],
            "process_names": list(result["process_names"]), "claude_command": entry["claude"] is not None,
            "asdf_pins": [{key: pin[key] for key in ("tool", "version", "env", "reason")} for pin in entry["pins"]]}


def _table(views):
    lines = [TABLE_HEADER, "| --- | --- | --- | --- | --- | --- |"]
    for view in views:
        command = lists.code_span(view["command_text"])
        if view["claude_command"]:
            command += " (Claude が書いたコマンド)"
        shown = view["display"] if view["path"] is None else lists.code_span(view["display"])
        lines.append(f"| {view['order']} | {view['number']} | {lists.table_cell(shown)} | "
                     f"{view['size']} | {lists.table_cell(view['judgment_label'])} | {lists.table_cell(command)} |")
    return "\n".join(lines)


def _previous(previous):
    if previous is None:
        return None
    return {key: previous[key] for key in ("judgment", "decided_by", "decided_on")}


def _selected_display(selected, listed):
    """選んだ項目のファイルの要素を示す文字列。Docker の項目は、一覧のファイルから種類と名前を求める。"""
    if not lists.is_docker_selected(selected):
        return lists.display_path(selected["path"])
    try:
        item = listed.selected_entry(selected)
    except lists.Rejected:
        return f"Docker の項目 {selected['docker']['key']}"
    return docker.display(item, listed.section(selected["number"]))


def _require_entries(entries, excluded):
    """入れられる項目が 1 つも無ければ、作らないことと、入れなかった項目ごとの理由を示す lists.Rejected を送出する。"""
    if not entries:
        raise lists.Rejected(["削除のシェルスクリプトに入れられる項目が無いので、作らない"]
                             + [f"{e['number']} ({e['display']}): {'。'.join(e['reasons'])}" for e in excluded])


def _pair(selected):
    """選んだ項目のファイルの要素を区別する値。ディレクトリは番号とパス、Docker の項目は番号と種類と名前か ID。"""
    if lists.is_docker_selected(selected):
        return selected["number"], ("docker", selected["docker"]["kind"], selected["docker"]["key"])
    return selected["number"], selected["path"]


def _still_valid(entry, selected, excluded):
    """ロックの中で確認し直す。項目がまだ同じ番号で選んだ項目 (selected。番号とパスの組の集合) にあり、作るときの確認と
    同じディレクトリのままか。違えば、理由を excluded に足して False を返す。作るときの確認の後 (ほかの項目の下を探して
    いる間など) に、項目が選んだ項目から外されるか、ディレクトリが消えるか置き換わることがあるため (計画の R10・R12)。
    番号も比べるのは、外した項目を別の番号で選び直したときに、選んだ項目に無い番号を書かないため。判定と選べない理由は、
    関数 create が、再度読み込んだ記録と設定で関数 _prepare をもう一度呼んで確認する。"""
    if _pair(entry["selected"]) not in selected:
        reasons = ["作っている間に、選んだ項目から外された"]
    elif entry["docker"] is not None:
        reasons = []
    else:
        identity, reasons = _identity(entry["path"])
        if not reasons and identity != entry["identity"]:
            reasons = ["作るときの確認の後に、別のディレクトリに置き換わった"]
    if reasons:
        excluded.append(lists.rejected_item({"number": entry["number"], "display": _display(entry)}, reasons))
        return False
    return True


def create(run, *, now=None, today=None, clock=time.monotonic):
    """サブコマンド script create。選んだ項目から削除のシェルスクリプトを作る (計画の R10・R12・R21・R37・KTD7・KTD13・KTD17)。

    now は作った時刻 (datetime。テストで使う)、today は記録に書く日付、clock は下の探索の時間の上限に使う時計。
    """
    base = {"run": run, "script": None, "commands": None, "table": None, "items": [], "claude_commands": [],
            "excluded": [], "recorded": [], "summary": None, "docker_summary": None, "docker_raw": None}
    excluded = []
    try:
        lists.check_run(run)
        _check_not_run(run)
        ctx = lists.load_context()
        selected = lists.read_selection(run)
        if not selected:
            raise lists.Rejected(["選んだ項目が無い。select add で消す項目を選んでから作る"])
        listed = lists.Lists(run)
        entries = []
        for item in selected:
            entry, reasons, app_worktree = _prepare(item, ctx, listed, clock)
            if reasons:
                excluded.append(lists.rejected_item({"number": item["number"], "display": _selected_display(item, listed)},
                                                    reasons, app_worktree))
            else:
                entries.append(entry)
        _require_entries(entries, excluded)
        # Docker の項目を入れるときは、Docker.raw の du を測って before.json に書く (計画の KTD11・KTD13)。時間がかかることが
        # あるので、ロックを取る前に測る
        raw = (docker.raw_usage(docker.raw_path(ctx.env.home), timeout=ctx.timeout)
               if any(entry["docker"] is not None for entry in entries) else None)
        with store.transaction() as tx:
            _check_not_run(run)  # ロックを取る前に、利用者が実行したことがあるため
            current = lists.read_selection(run, tx)
            pairs = {_pair(item) for item in current}
            # 作るときの確認の後に、ほかのプロセスが記録と設定を変えたことがあるので、再度読み込んで、判定と選べない理由の検査を
            # もう一度行う。下を探す検査は時間がかかるので、もう一度行わない (計画の R12)。書き込みはどれもロックを取って
            # 行うので、ここで読んだ内容は、書き終えるまで変わらない
            ctx = lists.load_context()
            rechecked = []
            for entry in entries:
                if not _still_valid(entry, pairs, excluded):
                    continue
                again, reasons, app_worktree = _prepare(entry["selected"], ctx, listed, clock, search=False)
                if reasons:
                    excluded.append(lists.rejected_item({"number": entry["number"], "display": _display(entry)}, reasons,
                                                        app_worktree))
                else:
                    rechecked.append(again)
            entries = rechecked
            # 作るときの確認の後に足された項目は確認していないので入れず、選んだ項目にあるのに入れなかったことを示す
            known = {_pair(item) for item in selected}
            excluded.extend(lists.rejected_item(
                {"number": item["number"], "display": _selected_display(item, listed)},
                ["作っている間に、選んだ項目に足された。入れるには、script create をもう一度実行する"])
                for item in current if _pair(item) not in known)
            _require_entries(entries, excluded)
            # 確認し直しで Docker の項目が無くなったら、ロックの前に測った Docker.raw の du を書かない。docker_raw は、Docker の
            # 項目を入れたときだけ書く (計画の KTD11・KTD13。before.json の検査 before_errors も、そのとおりかを見る)
            if not any(entry["docker"] is not None for entry in entries):
                raw = None
            entries.sort(key=_sort_key)
            _pin(entries, ctx)
            moment = now or datetime.datetime.now().astimezone()
            text = render(run, entries, moment, secrets.token_hex(16))
            # 判定表と同じ判定 (判定表の行で決まった「消してよい」) の項目と、使われているかどうかで判定が決まった項目
            # (asdf の一覧の項目と git の worktree) と、Docker の項目は記録しない (計画の R21)
            targets = [entry for entry in entries
                       if not (entry["result"]["source"] == "table" and entry["result"]["judgment"] == "deletable")
                       and entry["result"]["source"] != "usage" and entry["docker"] is None]
            # 親のディレクトリの記録で判定が決まった項目の新しい記録には、その判定のプロセス名と影響を持たせる (計画の R21)
            inherit = {entry["path"]: {"process_names": list(entry["result"]["process_names"]),
                                       "impact": entry["result"]["impact"]}
                       for entry in targets
                       if entry["result"]["source"] == "record" and entry["result"]["record"]["path"] != entry["path"]}
            data, written, errors = records.prepare_deletable(tx, [entry["path"] for entry in targets], env=ctx.env,
                                                              today=today, inherit=inherit)
            if errors:
                raise lists.Rejected(errors)
            # 古い削除のシェルスクリプト → before.json → 削除のシェルスクリプト → records.json → 作った時のコピーの順に書く。
            # 書き込みは 1 つずつ確定し、後の書き込みが失敗しても前の書き込みは戻らない。この順なら、途中で失敗しても、
            # 削除のシェルスクリプトがあれば before.json がそれに対応し、削除のシェルスクリプトの無い記録が残らない。コピーが
            # 無いか古ければ、削除のシェルスクリプトは何も消さずに終了する (計画の KTD13)
            tx.remove(lists.run_file(run, SCRIPT))
            # 古い削除のシェルスクリプトを消した後に、通常の実行が始まっていないかをもう一度確認する。始まっていれば、何も
            # 書かずに誤りを返す。実行中の削除のシェルスクリプトは、開始の行を書いた後と項目ごとに自分のファイルを確認し、
            # 書いた results.tsv を消して終了するか、残りの項目を実行しない (計画の KTD13)
            _check_not_run(run)
            tx.write(lists.run_file(run, BEFORE), _before(entries, moment, raw))
            tx.write_text(lists.run_file(run, SCRIPT), text)
            if data is not None:
                records.save(tx, data)
            for live, copy in _inputs(run):
                tx.copy(live, copy)
        views = [_item_view(order, entry) for order, entry in enumerate(entries, start=1)]
        script_path = path(run)
        total = sum(entry["bytes"] for entry in entries if entry["docker"] is None)
        expires_at = moment + datetime.timedelta(seconds=MAX_AGE_SECONDS)
        return {"status": "ok", **base,
                "script": {"path": script_path, "created_at": moment.isoformat(timespec="seconds"),
                           "expires_at": expires_at.isoformat(timespec="seconds")},
                "commands": {"dry_run": f"/bin/bash {_quote(script_path)} --dry-run",
                             "run": f"/bin/bash {_quote(script_path)}"},
                "table": _table(views), "items": views,
                "claude_commands": [{"number": view["number"], "display": view["display"],
                                     "command_text": view["command_text"], "impact": entry["claude"]["impact"],
                                     "reason": entry["claude"]["reason"], "decided_on": entry["claude"]["decided_on"]}
                                    for view, entry in zip(views, entries) if entry["claude"] is not None],
                "excluded": excluded,
                "recorded": [{"number": entry["number"], "display": lists.display_path(entry["path"]),
                              "previous": _previous(item["previous"])} for entry, item in zip(targets, written)],
                "summary": {"count": sum(1 for entry in entries if entry["docker"] is None), "bytes": total,
                            "size": lists.format_size(total)},
                "docker_summary": lists.docker_summary([entry["selected"] for entry in entries]),
                "docker_raw": None if raw is None else {"display": lists.display_path(raw["path"]), "bytes": raw["bytes"],
                                                        "error": raw["error"]},
                "errors": []}
    except lists.Rejected as e:
        return {"status": "unsatisfied", **base, "excluded": excluded, "errors": e.errors}
