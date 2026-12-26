"""既にある Issue に Issue type を付ける (スキル issue-type-apply と、サブコマンドのグループ issue-types)。

スキル issue-type-apply は、開いている Issue のうち Issue type の無いものを対象にし、Issue type の無い Issue にだけ付ける
(#344 の 3 つ目の PR の計画で決めたこと)。このモジュールは、開いている Issue を Issue type と一緒に読むこと、
計画案の節「Issue type を付ける Issue」の表を読むこと、表の Issue に Issue type を付けること (示すと実行する) を扱う。

節「Issue type を付ける Issue」の書式の SSOT は、文書 `issue-practice/skills/issue-type-apply/references/plan-format.md` と
このモジュール。
"""

import os
import re

from issue_practice import bodies, categories, config, draft, gh, issues

# 一覧で読む Issue の数の上限 (gh issue list の --limit)。読めた件数がこれと同じなら、すべては読めていない可能性がある
LIST_LIMIT = 1000

LIST_FIELDS = "number,url,title,issueType"


def _valid_issue(data):
    if not isinstance(data, dict):
        return False
    issue_type = data.get("issueType")
    return (isinstance(data.get("number"), int) and isinstance(data.get("url"), str) and isinstance(data.get("title"), str)
            and (issue_type is None or (isinstance(issue_type, dict) and isinstance(issue_type.get("name"), str))))


def fetch_open(repo):
    """開いている Issue を、Issue type と一緒に読む (`gh issue list` は PR を返さない)。

    返り値は (Issue の配列, None) か (None, 失敗した gh の結果)。Issue は {"number", "url", "title", "issue_type"} で、
    番号の小さい順。issue_type は Issue type の名前で、無ければ None。
    読めた件数が LIST_LIMIT と同じなら、すべては読めていない可能性があるので、gh の失敗として扱う。
    """
    result = gh.run(["issue", "list", "-R", repo, "--state", "open", "--json", LIST_FIELDS, "--limit", str(LIST_LIMIT)],
                    expect_json=True)
    if gh.failed(result):
        return None, result
    data = result["json"]
    if not isinstance(data, list) or not all(_valid_issue(i) for i in data):
        return None, {**result, "json_error": "応答が、番号・URL・題名・Issue type を持つ Issue の配列ではない"}
    if len(data) >= LIST_LIMIT:
        return None, {**result, "json_error": f"開いている Issue が {LIST_LIMIT} 件以上あり、すべては読めていない可能性がある"}
    found = [{"number": i["number"], "url": i["url"], "title": i["title"], "issue_type": (i["issueType"] or {}).get("name")}
             for i in data]
    return sorted(found, key=lambda i: i["number"]), None


def list_open(repo):
    """サブコマンド issue-types list。返り値は ({"issues", "untyped"}, None) か (None, 失敗した gh の結果)。

    issues は fetch_open の配列、untyped はそのうち Issue type の無い Issue の番号の配列。
    """
    found, failure = fetch_open(repo)
    if failure:
        return None, failure
    return {"issues": found, "untyped": [i["number"] for i in found if i["issue_type"] is None]}, None


SECTION_TITLE = "Issue type を付ける Issue"
HEADER = ("Issue", "題名", "分類", "決め方の項目")

_ROW_RE = re.compile(r"^\s*\|(?P<cells>.*)\|\s*$")
_DELIMITER_RE = re.compile(r"^\s*:?-{3,}:?\s*$")
_ISSUE_RE = re.compile(r"^#(?P<number>[1-9][0-9]*)$")
# 列の区切りの | (前に \ の無いもの)。題名の | は \| と書く
_CELL_SEPARATOR_RE = re.compile(r"(?<!\\)\|")


def _cells(line):
    m = _ROW_RE.match(line)
    if not m:
        return None
    return [cell.strip() for cell in _CELL_SEPARATOR_RE.split(m.group("cells"))]


def parse_table(text):
    """計画案の本文から、節「Issue type を付ける Issue」の表を読む。

    返り値は {"rows", "errors"}。rows の要素は {"number", "category" (分類の識別子), "line"} で、表の上から順。
    列「題名」と列「決め方の項目」は、利用者が承認するときに読むためのもので、読まない。
    errors は {"line" (ファイルの 1 行目を 1 とする行番号。行に結び付かない誤りは null), "message"} の配列。
    節の中の、表でない行 (説明の文) は読まない。
    """
    lines = [line.rstrip("\r") for line in bodies.split_lines(text)]
    visible = bodies.outside_fences(lines)
    level2 = [i for i in sorted(visible) if bodies.heading(lines[i]) and bodies.heading(lines[i])[0] == 2]
    starts = [i for i in level2 if bodies.heading(lines[i])[1] == SECTION_TITLE]
    if not starts:
        return {"rows": [], "errors": [{"line": None, "message": f"節「{SECTION_TITLE}」(## {SECTION_TITLE}) が無い"}]}
    if len(starts) > 1:
        return {"rows": [], "errors": [{"line": starts[1] + 1, "message": f"節「{SECTION_TITLE}」が複数ある"}]}
    start = starts[0]
    end = next((i for i in level2 if i > start), len(lines))
    table_lines = [i for i in range(start + 1, end) if i in visible and _cells(lines[i]) is not None]
    if not table_lines:
        return {"rows": [], "errors": [{"line": start + 1, "message": f"節「{SECTION_TITLE}」に表が無い"}]}
    # 表は、連続した表の行の 1 つのまとまり。まとまりが 2 つ以上あれば誤り
    groups = []
    for i in table_lines:
        if not groups or i != groups[-1][-1] + 1:
            groups.append([])
        groups[-1].append(i)
    if len(groups) > 1:
        return {"rows": [], "errors": [{"line": groups[1][0] + 1, "message": f"節「{SECTION_TITLE}」に表が複数ある"}]}
    table = groups[0]
    expected_header = f"| {' | '.join(HEADER)} |"
    if tuple(_cells(lines[table[0]])) != HEADER:
        return {"rows": [], "errors": [{"line": table[0] + 1, "message": f"表の見出しの行が「{expected_header}」ではない"}]}
    delimiter = _cells(lines[table[1]]) if len(table) > 1 else None
    if not delimiter or len(delimiter) != len(HEADER) or not all(_DELIMITER_RE.match(c) for c in delimiter):
        return {"rows": [], "errors": [{"line": table[0] + 2,
                                        "message": "表の見出しの行の次が、区切りの行 (| --- | --- | --- | --- |) ではない"}]}
    names = {name: ident for ident, name in categories.CATEGORIES}
    rows, errors, seen = [], [], {}
    for i in table[2:]:
        cells = _cells(lines[i])
        if len(cells) != len(HEADER):
            errors.append({"line": i + 1, "message": f"列の数が {len(HEADER)} ではない (題名の | は \\| と書く)"})
            continue
        issue, _title, category, _reason = cells
        m = _ISSUE_RE.match(issue)
        if not m:
            errors.append({"line": i + 1, "message": f"列「Issue」が #<番号> の形ではない: {issue!r}"})
            continue
        number = int(m.group("number"))
        if number in seen:
            errors.append({"line": i + 1, "message": f"#{number} が 2 回ある (行 {seen[number]})"})
            continue
        seen[number] = i + 1
        if category not in names:
            errors.append({"line": i + 1, "message": f"列「分類」が分類の名前ではない: {category!r} (分類: {'・'.join(names)})"})
            continue
        rows.append({"number": number, "category": names[category], "line": i + 1})
    if not errors and not rows:
        errors.append({"line": start + 1, "message": f"節「{SECTION_TITLE}」の表に行が無い"})
    return {"rows": rows, "errors": errors}


def read(path):
    """計画案のファイルを読み、先頭の書式 (draft.parse) と節「Issue type を付ける Issue」を解析する。

    返り値は {"file_name", "rows", "errors"}。rows と errors の形は parse_table と同じ。
    節「元にした Issue」に Issue の項目があれば誤りにする (Issue type を付けるだけで、本文を書き換えないので、
    項目は「- なし」だけ)。ファイルを開けなければ OSError を送出する。
    """
    with open(path, encoding="utf-8") as f:
        text = f.read()
    name = os.path.basename(path)
    head = draft.parse(text, name)
    table = parse_table(text)
    errors = list(head["errors"])
    if head["sources"]:
        errors.append({"line": head["sources"][0]["line"],
                       "message": f"節「{draft.SOURCES_HEADING}」は「{draft.NONE_ITEM}」だけにする (Issue type を付けるだけで、"
                                  "本文を書き換えないため)"})
    errors += table["errors"]
    errors.sort(key=lambda e: (e["line"] is not None, e["line"] or 0))
    return {"file_name": name, "rows": table["rows"], "errors": errors}


def plan(path, repo, root):
    """「示す」。計画案 path の表・設定ファイル (リポジトリのルート root から読む)・リポジトリで使える Issue type・
    開いている Issue を読み、表の Issue ごとに、付ける Issue type と行う書き込みを返す。GitHub には書き込まない。

    返り値は {"status": "ok" | "unsatisfied" | "gh_failed", "draft", "repo", "items", "errors"} (gh_failed では
    "gh_error" も持つ)。items の要素は {"number", "url", "title", "line", "category", "issue_type", "current", "actions"}。
    issue_type は設定ファイルから引いた、付ける Issue type。current は今の Issue type (無ければ None)。url・title・current は、
    開いている Issue の一覧に無ければ None。actions は {"action": "set-type", "type"} の配列で、既に目的の Issue type なら空。
    計画案の形か設定ファイルに誤りがあるか、設定ファイル (かキー issue_types) が無ければ、gh を実行しない。
    """
    parsed = read(path)
    loaded = config.load(root)
    errors = parsed["errors"] + [{"line": None, "message": e} for e in loaded.get("errors", [])]
    targets = {}
    if "errors" not in loaded and loaded["unconfigured"] is not None:
        errors.append({"line": None, "message": f"{loaded['unconfigured']} (付ける Issue type は、設定ファイルのキー "
                                                "issue_types の、分類との対応で決める)"})
    elif "errors" not in loaded:
        for row in parsed["rows"]:
            name, reason = config.issue_type(loaded, row["category"])
            if name is None:
                errors.append({"line": row["line"], "message": f"#{row['number']}: {reason}"})
            else:
                targets[row["number"]] = name
    errors.sort(key=lambda e: (e["line"] is not None, e["line"] or 0))
    out = {"draft": parsed["file_name"], "repo": repo, "items": [], "errors": errors}
    if errors:
        return {**out, "status": "unsatisfied"}
    usable, failure = issues.fetch_issue_types(repo)
    if failure:
        return {**out, "status": "gh_failed", "gh_error": failure}
    found, failure = fetch_open(repo)
    if failure:
        return {**out, "status": "gh_failed", "gh_error": failure}
    by_number = {i["number"]: i for i in found}
    for row in parsed["rows"]:
        type_name, issue = targets[row["number"]], by_number.get(row["number"])
        item = {"number": row["number"], "url": issue["url"] if issue else None, "title": issue["title"] if issue else None,
                "line": row["line"], "category": row["category"], "issue_type": type_name,
                "current": issue["issue_type"] if issue else None, "actions": []}
        out["items"].append(item)
        problems = []
        if type_name not in usable:
            problems.append(f"分類「{dict(categories.CATEGORIES)[row['category']]}」の Issue type {type_name!r} が、"
                            "リポジトリで使えない (無いか、有効ではない)")
        if issue is None:
            problems.append("開いている Issue の一覧に無い (クローズされているか、無いか、PR)")
        elif issue["issue_type"] is not None and issue["issue_type"] != type_name:
            problems.append(f"別の Issue type {issue['issue_type']!r} が付いている (上書きしない。分類を変えるときは、"
                            "文書 issue-categories.md の節「分類を変えるとき」に従う)")
        errors.extend({"line": row["line"], "message": f"#{row['number']}: {problem}"} for problem in problems)
        if not problems and issue["issue_type"] is None:
            item["actions"].append({"action": "set-type", "type": type_name})
    return {**out, "status": "unsatisfied" if errors else "ok"}


def apply(path, repo, root):
    """「実行する」。plan と同じ一覧を作り、誤りが無ければ、表の上から順に `gh issue edit <URL> --type <名前>` で
    Issue type を付ける。既に目的の Issue type が付いている Issue には何もしない (やり直せる)。記録のコメントは書かない。

    返り値は plan の辞書に done ({"number", "url", "action", "type"} の配列) を足したもの。gh が失敗したら、残りの
    Issue には付けずに中断し、status を gh_failed にして、それまでに付けた Issue を done に入れる。
    """
    result = plan(path, repo, root)
    result["done"] = []
    if result["status"] != "ok":
        return result
    for item in result["items"]:
        for action in item["actions"]:
            r = gh.run(["issue", "edit", item["url"], "--type", action["type"]], mutation=True)
            if gh.failed(r):
                return {**result, "status": "gh_failed", "gh_error": r}
            result["done"].append({"number": item["number"], "url": item["url"], "action": action["action"],
                                   "type": action["type"]})
    return result
