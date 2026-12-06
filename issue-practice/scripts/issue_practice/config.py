"""リポジトリの設定ファイルの読み込み。

キーと、未設定のときの扱いの SSOT は、文書 `issue-practice/references/project-config.md`。
テスト (ファイル `issue-practice/tests/test_config.py`) が、文書のキーの表と定数 KEYS が一致することを確認する。

関数は、読めた値の辞書か、理由の配列を持つ辞書 (`{"errors": [...]}`) を返す。例外は送出しない。
誤りのある設定は、設定が無いものとしては扱わない。書いたつもりの対応が使われないまま、Issue が作られないようにするため。
"""

import json
import os

from issue_practice import categories

# 設定ファイルのパス (リポジトリのルートからの相対パス)。ほかのプラグインと同じ置き方
CONFIG_PATH = os.path.join(".claude", "akm-claude-plugins", "issue-practice", "config.json")

# 設定ファイルに書けるキー。順序は文書のキーの表の順
KEYS = ("issue_types",)


def config_path(root):
    """リポジトリのルート root の設定ファイルのパス。"""
    return os.path.join(root, CONFIG_PATH)


def load(root):
    """リポジトリのルート root の設定ファイルを読む。

    返り値は {"issue_types", "unconfigured"} か {"errors"}。
    issue_types は、分類の識別子から Issue type の名前への辞書 (書かれた分類だけ)。
    unconfigured は、設定ファイルかキー issue_types が無いときの理由の文。どちらもあれば None。
    """
    path = config_path(root)
    if not os.path.exists(path):
        return {"issue_types": {}, "unconfigured": f"設定ファイル {CONFIG_PATH} が無い"}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return {"errors": [f"設定ファイル {CONFIG_PATH} を JSON として読めない: {e}"]}
    if not isinstance(data, dict):
        return {"errors": [f"設定ファイル {CONFIG_PATH} の最上位がオブジェクトではない"]}
    errors = [f"設定ファイル {CONFIG_PATH} のキー {key} は使えない (使えるキー: {', '.join(KEYS)})"
              for key in data if key not in KEYS]
    if "issue_types" not in data:
        if errors:
            return {"errors": errors}
        return {"issue_types": {}, "unconfigured": f"設定ファイル {CONFIG_PATH} にキー issue_types が無い"}
    issue_types = data["issue_types"]
    if not isinstance(issue_types, dict):
        return {"errors": errors + ["キー issue_types がオブジェクトではない"]}
    known = dict(categories.CATEGORIES)
    seen = {}
    for ident, name in issue_types.items():
        if ident not in known:
            errors.append(f"キー issue_types の {ident} は分類の識別子ではない (識別子: {', '.join(known)})")
        elif not isinstance(name, str) or name == "":
            errors.append(f"キー issue_types の {ident} の値が、空でない文字列ではない")
        elif name in seen:
            errors.append(f"キー issue_types で、分類 {seen[name]} と {ident} に同じ Issue type {name} を書いている")
        else:
            seen[name] = ident
    if errors:
        return {"errors": errors}
    return {"issue_types": dict(issue_types), "unconfigured": None}


def issue_type(loaded, ident):
    """load の結果から、分類 ident の Issue type を引く。

    返り値は (Issue type の名前, None) か、設定しないときの (None, 理由の文)。
    """
    name = loaded["issue_types"].get(ident)
    if name is not None:
        return name, None
    if loaded["unconfigured"] is not None:
        return None, loaded["unconfigured"]
    return None, f"キー issue_types に、分類「{dict(categories.CATEGORIES)[ident]}」({ident}) が無い"
