# 偽の asdf のプラグイン

テストが、一時ディレクトリに作る asdf のデータの場所のディレクトリ `plugins` にコピーする、偽のプラグインのスクリプト。ほかのツールの版のファイル (`.nvmrc` など) の読み方 (計画 [docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md](../../../../docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md) の R24・KTD10) を、実際のプラグインを使わずに確認するために使う。使い方は、ファイル `disk-usage-triage/tests/test_asdf.py` にある。

| プラグイン | スクリプト | 振る舞い |
| --- | --- | --- |
| `nodejs` | `bin/list-legacy-filenames` | `.nvmrc` と `.node-version` を出力する |
| `nodejs` | `bin/parse-legacy-file` | 引数のファイルの 1 行目から、先頭の `v` を除いた版を出力する |
| `ruby` | `bin/list-legacy-filenames` | `.ruby-version` を出力する。`bin/parse-legacy-file` は無い |
| `broken` | `bin/list-legacy-filenames` | 終了コード 1 で終了する |
