"""既にある Issue に Issue type を付ける (スキル issue-type-apply と、サブコマンドのグループ issue-types)。

スキル issue-type-apply は、開いている Issue のうち Issue type の無いものを対象にし、Issue type の無い Issue にだけ付ける
(#344 の 3 つ目の PR の計画で決めたこと)。このモジュールは、開いている Issue を Issue type と一緒に読むことと、
計画案の節「Issue type を付ける Issue」の表を読むことを扱う。

節「Issue type を付ける Issue」の書式の SSOT は、文書 `issue-practice/skills/issue-type-apply/references/plan-format.md` と
このモジュール。
"""

import os
import re

from issue_practice import bodies, categories, draft, gh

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
