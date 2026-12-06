"""PR マージ計画の表の解析と、表から mermaid の gitGraph の図を作ること (計画の KTD8・R32〜R34・U3 と #344)。

書式の SSOT は、文書 `issue-practice/skills/managing-issue-plan/references/merge-plan.md` とこのモジュールの定数。
テスト (ファイル `issue-practice/tests/test_mergeplan.py`) が、文書の設定の項目と表の見出しの行が定数と一致することを確認する。

表が SSOT で、図は表から作る。管理 Issue の本文では、マーク merge-plan で囲んだ範囲に、設定の箇条書き・表・図をこの順に書く。
計画案の表 (allow_keys=True) では、作業 Issue を計画案の節「作る Issue」のキーで書け、列「ブランチ」に `<番号>` を書ける。
作業 Issue を作った後に、関数 resolve でキーを番号に置き換える。

表は 3 つの形を読む。表の行が PR 1 つの形 (HEADER、形の名前は pr) は、1 つの作業 Issue に 0 個以上の行を持ち、
列「先にマージが要る PR」に前の行の順番を書く (#344)。表の行が作業 Issue 1 つの形 (WORK_HEADER、形の名前は work) と、
列が 6 つの古い形 (LEGACY_HEADER、形の名前は legacy) は、各行を「その作業 Issue の PR 1 つ」として読み、
列「先にマージが要る作業 Issue」を「その作業 Issue の行」と読み替える。新しく書く計画は形 pr で書き、
ほかの形の表は、読んだ形のまま書く (列を足さない)。

関数は、解析できた値の辞書か、理由を持つ辞書を返す。例外は送出しない。
"""

import copy
import re

from issue_practice import bodies, refs

REGION = "merge-plan"
SETTINGS = ("ブランチの構成", "PR をマージする人", "管理 Issue のブランチ", "管理 Issue のブランチのマージ先", "管理 Issue の PR",
            "管理 Issue の PR の名前 (計画時の案)")
HEADER = ("順番", "PR の名前 (計画時の案)", "作業 Issue", "ブランチ", "マージ先", "先にマージが要る PR", "PR の URL")
WORK_HEADER = ("順番", "作業 Issue", "PR の名前 (計画時の案)", "ブランチ", "マージ先", "先にマージが要る作業 Issue", "PR の URL")
LEGACY_HEADER = ("順", "作業 Issue", "ブランチ", "マージ先", "先にマージが要る作業 Issue", "PR")
FORMATS = {"pr": HEADER, "work": WORK_HEADER, "legacy": LEGACY_HEADER}
CONFIGS = ("1", "2", "3")
MERGERS = ("利用者", "管理セッション")
NONE_VALUE = "なし"
NUMBER_PLACEHOLDER = "<番号>"
DRAFT_COMMIT_ID = "draft PR"
DRAFT_PR_NOTICE = ("> [!NOTE]\n> この PR は、作業 Issue の PR をまとめるための PR です。作業 Issue の PR がすべてマージされるまで、"
                   "draft のままにします。管理 Issue: {url}")

_SETTING_RE = re.compile(r"^- (?P<name>[^:]+): (?P<value>.*)$")
_CONFIG_RE = re.compile(r"^(?P<config>[0-9]+)(?: \(.*\))?$")
_ROW_RE = re.compile(r"^\s*\|(?P<cells>.*)\|\s*$")
_DELIMITER_RE = re.compile(r"^\s*:?-{3,}:?\s*$")
_ORDER_RE = re.compile(r"^[1-9][0-9]*$")
_WORK_RE = re.compile(r"^#(?P<number>[1-9][0-9]*)(?:\s+(?P<description>\S.*))?$")
_KEY_RE = re.compile(r"^(?P<key>[A-Za-z0-9][A-Za-z0-9._-]*)(?:\s+(?P<description>\S.*))?$")
_REF_RE = re.compile(r"^#(?P<number>[1-9][0-9]*)$")
_DEP_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")


def _cells(line):
    m = _ROW_RE.match(line.rstrip("\r"))
    if not m:
        return None
    return [cell.strip() for cell in m.group("cells").split("|")]


def _branch_name(cell, allow_placeholder=False):
    """バッククォートを外したブランチの名前か、None (名前の形ではない)。"""
    name = cell.strip()
    if len(name) >= 2 and name.startswith("`") and name.endswith("`"):
        name = name[1:-1].strip()
    checked = name.replace(NUMBER_PLACEHOLDER, "0") if allow_placeholder else name
    if not _BRANCH_RE.match(checked) or ".." in checked:
        return None
    return name


def _identity(item):
    return ("number", item["number"]) if item["number"] is not None else ("key", item["key"])


def _label(item):
    return f"#{item['number']}" if item["number"] is not None else item["key"]


def _parse_settings(lines, offset, errors):
    """設定の箇条書きを読む。返り値は {"config", "merger", "managing_branch", "managing_base", "managing_pr", "managing_pr_name"}。

    設定「管理 Issue の PR の名前 (計画時の案)」が要るかは表の形で決まるので、関数 parse が表を読んだ後に確認する。
    返り値は (設定の辞書, 設定の名前から行番号への辞書)。
    """
    values = {}
    for index, line in lines:
        m = _SETTING_RE.match(line.rstrip("\r"))
        if not m or m.group("name") not in SETTINGS:
            continue
        name = m.group("name")
        if name in values:
            errors.append({"line": index + offset, "message": f"設定「{name}」が 2 回ある"})
            continue
        values[name] = (index + offset, m.group("value").strip())
    settings = {"config": None, "merger": None, "managing_branch": None, "managing_base": None, "managing_pr": None,
                "managing_pr_name": None}
    line_of = {name: line for name, (line, _) in values.items()}
    if "ブランチの構成" not in values:
        errors.append({"line": None, "message": "設定「ブランチの構成」が無い"})
    else:
        m = _CONFIG_RE.match(values["ブランチの構成"][1])
        if not m or m.group("config") not in CONFIGS:
            errors.append({"line": line_of["ブランチの構成"],
                           "message": f"ブランチの構成は {'・'.join(CONFIGS)} のどれか: {values['ブランチの構成'][1]!r}"})
        else:
            settings["config"] = m.group("config")
    if "PR をマージする人" not in values:
        errors.append({"line": None, "message": "設定「PR をマージする人」が無い"})
    elif values["PR をマージする人"][1] not in MERGERS:
        errors.append({"line": line_of["PR をマージする人"],
                       "message": f"PR をマージする人は {'・'.join(MERGERS)} のどちらか: {values['PR をマージする人'][1]!r}"})
    else:
        settings["merger"] = values["PR をマージする人"][1]
    managing = {key: values[name][1] for key, name in (("managing_branch", "管理 Issue のブランチ"),
                                                       ("managing_base", "管理 Issue のブランチのマージ先"),
                                                       ("managing_pr", "管理 Issue の PR"),
                                                       ("managing_pr_name", SETTINGS[5]))
                if name in values and values[name][1] and values[name][1] != NONE_VALUE}
    if settings["config"] == "1":
        for key, name in (("managing_branch", "管理 Issue のブランチ"), ("managing_base", "管理 Issue のブランチのマージ先"),
                          ("managing_pr", "管理 Issue の PR"), ("managing_pr_name", SETTINGS[5])):
            if key in managing:
                errors.append({"line": line_of[name], "message": f"ブランチの構成 1 では、設定「{name}」は {NONE_VALUE}"})
    elif settings["config"] in ("2", "3"):
        for key, name in (("managing_branch", "管理 Issue のブランチ"), ("managing_base", "管理 Issue のブランチのマージ先")):
            if key not in managing:
                errors.append({"line": line_of.get(name), "message": f"ブランチの構成 {settings['config']} では、設定「{name}」が要る"})
                continue
            branch = _branch_name(managing[key])
            if branch is None:
                errors.append({"line": line_of[name], "message": f"設定「{name}」がブランチの名前ではない: {managing[key]!r}"})
            else:
                settings[key] = branch
        if "managing_pr" in managing:
            ref = refs.parse_ref(managing["managing_pr"])
            if "error" in ref or ref["kind"] == "issue":
                errors.append({"line": line_of["管理 Issue の PR"],
                               "message": f"設定「管理 Issue の PR」が PR の URL ではない: {managing['managing_pr']!r}"})
            else:
                settings["managing_pr"] = managing["managing_pr"]
        settings["managing_pr_name"] = managing.get("managing_pr_name")
    return settings, line_of


def _parse_work(cell, allow_keys):
    m = _WORK_RE.match(cell)
    if m:
        return {"number": int(m.group("number")), "key": None, "description": m.group("description")}
    if allow_keys:
        m = _KEY_RE.match(cell)
        if m:
            return {"number": None, "key": m.group("key"), "description": m.group("description")}
    return None


def _parse_requires(cell, allow_keys):
    if cell == NONE_VALUE:
        return []
    items = []
    for text in [t.strip() for t in cell.split(",")]:
        m = _REF_RE.match(text)
        if m:
            items.append({"key": None, "number": int(m.group("number"))})
        elif allow_keys and _DEP_KEY_RE.match(text):
            items.append({"key": text, "number": None})
        else:
            return None
    return items


def _parse_orders(cell):
    """列「先にマージが要る PR」の順番の配列か、None (形が違う)。"""
    if cell == NONE_VALUE:
        return []
    orders = []
    for text in [t.strip() for t in cell.split(",")]:
        if not _ORDER_RE.match(text):
            return None
        orders.append(int(text))
    return orders


def parse(text, allow_keys=False, offset=0):
    """PR マージ計画 (設定の箇条書きと表) を読む。text はマークの中身か、計画案の節「PR マージ計画」の中身。

    allow_keys が真なら計画案の表として読み、作業 Issue をキーで書くことと、列「ブランチ」の `<番号>` を許す。
    offset は行番号に足す数 (本文の中の範囲を読むときに、本文の行番号で誤りを返すため)。
    返り値は {"settings", "prefix" (表の前の行の配列), "format" ("pr"・"work"・"legacy" のどれか。表が読めなければ None), "rows",
    "errors"}。rows の要素は {"order", "work" ({"number", "key", "description"}), "pr_name" (形 pr と work では列の文字列、
    形 legacy では None), "branch", "base", "requires", "after", "pr" (列の文字列か None), "line"}。requires は書いたままの
    値で、形 pr では順番の配列、形 work と legacy では作業 Issue の配列 ([{"number", "key"}])。after は、先にマージが要る
    行の順番の配列 (どの形でも同じ意味)。errors は {"line", "message"} の配列。
    """
    lines = bodies.split_lines(text)
    visible = bodies.outside_fences(lines)
    errors = []
    table_indices = [i for i in sorted(visible) if _cells(lines[i]) is not None]
    first_table = table_indices[0] if table_indices else len(lines)
    prefix_pairs = [(i + 1, lines[i].rstrip("\r")) for i in range(first_table) if i in visible]
    settings, setting_lines = _parse_settings(prefix_pairs, offset, errors)
    prefix = [line for _, line in prefix_pairs]
    while prefix and not prefix[0].strip():
        prefix.pop(0)
    while prefix and not prefix[-1].strip():
        prefix.pop()
    result = {"settings": settings, "prefix": prefix, "format": None, "rows": [], "errors": errors}
    if not table_indices:
        errors.append({"line": None, "message": "PR マージ計画の表が無い"})
        return result
    groups, previous = [], None
    for i in table_indices:
        if previous is None or i != previous + 1:
            groups.append([])
        groups[-1].append(i)
        previous = i
    if len(groups) > 1:
        errors.append({"line": groups[1][0] + 1 + offset, "message": "PR マージ計画の表が複数ある"})
        return result
    table = groups[0]
    header_line = table[0] + 1 + offset
    fmt = next((name for name, header in FORMATS.items() if tuple(_cells(lines[table[0]])) == header), None)
    if fmt is None:
        errors.append({"line": header_line, "message": f"表の見出しの行が「| {' | '.join(HEADER)} |」ではない"})
        return result
    result["format"] = fmt
    header = FORMATS[fmt]
    order_name, pr_column, requires_name = header[0], header[-1], header[-2]
    if fmt != "legacy" and settings["config"] in ("2", "3") and not settings["managing_pr_name"]:
        errors.append({"line": setting_lines.get(SETTINGS[5]),
                       "message": f"ブランチの構成 {settings['config']} では、設定「{SETTINGS[5]}」が要る"})
    if len(table) < 2 or len(_cells(lines[table[1]])) != len(header) \
            or not all(_DELIMITER_RE.match(c) for c in _cells(lines[table[1]])):
        errors.append({"line": header_line + 1, "message": "表の見出しの行の次が、区切りの行ではない"})
        return result
    rows, seen_work, seen_branch, seen_order = [], {}, {}, set()
    for i in table[2:]:
        number = i + 1 + offset

        def error(message, line=number):
            errors.append({"line": line, "message": message})

        cells = _cells(lines[i])
        if len(cells) != len(header):
            error(f"列の数が {len(header)} ではない")
            continue
        if fmt == "pr":
            order, pr_name, work_cell, branch_cell, base_cell, requires_cell, pr_cell = cells
        elif fmt == "work":
            order, work_cell, pr_name, branch_cell, base_cell, requires_cell, pr_cell = cells
        else:
            order, work_cell, branch_cell, base_cell, requires_cell, pr_cell = cells
            pr_name = None
        if not _ORDER_RE.match(order):
            error(f"列「{order_name}」が 1 以上の整数ではない: {order!r}")
            continue
        work = _parse_work(work_cell, allow_keys)
        if work is None:
            error(f"列「作業 Issue」が #<番号> の形ではない: {work_cell!r}" if not allow_keys else
                  f"列「作業 Issue」が #<番号> か、節「作る Issue」のキーではない: {work_cell!r}")
            continue
        if fmt != "legacy" and not pr_name:
            error("列「PR の名前 (計画時の案)」が空")
            continue
        branch = _branch_name(branch_cell, allow_placeholder=allow_keys)
        if branch is None:
            error(f"列「ブランチ」がブランチの名前ではない: {branch_cell!r}")
            continue
        base = _branch_name(base_cell)
        if base is None:
            error(f"列「マージ先」がブランチの名前ではない: {base_cell!r}")
            continue
        if fmt == "pr":
            requires = _parse_orders(requires_cell)
            if requires is None:
                error(f"列「{requires_name}」が {NONE_VALUE} か、順番を , で区切ったものではない: {requires_cell!r}")
                continue
        else:
            requires = _parse_requires(requires_cell, allow_keys)
            if requires is None:
                error(f"列「{requires_name}」が {NONE_VALUE} か、#<番号> を , で区切ったものではない: {requires_cell!r}")
                continue
        if pr_cell:
            ref = refs.parse_ref(pr_cell)
            if "error" in ref or ref["kind"] == "issue" or not (pr_cell.startswith("#") or pr_cell.startswith("https://")):
                error(f"列「{pr_column}」が PR の URL か #<番号> ではない: {pr_cell!r}")
                continue
        ident = _identity(work)
        if fmt != "pr" and ident in seen_work:
            error(f"作業 Issue {_label(work)} が 2 回ある (行 {seen_work[ident][0]})")
            continue
        if branch in seen_branch:
            error(f"ブランチ {branch} が 2 回ある (行 {seen_branch[branch]})")
            continue
        after = []
        if fmt == "pr":
            if len(set(requires)) != len(requires):
                error(f"列「{requires_name}」に同じ順番が 2 回ある: {requires_cell!r}")
            for req in requires:
                if req not in seen_order:
                    error(f"先にマージが要る PR の順番 {req} が、この行より前の行に無い")
            after = list(requires)
        else:
            for req in requires:
                if _identity(req) not in seen_work:
                    error(f"先にマージが要る作業 Issue {_label(req)} が、この行より前の行に無い")
                else:
                    after.append(seen_work[_identity(req)][1])
        seen_work.setdefault(ident, (number, int(order)))
        seen_branch[branch] = number
        seen_order.add(int(order))
        rows.append({"order": int(order), "work": work, "pr_name": pr_name, "branch": branch, "base": base, "requires": requires,
                     "after": after, "pr": pr_cell or None, "line": number})
    result["rows"] = rows
    if not rows and not errors and fmt != "pr":
        errors.append({"line": header_line, "message": "表に行が無い (行が 0 個の表は、表の行が PR 1 つの形で書く)"})
    for expected, row in enumerate(rows, start=1):
        if row["order"] != expected:
            errors.append({"line": row["line"], "message": f"列「{order_name}」が 1 から始まる連番になっていない ({expected} のところが {row['order']})"})
            break
    config = settings["config"]
    if rows and config == "1":
        bases = sorted({row["base"] for row in rows})
        if len(bases) > 1:
            errors.append({"line": header_line, "message": f"ブランチの構成 1 では、列「マージ先」をどの行も同じブランチにする ({', '.join(bases)})"})
    elif rows and config in ("2", "3") and settings["managing_branch"]:
        for row in rows:
            if row["base"] != settings["managing_branch"]:
                errors.append({"line": row["line"], "message": f"ブランチの構成 {config} では、列「マージ先」は管理 Issue のブランチ "
                                                               f"{settings['managing_branch']}"})
    errors.sort(key=lambda e: (e["line"] is not None, e["line"] or 0))
    return result


def resolve(plan, numbers):
    """計画案の表のキーを、作った Issue の番号に置き換える。numbers はキーから番号への辞書。

    列「ブランチ」の `<番号>` も、その行の作業 Issue の番号に置き換える。返り値は plan と同じ形の辞書 (errors に、番号の
    分からないキーを足す)。
    """
    resolved = copy.deepcopy(plan)
    errors = resolved["errors"]

    def number_of(item, line):
        if item["number"] is not None:
            return item["number"]
        if item["key"] in numbers:
            return numbers[item["key"]]
        errors.append({"line": line, "message": f"キー {item['key']} の Issue が無い (計画案から作った Issue が見つからない)"})
        return None

    def resolved_item(item, line):
        number = number_of(item, line)
        if number is None:
            return item
        return {**item, "number": number, "key": None}

    for row in resolved["rows"]:
        row["work"] = resolved_item(row["work"], row["line"])
        if row["work"]["number"] is not None:
            row["branch"] = row["branch"].replace(NUMBER_PLACEHOLDER, str(row["work"]["number"]))
        if resolved["format"] != "pr":
            row["requires"] = [resolved_item(req, row["line"]) for req in row["requires"]]
    return resolved


def _commit_ids(plan):
    """行の順番からコミットの ID への辞書。形 pr では `<作業 Issue の番号>-<その作業 Issue の中での順番>`、ほかの形では
    作業 Issue の番号 (計画案のキーのままなら、番号の代わりにキー)。"""
    ids, counts = {}, {}
    for row in plan["rows"]:
        label = _label(row["work"]).lstrip("#")
        if plan.get("format") == "pr":
            counts[label] = counts.get(label, 0) + 1
            ids[row["order"]] = f"{label}-{counts[label]}"
        else:
            ids[row["order"]] = label
    return ids


def graph(plan):
    """表から mermaid の gitGraph を作る。plan は誤りの無いもの。返り値は図の文字列 (最後に改行を付ける)。

    表に行が無ければ図を作らず、None を返す。
    """
    settings, rows = plan["settings"], plan["rows"]
    if not rows:
        return None
    commit_ids = _commit_ids(plan)
    out = ["gitGraph"]

    def emit(line):
        out.append("  " + line)

    if settings["config"] in ("2", "3"):
        default, target = settings["managing_base"], settings["managing_branch"]
        emit(f'commit id: "{default}"')
        emit(f"branch {target}")
        if settings["config"] == "2":
            emit(f'commit id: "{DRAFT_COMMIT_ID}"')
    else:
        default = target = rows[0]["base"]
        emit(f'commit id: "{default}"')
    created, merged = set(), set()

    def create(row):
        emit(f"branch {row['branch']}")
        emit(f'commit id: "{commit_ids[row["order"]]}"')
        emit(f"checkout {target}")
        created.add(row["order"])

    for row in rows:
        if not row["after"]:
            create(row)
    for row in rows:
        if row["order"] not in created:
            create(row)
        emit(f"merge {row['branch']}")
        merged.add(row["order"])
        for other in rows:
            if other["order"] not in created and all(order in merged for order in other["after"]):
                create(other)
    if settings["config"] in ("2", "3"):
        emit(f"checkout {default}")
        emit(f"merge {target}")
    return "\n".join(out) + "\n"


def _row_line(row, fmt):
    work = _label(row["work"]) + (f" {row['work']['description']}" if row["work"]["description"] else "")
    if fmt == "pr":
        requires = ", ".join(str(order) for order in row["requires"]) or NONE_VALUE
        cells = [str(row["order"]), row["pr_name"], work, f"`{row['branch']}`", row["base"], requires, row["pr"] or ""]
        return "|" + "|".join(f" {c} " if c else " " for c in cells) + "|"
    requires = ", ".join(_label(r) for r in row["requires"]) or NONE_VALUE
    cells = [str(row["order"]), work, f"`{row['branch']}`", row["base"], requires, row["pr"] or ""]
    if fmt == "work":
        cells.insert(2, row["pr_name"])
    return "|" + "|".join(f" {c} " if c else " " for c in cells) + "|"


def render(plan):
    """マークの中身 (設定の箇条書き・表・図) を作る。設定の箇条書きは、読んだときの表の前の行をそのまま使う。

    表は、読んだときの形 (plan["format"]) で書く。形 work と legacy の表を、形 pr に変えない。表に行が無ければ、図を書かない。
    """
    fmt = plan.get("format") or "pr"
    header = FORMATS[fmt]
    table = ["| " + " | ".join(header) + " |", "|" + "|".join([" --- "] * len(header)) + "|"]
    table += [_row_line(row, fmt) for row in plan["rows"]]
    parts = []
    if plan["prefix"]:
        parts.append("\n".join(plan["prefix"]))
    parts.append("\n".join(table))
    drawn = graph(plan)
    if drawn is not None:
        parts.append("```mermaid\n" + drawn + "```")
    return "\n\n".join(parts)


def extract_graph(text):
    """中身の最初の mermaid のコードブロックの中身 (最後に改行を付ける) か、None。"""
    lines = bodies.split_lines(text)
    for i, line in enumerate(lines):
        if line.rstrip("\r").strip() == "```mermaid":
            for j in range(i + 1, len(lines)):
                if lines[j].rstrip("\r").strip() == "```":
                    return "\n".join(line.rstrip("\r") for line in lines[i + 1:j]) + "\n"
            return None
    return None


def set_pr(plan, number, pr, head=None, planned_branch=None):
    """表の行にある列「PR の URL」(形 legacy の表では列「PR」) を pr にした plan を返す。返り値は {"plan", "previous", "row"} か {"error"}。

    形 pr の表では、PR のブランチの名前 head と列「ブランチ」が同じ行に書く。同じ行が無ければ、作業 Issue の記録のコメント
    branch-name-change のキー planned-branch の値 (planned_branch) と列「ブランチ」が同じ行に書く。どちらも無ければ誤り。
    その行の作業 Issue が number と違っても誤り。形 work と legacy の表では、作業 Issue (number) の行に書く
    (head と planned_branch は使わない)。row は書いた行の順番。
    """
    ref = refs.parse_ref(pr)
    if "error" in ref or ref["kind"] != "pull":
        return {"error": f"PR の URL ではない: {pr!r}"}
    changed = copy.deepcopy(plan)
    if plan.get("format") == "pr":
        by_branch = {row["branch"]: row for row in changed["rows"]}
        row = by_branch.get(head) or (by_branch.get(planned_branch) if planned_branch else None)
        if row is None:
            names = ", ".join(n for n in (head, planned_branch) if n) or "(不明)"
            return {"error": f"PR のブランチ ({names}) の行が、PR マージ計画の表に無い。ブランチの名前を計画と違う名前にしたときは、"
                             "作業 Issue に記録のコメント branch-name-change を書く"}
        if row["work"]["number"] != number:
            return {"error": f"PR のブランチ {row['branch']} の行の作業 Issue は {_label(row['work'])} で、#{number} ではない"}
    else:
        row = next((r for r in changed["rows"] if r["work"]["number"] == number), None)
        if row is None:
            return {"error": f"作業 Issue #{number} の行が、PR マージ計画の表に無い"}
    previous = row["pr"]
    row["pr"] = pr
    return {"plan": changed, "previous": previous, "row": row["order"]}


def set_managing_pr(plan, pr):
    """設定「管理 Issue の PR」を pr にした plan を返す (構成 2・3 だけ)。設定の行が無ければ、表の前の行の最後に足す。

    返り値は {"plan", "previous"} か {"error"}。
    """
    ref = refs.parse_ref(pr)
    if "error" in ref or ref["kind"] != "pull":
        return {"error": f"PR の URL ではない: {pr!r}"}
    if plan["settings"]["config"] not in ("2", "3"):
        return {"error": "ブランチの構成 1 には、管理 Issue の PR が無い"}
    changed = copy.deepcopy(plan)
    line = f"- {SETTINGS[4]}: {pr}"
    for i, text in enumerate(changed["prefix"]):
        m = _SETTING_RE.match(text)
        if m and m.group("name") == SETTINGS[4]:
            changed["prefix"][i] = line
            break
    else:
        changed["prefix"].append(line)
    changed["settings"] = {**changed["settings"], "managing_pr": pr}
    return {"plan": changed, "previous": plan["settings"]["managing_pr"]}


def read_region(body):
    """本文のマーク merge-plan の範囲を読んで parse する。返り値は parse の結果に {"content"} を足したものか、{"error"}。"""
    region = bodies.find_region(body, REGION)
    if "error" in region:
        return region
    text = "\n".join(line for _, line in region["lines"])
    plan = parse(text, offset=region["start_line"])
    return {**plan, "content": region["content"]}


def pr_url(cell, owner, repo):
    """列「PR の URL」(古い形の表では列「PR」) の文字列を URL にする。#<番号> はリポジトリの PR の URL にする。"""
    if not cell:
        return None
    if cell.startswith("#"):
        return f"https://github.com/{owner}/{repo}/pull/{int(cell[1:])}"
    return refs.parse_ref(cell)["url"]


def rows_output(plan, owner, repo):
    """JSON に出す行の配列。作業 Issue と PR の URL を足す。"""
    out = []
    for row in plan["rows"]:
        work = row["work"]
        out.append({"order": row["order"],
                    "work": {"number": work["number"], "key": work["key"], "description": work["description"],
                             "url": f"https://github.com/{owner}/{repo}/issues/{work['number']}" if work["number"] else None},
                    "pr_name": row["pr_name"], "branch": row["branch"], "base": row["base"],
                    "requires": list(row["requires"]) if plan.get("format") == "pr" else
                    [r["number"] if r["number"] is not None else r["key"] for r in row["requires"]],
                    "after": list(row["after"]),
                    "pr": row["pr"], "pr_url": pr_url(row["pr"], owner, repo), "line": row["line"]})
    return out
