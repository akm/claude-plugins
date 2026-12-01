#!/usr/bin/env python3
"""Docker (ファイル `disk-usage-triage/scripts/disk_usage_triage/docker.py` と、Docker の一覧・選んだ項目・削除のシェル
スクリプト・比較の Docker の部分) のテスト (計画 docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の U11)。

偽の docker (ファイル `disk-usage-triage/tests/fakebin/docker`) が、固定データ (ディレクトリ
`disk-usage-triage/tests/fixtures/docker/`) から作った Docker の状態を読む。固定データの中身は、ファイル
`disk-usage-triage/tests/fixtures/docker/README.md` にある。

  python3 -m unittest discover -s disk-usage-triage/tests
"""

import hashlib
import json
import os
import unittest

from fakedocker_case import ENGINE_ID, FakeDockerMixin
from triage_case import TriageCase

from disk_usage_triage import commands, docker  # noqa: E402


def hx(text):
    return hashlib.sha256(text.encode()).hexdigest()


ANON = {name: hx(f"anon-{name}") for name in ("1", "2", "3", "4")}  # 固定データの匿名ボリュームの名前
IMAGE = {key: "sha256:" + hx(f"image-{key}") for key in ("postgres", "app", "old", "tool", "web")}
CONTAINER = {key: hx(f"container-{key}") for key in ("db", "web", "scratch")}


def keep_record(kind, name, decided_on="2026-11-30", reason=None):
    """records.json の、Docker の対象の利用者の「残す」の記録。"""
    return {"target": {"kind": kind, "name": name}, "judgment": "keep", "decided_by": "user", "decided_on": decided_on,
            "reason": reason, "impact": None, "basis": [], "command": None, "process_names": []}


class SizeTest(unittest.TestCase):

    def test_parse_size(self):
        """量の文字列を、単位 (1,000 倍ごと) を掛けたバイトにする (計画の KTD11)。"""
        cases = {"0B": 0, "8.29kB": 8_290, "200.7MB": 200_700_000, "2.147GB": 2_147_000_000, "1.5TB": 1_500_000_000_000,
                 "-5.404e+06B": -5_404_000}
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(docker.parse_size(text), expected)

    def test_unreadable_size(self):
        for text in ("N/A", "", "12", "1.2 GB", "1.2GiB", None, "1e400GB"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    docker.parse_size(text)


class CommandsTest(unittest.TestCase):

    def test_volume_rm_in_lines_of_100(self):
        """101 個以上の名前は、100 個ずつの行に分かれる (計画の KTD11)。"""
        names = [f"v{i:03d}" for i in range(250)]
        lines = commands.argv_lines({"type": "docker-volume", "names": names})
        self.assertEqual([len(line) - 3 for line in lines], [100, 100, 50])
        self.assertTrue(all(line[:3] == ["docker", "volume", "rm"] for line in lines))
        self.assertEqual([name for line in lines for name in line[3:]], names)
        with self.assertRaises(ValueError):
            commands.argv({"type": "docker-volume", "names": names})

    def test_docker_commands_have_no_force(self):
        """docker container rm・docker volume rm・docker image rm に -f・--force を付けない。ビルドキャッシュは
        docker buildx prune -f --builder <コンテキストの名前> で、--all を付けない (計画の R28〜R31・R39)。"""
        cases = [({"type": "docker-container", "id": CONTAINER["db"]}, ["docker", "container", "rm", CONTAINER["db"]]),
                 ({"type": "docker-volume", "names": ["app_db-data"]}, ["docker", "volume", "rm", "app_db-data"]),
                 ({"type": "docker-image", "refs": ["example/app:1.0", "example/app:latest"]},
                  ["docker", "image", "rm", "example/app:1.0", "example/app:latest"]),
                 ({"type": "docker-build-cache", "builder": "desktop-linux"},
                  ["docker", "buildx", "prune", "-f", "--builder", "desktop-linux"])]
        for command, expected in cases:
            with self.subTest(command=command["type"]):
                self.assertEqual(commands.argv(command), expected)


class SurveyCase(FakeDockerMixin, TriageCase):

    def survey(self, timeout=30, all_records=()):
        return docker.survey(timeout=timeout, all_records=all_records)

    def items_by(self, items):
        """項目を、種類と名前か ID で引ける辞書にする。"""
        found = {}
        for item in items:
            key = item.get("name") or item.get("id") or item["kind"]
            found[(item["kind"], key)] = item
        return found


class SurveyTest(SurveyCase):

    def test_items(self):
        section, items = self.survey()
        self.assertEqual(section, {"engine_id": ENGINE_ID, "context": "desktop-linux",
                                   "platform": "Docker Desktop 4.84.0 (234817)"})
        by = self.items_by(items)
        group = by[("anonymous-volumes", "anonymous-volumes")]
        self.assertEqual(sorted(m["name"] for m in group["members"]), sorted([ANON["1"], ANON["2"], ANON["4"]]))
        self.assertEqual(group["bytes"], 200_500_000 + 1_200_000_000 + 0)
        self.assertEqual(by[("volume", ANON["3"])]["links"], 1, "使われている匿名ボリュームは、1 つずつの項目になる")
        self.assertTrue(by[("volume", ANON["3"])]["anonymous"])
        db = by[("volume", "app_db-data")]
        self.assertEqual((db["project"], db["links"], db["bytes"], db["created_at"], db["anonymous"]),
                         ("app", 0, 681_600_000, "2026-03-15T09:55:37Z", False))
        self.assertIsNone(by[("volume", "cache-data")]["project"], "ラベルが null のボリュームは、プロジェクトなし")
        self.assertEqual(by[("image", IMAGE["app"])]["tags"], ["example/app:1.0", "example/app:latest"])
        self.assertEqual(by[("image", IMAGE["old"])]["tags"], [])
        self.assertIsNone(by[("image", IMAGE["tool"])]["bytes"], "UniqueSize が負の image の量は不明 (計画の R29)")
        self.assertEqual(by[("image", IMAGE["postgres"])]["bytes"], 692_100_000, "image の量は UniqueSize")
        self.assertEqual(by[("container", "app-db-1")]["id"], CONTAINER["db"])
        self.assertEqual(by[("container", "app-db-1")]["project"], "app")
        self.assertEqual(by[("container", "web-1")]["state"], "running")
        self.assertEqual(by[("build-cache", "build-cache")]["bytes"], 2_000_000_000, "使われていないキャッシュだけの合計")
        self.assertEqual(len(items), 15)

    def test_labels_with_commas(self):
        """ラベルのほかの値にコンマがあっても、匿名ボリュームのラベルと Compose のプロジェクト名を正しく読む (計画の KTD11)。"""
        _, items = self.survey()
        by = self.items_by(items)
        self.assertEqual(by[("volume", "web_uploads")]["project"], "web")
        self.assertIn(ANON["4"], [m["name"] for m in by[("anonymous-volumes", "anonymous-volumes")]["members"]])
        self.assertEqual(by[("container", "web-1")]["project"], "web")

    def test_kept_volumes_are_not_in_group(self):
        """記録で「残す」の匿名ボリュームは、まとまりに入れず、1 つずつの項目にする (計画の R28)。"""
        _, items = self.survey(all_records=[keep_record("docker-volume", ANON["1"])])
        by = self.items_by(items)
        self.assertEqual(sorted(m["name"] for m in by[("anonymous-volumes", "anonymous-volumes")]["members"]),
                         sorted([ANON["2"], ANON["4"]]))
        self.assertEqual(by[("volume", ANON["1"])]["links"], 0)

    def test_all_anonymous_kept(self):
        records_ = [keep_record("docker-volume", ANON[key]) for key in ("1", "2", "4")]
        _, items = self.survey(all_records=records_)
        self.assertNotIn("anonymous-volumes", [item["kind"] for item in items], "中身の無いまとまりは作らない")

    def test_commands_run(self):
        self.survey()
        names = [v["Name"] for v in self.docker.state()["df"]["Volumes"]]
        calls = self.docker.calls()
        self.assertEqual(calls[:4], [["version", "--format", "json"], ["info", "--format", "{{.ID}}"],
                                     ["system", "df", "-v", "--format", "json"],
                                     ["image", "ls", "--no-trunc", "--format", "json"]])
        self.assertIn(["volume", "inspect", *names], calls)
        self.assertNotIn("ps", [call[0] for call in calls], "docker ps -a は使わない (計画の KTD11)")


class UnavailableTest(SurveyCase):

    def test_not_running(self):
        """Docker Desktop が起動していないときは Unavailable (計画の R32)。"""
        self.docker.update(lambda state: state.update(version=None))
        with self.assertRaises(docker.Unavailable) as caught:
            self.survey()
        self.assertIn("Docker Desktop が起動していない", str(caught.exception))

    def test_no_docker_command(self):
        os.environ["PATH"] = self.make_dir("empty-bin")
        with self.assertRaises(docker.Unavailable) as caught:
            self.survey()
        self.assertIn("docker のコマンドを起動できない", str(caught.exception))

    def test_not_docker_desktop(self):
        """Server.Platform.Name が Docker Desktop で始まらないときは Unavailable (計画の R32)。"""
        def change(state):
            state["version"]["Server"]["Platform"]["Name"] = "Docker Engine - Community"
            state["version"]["Client"]["Context"] = "colima"
        self.docker.update(change)
        with self.assertRaises(docker.Unavailable) as caught:
            self.survey()
        self.assertIn("Docker Desktop ではない Docker Engine", str(caught.exception))
        self.assertIn("colima", str(caught.exception))


class FailedTest(SurveyCase):

    def test_timeout(self):
        """docker system df -v が時間の上限を超えたときは Failed (計画の R4・R32)。"""
        self.docker.update(lambda state: state.update(hang=["system df"]))
        with self.assertRaises(docker.Failed) as caught:
            self.survey(timeout=2)
        self.assertIn("時間の上限 (2 秒)", str(caught.exception))

    def test_command_fails(self):
        self.docker.update(lambda state: state.update(fail={"image ls": 1}))
        with self.assertRaises(docker.Failed) as caught:
            self.survey()
        self.assertIn("docker image ls が終了コード 1 で失敗した", str(caught.exception))

    def test_unreadable_size(self):
        """image の UniqueSize のほかに、読めない量か負の量があれば Failed (計画の KTD11)。"""
        for value in ("N/A", "-1B"):
            with self.subTest(value=value):
                self.docker.update(lambda state: state["df"]["Volumes"][0].update(Size=value))
                with self.assertRaises(docker.Failed):
                    self.survey()


class JudgeTest(SurveyCase):

    def judged(self, all_records=(), survey_records=()):
        section, items = self.survey(all_records=survey_records)
        by = self.items_by(items)
        return section, {key: docker.judge_item(item, section, list(all_records)) for key, item in by.items()}, by

    def test_judgments(self):
        """計画の R28〜R31 の判定。"""
        section, results, _ = self.judged()
        expected = {("anonymous-volumes", "anonymous-volumes"): "deletable", ("volume", ANON["3"]): "keep",
                    ("volume", "app_db-data"): "review", ("volume", "app_cache"): "keep",
                    ("volume", "cache-data"): "review", ("volume", "web_uploads"): "review",
                    ("image", IMAGE["postgres"]): "deletable", ("image", IMAGE["app"]): "deletable",
                    ("image", IMAGE["old"]): "keep", ("image", IMAGE["tool"]): "deletable",
                    ("image", IMAGE["web"]): "keep", ("container", "app-db-1"): "review",
                    ("container", "web-1"): "keep", ("container", "scratch"): "review",
                    ("build-cache", "build-cache"): "deletable"}
        self.assertEqual({key: result["judgment"] for key, result in results.items()}, expected)
        self.assertEqual(results[("image", IMAGE["app"])]["command"],
                         {"type": "docker-image", "refs": ["example/app:1.0", "example/app:latest"]})
        self.assertEqual(results[("image", IMAGE["postgres"])]["command"], {"type": "docker-image", "refs": ["postgres:16"]})
        self.assertEqual(results[("container", "scratch")]["command"],
                         {"type": "docker-container", "id": CONTAINER["scratch"]})
        self.assertEqual(results[("build-cache", "build-cache")]["command"],
                         {"type": "docker-build-cache", "builder": "desktop-linux"})
        self.assertIn("コンテナ 1 個 (停止しているものを含む) が使っている", results[("image", IMAGE["old"])]["reason"])
        self.assertIsNone(results[("image", IMAGE["old"])]["command"])

    def test_keep_records(self):
        """記録で「残す」としたリポジトリの image・ボリューム・Compose のプロジェクトのボリュームとコンテナは「残す」
        (計画の R18・R29・R31)。"""
        records_ = [keep_record("docker-image-repository", "example/app"), keep_record("docker-volume", "cache-data"),
                    keep_record("docker-compose-project", "app", reason="開発用のデータベース")]
        _, results, _ = self.judged(records_)
        for key in (("image", IMAGE["app"]), ("volume", "cache-data"), ("volume", "app_db-data"),
                    ("container", "app-db-1")):
            with self.subTest(key=key):
                self.assertEqual(results[key]["judgment"], "keep")
                self.assertEqual(results[key]["source"], "record")
        self.assertEqual(results[("volume", "app_db-data")]["reason"], "開発用のデータベース")
        self.assertEqual(results[("volume", "cache-data")]["reason"],
                         "利用者が 2026-11-30 に cache-data を「残す」と記録した")
        self.assertEqual(results[("image", IMAGE["postgres"])]["judgment"], "deletable")

    def test_group_kept_after_list(self):
        """一覧を作った後に、まとまりのボリュームを「残す」と記録すると、まとまり全体が「残す」になる (計画の R28)。"""
        _, results, _ = self.judged([keep_record("docker-volume", ANON["2"])])
        group = results[("anonymous-volumes", "anonymous-volumes")]
        self.assertEqual(group["judgment"], "keep")
        self.assertIn("一覧を作った後に、まとまりの匿名ボリューム 1 個を「残す」と記録した", group["reason"])
        self.assertIn("Docker の一覧を作り直す", group["reason"])

    def test_display(self):
        section, items = self.survey()
        by = self.items_by(items)
        cases = {("anonymous-volumes", "anonymous-volumes"): "匿名ボリュームのまとまり 3 個",
                 ("volume", ANON["3"]): f"匿名ボリューム {ANON['3'][:12]}",
                 ("volume", "app_db-data"): "ボリューム app_db-data",
                 ("image", IMAGE["app"]): "image example/app:1.0 ほか 1 個",
                 ("image", IMAGE["old"]): f"image {IMAGE['old'][7:19]}",
                 ("container", "app-db-1"): f"コンテナ app-db-1 ({CONTAINER['db'][:12]})",
                 ("build-cache", "build-cache"): "ビルドキャッシュ builder desktop-linux"}
        for key, text in cases.items():
            with self.subTest(key=key):
                self.assertEqual(docker.display(by[key], section), text)
        self.assertEqual(docker.project_text(by[("volume", "cache-data")]), "(プロジェクトなし)")
        self.assertEqual(docker.project_text(by[("image", IMAGE["app"])]), "")


if __name__ == "__main__":
    unittest.main()
