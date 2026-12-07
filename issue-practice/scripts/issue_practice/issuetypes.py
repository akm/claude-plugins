"""既にある Issue に Issue type を付ける (スキル issue-type-apply と、サブコマンドのグループ issue-types)。

スキル issue-type-apply は、開いている Issue のうち Issue type の無いものを対象にし、Issue type の無い Issue にだけ付ける
(#344 の 3 つ目の PR の計画で決めたこと)。この単位は、開いている Issue を Issue type と一緒に読む。
"""

from issue_practice import gh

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
