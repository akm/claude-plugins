"""Docker の中身の調査と判定 (計画 docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の R10・R18・R28〜R32・R39・
KD3・KD12・KTD11・KTD13・KTD17)。

Docker Desktop の中身 (ボリューム・image・コンテナ・ビルドキャッシュ) を `docker` のコマンドの JSON の出力から読み、Docker の一覧
(計画の R28〜R32) の項目にする。Docker の状態を変えるコマンドは実行しない。一覧のファイルに保存すること・選んだ項目・削除の
シェルスクリプトに書くことは、モジュール lists・script が行う。

- 調査 (関数 survey): 起動と Docker Desktop の確認・コンテキストの名前・Docker Engine の ID (`docker version`・`docker info`)、
  量と使っているコンテナの数 (`docker system df -v`)、image のすべてのタグ (`docker image ls`)、ラベルと作られた時刻
  (`docker volume inspect`・`docker container inspect`)。時間の上限は、調査の全体で 1 つ (計画の KTD11)
- 項目の判定 (関数 judge_item): 一覧のファイルに保存した、測ったときの値と、その時の記録から求める (計画の R28〜R31・KTD17)
- 項目の示し方 (関数 display・name_text・kind_label)
- Docker.raw の du (関数 raw_usage。計画の KTD11・KTD13)

`docker` は PATH で探す (計画の KTD11)。テストでは、偽の docker (ファイル `disk-usage-triage/tests/fakebin/docker`) のある
ディレクトリを環境変数 PATH の先頭に足す。
"""

import json
import math
import os
import re
import time

from . import proc, records

DOCKER = "docker"
ANONYMOUS_LABEL = "com.docker.volume.anonymous"  # 匿名ボリュームのラベル (計画の R28)
PROJECT_LABEL = "com.docker.compose.project"  # Compose のプロジェクトのラベル (計画の R18)
PLATFORM_PREFIX = "Docker Desktop"  # docker version の Server.Platform.Name の先頭 (計画の R32)
ENGINE_ID_FORMAT = "{{.ID}}"  # docker info で Docker Engine の ID を出す書式。削除のシェルスクリプトも同じ書式で読む (計画の R39)
INSPECT_BATCH = 500  # docker volume inspect・docker container inspect に 1 回で渡す名前の数。引数の長さの上限を越えないため
STOPPED_STATES = ("exited", "created", "dead")  # 停止しているコンテナの状態 (計画の R31)
RAW_PARTS = ("Library", "Containers", "com.docker.docker", "Data", "vms", "0", "data", "Docker.raw")  # 計画の KTD11

# 項目の種類 (一覧のファイルの kind)
ANONYMOUS_VOLUMES = "anonymous-volumes"  # 匿名ボリュームのまとまり (計画の R28)
VOLUME = "volume"
IMAGE = "image"
CONTAINER = "container"
BUILD_CACHE = "build-cache"
ITEM_KINDS = (ANONYMOUS_VOLUMES, VOLUME, IMAGE, CONTAINER, BUILD_CACHE)
# 項目の種類ごとの、一覧のファイルの項目のキー (number・kind・bytes のほか)
ITEM_EXTRA_KEYS = {
    ANONYMOUS_VOLUMES: ("members",),
    VOLUME: ("name", "anonymous", "project", "links", "created_at"),
    IMAGE: ("id", "tags", "containers"),
    CONTAINER: ("id", "name", "state", "project"),
    BUILD_CACHE: (),
}
MEMBER_KEYS = ("name", "project")  # 匿名ボリュームのまとまりの中のボリュームのキー
SECTION_KEYS = ("engine_id", "context", "platform")  # 一覧のキー docker のキー
# 消すコマンドの種類 (削除のシェルスクリプトの種類。計画の R43 の順は、モジュール script の定数 KINDS)
COMMAND_TYPES = {CONTAINER: "docker-container", VOLUME: "docker-volume", ANONYMOUS_VOLUMES: "docker-volume",
                 IMAGE: "docker-image", BUILD_CACHE: "docker-build-cache"}

NO_PROJECT = "(プロジェクトなし)"
IMPACT_VOLUME = "ボリュームのデータが失われる"
IMPACT_IMAGE = "もう一度使うときは、pull かビルドをし直す"
IMPACT_CONTAINER = ("コンテナの中で書き換えたファイルが失われる。そのコンテナだけが使っていたボリュームは、次のトリアージで"
                    "使われていないと判定する")
IMPACT_BUILD_CACHE = "次のビルドが遅くなる"

_UNITS = {"B": 1, "kB": 10 ** 3, "MB": 10 ** 6, "GB": 10 ** 9, "TB": 10 ** 12, "PB": 10 ** 15, "EB": 10 ** 18}
_SIZE = re.compile(r"(-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)(B|kB|MB|GB|TB|PB|EB)\Z")
_COUNT = re.compile(r"[0-9]+\Z")
_CONTEXT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.+-]*\Z")  # docker context の名前の規則
_ENGINE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9:_.-]*\Z")
_IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}\Z")
_CONTAINER_ID = re.compile(r"[0-9a-f]{64}\Z")
_VOLUME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]+\Z")  # ボリュームの名前の規則 (モジュール records と同じ)


class Failed(Exception):
    """Docker の一覧を作れない (時間の上限を超えた・docker のコマンドが失敗した・出力を読めない)。計画の R32 の終了コード 3。"""


class Unavailable(Exception):
    """Docker Desktop が起動していないか、Docker Desktop ではない Docker Engine に接続している。計画の R32 の終了コード 0。"""


# --- 値の読み取り ---------------------------------------------------------------------------------------------------

def parse_size(text):
    """docker の量の文字列 (例: "201MB"・"8.29kB"・"0B"・"-5.404e+06B") をバイトの整数にする (計画の KTD11)。

    単位は 1,000 倍ごと。負の値もそのまま返す (image の UniqueSize で起こる)。読めなければ ValueError。
    """
    match = _SIZE.match(text) if isinstance(text, str) else None
    if not match:
        raise ValueError(f"量の文字列 ({text!r}) を読めない")
    value = float(match[1]) * _UNITS[match[2]]
    if not math.isfinite(value) or abs(value) >= 2 ** 63:
        raise ValueError(f"量の文字列 ({text!r}) が、表せる範囲の外")
    return round(value)


def _size(text, where):
    try:
        value = parse_size(text)
    except ValueError as e:
        raise Failed(f"{where}: {e}") from None
    if value < 0:
        raise Failed(f"{where}: 量が負 ({text!r})")
    return value


def _count(text, where):
    if not isinstance(text, str) or not _COUNT.match(text):
        raise Failed(f"{where}: 数が、数字の文字列でない ({text!r})")
    return int(text)


def _text(value, where):
    if not isinstance(value, str):
        raise Failed(f"{where}: 文字列でない ({value!r})")
    return value


def _labels(value, where):
    """ラベルのオブジェクト。null は空にする。"""
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        raise Failed(f"{where}: ラベルが、文字列を値に持つオブジェクトでない")
    return value


def _project(labels):
    value = labels.get(PROJECT_LABEL)
    return value if value else None


# --- 調査 -----------------------------------------------------------------------------------------------------------

class _Runner:
    """docker のコマンドを、調査の全体で 1 つの時間の上限の中で実行する (計画の KTD11)。"""

    def __init__(self, timeout, clock):
        self.timeout = timeout
        self.clock = clock
        self.deadline = clock() + timeout

    def run(self, *args):
        """docker <args> を実行し、proc.run の返り値を返す。残りの時間が無いか、時間の上限を超えたら Failed。"""
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            raise Failed(self.timed_out())
        result = proc.run([DOCKER, *args], timeout=remaining)
        if result["timed_out"]:
            raise Failed(self.timed_out())
        return result

    def timed_out(self):
        return f"Docker の調査が、時間の上限 ({self.timeout} 秒) までに完了しなかった"

    def checked(self, *args):
        """docker <args> を実行し、標準出力を返す。起動できないか終了コードが 0 でなければ Failed。"""
        result = self.run(*args)
        if result["start_error"]:
            raise Failed(result["start_error"])
        if result["exit_code"] != 0:
            raise Failed(f"docker {' '.join(args[:2])} が終了コード {result['exit_code']} で失敗した"
                         f"{_tail(result['stderr'])}")
        return result["stdout"]


def _tail(stderr):
    """標準エラー出力の最後の空でない行を、理由に添える形にする。制御文字は空白にする。"""
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    if not lines:
        return ""
    text = "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in lines[-1])
    return f" ({text[:300]})"


def _json(text, where):
    try:
        return json.loads(text)
    except ValueError:
        raise Failed(f"{where} の出力が JSON でない") from None


def _json_lines(text, where):
    values = []
    for line in text.splitlines():
        if line.strip():
            value = _json(line, where)
            if not isinstance(value, dict):
                raise Failed(f"{where} の出力の行が、JSON のオブジェクトでない")
            values.append(value)
    return values


def _version(runner):
    """docker version で、起動と Docker Desktop を確認し、コンテキストの名前とプラットフォームの名前を返す (計画の R30・R32)。"""
    result = runner.run("version", "--format", "json")
    if result["start_error"]:
        raise Unavailable(f"docker のコマンドを起動できない ({result['start_error']})")
    if result["exit_code"] != 0:
        raise Unavailable(f"Docker Desktop が起動していない (docker version が終了コード {result['exit_code']} で"
                          f"失敗した{_tail(result['stderr'])})")
    data = _json(result["stdout"], "docker version")
    server = data.get("Server") if isinstance(data, dict) else None
    if not isinstance(server, dict):
        raise Unavailable("Docker Desktop が起動していない (docker version の出力に Docker Engine の情報が無い)")
    client = data.get("Client")
    context = client.get("Context") if isinstance(client, dict) else None
    platform = server.get("Platform", {}).get("Name") if isinstance(server.get("Platform"), dict) else None
    if not isinstance(platform, str) or not platform.startswith(PLATFORM_PREFIX):
        raise Unavailable(f"Docker Desktop ではない Docker Engine ({platform!r}) に接続している (コンテキスト "
                          f"{context!r})。Docker の一覧は、Docker Desktop の中身だけを調べる")
    if not isinstance(context, str) or not _CONTEXT.match(context):
        raise Failed(f"docker version の出力のコンテキストの名前 ({context!r}) を読めない")
    return context, platform


def _engine_id(runner):
    value = runner.checked("info", "--format", ENGINE_ID_FORMAT).strip()
    if not _ENGINE_ID.match(value):
        raise Failed(f"docker info の Docker Engine の ID ({value!r}) を読めない")
    return value


def _system_df(runner):
    data = _json(runner.checked("system", "df", "-v", "--format", "json"), "docker system df -v")
    keys = ("Images", "Containers", "Volumes", "BuildCache")
    if not isinstance(data, dict) or not all(isinstance(data.get(key), list) for key in keys):
        raise Failed(f"docker system df -v の出力が、配列のキー {'・'.join(keys)} を持つオブジェクトでない")
    for key in keys:
        if not all(isinstance(entry, dict) for entry in data[key]):
            raise Failed(f"docker system df -v の出力の {key} の要素が、オブジェクトでない")
    return data


def _tags(runner):
    """image の ID ごとの、すべての `<リポジトリ>:<タグ>` (計画の R29)。docker image ls はタグごとに 1 行を出す。"""
    tags = {}
    for line in _json_lines(runner.checked("image", "ls", "--no-trunc", "--format", "json"), "docker image ls"):
        image_id = _text(line.get("ID"), "docker image ls の ID")
        repository = _text(line.get("Repository"), "docker image ls の Repository")
        tag = _text(line.get("Tag"), "docker image ls の Tag")
        names = tags.setdefault(image_id, [])
        if repository != "<none>" and tag != "<none>" and f"{repository}:{tag}" not in names:
            names.append(f"{repository}:{tag}")
    return tags


def _batches(values, size):
    return [values[i:i + size] for i in range(0, len(values), size)]


def _inspect(runner, kind, names):
    """docker <kind> inspect の結果を、名前か ID ごとのオブジェクトにする。"""
    found = {}
    for batch in _batches(names, INSPECT_BATCH):
        data = _json(runner.checked(kind, "inspect", *batch), f"docker {kind} inspect")
        if not isinstance(data, list) or not all(isinstance(entry, dict) for entry in data):
            raise Failed(f"docker {kind} inspect の出力が、オブジェクトの配列でない")
        for entry in data:
            key = entry.get("Name") if kind == "volume" else entry.get("Id")
            found[key] = entry
    missing = [name for name in names if name not in found]
    if missing:
        raise Failed(f"docker {kind} inspect の出力に、{missing[0]} が無い (調べている間に消えたことがある。もう一度調べる)")
    return found


def _kept(all_records, name, project):
    """ボリュームが、記録の「残す」(ボリュームの名前か Compose のプロジェクト) に一致すれば、その記録と対象。無ければ None。"""
    targets = [{"kind": "docker-volume", "name": name}]
    if project:
        targets.append({"kind": "docker-compose-project", "name": project})
    return _keep_record(all_records, targets)


def _keep_record(all_records, targets):
    for target in targets:
        record = records.find(all_records, target)
        if record is not None and record["judgment"] == "keep":
            return record, target
    return None


def survey(*, timeout, clock=time.monotonic, all_records=()):
    """Docker の中身を調べる (計画の R28〜R32・KTD11)。返り値は (キー docker の中身, 項目の配列)。

    項目は、使用量の順に並べていない (並べるのはモジュール lists)。番号も付けない。使われていない匿名ボリュームのうち、
    all_records の「残す」に一致しないものを、1 つの匿名ボリュームのまとまりにする (計画の R28)。
    Docker Desktop が起動していないか、Docker Desktop ではないときは Unavailable、ほかの理由で調べられないときは Failed。
    """
    runner = _Runner(timeout, clock)
    context, platform = _version(runner)
    engine_id = _engine_id(runner)
    df = _system_df(runner)
    tags = _tags(runner)
    items = []

    volumes = df["Volumes"]
    names = [_text(v.get("Name"), "docker system df -v のボリュームの Name") for v in volumes]
    inspected = _inspect(runner, "volume", names) if names else {}
    members = []
    group_bytes = 0
    for volume, name in zip(volumes, names):
        where = f"ボリューム {name}"
        size = _size(volume.get("Size"), f"{where} の Size")
        links = _count(volume.get("Links"), f"{where} の Links")
        detail = inspected[name]
        labels = _labels(detail.get("Labels"), f"{where} の Labels")
        project = _project(labels)
        anonymous = ANONYMOUS_LABEL in labels
        if anonymous and links == 0 and _kept(all_records, name, project) is None:
            members.append({"name": name, "project": project})
            group_bytes += size
            continue
        items.append({"kind": VOLUME, "bytes": size, "name": name, "anonymous": anonymous, "project": project,
                      "links": links, "created_at": _text(detail.get("CreatedAt"), f"{where} の CreatedAt")})
    if members:
        items.append({"kind": ANONYMOUS_VOLUMES, "bytes": group_bytes, "members": members})

    for image in df["Images"]:
        image_id = _text(image.get("ID"), "docker system df -v の image の ID")
        where = f"image {image_id}"
        try:
            unique = parse_size(image.get("UniqueSize"))
        except ValueError as e:
            raise Failed(f"{where} の UniqueSize: {e}") from None
        items.append({"kind": IMAGE, "bytes": unique if unique >= 0 else None, "id": image_id,
                      "tags": list(tags.get(image_id, [])),
                      "containers": _count(image.get("Containers"), f"{where} の Containers")})

    containers = df["Containers"]
    ids = [_text(c.get("ID"), "docker system df -v のコンテナの ID") for c in containers]
    details = _inspect(runner, "container", ids) if ids else {}
    for container, container_id in zip(containers, ids):
        where = f"コンテナ {container_id}"
        config = details[container_id].get("Config")
        labels = _labels(config.get("Labels") if isinstance(config, dict) else None, f"{where} の Labels")
        items.append({"kind": CONTAINER, "bytes": _size(container.get("Size"), f"{where} の Size"), "id": container_id,
                      "name": _text(container.get("Names"), f"{where} の Names"),
                      "state": _text(container.get("State"), f"{where} の State"), "project": _project(labels)})

    unused = [entry for entry in df["BuildCache"] if entry.get("InUse") != "true"]
    if unused:
        total = sum(_size(entry.get("Size"), "ビルドキャッシュの Size") for entry in unused)
        items.append({"kind": BUILD_CACHE, "bytes": total})
    return {"engine_id": engine_id, "context": context, "platform": platform}, items


# --- 一覧のファイルの形 ---------------------------------------------------------------------------------------------

def _name_ok(value):
    return isinstance(value, str) and bool(_VOLUME.match(value))


def _project_ok(value):
    return value is None or (isinstance(value, str) and value != "")


def section_errors(section):
    """一覧のキー docker の中身の形の誤りの配列 (files.md の節「Docker の一覧」)。"""
    if not isinstance(section, dict) or set(section) != set(SECTION_KEYS):
        return [f"docker が、キー {'・'.join(SECTION_KEYS)} だけを持つオブジェクトでない"]
    errors = []
    if not isinstance(section["engine_id"], str) or not _ENGINE_ID.match(section["engine_id"]):
        errors.append("docker の engine_id が、Docker Engine の ID の形でない")
    if not isinstance(section["context"], str) or not _CONTEXT.match(section["context"]):
        errors.append("docker の context が、コンテキストの名前の形でない")
    if not isinstance(section["platform"], str):
        errors.append("docker の platform が文字列でない")
    return errors


def item_errors(where, item):
    """Docker の一覧の項目の、number のほかのキーの誤りの配列 (files.md の節「Docker の一覧」)。"""
    kind = item.get("kind") if isinstance(item, dict) else None
    if kind not in ITEM_KINDS:
        return [f"{where} の kind が {'・'.join(ITEM_KINDS)} のどれでもない"]
    keys = ("number", "kind", "bytes", *ITEM_EXTRA_KEYS[kind])
    if set(item) != set(keys):
        return [f"{where} が、キー {'・'.join(keys)} だけを持つオブジェクトでない"]
    errors = []
    size = item["bytes"]
    if not (type(size) is int and size >= 0) and not (kind == IMAGE and size is None):
        errors.append(f"{where} の bytes が 0 以上の整数でない (image だけは null にできる)")
    if kind == ANONYMOUS_VOLUMES:
        members = item["members"]
        if not isinstance(members, list) or not members or not all(
                isinstance(m, dict) and set(m) == set(MEMBER_KEYS) and _name_ok(m["name"]) and _project_ok(m["project"])
                for m in members):
            errors.append(f"{where} の members が、キー name・project を持つオブジェクトの、1 つ以上の要素の配列でない")
    elif kind == VOLUME:
        if not _name_ok(item["name"]) or not isinstance(item["anonymous"], bool) or not _project_ok(item["project"]):
            errors.append(f"{where} の name・anonymous・project の形が違う")
        if type(item["links"]) is not int or item["links"] < 0 or not isinstance(item["created_at"], str):
            errors.append(f"{where} の links が 0 以上の整数でないか、created_at が文字列でない")
    elif kind == IMAGE:
        if not isinstance(item["id"], str) or not _IMAGE_ID.match(item["id"]):
            errors.append(f"{where} の id が、sha256: で始まる image の ID でない")
        if not isinstance(item["tags"], list) or not all(_tag_ok(tag) for tag in item["tags"]):
            errors.append(f"{where} の tags が、<リポジトリ>:<タグ> の配列でない")
        if type(item["containers"]) is not int or item["containers"] < 0:
            errors.append(f"{where} の containers が 0 以上の整数でない")
    elif kind == CONTAINER:
        if not isinstance(item["id"], str) or not _CONTAINER_ID.match(item["id"]):
            errors.append(f"{where} の id が、64 文字のコンテナの ID でない")
        if not isinstance(item["name"], str) or not isinstance(item["state"], str) or not _project_ok(item["project"]):
            errors.append(f"{where} の name・state・project の形が違う")
    return errors


def _tag_ok(tag):
    if not isinstance(tag, str) or ":" not in tag.rsplit("/", 1)[-1] or tag.startswith("-"):
        return False
    return not any(ord(c) < 33 or ord(c) == 127 for c in tag)


def repository(tag):
    """`<リポジトリ>:<タグ>` のリポジトリ。レジストリのポート (例: localhost:5000/app:1.0) の : は含めたままにする。"""
    return tag.rsplit(":", 1)[0]


def repositories(item):
    return list(dict.fromkeys(repository(tag) for tag in item["tags"]))


# --- 判定 -----------------------------------------------------------------------------------------------------------

def _result(judgment, reason, *, impact=None, command=None, source="usage", record=None):
    return {"judgment": judgment, "source": source, "pattern": None, "matched_path": None, "reason": reason,
            "impact": impact, "command": command, "process_names": [], "dedicated_list": None, "protection": None,
            "record": record}


def _kept_result(found):
    record, target = found
    who = {"user": "利用者", "claude": "Claude"}[record["decided_by"]]
    reason = record["reason"] or f"{who}が {record['decided_on']} に {records.display(target)} を「残す」と記録した"
    return _result("keep", reason, source="record",
                   record={"path": None, "decided_by": record["decided_by"], "decided_on": record["decided_on"],
                           "judgment": "keep"})


def _used_reason(count):
    return f"コンテナ {count} 個 (停止しているものを含む) が使っている"


def command(item, section):
    """項目を消すコマンド (計画の R28〜R31・KTD6)。モジュール commands の関数 argv_lines が、引数の配列にする。"""
    kind = item["kind"]
    if kind == ANONYMOUS_VOLUMES:
        return {"type": COMMAND_TYPES[kind], "names": [member["name"] for member in item["members"]]}
    if kind == VOLUME:
        return {"type": COMMAND_TYPES[kind], "names": [item["name"]]}
    if kind == IMAGE:
        return {"type": COMMAND_TYPES[kind], "refs": list(item["tags"]) or [item["id"]]}
    if kind == CONTAINER:
        return {"type": COMMAND_TYPES[kind], "id": item["id"]}
    return {"type": COMMAND_TYPES[kind], "builder": section["context"]}


def judge_item(item, section, all_records):
    """Docker の一覧の項目の判定 (計画の R13・R28〜R31)。記録の「残す」→ 使われているか → 種類ごとの判定の順に決める。

    保護の一覧と判定表は、パスが無いので使わない。返り値の形は、モジュール judge の関数 judge と同じ。
    """
    kind = item["kind"]
    if kind == ANONYMOUS_VOLUMES:
        kept = [(member, found) for member in item["members"]
                if (found := _kept(all_records, member["name"], member["project"])) is not None]
        if kept:
            shown = "・".join(records.display(target) for _, (_, target) in kept[:3])
            more = f" ほか {len(kept) - 3} 個" if len(kept) > 3 else ""
            result = _kept_result(kept[0][1])
            result["reason"] = (f"一覧を作った後に、まとまりの匿名ボリューム {len(kept)} 個を「残す」と記録した ({shown}{more})。"
                                "Docker の一覧を作り直すと、それらを除いたまとまりになる")
            return result
        return _result("deletable", f"どのコンテナも使っていない匿名ボリューム {len(item['members']):,} 個",
                       impact=IMPACT_VOLUME, command=command(item, section))
    if kind == VOLUME:
        found = _kept(all_records, item["name"], item["project"])
        if found is not None:
            return _kept_result(found)
        if item["links"] > 0:
            return _result("keep", _used_reason(item["links"]))
        if item["anonymous"]:
            return _result("deletable", "どのコンテナも使っていない匿名ボリューム", impact=IMPACT_VOLUME,
                           command=command(item, section))
        return _result("review", "どのコンテナも使っていない名前付きのボリューム。Compose のプロジェクトのデータが入っている"
                                 "ことがある", impact=IMPACT_VOLUME, command=command(item, section))
    if kind == IMAGE:
        found = _keep_record(all_records, [{"kind": "docker-image-repository", "name": name}
                                           for name in repositories(item)])
        if found is not None:
            return _kept_result(found)
        if item["containers"] > 0:
            return _result("keep", _used_reason(item["containers"]))
        return _result("deletable", "どのコンテナも使っていない", impact=IMPACT_IMAGE, command=command(item, section))
    if kind == CONTAINER:
        if item["project"]:
            found = _keep_record(all_records, [{"kind": "docker-compose-project", "name": item["project"]}])
            if found is not None:
                return _kept_result(found)
        if item["state"] not in STOPPED_STATES:
            return _result("keep", f"実行中 (状態 {item['state']})")
        return _result("review", f"停止している (状態 {item['state']})", impact=IMPACT_CONTAINER,
                       command=command(item, section))
    return _result("deletable", f"builder {section['context']} のビルドキャッシュのうち、使われていないもの",
                   impact=IMPACT_BUILD_CACHE, command=command(item, section))


# --- 示し方 ---------------------------------------------------------------------------------------------------------

def _short_id(value):
    return value.split(":", 1)[-1][:12]


def kind_label(item):
    """表の列「種類」の値 (計画の R28)。"""
    kind = item["kind"]
    if kind == VOLUME:
        return "匿名ボリューム" if item["anonymous"] else "ボリューム"
    return {ANONYMOUS_VOLUMES: "匿名ボリュームのまとまり", IMAGE: "image", CONTAINER: "コンテナ",
            BUILD_CACHE: "ビルドキャッシュ"}[kind]


def name_text(item, section):
    """表の列「名前」の値 (計画の R28)。"""
    kind = item["kind"]
    if kind == ANONYMOUS_VOLUMES:
        return f"{len(item['members']):,} 個"
    if kind == VOLUME:
        return item["name"][:12] if item["anonymous"] else item["name"]
    if kind == IMAGE:
        if not item["tags"]:
            return _short_id(item["id"])
        more = f" ほか {len(item['tags']) - 1} 個" if len(item["tags"]) > 1 else ""
        return item["tags"][0] + more
    if kind == CONTAINER:
        return f"{item['name']} ({_short_id(item['id'])})"
    return f"builder {section['context']}"


def display(item, section):
    """項目を 1 つの文字列で示す (選んだ項目・削除のシェルスクリプト・比較で使う)。"""
    return f"{kind_label(item)} {name_text(item, section)}"


def project_text(item):
    """表の列「Compose のプロジェクト」の値。ボリュームとコンテナのほかは空。"""
    if item["kind"] in (VOLUME, CONTAINER):
        return item["project"] or NO_PROJECT
    return ""


def sort_key(item):
    """一覧の並べ方 (計画の R5・R29・R43)。Docker の中の量の多い順で、量が不明の image は最後。同じ量は名前 (コンテナは名前、
    image は ID) の順。"""
    size = item["bytes"]
    name = {VOLUME: item.get("name"), IMAGE: item.get("id"), CONTAINER: item.get("name")}.get(item["kind"]) or ""
    return (size is None, -(size or 0), name)


def selection_key(item):
    """選んだ項目のファイルで、Docker の項目を区別する値 (計画の KTD17)。ボリュームは名前、image とコンテナは ID。"""
    kind = item["kind"]
    if kind == VOLUME:
        return item["name"]
    if kind in (IMAGE, CONTAINER):
        return item["id"]
    return ""


def check(item):
    """削除のシェルスクリプトの再確認で、Docker Engine の ID のほかに確認すること (計画の R39)。返り値は (種類, 引数の配列)。

    種類は image (ID と、それぞれのタグが指す ID)・volume (名前と作られた時刻)・container (ID)・volumes (匿名ボリュームの
    まとまり。どれかの名前があるか。引数は、削除のシェルスクリプトが名前を持つ関数の名前を渡すので空)・none (Docker Engine の ID
    だけ)。
    """
    kind = item["kind"]
    if kind == IMAGE:
        return "image", [item["id"], *item["tags"]]
    if kind == VOLUME:
        return "volume", [item["name"], item["created_at"]]
    if kind == CONTAINER:
        return "container", [item["id"]]
    if kind == ANONYMOUS_VOLUMES:
        return "volumes", []
    return "none", []


# --- Docker.raw -----------------------------------------------------------------------------------------------------

def raw_path(home):
    """Docker Desktop のデフォルトの場所の Docker.raw のパス (計画の KTD11)。"""
    return os.path.join(home, *RAW_PARTS)


def raw_usage(path, *, timeout):
    """Docker.raw (パス path。関数 raw_path) の du -k の値 (計画の KTD11・KTD13)。返り値は {path, bytes, error}。無いか
    測れなければ bytes は None。"""
    from . import scan  # モジュール scan の du の実行の仕方 (偽の du を含む) を使う

    if not os.path.isfile(path):
        return {"path": path, "bytes": None, "error": "Docker Desktop のデフォルトの場所に Docker.raw が無い"}
    result = proc.run([scan.du_command(), "-k", path], timeout=timeout, extra_env={"LC_ALL": scan.DU_LOCALE})
    if result["timed_out"]:
        return {"path": path, "bytes": None, "error": f"du が時間の上限 ({timeout} 秒) までに完了しなかった"}
    if result["start_error"] or result["exit_code"] != 0:
        error = result["start_error"] or f"du が終了コード {result['exit_code']} で失敗した"
        return {"path": path, "bytes": None, "error": error}
    first = result["stdout"].split("\t", 1)[0].strip()
    if not _COUNT.match(first):
        return {"path": path, "bytes": None, "error": "du の出力を読めない"}
    return {"path": path, "bytes": int(first) * 1024, "error": None}
