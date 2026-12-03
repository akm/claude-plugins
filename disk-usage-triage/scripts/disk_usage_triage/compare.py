"""比較 (計画 docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の R46・R47・KD15・KTD13・KTD15)。

利用者が削除のシェルスクリプトを実行した後に、削除のシェルスクリプトに入れた項目 (ファイル `before.json` の項目) ごとの、
実行の前と後の使用量と結果、ディスクの空きの前と後を示す。空きが増えた量が消した量よりかなり少ないときは、理由の候補と
確認するコマンドを示す。読むファイルの様式の SSOT は、文書 `disk-usage-triage/references/files.md` の節「`before.json`」
「`results.tsv`」。比較の規則の SSOT は、計画の R46 と KTD13。

- 項目の行は、`before.json` の `id` で対応させる。選んだ項目のファイル `selection.json` は、通常の実行の後にも変わりうるので
  使わない (計画の KTD13)。
- 結果のファイル `results.tsv` の 1 行目が開始の行であることを前提にしない (計画の R46)。
- 何も書かない。実行するたびに、実行の後の使用量を測り直す (計画の KTD13)。
- 出力に、トリアージのディレクトリのパスを含めない。Claude がそのパスをコマンドに書くと、hook が拒否するため (計画の KTD17)。
- Docker の項目は、実行の後の使用量を測らず、消した量に入れない。Docker.raw の du を、作成の時と比較の時で示す。成功した
  Docker の項目があれば、「かなり少ない」の判定をせず、比較の時のディスクの空きも示す。Docker.raw は、削除のシェルスクリプトが
  終了した後も小さくなるため (計画の R46・R47・KTD13)。
"""

import datetime
import os
import re
import shutil
import stat

from . import docker, lists, scan as du_scan, script, store

ITEM_COLUMNS = 6  # 項目の行をタブで区切った列の数 (種類・項目の ID・結果・終了コード・時刻・理由。files.md の節「`results.tsv`」)
RUN_COLUMNS = 3  # 開始・終了・中断の行をタブで区切った列の数 (種類・時刻・ディスクの空き)
OUTCOMES = ("ok", "failed", "skipped", "none")  # 項目の結果。none は、どの実行にもその項目の行が無い (計画の R46)
LOW_GAIN = (8, 10)  # 空きが増えた量が、消した量のこの割合 (80%) 未満なら、理由の候補を示す (計画の KTD13)
TABLE_HEADER = "| 順 | 番号 | パス | 実行の前 | 実行の後 | 結果 |"
SNAPSHOT_COMMANDS = ("tmutil listlocalsnapshots /", "diskutil apfs listSnapshots /System/Volumes/Data")  # 計画の R46

_DIGITS = re.compile(r"[0-9]+\Z")  # \d は ASCII でない数字にも一致するので使わない
# 結果のファイルで数を書く列の値と、before.json の使用量 (bytes) の上限 (この値は含まない)。削除のシェルスクリプトが書く数
# (Unix 時刻・バイト・終了コード) と、du で測った使用量は、どれも 64 ビットの符号付き整数に入る
_MAX_NUMBER = 2 ** 63
_START, _ITEM, _END, _INTERRUPTED = script.RESULT_LINE_KINDS


class Malformed(Exception):
    """結果のファイルに形の違う行がある。errors は、行番号と理由の配列 (計画の KTD13)。"""

    def __init__(self, errors):
        super().__init__("。".join(errors))
        self.errors = list(errors)


# --- results.tsv の読み取り -----------------------------------------------------------------------------------------

def _number(text):
    """数を書く列の値。数字だけでできていて _MAX_NUMBER 未満なら int、そうでなければ None。

    桁数を先に比べるのは、int への変換が 4300 桁を越える文字列で ValueError を送出するため。上限を設けるのは、使用量の表示
    (lists.format_size) が、浮動小数点で表せない大きさの数で OverflowError を送出するため。
    """
    if not _DIGITS.match(text) or len(text) > len(str(_MAX_NUMBER)):
        return None
    value = int(text)
    return value if value < _MAX_NUMBER else None


def _timestamp(text):
    """時刻を書く列の値。_number で読めて、datetime.datetime.fromtimestamp で表せる (表示できる) なら int、そうでなければ
    None。"""
    value = _number(text)
    if value is None:
        return None
    try:
        datetime.datetime.fromtimestamp(value)
    except (OverflowError, ValueError, OSError):
        return None
    return value


def _run_line(fields):
    """開始・終了・中断の行の時刻とディスクの空き。返り値は ({time, free}, 誤りの配列)。空きは、読めなかったときは None。"""
    errors = []
    time = _timestamp(fields[1])
    if time is None:
        errors.append(f"時刻が、数字でないか、表せる範囲の外 ({fields[1]!r})")
    if fields[2] == "":
        free = None
    else:
        free = _number(fields[2])
        if free is None:
            errors.append(f"ディスクの空きが、数字か空でないか、表せる範囲の外 ({fields[2]!r})")
    return {"time": time, "free": free}, errors


def _item_line(fields, ids):
    """項目の行。返り値は (項目の ID, {result, exit_code, time, reason}, 誤りの配列)。"""
    _, number, result, code, time, reason = fields
    errors = []
    if number not in ids:
        errors.append(f"項目の ID ({number}) が、before.json に無い")
    if result not in script.ITEM_RESULTS:
        errors.append(f"知らない結果 ({result!r}) の行")
    exit_code = _number(code)
    if result == "ok" and exit_code != 0:
        errors.append(f"ok の行の終了コードが 0 でない ({code!r})")
    if result == "failed" and (exit_code is None or exit_code == 0):
        errors.append(f"failed の行の終了コードが、0 でない数字でない ({code!r})")
    if result == "skipped" and code != "":
        errors.append(f"skipped の行に終了コードがある ({code!r})")
    if result in ("ok", "failed") and reason != "":
        errors.append(f"{result} の行に理由がある")
    if result == "skipped" and reason == "":
        errors.append("skipped の行に理由が無い")
    if _timestamp(time) is None:
        errors.append(f"時刻が、数字でないか、表せる範囲の外 ({time!r})")
    return number, {"result": result, "exit_code": exit_code, "time": _timestamp(time), "reason": reason or None}, errors


def read_results(data, ids):
    """結果のファイル results.tsv の中身 (バイト列) を読む。ids は before.json の項目の ID の集まり。

    返り値の辞書のキー:
      runs          実行の配列。開始の行から次の開始の行の前までを 1 つの実行とする。要素は {start: {time, free},
                    end: {kind (run-end か interrupted), time, free} か None (終了の行も中断の行も無い)}。free は、
                    読めなかったときは None
      before_start  最初の開始の行より前に、ほかの行があるか (計画の R46)
      parallel      同じ削除のシェルスクリプトを並行して実行したかもしれない形があるか。実行の終了の行か中断の行の後に、開始の
                    行の無い行がある形と、終了の行も中断の行も無い実行の後に、開始の行がある形 (計画の R46)。後の形は、前の
                    実行が終了の行を書かずに終了した後に、もう一度実行したときにもでき、区別できない
      lines         項目の ID から、その項目の行の配列 (ファイルの順) への辞書。要素は {result, exit_code, time, reason}

    形の違う行 (知らない行の種類・列の数の違い・数字でないか表せる範囲の外の時刻か空き・知らない結果・before.json に無い ID
    など) が 1 つでもあれば、すべての行番号と理由を持つ Malformed を送出する (計画の KTD13)。最初の開始の行より前の行と、実行の
    終了の行の後の、開始の行の無い行は、形の違う行に数えない。
    """
    text = data.decode("utf-8", errors="surrogateescape")
    if text == "":
        raise Malformed(["結果のファイルに行が無い"])
    lines = text.split("\n")
    complete = lines[-1] == ""
    if complete:
        lines.pop()
    runs, item_lines, errors = [], {}, []
    before_start = parallel = False
    for index, line in enumerate(lines, start=1):
        where = f"{index} 行目"
        if index == len(lines) and not complete:
            errors.append(f"{where}: 末尾に改行が無い (書いている途中で終了したかもしれない)")
            continue
        fields = line.split("\t")
        kind = fields[0]
        expected = ITEM_COLUMNS if kind == _ITEM else RUN_COLUMNS if kind in (_START, _END, _INTERRUPTED) else None
        if expected is None:
            errors.append(f"{where}: 知らない行の種類 ({kind!r})")
            continue
        if len(fields) != expected:
            errors.append(f"{where}: 列の数が {expected} でない ({len(fields)})")
            continue
        if kind != _START and not runs:
            before_start = True
        elif kind != _START and runs[-1]["end"] is not None:
            parallel = True
        elif kind == _START and runs and runs[-1]["end"] is None:
            parallel = True
        if kind == _ITEM:
            number, entry, found = _item_line(fields, ids)
            errors += [f"{where}: {error}" for error in found]
            item_lines.setdefault(number, []).append(entry)
            continue
        values, found = _run_line(fields)
        errors += [f"{where}: {error}" for error in found]
        if kind == _START:
            runs.append({"start": values, "end": None})
        elif runs:
            runs[-1]["end"] = {"kind": kind, **values}
    if errors:
        raise Malformed(errors)
    return {"runs": runs, "before_start": before_start, "parallel": parallel, "lines": item_lines}


def outcome(lines):
    """項目の行の配列から、項目の結果を決める。どれかの実行で ok なら ok、そうでなければその項目の最後の行の結果。行が無ければ
    none (計画の R46・KTD13)。返り値は {result, exit_code, reason}。"""
    if any(line["result"] == "ok" for line in lines):
        return {"result": "ok", "exit_code": 0, "reason": None}
    if not lines:
        return {"result": "none", "exit_code": None, "reason": None}
    last = lines[-1]
    return {"result": last["result"], "exit_code": last["exit_code"], "reason": last["reason"]}


def disk_free(results):
    """ディスクの空きの、実行の前 (最初の実行の開始の行) と後 (最後の実行の終了の行か中断の行) (計画の KTD13)。

    返り値は {before, after, error}。比べられないときは、使えない値を None にし、error に理由を書く (計画の R46)。
    """
    runs = results["runs"]
    if results["before_start"] or not runs:
        return {"before": None, "after": None,
                "error": "結果のファイルの最初の開始の行より前に、ほかの行がある (作り直す前と後の削除のシェルスクリプトを"
                         "並行して実行したときなど)。実行の前の空きが分からない"}
    before = runs[0]["start"]["free"]
    if results["parallel"]:
        return {"before": before, "after": None,
                "error": "結果のファイルに、実行の終了の行の後の、開始の行の無い行か、終了の行も中断の行も無い実行の後の開始の"
                         "行がある (同じ削除のシェルスクリプトを並行して実行したときや、前の実行が終了の行を書かずに終了した"
                         "後にもう一度実行したとき)。実行の後の空きが分からない"}
    last = runs[-1]["end"]
    if last is None:
        return {"before": before, "after": None,
                "error": "最後の実行に、終了の行も中断の行も無い (実行中か、端末を閉じるなどで終了した)。実行中なら、"
                         "終了してからもう一度比べる"}
    after = last["free"]
    if before is None or after is None:
        return {"before": before, "after": after,
                "error": "削除のシェルスクリプトが、使う行のディスクの空きを読めなかった"}
    return {"before": before, "after": after, "error": None}


# --- 実行の後の使用量 -----------------------------------------------------------------------------------------------

# Docker の項目の実行の後 (測らない。計画の R46)
DOCKER_AFTER = {"state": "docker", "bytes": None, "error": None, "unreadable": 0}


def _unmeasured(error):
    return {"state": "unmeasured", "bytes": None, "error": error, "unreadable": 0}


def measure(path, *, timeout):
    """項目の実行の後の使用量を、一覧と同じ du で測る (計画の R46・KTD4・KTD13)。timeout は du の時間の上限 (秒)。

    返り値の辞書のキー:
      state       measured (測った)・absent (パスが無い。使用量は 0)・unmeasured (測れなかった)
      bytes       使用量 (バイト)。unmeasured のときは None
      error       unmeasured のときの理由。ほかは None
      unreadable  du が読めなかったパスの数。1 以上なら、bytes は実際より少ない
    """
    try:
        st = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return {"state": "absent", "bytes": 0, "error": None, "unreadable": 0}
    except OSError as e:
        return _unmeasured(f"パスを確認できない ({e.strerror})")
    if stat.S_ISLNK(st.st_mode):
        return _unmeasured("パスがシンボリックリンクになっている (リンク先は測らない)")
    if not stat.S_ISDIR(st.st_mode):
        return _unmeasured("パスがディレクトリでない")
    # du はシンボリックリンクを解決したパスを調べるので、途中にシンボリックリンクがあると、別のディレクトリを測る
    if os.path.realpath(path) != path:
        return _unmeasured("パスの途中に、シンボリックリンクがある")
    scanned = du_scan.scan_directory(path, timeout=timeout)
    if scanned["status"] != du_scan.STATUS_OK:
        return _unmeasured(scanned["error"])
    unreadable = len(scanned["unreadable"]) + sum(len(item["unreadable"]) for item in scanned["items"])
    return {"state": "measured", "bytes": scanned["bytes"], "error": None, "unreadable": unreadable}


# --- 集計 -----------------------------------------------------------------------------------------------------------

def deleted_amount(entries):
    """消した量。成功した項目ごとの「実行の前の使用量 − 実行の後の使用量」(負なら 0) の合計 (計画の R46)。

    entries の要素は {number, bytes (実行の前の使用量), result, after (関数 measure の返り値)}。返り値は (消した量か None,
    実行の後の使用量を測れなかった成功した項目の番号の配列)。1 つでもあれば、消した量は None。Docker の項目 (after の state が
    docker) は入れない (計画の KTD13)。
    """
    oks = [entry for entry in entries if entry["result"] == "ok" and entry["after"]["state"] != "docker"]
    missing = [entry["number"] for entry in oks if entry["after"]["state"] == "unmeasured"]
    if missing:
        return None, missing
    return sum(max(0, entry["bytes"] - entry["after"]["bytes"]) for entry in oks), []


def low_gain(gained, deleted):
    """空きが増えた量 gained が、消した量 deleted の 80% 未満か (計画の KTD13)。deleted が 0 なら判定しない (False)。"""
    numerator, denominator = LOW_GAIN
    return deleted > 0 and gained * denominator < deleted * numerator


def ratio(gained, deleted):
    """消した量に対する、空きが増えた量の割合 (整数の %。切り捨て)。空きが減ったときと、消した量が 0 のときは None。"""
    if deleted <= 0 or gained < 0:
        return None
    return gained * 100 // deleted


def signed_size(value):
    """使用量の表示 (計画の R8) に、負なら - を付けたもの。"""
    return f"-{lists.format_size(-value)}" if value < 0 else lists.format_size(value)


# --- 表示 -----------------------------------------------------------------------------------------------------------

def _text(value):
    """表示する文字列。UTF-8 として読めないバイト (surrogate のコードポイント) を \\xff の形にする (計画の KTD2)。"""
    return value.encode("utf-8", errors="surrogateescape").decode("utf-8", errors="backslashreplace")


def _clock(timestamp):
    return datetime.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")


def _after_cell(after):
    if after["state"] == "docker":
        return "測らない (Docker の項目)"
    if after["state"] == "absent":
        return "無い"
    if after["state"] == "unmeasured":
        return f"測れない ({_text(after['error'])})"
    return lists.format_size(after["bytes"])


def _result_cell(view):
    if view["result"] == "ok":
        return "成功"
    if view["result"] == "failed":
        return f"失敗 (終了コード {view['exit_code']})"
    if view["result"] == "skipped":
        return f"実行しなかった ({_text(view['reason'])})"
    return "結果が無い"


def _table(views):
    lines = [TABLE_HEADER, "| --- | --- | --- | --- | --- | --- |"]
    for view in views:
        shown = view["display"] if view["path"] is None else lists.code_span(view["display"])
        cells = [str(view["order"]), view["number"], shown, view["before"]["size"],
                 _after_cell(view["after"]), _result_cell(view)]
        lines.append("| " + " | ".join(lists.table_cell(cell) for cell in cells) + " |")
    return "\n".join(lines)


def _runs_note(runs):
    """実行の回数と日時の注記。"""
    if not runs:
        return "結果のファイルに開始の行が無い。"
    first, last = _clock(runs[0]["start"]["time"]), runs[-1]["end"]
    verb = None if last is None else "終了した" if last["kind"] == _END else "中断した"
    if len(runs) == 1:
        if last is None:
            return f"実行は 1 回 ({first} に開始した。終了の行も中断の行も無い)。"
        return f"実行は 1 回 ({first} に開始し、{_clock(last['time'])} に{verb})。"
    if last is None:
        return f"実行は {len(runs)} 回 (最初の実行は {first} に開始した。最後の実行には、終了の行も中断の行も無い)。"
    return f"実行は {len(runs)} 回 (最初の実行は {first} に開始し、最後の実行は {_clock(last['time'])} に{verb})。"


def _counts_note(counts):
    text = (f"成功: {counts['ok']}・失敗: {counts['failed']}・実行しなかった: {counts['skipped']}・"
            f"結果が無い: {counts['none']}。")
    if counts["none"]:
        text += ("結果が無い項目は、どの実行にもその項目の行が無い項目 (中断などで、その項目のコマンドを実行する前に終了したか、"
                 "コマンドを実行している間か実行した直後に、項目の行を書かずに終了した)。")
    return text


def _measured_note(items):
    """実行の前の使用量を測った時刻 (一覧ごと) の注記 (計画の R46)。"""
    moments = {}
    for item in items:
        moments.setdefault(item["id"][0], item["measured_at"])
    listed = "、".join(f"一覧 {letter} は {datetime.datetime.fromisoformat(moments[letter]).strftime('%Y-%m-%d %H:%M')}"
                      for letter in sorted(moments))
    return f"実行の前の使用量は、一覧を作った時 ({listed}) に測った値で、測り直していない。"


def _free_note(free, deleted):
    if free["error"]:
        return f"ディスクの空きは比べない ({free['error']})。"
    gained = free["after"] - free["before"]
    change = f"{lists.format_size(gained)} 増えた" if gained >= 0 else f"{lists.format_size(-gained)} 減った"
    percent = ratio(gained, deleted) if deleted is not None else None
    if percent is not None:
        change += f"。消した量の {percent}%"
    return (f"ディスクの空き: 実行の前 {lists.format_size(free['before'])}、実行の後 {lists.format_size(free['after'])} "
            f"({change})。")


def _candidate_notes(gained, deleted):
    """空きが増えた量が消した量よりかなり少ないときの、理由の候補と確認するコマンド (計画の R46)。"""
    if gained >= 0:
        head = (f"空きが増えた量 ({lists.format_size(gained)}) が、消した量 ({lists.format_size(deleted)}) の 80% 未満 "
                f"({ratio(gained, deleted)}%)。")
    else:
        head = f"空きが増えず、{lists.format_size(-gained)} 減った (消した量は {lists.format_size(deleted)})。"
    commands = "・".join(f"`{command}`" for command in SNAPSHOT_COMMANDS)
    return [head + "次の理由が考えられる (確認するコマンドは、どれも読み取るだけで、何も消さない)。",
            "理由の候補: Time Machine のローカルスナップショットか、APFS のスナップショットが、消したファイルの中身を持って"
            f"いる。スナップショットが消えるまで、空きは増えない。確認するコマンド: {commands}",
            "理由の候補: 消したファイルが、ほかのファイルと中身を共有する APFS のクローン (`cp -c` や Finder の複製で作った"
            "もの) だった。中身を共有するファイルをすべて消すまで、空きは増えない。確認するコマンドは無い",
            "理由の候補: ホームディレクトリと別のボリュームの項目を消した。その分は、この空き (ホームディレクトリのある"
            "ボリュームの空き) に表れない"]


def _raw(before, timeout):
    """Docker.raw の du の、作成の時と比較の時の値 (計画の KTD13)。before.json に docker_raw が無ければ (Docker の項目を入れて
    いなければ) None。返り値は {before, after, change (比較の時 − 作成の時。どちらかを測れなければ None), error}。"""
    if "docker_raw" not in before:
        return None
    created = before["docker_raw"]
    now = docker.raw_usage(created["path"], timeout=timeout)
    errors = []
    if created["error"]:
        errors.append(f"作成の時: {created['error']}")
    if now["error"]:
        errors.append(f"比較の時: {now['error']}")
    change = None if created["bytes"] is None or now["bytes"] is None else now["bytes"] - created["bytes"]
    return {"before": created["bytes"], "after": now["bytes"], "change": change, "error": "。".join(errors) or None}


def disk_free_now():
    """比較の時の、ホームディレクトリのあるボリュームのディスクの空き (バイト。df の Available と同じく、root でない利用者が
    使える量)。返り値は (空きか None, 測れなかった理由か None)。"""
    try:
        return shutil.disk_usage(os.path.expanduser("~")).free, None
    except OSError as e:
        return None, e.strerror or type(e).__name__


def _now_note(now, error, free):
    """成功した Docker の項目があるときの、比較の時のディスクの空きの注記 (計画の R46)。"""
    reason = ("実行の後の空きは、削除のシェルスクリプトが終了した時の値で、Docker.raw はその後も小さくなるので、Docker の項目で"
              "空いた量が入っていないことがある。しばらく後に比べ直すと、Docker.raw の du の差と比較の時の空きが増えることがある。")
    if now is None:
        return f"比較の時のディスクの空きを測れなかった ({error})。{reason}"
    text = f"比較の時のディスクの空き: {lists.format_size(now)}"
    if free["before"] is not None:
        diff = now - free["before"]
        change = f"{lists.format_size(diff)} 増えた" if diff >= 0 else f"{lists.format_size(-diff)} 減った"
        text += f" (実行の前から {change})"
    return f"{text}。{reason}"


def _raw_note(raw):
    """Docker.raw の du の注記 (計画の R46・KTD13)。"""
    if raw["change"] is None:
        return f"Docker.raw の du は比べない ({raw['error']})。"
    change = (f"{lists.format_size(-raw['change'])} 減った" if raw["change"] <= 0
              else f"{lists.format_size(raw['change'])} 増えた")
    return (f"Docker.raw の du: 作成の時 {lists.format_size(raw['before'])}、比較の時 {lists.format_size(raw['after'])} "
            f"({change})。Docker の項目を消して macOS で空いた量の目安で、その間のほかの Docker の利用による増減も入る。")


# --- サブコマンド compare -------------------------------------------------------------------------------------------

def _unreadable(name, error):
    """読めないファイルの誤り。OSError の文字列はパスを含むので、理由には strerror だけを使う (計画の KTD17)。"""
    return lists.Rejected([f"{name} を読めない ({error.strerror or type(error).__name__})。比べられない"])


def _load_before(run):
    """before.json を読む。無ければ None。壊れているか読めなければ Rejected。"""
    try:
        data = store.read(lists.run_file(run, script.BEFORE))
    except store.Corrupt as e:
        raise lists.Rejected([f"{script.BEFORE} が壊れている ({e.reason})。比べられない"]) from None
    except OSError as e:  # 権限が無い・ディレクトリになっているなど。無いとき (FileNotFoundError) は store.read が None を返す
        raise _unreadable(script.BEFORE, e) from None
    if data is None:
        return None
    errors = script.before_errors(data)
    if not errors:
        ids = [item["id"] for item in data["items"]]
        if len(set(ids)) != len(ids):
            errors.append("items の id が重複している")
        errors += [f"items[{index}] の bytes が、表せる範囲の外 (2**63 以上)"
                   for index, item in enumerate(data["items"]) if item["bytes"] is not None and item["bytes"] >= _MAX_NUMBER]
    if errors:
        raise lists.Rejected([f"{script.BEFORE} が壊れている ({'。'.join(errors)})。比べられない"])
    return data


def _read_results_file(run):
    """結果のファイルの中身 (バイト列)。無ければ None。読めなければ Rejected。"""
    try:
        with open(os.path.join(store.home(), lists.run_file(run, script.RESULTS)), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None
    except OSError as e:  # 権限が無い・ディレクトリになっているなど
        raise _unreadable(f"結果のファイル ({script.RESULTS})", e) from None


def _view(order, item, outcome_, after):
    size = None if after["bytes"] is None else lists.format_size(after["bytes"])
    display = item["label"] if item["path"] is None else lists.display_path(item["path"])
    return {"order": order, "number": item["id"], "path": item["path"], "display": display, "kind": item["kind"],
            "before": {"bytes": item["bytes"], "size": lists.size_text(item["bytes"]), "measured_at": item["measured_at"]},
            "after": {"state": after["state"], "bytes": after["bytes"], "size": size, "error": after["error"],
                      "unreadable_count": after["unreadable"]},
            **outcome_}


def compare(run):
    """サブコマンド compare。削除のシェルスクリプトを実行した後に、項目の使用量の前と後・結果・ディスクの空きを比べる
    (計画の R46・KTD13)。何も書かない。"""
    base = {"run": run, "table": None, "notes": [], "items": [], "summary": None}
    try:
        lists.check_run(run)
        current, errors = lists.load_config()
        if errors:
            raise lists.Rejected(errors)
        before = _load_before(run)
        data = _read_results_file(run)
        if before is None and data is None:
            raise lists.Rejected([f"トリアージ {run} では、まだ削除のシェルスクリプトを作っていない ({script.BEFORE} が無い)。"
                                  "消す項目を選んで、script create で作る"])
        if before is None:
            raise lists.Rejected([f"トリアージ {run} には結果のファイル ({script.RESULTS}) があるのに、{script.BEFORE} が"
                                  "無いので、比べられない"])
        if data is None:
            raise lists.Rejected([f"トリアージ {run} の削除のシェルスクリプトは、まだ実行していない (結果のファイル "
                                  f"{script.RESULTS} が無い)。利用者に、端末で実行するよう依頼する。--dry-run だけを"
                                  "実行したときと、全項目の再確認か端末からの入力で何も消さずに終了したときも、結果のファイル"
                                  "は無い"])
        try:
            results = read_results(data, {item["id"] for item in before["items"]})
        except Malformed as e:
            raise lists.Rejected([f"結果のファイル ({script.RESULTS}) に形の違う行があるので、比べない"]
                                 + [_text(error) for error in e.errors]) from None
        views = [_view(order, item, outcome(results["lines"].get(item["id"], [])),
                       DOCKER_AFTER if item["path"] is None else measure(item["path"], timeout=current["timeout_seconds"]))
                 for order, item in enumerate(before["items"], start=1)]
        docker_ok = [view["number"] for view in views if view["path"] is None and view["result"] == "ok"]
        raw = _raw(before, current["timeout_seconds"])
        deleted, missing = deleted_amount([{"number": view["number"], "bytes": view["before"]["bytes"],
                                            "result": view["result"], "after": view["after"]} for view in views])
        free = disk_free(results)
        gained = None if free["error"] else free["after"] - free["before"]
        low = gained is not None and deleted is not None and not docker_ok and low_gain(gained, deleted)
        counts = {name: sum(1 for view in views if view["result"] == name) for name in OUTCOMES}
        notes = [_runs_note(results["runs"]), _counts_note(counts)]
        if deleted is None:
            notes.append(f"消した量は決めない (成功した項目のうち、実行の後の使用量を測れなかった項目がある: "
                         f"{'・'.join(missing)})。そのため、空きが増えた量と比べない。")
        else:
            notes.append(f"消した量 (成功した項目の、実行の前と後の使用量の差の合計): {lists.format_size(deleted)}。")
        notes.append(_free_note(free, deleted))
        now, now_error = disk_free_now() if docker_ok else (None, None)
        if docker_ok:
            notes.append(_now_note(now, now_error, free))
        if raw is not None:
            notes.append(_raw_note(raw))
        if docker_ok and gained is not None and deleted is not None:
            notes.append(f"成功した Docker の項目 ({'・'.join(docker_ok)}) があるので、空きが増えた量と消した量を比べず、「かなり"
                         "少ない」の判定をしない。空きが増えた量に、Docker.raw が減った量が入るため。")
        notes.append(_measured_note(before["items"]))
        unreadable = [view["number"] for view in views if view["after"]["unreadable_count"]]
        if unreadable:
            notes.append(f"実行の後の使用量のうち、{'・'.join(unreadable)} は、読めなかったパスがあるので、実際より少ない。")
        notes.append(lists.DU_NOTE)
        if low:
            notes += _candidate_notes(gained, deleted)
        summary = {"runs": len(results["runs"]), "counts": counts, "deleted": deleted,
                   "disk_free": {"before": free["before"], "after": free["after"], "gained": gained,
                                 "ratio": None if gained is None or deleted is None else ratio(gained, deleted),
                                 "error": free["error"], "now": now},
                   "low_gain": low, "docker_raw": raw}
        return {"status": "ok", **base, "table": _table(views), "notes": notes, "items": views, "summary": summary,
                "errors": []}
    except lists.Rejected as e:
        return {"status": "unsatisfied", **base, "errors": e.errors}
