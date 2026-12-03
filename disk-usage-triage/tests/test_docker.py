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
from unittest import mock

from fakedocker_case import ENGINE_ID, FakeDockerMixin
from test_lists import ListsCase, table_rows, user_record
from test_script import ScriptCase
from triage_case import TriageCase

from disk_usage_triage import commands, docker, lists, script  # noqa: E402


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


class DockerListCase(FakeDockerMixin, ListsCase):
    """調べるディレクトリ ~/Library/Containers の最初の一覧 (A1 が com.docker.docker) を作り、A1 を指定して Docker の一覧
    (英字 B) を作る。Docker の一覧の項目の並びは、Docker の中の量の多い順 (量が不明の image は最後)。"""

    def setUp(self):
        super().setUp()
        self.containers = self.make_dir("user-home", "Library", "Containers")
        self.make_dir("user-home", "Library", "Containers", "com.docker.docker")
        self.write_config(["~/Library/Containers"])
        self.du_responses([self.du(self.containers, [("com.docker.docker", 100)])])

    def first(self):
        run = self.start()
        self.scan_ok(run)
        return run

    def docker_list(self, run=None):
        """Docker の一覧を作る。返り値は (ID, scan の出力)。"""
        run = run or self.first()
        return run, self.scan_ok(run, "--item", "A1")

    def number_of(self, payload):
        """出力の項目の、項目を示す文字列から番号への辞書。"""
        return {item["display"]: item["number"] for item in payload["items"]}

    def select_ok(self, run, *args):
        code, payload, stderr = self.cli("select", "add", "--run", run, *args)
        self.assertEqual(code, 0, stderr)
        return payload


GROUP = "匿名ボリュームのまとまり 3 個"
APP_IMAGE = "image example/app:1.0 ほか 1 個"
DB_VOLUME = "ボリューム app_db-data"
BUILD = "ビルドキャッシュ builder desktop-linux"
USED_ANON = f"匿名ボリューム {ANON['3'][:12]}"


class DockerListTest(DockerListCase):

    def test_list(self):
        """Docker の一覧が、Docker の中の量の多い順に、表と注記と一緒に出る (計画の R10・R28〜R30)。"""
        run, payload = self.docker_list()
        self.assertEqual(payload["dedicated_list"], "docker")
        self.assertEqual(payload["letter"], "B")
        self.assertIsNone(payload["docker_unavailable"])
        self.assertTrue(payload["table"].startswith(lists.DOCKER_TABLE_HEADER))
        displays = [item["display"] for item in payload["items"]]
        self.assertEqual(displays[:4], [APP_IMAGE, "ボリューム web_uploads", BUILD, GROUP])
        self.assertEqual(displays[-1], "image example/tool:2.0", "量が不明の image は最後")
        rows = {row[0]: row for row in table_rows(payload["table"])}
        number = self.number_of(payload)
        self.assertEqual(rows[number[DB_VOLUME]][3:6], ["app", "681.6 MB", "確認が要る"])
        self.assertEqual(rows[number["image example/tool:2.0"]][4], "不明")
        self.assertEqual(rows[number[GROUP]][1:3], ["匿名ボリュームのまとまり", "3 個"])
        group = next(item for item in payload["items"] if item["display"] == GROUP)
        self.assertEqual(group["docker"]["count"], 3)
        self.assertNotIn("members", group["docker"], "まとまりの中の名前は出力しない")
        self.assertEqual(group["command_text"], "docker volume rm <名前 3 個>")
        notes = "\n".join(payload["notes"])
        self.assertIn(lists.DOCKER_NOTE, notes)
        self.assertIn(f"image の {number['image example/tool:2.0']} は、量が不明", notes)
        self.assertIn("Compose のプロジェクトごとの、使われていない名前付きのボリュームと停止しているコンテナ: `web` "
                      "(1 項目・2.1 GB)・`app` (2 項目・682.8 MB)・(プロジェクトなし) (2 項目・0.0 MB)。", notes)
        self.assertIn("--all を付けずに消す", notes)
        self.assertIn("「消してよい」の項目 (5 項目・合計 6.2 GB。うち 1 項目は量が不明で、合計に入れていない)", notes)
        with open(self.list_file(run, "B"), encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["source"]["kind"], "docker")
        self.assertEqual(data["dirs"], [])
        self.assertEqual(data["docker"]["engine_id"], ENGINE_ID)
        shown = self.cli("list", "show", "--run", run, "B")[1]
        self.assertEqual(shown["table"], payload["table"])

    def test_not_running(self):
        """Docker Desktop が起動していないときは、一覧を作らずに理由を返し、終了コードは 0 (計画の R32)。"""
        self.docker.update(lambda state: state.update(version=None))
        run, payload = self.docker_list()
        self.assertIsNone(payload["letter"])
        self.assertIn("Docker Desktop が起動していない", payload["docker_unavailable"])
        self.assertFalse(os.path.exists(self.list_file(run, "B")))

    def test_not_docker_desktop(self):
        self.docker.update(lambda state: state["version"]["Server"]["Platform"].update(Name="Docker Engine - Community"))
        _, payload = self.docker_list()
        self.assertIsNone(payload["letter"])
        self.assertIn("Docker Desktop ではない Docker Engine", payload["docker_unavailable"])

    def test_timeout(self):
        """docker system df -v が時間の上限を超えたときは、一覧を作らずに終了コード 3 で理由を返す (計画の R32)。"""
        self.write_config(["~/Library/Containers"], timeout=2)
        self.docker.update(lambda state: state.update(hang=["system df"]))
        run = self.first()
        payload = self.assert_unsatisfied(self.cli("scan", "--run", run, "--item", "A1"), "時間の上限 (2 秒)")
        self.assertIsNone(payload["letter"])
        self.assertFalse(os.path.exists(self.list_file(run, "B")))

    def test_no_lower_level(self):
        run, payload = self.docker_list()
        self.assert_unsatisfied(self.cli("scan", "--run", run, "--item", "B1"), "Docker の一覧の項目で、下の階層は無い")

    def test_group_kept_after_list(self):
        """一覧を作った後に、まとまりのボリュームを「残す」と記録すると、まとまり全体が「残す」になる (計画の R28)。"""
        run, payload = self.docker_list()
        self.write_records(keep_record("docker-volume", ANON["2"]))
        shown = self.cli("list", "show", "--run", run, "B")[1]
        group = next(item for item in shown["items"] if item["display"] == GROUP)
        self.assertEqual(group["judgment"], "keep")
        self.assertIn("Docker の一覧を作り直す", group["reason"])
        _, again = self.docker_list(run)
        self.assertIn("匿名ボリュームのまとまり 2 個", [item["display"] for item in again["items"]])


class DockerSelectTest(DockerListCase):

    def test_select_and_summary(self):
        """Docker の項目を選ぶと、Docker の項目の数と Docker の中の量が分けて示される (計画の R10)。"""
        run, listed = self.docker_list()
        number = self.number_of(listed)
        payload = self.select_ok(run, number[GROUP], number[DB_VOLUME], number["image example/tool:2.0"],
                                 number[USED_ANON])
        self.assertEqual([item["display"] for item in payload["added"]], [GROUP, DB_VOLUME, "image example/tool:2.0"])
        self.assertEqual(payload["rejected"][0]["number"], number[USED_ANON])
        self.assertIn("判定が「残す」", payload["rejected"][0]["reasons"][0])
        self.assertEqual(payload["selection"], {"count": 0, "bytes": 0, "size": "0.0 MB"})
        docker_selection = payload["docker_selection"]
        self.assertEqual((docker_selection["count"], docker_selection["bytes"], docker_selection["unknown_count"]),
                         (3, 1_400_500_000 + 681_600_000, 1))
        self.assertEqual(docker_selection["note"], lists.DOCKER_NOTE)
        shown = self.cli("select", "show", "--run", run)[1]
        self.assertEqual(len(shown["items"]), 3)
        self.assertIn("不明", shown["table"])
        removed = self.cli("select", "remove", "--run", run, number[DB_VOLUME])[1]
        self.assertEqual(removed["removed"][0]["display"], DB_VOLUME)
        self.assertEqual(removed["docker_selection"]["count"], 2)

    def test_all_deletable(self):
        run, listed = self.docker_list()
        payload = self.select_ok(run, "--all-deletable", "B")
        self.assertEqual(sorted(item["display"] for item in payload["added"]),
                         sorted([APP_IMAGE, BUILD, GROUP, "image postgres:16", "image example/tool:2.0"]))

    def test_two_docker_lists(self):
        """2 つの Docker の一覧の項目は、両方を選べない (計画の R10)。"""
        run, listed = self.docker_list()
        self.select_ok(run, self.number_of(listed)[GROUP])
        _, again = self.docker_list(run)
        self.assertEqual(again["letter"], "C")
        payload = self.select_ok(run, self.number_of(again)[DB_VOLUME])
        self.assertEqual(payload["added"], [])
        self.assertIn("ほかの Docker の一覧 B の項目", payload["rejected"][0]["reasons"][0])
        same = self.select_ok(run, self.number_of(listed)[DB_VOLUME])
        self.assertEqual([item["display"] for item in same["added"]], [DB_VOLUME], "同じ一覧の項目は選べる")

    def test_with_directories(self):
        """ディレクトリの項目と一緒に選ぶと、数と合計にはディレクトリの項目だけが入る (計画の R10)。"""
        os.makedirs(os.path.join(self.containers, "com.example.app"))
        self.du_responses([self.du(self.containers, [("com.docker.docker", 100), ("com.example.app", 50)])])
        self.write_records(user_record(os.path.join(self.containers, "com.example.app"), "deletable"))
        run, listed = self.docker_list()
        payload = self.select_ok(run, "A2", self.number_of(listed)[GROUP])
        self.assertEqual(payload["selection"]["count"], 1)
        self.assertEqual(payload["selection"]["bytes"], 50 * 1024)
        self.assertEqual(payload["docker_selection"]["count"], 1)


class DockerRecordTest(DockerListCase):

    def add_keep(self, run, number):
        return self.cli("records", "add", "--run", run, "--item", number, "--input-file",
                        self.write_input({"judgment": "keep"}))

    def test_records_add_item(self):
        """ボリュームの項目はボリュームの名前、リポジトリが 1 つの image はそのリポジトリとして記録する (計画の KTD3)。"""
        run, listed = self.docker_list()
        number = self.number_of(listed)
        code, payload, stderr = self.add_keep(run, number[DB_VOLUME])
        self.assertEqual(code, 0, stderr)
        self.assertEqual(payload["record"]["target"], {"kind": "docker-volume", "name": "app_db-data"})
        code, payload, stderr = self.add_keep(run, number[APP_IMAGE])
        self.assertEqual(code, 0, stderr)
        self.assertEqual(payload["record"]["target"], {"kind": "docker-image-repository", "name": "example/app"})
        shown = self.cli("list", "show", "--run", run, "B")[1]
        judged = {item["display"]: item["judgment"] for item in shown["items"]}
        self.assertEqual((judged[DB_VOLUME], judged[APP_IMAGE]), ("keep", "keep"))

    def test_records_add_item_rejected(self):
        run, listed = self.docker_list()
        number = self.number_of(listed)
        for display, fragment in ((GROUP, "匿名ボリュームのまとまりで"), (BUILD, "ビルドキャッシュで"),
                                  (f"コンテナ app-db-1 ({CONTAINER['db'][:12]})", "コンテナで"),
                                  (f"image {IMAGE['old'][7:19]}", "タグの無い image")):
            with self.subTest(display=display):
                self.assert_unsatisfied(self.add_keep(run, number[display]), fragment)

    def test_two_repositories(self):
        def change(state):
            line = dict(state["images"][1])
            line.update(Repository="registry.example.com/app", Tag="1.0")
            state["images"].append(line)
        self.docker.update(change)
        run, listed = self.docker_list()
        number = next(item["number"] for item in listed["items"] if item["docker"].get("id") == IMAGE["app"])
        self.assert_unsatisfied(self.add_keep(run, number), "リポジトリが 2 つある image", "入力のファイルの target")

    def test_judge_set_rejected(self):
        """judge set は、Docker の項目に Claude の判定を記録しない。"""
        run, listed = self.docker_list()
        path = self.write_input({"judgment": "review", "reason": "x", "impact": "y", "basis": ["z"],
                                 "command": {"type": "rm"}})
        self.assert_unsatisfied(self.cli("judge", "set", "--run", run, self.number_of(listed)[DB_VOLUME],
                                         "--input-file", path), "Docker の一覧の項目")


SCRATCH = f"コンテナ scratch ({CONTAINER['scratch'][:12]})"


class DockerScriptCase(DockerListCase, ScriptCase):
    """Docker の項目を削除のシェルスクリプトに入れる (計画の R28〜R31・R39・R43)。調べるディレクトリは ~/Library/Containers で、
    最初の一覧は A1 が com.docker.docker (Docker の一覧 B を作る項目)・A2 が com.example.app (利用者の「消してよい」の記録)。"""

    RAW_KIB = 3_000_000

    def setUp(self):
        super().setUp()
        os.symlink(os.path.join(self.docker.bin, "docker"), os.path.join(self.bin, "docker"))
        self.app = os.path.join(self.containers, "com.example.app")
        os.makedirs(self.app)
        with open(os.path.join(self.app, "data.bin"), "wb") as f:
            f.write(b"x" * 100)
        self.raw = docker.raw_path(self.user_home)
        os.makedirs(os.path.dirname(self.raw))
        with open(self.raw, "wb") as f:
            f.write(b"raw")
        self.write_records(user_record(self.app, "deletable"))

    def du_raw(self, kib):
        return {"args": ["-k", self.raw], "stdout": f"{kib}\t{self.raw}\n"}

    def prepare_docker(self, *displays, directory=False):
        """最初の一覧と Docker の一覧 B を作り、displays の Docker の項目 (と、directory が真なら A2) を選ぶ。返り値は
        (トリアージの ID, 番号の辞書)。"""
        self.du_responses([self.du(self.containers, [("com.docker.docker", 100), ("com.example.app", 50)]),
                           self.du_raw(self.RAW_KIB)])
        run, listed = self.docker_list()
        number = self.number_of(listed)
        self.select(run, *(["A2"] if directory else []), *(number[display] for display in displays))
        return run, number

    def script_env(self, **extra):
        return super().script_env(**self.docker.env(), **extra)

    def docker_lines(self, run):
        """削除のシェルスクリプトの、docker のコマンドの行。"""
        return [line.strip() for line in self.script_text(run).splitlines() if line.strip().startswith("docker ")]


class DockerScriptTest(DockerScriptCase):

    def test_order_and_commands(self):
        """Docker の項目は、ほかの種類の後に、コンテナ → ボリューム → image → ビルドキャッシュの順に並び、container rm・
        volume rm・image rm に -f・--force が付かない (計画の R28〜R31・R39・R43)。"""
        run, number = self.prepare_docker(GROUP, DB_VOLUME, APP_IMAGE, SCRATCH, BUILD, directory=True)
        payload = self.create(run)
        self.assertEqual([(item["display"], item["kind"]) for item in payload["items"]],
                         [("~/Library/Containers/com.example.app", "rm"), (SCRATCH, "docker-container"),
                          (GROUP, "docker-volume"), (DB_VOLUME, "docker-volume"), (APP_IMAGE, "docker-image"),
                          (BUILD, "docker-build-cache")])
        texts = {item["display"]: item["command_text"] for item in payload["items"]}
        self.assertEqual(texts[GROUP], "docker volume rm <名前 3 個>")
        self.assertEqual(texts[DB_VOLUME], "docker volume rm app_db-data")
        self.assertEqual(texts[APP_IMAGE], "docker image rm example/app:1.0 example/app:latest")
        self.assertIn("  image_rm_existing example/app:1.0 example/app:latest", self.script_text(run),
                      "image は、今もあるタグだけを消す関数で消す (計画の R39)")
        self.assertEqual(texts[SCRATCH], f"docker container rm {CONTAINER['scratch']}")
        self.assertEqual(texts[BUILD], "docker buildx prune -f --builder desktop-linux")
        for line in self.docker_lines(run):
            if line.startswith(("docker container rm", "docker volume rm", "docker image rm")):
                self.assertNotIn(" -f", line)
                self.assertNotIn("--force", line)
        self.assertEqual(payload["summary"], {"count": 1, "bytes": 50 * 1024, "size": lists.format_size(50 * 1024)})
        self.assertEqual(payload["docker_summary"]["count"], 5)
        self.assertEqual(payload["docker_raw"]["bytes"], self.RAW_KIB * 1024)
        self.assertNotIn(number[DB_VOLUME], [item["number"] for item in payload["recorded"]],
                         "Docker の項目は「消してよい」と記録しない (計画の R21)")
        text = self.script_text(run)
        self.assertIn(f"DOCKER_ENGINE_ID={ENGINE_ID}", text)
        self.assertIn(f"docker_volumes_{number[GROUP]}() {{", text)
        self.assertIn("# --- 5. docker buildx prune ---", text)
        with open(self.run_file(run, script.BEFORE), encoding="utf-8") as f:
            before = json.load(f)
        self.assertEqual(script.before_errors(before), [])
        self.assertEqual(before["docker_raw"], {"path": self.raw, "bytes": self.RAW_KIB * 1024, "error": None})
        self.assertEqual([item.get("label") for item in before["items"]][1:3], [SCRATCH, GROUP])

    def test_docker_items_removed_in_lock(self):
        """作るときの確認の後に、Docker の項目が「残す」になってロックの中で除かれると、before.json に docker_raw を書かない
        (計画の KTD11・KTD13)。"""
        run, number = self.prepare_docker(DB_VOLUME, directory=True)
        real = script.lists.load_context
        calls = []

        def load_context():
            calls.append(1)
            if len(calls) == 2:  # ロックの中で読み込み直すとき。ほかのプロセスが、その間に「残す」と記録したことにする
                self.write_records(user_record(self.app, "deletable"), keep_record("docker-volume", "app_db-data"))
            return real()
        with mock.patch.object(script.lists, "load_context", side_effect=load_context):
            payload = script.create(run)
        self.assertEqual(payload["status"], "ok", payload["errors"])
        self.assertEqual([item["kind"] for item in payload["items"]], ["rm"])
        self.assertEqual(payload["excluded"][0]["number"], number[DB_VOLUME])
        self.assertIsNone(payload["docker_raw"])
        with open(self.run_file(run, script.BEFORE), encoding="utf-8") as f:
            before = json.load(f)
        self.assertNotIn("docker_raw", before)
        self.assertEqual(script.before_errors(before), [])

    def test_run_and_compare(self):
        """利用者が実行すると Docker の項目が消え、比較では Docker の項目を測らず、Docker.raw の du の前後を示す
        (計画の R46・KTD13)。"""
        run, number = self.prepare_docker(GROUP, DB_VOLUME, APP_IMAGE, SCRATCH, BUILD, directory=True)
        self.create(run)
        code, output = self.run_terminal(run, "6")
        self.assertEqual(code, 0, output)
        state = self.docker.state()
        names = [v["Name"] for v in state["df"]["Volumes"]]
        for name in (ANON["1"], ANON["2"], ANON["4"], "app_db-data"):
            self.assertNotIn(name, names)
        self.assertIn(ANON["3"], names)
        self.assertNotIn(IMAGE["app"], [i["ID"] for i in state["df"]["Images"]])
        self.assertNotIn(CONTAINER["scratch"], [c["ID"] for c in state["df"]["Containers"]])
        self.assertEqual([entry["InUse"] for entry in state["df"]["BuildCache"]], ["true"])
        rows = {row[1]: row[2] for row in self.results(run) if row[0] == "item"}
        self.assertEqual(set(rows.values()), {"ok"})
        self.du_responses([self.du_raw(self.RAW_KIB - 1_000_000)])
        code, compared, stderr = self.cli("compare", "--run", run)
        self.assertEqual(code, 0, stderr)
        table = {row[1]: row for row in table_rows(compared["table"])}
        self.assertEqual(table[number[GROUP]][4:], ["測らない (Docker の項目)", "成功"])
        self.assertEqual(table[number[GROUP]][2], GROUP)
        self.assertEqual(compared["summary"]["deleted"], 50 * 1024, "Docker の項目は消した量に入れない")
        self.assertFalse(compared["summary"]["low_gain"])
        self.assertEqual(compared["summary"]["docker_raw"]["change"], -1_000_000 * 1024)
        notes = "\n".join(compared["notes"])
        self.assertIn("Docker.raw の du: 作成の時 3.1 GB、比較の時 2.0 GB (1.0 GB 減った)", notes)
        self.assertIn("成功した Docker の項目", notes)
        self.assertIsInstance(compared["summary"]["disk_free"]["now"], int, "成功した Docker の項目があれば、比較の時の空きを測る")
        self.assertRegex(notes, r"比較の時のディスクの空き: [0-9.]+ [GM]B \(実行の前から [0-9.]+ [GM]B (増えた|減った)\)")
        self.assertIn("Docker.raw はその後も小さくなる", notes)

    def test_batches(self):
        """匿名ボリュームのまとまりは 100 個ずつの行になり、1 行が失敗しても残りの行を実行し、項目は失敗になる。もう一度実行すると、
        今もある名前だけを消して成功する (計画の R39・R43・KTD11)。"""
        extra = [hx(f"extra-{i}") for i in range(250)]

        def add(state):
            for name in extra:
                state["df"]["Volumes"].append({**state["df"]["Volumes"][0], "Name": name, "Size": "1MB"})
                state["volumes"].append({**state["volumes"][0], "Name": name})
        self.docker.update(add)
        group = "匿名ボリュームのまとまり 253 個"
        run, number = self.prepare_docker(group)
        payload = self.create(run)
        self.assertEqual(payload["items"][0]["command_text"], "docker volume rm <名前 253 個を 100 個ずつ 3 回>")
        text = self.script_text(run)
        function = text[text.index(f"docker_volumes_{number[group]}() {{"):]
        function = function[:function.index("\n}")]
        self.assertEqual([len(line.split()) - 1 for line in function.splitlines() if line.startswith('  "$@" ')],
                         [100, 100, 53])
        dry = self.dry_run(run)
        self.assertIn("docker volume rm <名前 253 個を 100 個ずつ 3 回>", dry.stdout)
        used = extra[150 - 3]  # まとまりの 151 番目 (2 行目) の名前

        def use(links):
            def change(state):
                next(v for v in state["df"]["Volumes"] if v["Name"] == used)["Links"] = links
            return change
        self.docker.update(use("1"))  # 一覧を作った後に、コンテナが使い始めた
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 1, output)
        [item] = [row for row in self.results(run) if row[0] == "item"]
        self.assertEqual(item[2:4], ["failed", "1"])
        left = [v["Name"] for v in self.docker.state()["df"]["Volumes"]]
        self.assertEqual(set(extra) & set(left), {used}, "失敗した行の後の行も実行する")
        self.docker.update(use("0"))
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 0, output)
        last = [row for row in self.results(run) if row[0] == "item"][-1]
        self.assertEqual(last[2:4], ["ok", "0"], "もう一度実行すると、残っていた名前だけを消して成功する")
        self.assertNotIn(used, [v["Name"] for v in self.docker.state()["df"]["Volumes"]])

    def test_group_partly_gone(self):
        """匿名ボリュームのまとまりの一部の名前が、実行の前に無くなっていても、残りの名前を消して成功する (計画の R39)。"""
        run, number = self.prepare_docker(GROUP)
        self.create(run)
        self.docker.update(lambda state: state["df"].update(
            Volumes=[v for v in state["df"]["Volumes"] if v["Name"] != ANON["1"]]))
        dry = self.dry_run(run)
        self.assertIn(f"実行する    {number[GROUP]}", dry.stdout)
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 0, output)
        [item] = [row for row in self.results(run) if row[0] == "item"]
        self.assertEqual(item[2:4], ["ok", "0"])
        left = [v["Name"] for v in self.docker.state()["df"]["Volumes"]]
        self.assertFalse({ANON["2"], ANON["4"]} & set(left))

    def test_group_all_gone(self):
        """匿名ボリュームのまとまりのどの名前も無ければ、「無い」として実行しない (計画の R39)。"""
        run, number = self.prepare_docker(GROUP)
        self.create(run)
        gone = {ANON["1"], ANON["2"], ANON["4"]}
        self.docker.update(lambda state: state["df"].update(
            Volumes=[v for v in state["df"]["Volumes"] if v["Name"] not in gone]))
        dry = self.dry_run(run)
        self.assertIn(f"{number[GROUP]}  {GROUP}", dry.stdout)
        self.assertIn("(無い (Docker の一覧を作った後に消えた))", dry.stdout)
        self.assertNotIn(f"実行する    {number[GROUP]}", dry.stdout)

    def test_image_rerun_after_partial(self):
        """タグが 2 つの image で、最後のタグの削除を Docker が拒否すると、項目は失敗になる。もう一度実行するときは、外れたタグを
        前の実行が外したものとして扱い、残っているタグだけを消す (計画の R39)。"""
        run, number = self.prepare_docker(APP_IMAGE)
        self.create(run)

        def containers(count):
            def change(state):
                next(i for i in state["df"]["Images"] if i["ID"] == IMAGE["app"])["Containers"] = count
            return change
        self.docker.update(containers("1"))  # 一覧を作った後に、コンテナが使い始めた
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 1, output)
        tags = [f"{line['Repository']}:{line['Tag']}" for line in self.docker.state()["images"]
                if line["ID"] == IMAGE["app"]]
        self.assertEqual(tags, ["example/app:latest"], "1 つ目のタグだけが外れ、最後のタグは残る")
        self.docker.update(containers("0"))
        dry = self.dry_run(run)
        self.assertIn(f"実行する    {number[APP_IMAGE]}", dry.stdout)
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 0, output)
        last = [row for row in self.results(run) if row[0] == "item"][-1]
        self.assertEqual(last[2:4], ["ok", "0"])
        self.assertNotIn(IMAGE["app"], [i["ID"] for i in self.docker.state()["df"]["Images"]])

    def test_image_tag_gone_before_first_run(self):
        """通常の実行の前に外れたタグは、合わない理由になる (計画の R39)。"""
        run, number = self.prepare_docker(APP_IMAGE)
        self.create(run)
        self.docker.update(lambda state: state.update(
            images=[line for line in state["images"] if (line["Repository"], line["Tag"]) != ("example/app", "latest")]))
        dry = self.dry_run(run)
        self.assertIn("タグ example/app:latest が無い (Docker の一覧を作った後に外された)", dry.stdout)
        self.assertNotIn(f"実行する    {number[APP_IMAGE]}", dry.stdout)

    def test_recheck(self):
        """Docker Engine の ID・タグが指す image・ボリュームの作られた時刻・あること を、実行の直前に確認する (計画の R39)。"""
        run, number = self.prepare_docker(GROUP, DB_VOLUME, APP_IMAGE, SCRATCH)
        self.create(run)

        def change(state):
            next(line for line in state["images"] if line["Tag"] == "latest")["ID"] = IMAGE["postgres"]
            next(v for v in state["volumes"] if v["Name"] == "app_db-data")["CreatedAt"] = "2026-12-01T00:00:00Z"
            state["df"]["Containers"] = [c for c in state["df"]["Containers"] if c["ID"] != CONTAINER["scratch"]]
            state["containers"] = [c for c in state["containers"] if c["Id"] != CONTAINER["scratch"]]
        self.docker.update(change)
        dry = self.dry_run(run)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("タグ example/app:latest が、Docker の一覧を作った後に、別の image に付け替わった", dry.stdout)
        self.assertIn("同じ名前のボリュームが作り直された", dry.stdout)
        self.assertIn(f"{number[SCRATCH]}  {SCRATCH}  0.0 MB (Docker の中の量) (無い (Docker の一覧を作った後に消えた))",
                      dry.stdout)
        self.assertIn(f"実行する    {number[GROUP]}", dry.stdout)
        self.docker.update(lambda state: state.update(engine_id="00000000-0000-0000-0000-000000000000"))
        dry = self.dry_run(run)
        skipped = [line for line in dry.stdout.splitlines() if line.startswith("実行しない")]
        self.assertEqual(len(skipped), 4)
        self.assertTrue(all("Docker Engine が、Docker の一覧を作った時と違う" in line for line in skipped))
        self.docker.update(lambda state: state.update(version=None))
        result = self.run_detached(run)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Docker Engine に接続できなかった", result.stdout)
        self.assertIsNone(self.results(run), "何も消さずに終了する")

    def test_rerun_gone(self):
        """もう一度実行するときに無いものは、「前の実行の後に無くなった」として飛ばす (計画の R39)。"""
        run, number = self.prepare_docker(DB_VOLUME, SCRATCH)
        self.create(run)
        self.docker.update(lambda state: state.update(fail={"container rm": 1}))
        code, output = self.run_terminal(run, "2")
        self.assertEqual(code, 1, output)

        def remove(state):
            state["fail"] = {}
            state["df"]["Containers"] = [c for c in state["df"]["Containers"] if c["ID"] != CONTAINER["scratch"]]
            state["containers"] = [c for c in state["containers"] if c["Id"] != CONTAINER["scratch"]]
        self.docker.update(remove)
        dry = self.dry_run(run)
        self.assertIn(f"{number[SCRATCH]}  {SCRATCH}  0.0 MB (Docker の中の量) (前の実行の後に無くなった)", dry.stdout)
        self.assertIn(f"{number[DB_VOLUME]}  {DB_VOLUME}  681.6 MB (Docker の中の量) (前の実行で消した)", dry.stdout)


if __name__ == "__main__":
    unittest.main()
