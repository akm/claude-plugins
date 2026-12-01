# 偽の `docker` の固定データ

偽の `docker` (ファイル `disk-usage-triage/tests/fakebin/docker`) が読む Docker の状態の、初めの値。テストは、ファイル `disk-usage-triage/tests/fakedocker_case.py` の関数 `initial_state` で、これらのファイルを 1 つの状態のファイルにまとめる。使い方は、ファイル `disk-usage-triage/tests/test_docker.py` にある。

計画 [docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md](../../../../docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md) の U11 では、U1 (実測) で取った出力を元にする予定だった。しかし U1 の出力は残っていなかったので、U11 を実装するときに取り直した (2026-12-01 に利用者が決めた)。

## 取った環境

- 日付: 2026-12-01
- Docker Desktop 4.84.0 (Docker Engine 29.6.2・Docker CLI 29.6.2)、コンテキスト `desktop-linux`
- Claude Code の Bash ツールから、読み取るだけのコマンドを実行した。Docker の状態は変えていない
- 取った時点の Docker には、ボリュームが 1,163 個・image が 3 個あり、コンテナとビルドキャッシュは無かった

## ファイル

| ファイル | 取ったコマンド | 元にしたもの |
| --- | --- | --- |
| `version.json` | `docker version --format json` | 取った出力のまま。製品と版の情報だけで、利用者やプロジェクトの名前を含まないため |
| `system-df.json` | `docker system df -v --format json` | 取った出力のキーと値の形に合わせて、要素を手で書いた (下の節) |
| `image-ls.jsonl` | `docker image ls --no-trunc --format json` | 同上 |
| `volume-inspect.json` | `docker volume inspect <名前>...` | 同上 |
| `container-inspect.json` | `docker container inspect <ID>...` | 取った時点でコンテナが無かったので、Docker CLI と Docker Engine の文書の形から、使うキー (`Id`・`Name`・`Config.Labels`・`State.Status`) を手で書いた |

Docker Engine の ID (`docker info --format '{{.ID}}'`) は、公開してよい値をファイル `disk-usage-triage/tests/fakedocker_case.py` の定数 `ENGINE_ID` に書いた。

## 取った出力から分かった形

- `docker system df -v --format json` は、キー `Images`・`Containers`・`Volumes`・`BuildCache` を持つ 1 つのオブジェクトで、末尾に改行が無い。値はすべて文字列。
- `--format json` のとき、image の ID は `sha256:` で始まる 64 文字の 16 進数で、短くしない。コンテナの ID も短くしない (Docker CLI 29 のソースの `cli/command/formatter/disk_usage.go` で、短くするのは表の形のときだけ)。
- ボリュームのキーは `Availability`・`Driver`・`Group`・`Labels`・`Links`・`Mountpoint`・`Name`・`Scope`・`Size`・`Status`。`Labels` は `key=value` をコンマでつないだ 1 つの文字列。
- image のキーは `Containers`・`CreatedAt`・`CreatedSince`・`Digest`・`ID`・`Repository`・`SharedSize`・`Size`・`Tag`・`UniqueSize`。
- コンテナのキー (Docker CLI のソースから): `Command`・`CreatedAt`・`ID`・`Image`・`Labels`・`LocalVolumes`・`Mounts`・`Names`・`Networks`・`Platform`・`Ports`・`RunningFor`・`Size`・`State`・`Status`。
- ビルドキャッシュのキー (Docker CLI のソースから): `CacheType`・`CreatedAt`・`CreatedSince`・`Description`・`ID` (使われているものは末尾に `*`)・`InUse`・`LastUsedAt`・`LastUsedSince`・`Parent`・`Shared`・`Size`・`UsageCount`。`InUse` と `Shared` は `"true"` か `"false"`。
- `docker image ls --no-trunc --format json` は、タグごとに 1 行。タグの無い image は、`Repository` と `Tag` が `<none>`。
- `docker volume inspect` の `Labels` は JSON のオブジェクトで、ラベルの無いボリュームでは `null`。`CreatedAt` は `2025-12-02T14:39:04Z` の形。

## 手で書いた要素

取った出力の名前・ID・ラベル・パスは、ほかのプロジェクトの名前を含むので、使わずに次の要素を書いた。匿名ボリュームの名前・image の ID・コンテナの ID は、`anon-1` などの文字列の SHA-256 の 16 進数にした。

| 種類 | 名前 | テストで試すこと |
| --- | --- | --- |
| 匿名ボリューム | `anon-1`・`anon-2` | 使われていない (`Links` が `0`)。匿名ボリュームのまとまりに入る |
| 匿名ボリューム | `anon-3` | 使われている (`Links` が `1`)。1 つずつの「残す」の項目になる |
| 匿名ボリューム | `anon-4` | ほかのラベルの値にコンマがある。まとまりに入る |
| 名前付きのボリューム | `app_db-data`・`app_cache` | Compose のプロジェクト `app`。`app_cache` は使われている |
| 名前付きのボリューム | `cache-data` | ラベルが無い (`null`)。プロジェクトなし |
| 名前付きのボリューム | `web_uploads` | Compose のプロジェクト `web`。ほかのラベルの値に `,com.docker.compose.project=other` がある |
| image | `postgres:16` | 使われていない |
| image | `example/app:1.0`・`example/app:latest` | 1 つの image にタグが 2 つある |
| image | タグ無し | タグを別の image に付け替えた後の古い image。停止しているコンテナが使っている |
| image | `example/tool:2.0` | `UniqueSize` が負 (`-5.404e+06B`。U1 で 23 個の image にあった形) |
| image | `example/web:1.0` | 実行中のコンテナが使っている |
| コンテナ | `app-db-1` | 停止している (`exited`)。Compose のプロジェクト `app` |
| コンテナ | `web-1` | 実行中 (`running`)。ラベルの値にコンマがある |
| コンテナ | `scratch` | 作っただけ (`created`)。プロジェクトなし |
| ビルドキャッシュ | 3 つ | 使われていない 2 つ (1.5 GB と 500 MB) と、使われている 1 つ |
