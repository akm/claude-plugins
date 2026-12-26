"""記録のコメントの 1 行目の生成と解析、Issue のコメントの一覧から記録を集めること (計画の KTD4・KTD5)。

形の SSOT は、文書 `issue-practice/references/record-comments.md` とこのモジュールの定数 KINDS・KEYS。
テスト (ファイル `issue-practice/tests/test_docs.py`) が、文書の表と定数が一致することを確認する。

関数は、解析できた値の辞書か、理由の配列を持つ辞書 (`{"errors": [...]}`) を返す。例外は送出しない。
"""

import datetime
import re

from issue_practice import draft, gh, refs

PREFIX = "issue-practice:"

# 種類ごとの必須のキーと任意のキー。where は書く場所 (comment: 記録のコメントの 1 行目、body: 作る Issue の本文の末尾の行)。
# 順序は文書の表の順で、records format はこの順にキーを並べる
KINDS = {
    "session": {"required": ("role", "session"), "optional": ("branch", "previous"), "where": "comment"},
    "approval": {"required": ("draft",), "optional": (), "where": "comment"},
    "plan-change": {"required": (), "optional": ("draft",), "where": "comment"},
    "report": {"required": ("type",), "optional": ("pr",), "where": "comment"},
    "pr-name-change": {"required": ("pr",), "optional": (), "where": "comment"},
    "branch-name-change": {"required": ("pr", "planned-branch"), "optional": (), "where": "comment"},
    "base-change": {"required": ("pr", "base"), "optional": (), "where": "comment"},
    "unplanned-pr": {"required": ("pr",), "optional": (), "where": "comment"},
    "planned-pr-skipped": {"required": ("planned-branch",), "optional": (), "where": "comment"},
    "draft-removed": {"required": ("date",), "optional": ("draft",), "where": "comment"},
    "current-swap": {"required": ("date",), "optional": ("old",), "where": "comment"},
    "release-start": {"required": (), "optional": (), "where": "comment"},
    "dependency-resolved": {"required": ("issue",), "optional": (), "where": "comment"},
    "close-check": {"required": ("result",), "optional": (), "where": "comment"},
    "abandon": {"required": ("session",), "optional": (), "where": "comment"},
    "created-from": {"required": ("draft", "key"), "optional": (), "where": "body"},
}

ROLES = ("managing", "working", "self-managing")
# これから書く報告の種類
REPORT_TYPES = ("pr", "check", "merge-plan-change", "condition-change", "carve-out", "suspend")
# 既にある記録を読むためだけに残す報告の種類と、同じ意味の今の種類。records format では作らない
LEGACY_REPORT_TYPES = {"split": "merge-plan-change"}
RESULTS = ("pass", "fail")

_SESSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_KIND_RE = re.compile(r"^[a-z][a-z-]*$")
_PAIR_RE = re.compile(r"^(?P<key>[a-z][a-z-]*)=(?P<value>.*)$")


def _enum(values):
    def check(value):
        return None if value in values else f"{' / '.join(values)} のどれか"
    return check


def _pattern(regex, description):
    def check(value):
        return None if regex.match(value) else description
    return check


def _branch(value):
    if not _BRANCH_RE.match(value) or ".." in value:
        return "英数字で始まり、英数字・.・_・/・- が続くブランチの名前 (.. を含まない)"
    return None


def _draft(value):
    parsed = draft.parse_file_name(value)
    return parsed["error"] if "error" in parsed else None


def _date(value):
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return "YYYY-MM-DD の日付"
    return None if re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", value) else "YYYY-MM-DD の日付"


def _issue(value):
    parsed = refs.parse_ref(value)
    if "error" in parsed or value.startswith("https://") or value.isdigit():
        return "#番号 か owner/repo#番号 の Issue の参照"
    return None


def _pr_url(value):
    parsed = refs.parse_ref(value)
    if "error" in parsed or parsed["kind"] != "pull":
        return "PR の URL (https://github.com/<owner>/<repo>/pull/<番号>)"
    return None


# キーごとの値の検査。値が形どおりなら None、違えば期待する形の説明を返す
KEYS = {
    "role": _enum(ROLES),
    "session": _pattern(_SESSION_RE, "英数字で始まり、英数字・_・.・- が続くセッションの ID"),
    "previous": _pattern(_SESSION_RE, "英数字で始まり、英数字・_・.・- が続くセッションの ID"),
    "branch": _branch,
    "planned-branch": _branch,
    "base": _branch,
    "draft": _draft,
    "type": _enum(REPORT_TYPES + tuple(LEGACY_REPORT_TYPES)),
    "pr": _pr_url,
    "date": _date,
    "old": _issue,
    "issue": _issue,
    "result": _enum(RESULTS),
    "key": _pattern(_KEY_RE, "英数字で始まり、英数字・.・_・- が続くキー"),
}


def _check(kind, values, where):
    """種類と値を検査し、誤りの配列を返す。"""
    errors = []
    spec = KINDS.get(kind)
    if spec is None:
        return [f"知らない種類: {kind!r}"]
    if where is not None and spec["where"] != where:
        place = "Issue の本文の末尾の行" if spec["where"] == "body" else "記録のコメントの 1 行目"
        errors.append(f"種類 {kind} は{place}だけで使う")
    allowed = spec["required"] + spec["optional"]
    for key in values:
        if key not in allowed:
            errors.append(f"種類 {kind} に知らないキー: {key!r} (書けるキー: {', '.join(allowed) or 'なし'})")
    for key in spec["required"]:
        if key not in values:
            errors.append(f"種類 {kind} の必須のキーが無い: {key}")
    for key, value in values.items():
        if key not in allowed:
            continue
        if not value or any(c.isspace() for c in value):
            errors.append(f"キー {key} の値が空か、空白を含む")
            continue
        problem = KEYS[key](value)
        if problem:
            errors.append(f"キー {key} の値 {value!r} が {problem} ではない")
    return errors


def _check_writable(kind, values):
    """これから書く 1 行目に使えない値の誤りの配列を返す。既にある記録だけで読む報告の種類は、作らない。"""
    old = values.get("type") if kind == "report" else None
    if old in LEGACY_REPORT_TYPES:
        return [f"報告の種類 {old} は、既にある記録を読むためだけに残している。これから書く報告では {LEGACY_REPORT_TYPES[old]} を使う"]
    return []


def format_line(kind, values, where=None):
    """1 行目を作る。values はキーと値の辞書。返り値は {"line"} か {"errors"}。キーは KINDS の順に並べる。"""
    errors = _check(kind, values, where) or _check_writable(kind, values)
    if errors:
        return {"errors": errors}
    spec = KINDS[kind]
    parts = [PREFIX, kind] + [f"{key}={values[key]}" for key in spec["required"] + spec["optional"] if key in values]
    return {"line": " ".join(parts)}


def is_record_line(line):
    return (line or "").startswith(PREFIX)


def parse_line(line, where=None):
    """1 行目を解析する。返り値は {"kind", "values"} か {"errors"}。where を渡すと、その場所で使える種類かも検査する。"""
    line = (line or "").rstrip("\r")
    if not is_record_line(line):
        return {"errors": [f"{PREFIX} で始まらない"]}
    tokens = line[len(PREFIX):].split()
    if not tokens:
        return {"errors": ["種類が無い"]}
    kind, errors, values = tokens[0], [], {}
    if not _KIND_RE.match(kind):
        return {"errors": [f"種類の形ではない: {kind!r}"]}
    for token in tokens[1:]:
        m = _PAIR_RE.match(token)
        if not m:
            errors.append(f"<キー>=<値> の形ではない: {token!r}")
            continue
        if m.group("key") in values:
            errors.append(f"同じキーが 2 回ある: {m.group('key')}")
            continue
        values[m.group("key")] = m.group("value")
    errors += _check(kind, values, where)
    if errors:
        return {"errors": errors}
    return {"kind": kind, "values": values}


def parse_assignments(items):
    """`<キー>=<値>` の文字列の配列を辞書にする。返り値は ({キー: 値}, 誤りの配列)。"""
    values, errors = {}, []
    for item in items:
        m = _PAIR_RE.match(item)
        if not m:
            errors.append(f"<キー>=<値> の形ではない: {item!r}")
        elif m.group("key") in values:
            errors.append(f"同じキーが 2 回ある: {m.group('key')}")
        else:
            values[m.group("key")] = m.group("value")
    return values, errors


def _split_body(body):
    first, _, rest = (body or "").partition("\n")
    return first.rstrip("\r"), rest.lstrip("\r\n")


def collect(comments, login):
    """コメントの配列 (REST の issue comment の形) から記録を集める。

    投稿者 (user.login) が login と違うコメントと、1 行目が PREFIX で始まらないコメントは除く。ログインは大文字と小文字を
    区別しない。返り値は {"records", "invalid", "skipped_other_authors"}。records の要素は
    {"kind", "values", "id", "url", "created_at", "updated_at", "body"} (body は 1 行目と続く空行を除いた本文)、
    invalid の要素は {"id", "url", "line", "errors"}。
    """
    records, invalid, skipped = [], [], 0
    for comment in comments:
        author = ((comment.get("user") or {}).get("login") or "")
        if author.lower() != (login or "").lower():
            if is_record_line(_split_body(comment.get("body"))[0]):
                skipped += 1
            continue
        first, rest = _split_body(comment.get("body"))
        if not is_record_line(first):
            continue
        parsed = parse_line(first, where="comment")
        base = {"id": comment.get("id"), "url": comment.get("html_url")}
        if "errors" in parsed:
            invalid.append({**base, "line": first, "errors": parsed["errors"]})
            continue
        records.append({"kind": parsed["kind"], "values": parsed["values"], **base,
                        "created_at": comment.get("created_at"), "updated_at": comment.get("updated_at"), "body": rest})
    return {"records": records, "invalid": invalid, "skipped_other_authors": skipped}


def same_pr(a, b):
    """a と b (PR の URL か参照) が同じ PR を指すか。どちらかが読めなければ偽。"""
    ra, rb = refs.parse_ref(a or ""), refs.parse_ref(b or "")
    return "error" not in ra and "error" not in rb and refs.same_issue(ra, rb)


def last_record(listed_records, kind, pr=None, planned_branch=None):
    """記録の配列から、種類が kind の最後の記録を返す。無ければ None。

    pr を渡したら、キー pr が pr と同じ PR の記録だけを、planned_branch を渡したら、キー planned-branch が planned_branch と
    同じ記録だけを探す。
    """
    found = [r for r in listed_records if r["kind"] == kind
             and (pr is None or same_pr(r["values"].get("pr"), pr))
             and (planned_branch is None or r["values"].get("planned-branch") == planned_branch)]
    return found[-1] if found else None


def planned_branch_of(listed_records, pr):
    """記録の配列から、キー pr が pr と同じ PR の、最後の branch-name-change のキー planned-branch の値を返す。無ければ None。"""
    found = last_record(listed_records, "branch-name-change", pr=pr)
    return found["values"]["planned-branch"] if found else None


def fetch_comments(ref):
    """Issue (か PR) のコメントを、投稿の順に全部読む。返り値は (コメントの配列, None) か (None, 失敗した gh の結果)。"""
    result = gh.run(["api", f"repos/{ref['owner']}/{ref['repo']}/issues/{ref['number']}/comments", "--paginate", "--slurp"],
                    expect_json=True)
    if gh.failed(result):
        return None, result
    pages = result["json"]
    if not isinstance(pages, list) or not all(isinstance(p, list) for p in pages):
        return None, {**result, "json_error": "応答がページの配列 (--slurp の形) ではない"}
    return [c for page in pages for c in page if isinstance(c, dict)], None


def list_records(ref):
    """Issue の記録を集める。返り値は ({"login", "records", "invalid", "skipped_other_authors"}, None) か
    (None, 失敗した gh の結果)。"""
    login, failure = gh.viewer_login()
    if failure:
        return None, failure
    comments, failure = fetch_comments(ref)
    if failure:
        return None, failure
    return {"login": login, **collect(comments, login)}, None


# --- 管理 Issue の sub-issue (#344) ----------------------------------------------------------------------------

SUB_ISSUE_FIELDS = "number,url,subIssues"


def fetch_sub_issues(ref):
    """Issue の sub-issue を読む。返り値は ([{"number", "url", "state", "title"}], None) か (None, 失敗した gh の結果)。

    gh は sub-issue を最初の 100 件まで読む (`subIssues(first:100)`)。読めた件数が totalCount と違えば、すべては読めて
    いないので、失敗として返す。
    """
    result = gh.run(["issue", "view", str(ref["number"]), "-R", f"{ref['owner']}/{ref['repo']}", "--json", SUB_ISSUE_FIELDS],
                    expect_json=True)
    if gh.failed(result):
        return None, result
    data = result["json"]
    sub = data.get("subIssues") if isinstance(data, dict) else None
    nodes = sub.get("nodes") if isinstance(sub, dict) else None
    if not isinstance(nodes, list) or not all(isinstance(n, dict) and isinstance(n.get("url"), str) for n in nodes):
        return None, {**result, "json_error": "応答に subIssues の nodes が無い"}
    if sub.get("totalCount") != len(nodes):
        return None, {**result, "json_error": f"sub-issue をすべては読めなかった (totalCount {sub.get('totalCount')} 件のうち "
                                              f"{len(nodes)} 件)"}
    return [{"number": n.get("number"), "url": n["url"], "state": n.get("state"), "title": n.get("title")} for n in nodes], None


def read_sub_issues(managing_ref, closed=False):
    """管理 Issue の sub-issue と、それぞれの記録のコメントを読む。

    記録のコメント approval がある sub-issue が作業 Issue で、無い sub-issue は計画に無い sub-issue (#344)。closed が偽なら、
    クローズした sub-issue の記録のコメントは読まない (records と approved を None にする)。
    返り値は ([{"number", "url", "state", "title", "records", "approved"}], None) か (None, 失敗した gh の結果)。
    """
    subs, failure = fetch_sub_issues(managing_ref)
    if failure:
        return None, failure
    login, out = None, []
    for sub in subs:
        entry = {**sub, "records": None, "approved": None}
        if sub["state"] == "OPEN" or closed:
            if login is None:
                login, failure = gh.viewer_login()
                if failure:
                    return None, failure
            comments, failure = fetch_comments(refs.parse_ref(sub["url"]))
            if failure:
                return None, failure
            entry["records"] = collect(comments, login)["records"]
            entry["approved"] = any(r["kind"] == "approval" for r in entry["records"])
        out.append(entry)
    return out, None


# --- 動いている作業セッション (計画の R29・KTD17) -------------------------------------------------------------

# 記録のコメント session の本文で、セッションの名前を書く行 (形は文書 references/start-instruction.md の節「起動の後の記録」)
SESSION_NAME_RE = re.compile(r"^- (?:作業|管理)セッションの名前: (?P<name>\S.*)$", re.MULTILINE)


def session_name(body):
    """記録のコメント session の本文から、セッションの名前を読む。名前の行が無ければ None。"""
    m = SESSION_NAME_RE.search(body or "")
    return m.group("name").strip() if m else None


def _session_entry(record):
    return {"session": record["values"]["session"], "previous": record["values"].get("previous"),
            "branch": record["values"].get("branch"), "name": session_name(record["body"]), "record_url": record["url"]}


def active_sessions(managing_ref):
    """管理 Issue の管理セッションと、作業 Issue (管理 Issue の sub-issue) の動いている作業セッションを、記録のコメントから集める。

    作業 Issue ごとに、最後の session の記録 (role=working) を使う。クローズした作業 Issue・session の記録が無い作業 Issue・
    最後の session の記録と同じセッションの abandon の記録がある作業 Issue は除く。開いている sub-issue のうち、記録の
    コメント approval が無いものは、計画に無い sub-issue として unplanned に入れる (#344)。
    返り値は ({"managing", "sessions", "excluded", "unplanned"}, None) か (None, 失敗した gh の結果)。managing は管理 Issue の
    最後の session の記録 (role=managing) {"session", "previous", "branch", "name", "record_url"} か None。sessions の要素は
    {"number", "url", "session", "previous", "branch", "name", "record_url"}、excluded の要素は {"number", "url", "reason"}
    (reason は closed・no-session・abandoned)、unplanned の要素は {"number", "url", "title"}。
    """
    result = {"managing": None, "sessions": [], "excluded": [], "unplanned": []}
    listed, failure = list_records(managing_ref)
    if failure:
        return None, failure
    managing = [r for r in listed["records"] if r["kind"] == "session" and r["values"]["role"] == "managing"]
    if managing:
        result["managing"] = _session_entry(managing[-1])
    subs, failure = read_sub_issues(managing_ref)
    if failure:
        return None, failure
    for sub in subs:
        base = {"number": sub["number"], "url": sub["url"]}
        if sub["state"] != "OPEN":
            result["excluded"].append({**base, "reason": "closed"})
            continue
        if not sub["approved"]:
            result["unplanned"].append({**base, "title": sub["title"]})
            continue
        sessions = [r for r in sub["records"] if r["kind"] == "session" and r["values"]["role"] == "working"]
        if not sessions:
            result["excluded"].append({**base, "reason": "no-session"})
            continue
        latest = _session_entry(sessions[-1])
        if any(r["kind"] == "abandon" and r["values"]["session"] == latest["session"] for r in sub["records"]):
            result["excluded"].append({**base, "reason": "abandoned"})
            continue
        result["sessions"].append({**base, **latest})
    return result, None
