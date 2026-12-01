#!/usr/bin/env python3
"""削除のシェルスクリプト (ファイル `disk-usage-triage/scripts/disk_usage_triage/script.py`) のテスト (計画
docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の U7)。

偽の du (ファイル `disk-usage-triage/tests/fakebin/du`) で一覧を作って項目を選び、サブコマンド script create で削除の
シェルスクリプトを作る。作った削除のシェルスクリプトは、一時ディレクトリと偽のコマンド (ディレクトリ
`disk-usage-triage/tests/fakebin` の id・date・pgrep・tool) を使い、/bin/bash で実際に実行して検査する (計画の U7 の Approach の 2。
macOS では版 3.2 の bash で動くことも確認する)。通常の実行は、端末から項目の数を入力させるので、Python の標準ライブラリ pty で
疑似端末を用意する。環境変数 CLAUDECODE は消してから実行する (Claude Code の中でテストを実行すると付いているため)。

  python3 -m unittest discover -s disk-usage-triage/tests
"""

import json
import os
import pty
import re
import select
import shutil
import signal
import stat
import subprocess
import time
import unittest
from unittest import mock

from test_lists import ListsCase, user_record
from triage_case import HERE

from disk_usage_triage import compare, lists, records, script, store  # noqa: E402

FAKEBIN = os.path.join(HERE, "fakebin")
PLUGIN = os.path.realpath(os.path.join(HERE, ".."))
TOOLS = ("brew", "go", "npm", "pip", "pnpm", "uv", "xcrun")  # 偽のツールのコマンドの名前 (定数 commands.ALLOWED の実行ファイル)
PROMPT = "中止するときは".encode("utf-8")  # 端末からの入力を求める文の一部
SPECIAL = "it's a 日本語 dir"  # 空白・クォート・日本語を含む名前
UV_PRUNE = {"type": "tool", "args": ["uv", "cache", "prune", "--cache-dir", "{path}"]}


def claude_record(path, judgment="deletable", command=None, process_names=(), decided_on="2026-11-27"):
    """records.json の、Claude の記録。"""
    return {"target": {"kind": "directory", "path": path}, "judgment": judgment, "decided_by": "claude",
            "decided_on": decided_on, "reason": "テストのアプリのキャッシュ", "impact": "次に起動したときに作り直す",
            "basis": ["https://example.com/docs/cache"], "command": command or {"type": "rm"},
            "process_names": list(process_names)}


def run_in_terminal(argv, env, answer, *, interrupt_when=None, before_answer=None, while_running=None, timeout=60):
    """argv を、疑似端末を制御端末にした子プロセスで実行する。返り値は (終了コード, 端末に出た文字列)。

    端末からの入力を求める文が出たら answer と改行を入力する。interrupt_when は、入力した後に呼ぶ関数で、真を返したら Ctrl-C
    (端末が、前面のプロセスグループに INT を送る) を入力する。before_answer は、入力を求める文が出た後、answer を入力する前に
    1 回呼ぶ関数。while_running は、answer を入力した後、真を返すまで繰り返し呼ぶ関数。
    """
    pid, fd = pty.fork()
    if pid == 0:  # 子プロセス
        try:
            os.execve(argv[0], argv, env)
        finally:
            os._exit(127)
    output = b""
    answered = interrupted = running_done = False
    deadline = time.monotonic() + timeout
    try:
        while True:
            if time.monotonic() > deadline:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                raise AssertionError("削除のシェルスクリプトが時間の上限までに終了しなかった: "
                                     + output.decode("utf-8", errors="replace"))
            ready, _, _ = select.select([fd], [], [], 0.05)
            if ready:
                try:
                    output += os.read(fd, 65536)
                except OSError:  # Linux では、子プロセスが端末を閉じると EIO になる
                    pass
            if not answered and PROMPT in output:
                if before_answer is not None:
                    before_answer()
                os.write(fd, answer.encode("utf-8") + b"\n")
                answered = True
            if answered and while_running is not None and not running_done:
                running_done = bool(while_running())
            if answered and interrupt_when is not None and not interrupted and interrupt_when():
                os.write(fd, b"\x03")
                interrupted = True
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                break
        while select.select([fd], [], [], 0.05)[0]:
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
    finally:
        os.close(fd)
    return os.waitstatus_to_exitcode(status), output.decode("utf-8", errors="replace")


class ScriptCase(ListsCase):
    """調べるディレクトリ ~/Library/Caches の下に、次の 4 つの項目のディレクトリを作る。一覧 A の番号は使用量の順。

    A1 go-build (判定表のツールのコマンド go clean -cache)・A2 Homebrew (判定表の rm)・A3 com.example.app (Claude の記録の rm)・
    A4 SPECIAL (Claude の記録の rm)
    """

    ENTRIES = (("go-build", 4000), ("Homebrew", 3000), ("com.example.app", 2000), (SPECIAL, 1000))

    def setUp(self):
        super().setUp()
        self.bin = self.make_dir("fake-bin")
        for name in ("id", "date", "pgrep"):
            os.symlink(os.path.join(FAKEBIN, name), os.path.join(self.bin, name))
        for name in TOOLS:
            os.symlink(os.path.join(FAKEBIN, "tool"), os.path.join(self.bin, name))
        self.tool_log = os.path.join(self.root, "tool.log")
        self.pgrep_log = os.path.join(self.root, "pgrep.log")
        self.paths = {name: os.path.join(self.caches, name) for name, _ in self.ENTRIES}
        self.numbers = {name: f"A{index}" for index, (name, _) in enumerate(self.ENTRIES, start=1)}
        for path in self.paths.values():
            os.makedirs(path)
            with open(os.path.join(path, "data.bin"), "wb") as f:
                f.write(b"x" * 100)

    def default_records(self, **example_options):
        return [claude_record(self.paths["com.example.app"], **example_options), claude_record(self.paths[SPECIAL])]

    def prepare(self, *numbers, records=None, developer=()):
        """記録を書き、最初の一覧を作り、numbers の項目を選ぶ。返り値はトリアージの ID。"""
        self.write_records(*(self.default_records() if records is None else records))
        run, _ = self.first_list(list(self.ENTRIES), developer)
        if numbers:
            self.select(run, *numbers)
        return run

    def select(self, run, *numbers):
        code, payload, stderr = self.cli("select", "add", "--run", run, *numbers)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(payload["rejected"], [], "テストの準備で選ぶ項目は、どれも選べること")
        return payload

    def create(self, run, expected=0):
        code, payload, stderr = self.cli("script", "create", "--run", run)
        self.assertEqual(code, expected, f"{stderr}\n{json.dumps(payload, ensure_ascii=False, indent=1)}")
        return payload

    def run_file(self, run, name):
        return os.path.join(self.home, "runs", run, name)

    def script_text(self, run):
        with open(self.run_file(run, script.SCRIPT), encoding="utf-8", errors="surrogateescape") as f:
            return f.read()

    def created_at(self, run):
        return int(re.search(r"^CREATED_AT=([0-9]+)$", self.script_text(run), re.MULTILINE).group(1))

    def results(self, run):
        """results.tsv の行 (タブで区切った列の配列) の配列。無ければ None。"""
        path = self.run_file(run, script.RESULTS)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return [line.rstrip("\n").split("\t") for line in f]

    def tool_calls(self):
        """偽のツールのコマンドの呼び出しの配列。要素は {name, stdin, env, args}。"""
        if not os.path.exists(self.tool_log):
            return []
        calls = []
        with open(self.tool_log, encoding="utf-8") as f:
            for line in f:
                fields = line.rstrip("\n").split("\t")
                calls.append({"name": fields[1], "stdin": fields[2],
                              "env": dict(zip(("GOCACHE", "GOMODCACHE", "HOMEBREW_CACHE"), fields[3:6])),
                              "args": fields[6:]})
        return calls

    def script_env(self, **extra):
        """削除のシェルスクリプトを実行する環境変数。CLAUDECODE を消し、偽のコマンドのディレクトリを環境変数 PATH の先頭に足す。"""
        dropped = ("CLAUDECODE", "GOCACHE", "GOMODCACHE", "HOMEBREW_CACHE")
        env = {k: v for k, v in os.environ.items() if k not in dropped and not k.startswith("FAKE_")}
        env.update(PATH=f"{self.bin}:/usr/bin:/bin", HOME=self.user_home, FAKE_TOOL_LOG=self.tool_log,
                   FAKE_PGREP_LOG=self.pgrep_log)
        env.update(extra)
        return env

    def run_detached(self, run, *args, shell="/bin/bash", **extra):
        """制御端末の無いプロセス (新しいセッション) で実行する。返り値は subprocess.CompletedProcess。"""
        return subprocess.run([shell, self.run_file(run, script.SCRIPT), *args], env=self.script_env(**extra),
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, start_new_session=True,
                              timeout=60)

    def dry_run(self, run, **extra):
        return self.run_detached(run, "--dry-run", **extra)

    def run_terminal(self, run, answer, *, interrupt_when=None, before_answer=None, while_running=None, **extra):
        return run_in_terminal(["/bin/bash", self.run_file(run, script.SCRIPT)], self.script_env(**extra), answer,
                               interrupt_when=interrupt_when, before_answer=before_answer,
                               while_running=while_running)


class CreateTest(ScriptCase):
    """サブコマンド script create (計画の R10・R12・R16・R17・R20・R21・R43・KTD7・KTD13・KTD17)。"""

    def test_creates_script_in_order(self):
        """ツールのコマンド → rm の順に並べ、同じ種類は使用量の多い順にする (計画の R43)。"""
        run = self.prepare("A3", "A2", "A1")
        payload = self.create(run)
        self.assertEqual([item["number"] for item in payload["items"]], ["A1", "A2", "A3"])
        self.assertEqual([item["kind"] for item in payload["items"]], ["tool", "rm", "rm"])
        self.assertEqual([item["order"] for item in payload["items"]], [1, 2, 3])
        self.assertEqual(payload["summary"], {"count": 3, "bytes": (4000 + 3000 + 2000) * 1024,
                                              "size": "9.2 MB"})
        path = self.run_file(run, script.SCRIPT)
        self.assertEqual(payload["script"]["path"], path, "削除のシェルスクリプトの絶対パスを出力する (計画の KTD17)")
        self.assertEqual(payload["commands"], {"dry_run": f"/bin/bash {path} --dry-run", "run": f"/bin/bash {path}"})
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600, "実行の権限を付けない")
        text = self.script_text(run)
        self.assertTrue(text.startswith("#!/bin/bash\n"))
        self.assertLess(text.index("item A1 "), text.index("item A2 "))
        self.assertLess(text.index("item A2 "), text.index("item A3 "))
        self.assertTrue(payload["table"].startswith("| 順 | 番号 | パス | 使用量 | 判定 | 消し方 |"))
        self.assertEqual(payload["excluded"], [])

    def test_script_does_not_depend_on_plugin(self):
        """削除のシェルスクリプトに、プラグインのディレクトリのパスが含まれない (計画の R44)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        self.assertNotIn(PLUGIN, self.script_text(run))

    def test_command_text_is_the_command_in_script(self):
        """一覧と削除のシェルスクリプトで、消すコマンドを同じ形で示す (計画の KTD7)。"""
        run = self.prepare("A1", "A2")
        payload = self.create(run)
        go_build, homebrew = payload["items"]
        self.assertEqual(go_build["command_text"], f"/usr/bin/env GOCACHE={self.paths['go-build']} go clean -cache")
        self.assertEqual(homebrew["command_text"], f"/bin/rm -rf -- {self.paths['Homebrew']}")
        text = self.script_text(run)
        for item in payload["items"]:
            self.assertIn(item["command_text"], text)

    def test_claude_command_is_marked(self):
        """Claude が書いたコマンドの前に、そのことのコメントを書き、出力でコマンドと影響を示す (計画の R16・Risks)。"""
        records = self.default_records(command=UV_PRUNE)
        run = self.prepare("A3", "A2", records=records)
        payload = self.create(run)
        example = next(item for item in payload["items"] if item["number"] == "A3")
        self.assertEqual(example["kind"], "tool")
        self.assertTrue(example["claude_command"])
        self.assertFalse(next(item for item in payload["items"] if item["number"] == "A2")["claude_command"])
        self.assertEqual(payload["claude_commands"], [
            {"number": "A3", "display": "~/Library/Caches/com.example.app", "command_text": example["command_text"],
             "impact": "次に起動したときに作り直す", "reason": "テストのアプリのキャッシュ", "decided_on": "2026-11-27"}])
        text = self.script_text(run)
        before = text[:text.index("item A3 ")].rsplit("\n\n", 1)[1]
        self.assertIn("Claude が調べて書いたコマンド", before)

    def test_claude_command_failing_check_is_excluded(self):
        """記録の後に検査に合わなくなったコマンドは、削除のシェルスクリプトに入れずに理由を返す (計画の R20)。"""
        broken = {"type": "tool", "args": ["uv", "cache", "prune", "--cache-dir", "{path}", "--verbose"]}
        run = self.prepare("A3", "A2", records=self.default_records(command=broken))
        payload = self.create(run)
        self.assertEqual([item["number"] for item in payload["items"]], ["A2"])
        self.assertEqual([entry["number"] for entry in payload["excluded"]], ["A3"])
        self.assertIn("検査に合わない", payload["excluded"][0]["reasons"][0])
        self.assertNotIn("item A3 ", self.script_text(run))
        record = next(r for r in self.read_home("records.json")["records"]
                      if r["target"]["path"] == self.paths["com.example.app"])
        self.assertEqual(record["decided_by"], "claude", "入れなかった項目は記録しない")

    def test_keep_recorded_after_selection_is_excluded(self):
        """選んだ後に「残す」と記録した項目と、「残す」の項目を含むようになった親は入れない (計画の R12)。"""
        run = self.prepare("A3", "A2", "A1")
        code, payload, stderr = self.cli("records", "add", "--run", run, "--item", "A3", "--input-file",
                                         self.write_input({"judgment": "keep"}))
        self.assertEqual(code, 0, stderr)
        kept_child = self.make_dir("user-home", "Library", "Caches", "Homebrew", "keep-me")
        records = self.read_home("records.json")["records"] + [user_record(kept_child, "keep")]
        self.write_records(*records)
        payload = self.create(run)
        self.assertEqual([item["number"] for item in payload["items"]], ["A1"])
        reasons = {entry["number"]: " ".join(entry["reasons"]) for entry in payload["excluded"]}
        self.assertIn("残す", reasons["A3"])
        self.assertIn("keep-me", reasons["A2"])
        selected = self.read_home(os.path.join("runs", run, "selection.json"))["items"]
        self.assertEqual(len(selected), 3, "入れなかった項目を、選んだ項目から外さない")

    def test_nothing_to_include(self):
        run = self.prepare("A3")
        self.write_records(user_record(self.paths["com.example.app"], "keep"), claude_record(self.paths[SPECIAL]))
        before = self.read_home("records.json")
        code, payload, stderr = self.cli("script", "create", "--run", run)
        self.assertEqual(code, 3, stderr)
        self.assertIn("入れられる項目が無い", payload["errors"][0])
        self.assertEqual([entry["number"] for entry in payload["excluded"]], ["A3"])
        self.assertFalse(os.path.exists(self.run_file(run, script.SCRIPT)))
        self.assertFalse(os.path.exists(self.run_file(run, script.BEFORE)))
        self.assertEqual(self.read_home("records.json"), before)

    def test_empty_selection(self):
        run = self.prepare()
        code, payload, _ = self.cli("script", "create", "--run", run)
        self.assertEqual(code, 3)
        self.assertIn("選んだ項目が無い", payload["errors"][0])

    def test_corrupt_records(self):
        """壊れた records.json があると、削除のシェルスクリプトを作らない (計画の U7 の Test scenarios)。"""
        run = self.prepare("A2")
        self.write_home_text("records.json", "{")
        code, payload, _ = self.cli("script", "create", "--run", run)
        self.assertEqual(code, 3)
        self.assertIn("records.json", payload["errors"][0])
        self.assertFalse(os.path.exists(self.run_file(run, script.SCRIPT)))

    def test_missing_symlink_and_non_directory_are_excluded(self):
        """作るときに、パスが無いか、シンボリックリンクか、ディレクトリでなければ入れない (計画の KTD7)。"""
        run = self.prepare("A1", "A2", "A3", "A4")
        shutil.rmtree(self.paths["go-build"])
        moved = os.path.join(self.root, "moved")
        os.rename(self.paths["Homebrew"], moved)
        os.symlink(moved, self.paths["Homebrew"])
        shutil.rmtree(self.paths["com.example.app"])
        with open(self.paths["com.example.app"], "w", encoding="utf-8") as f:
            f.write("file")
        payload = self.create(run)
        self.assertEqual([item["number"] for item in payload["items"]], ["A4"])
        reasons = {entry["number"]: entry["reasons"][0] for entry in payload["excluded"]}
        self.assertIn("無い", reasons["A1"])
        self.assertIn("シンボリックリンク", reasons["A2"])
        self.assertIn("ディレクトリでない", reasons["A3"])

    def test_process_name_with_control_character_is_excluded(self):
        """プロセス名が制御文字を含む項目は入れない (計画の R17)。"""
        run = self.prepare("A3", "A2", records=self.default_records(process_names=["Ex\nample"]))
        payload = self.create(run)
        self.assertEqual([item["number"] for item in payload["items"]], ["A2"])
        self.assertIn("使えない文字", payload["excluded"][0]["reasons"][0])

    def test_process_name_with_regex_symbol_is_excluded(self):
        """プロセス名が、名前そのものに一致しない正規表現の記号を含む項目は入れない (計画の R17)。"""
        run = self.prepare("A3", "A2", records=self.default_records(process_names=["Example Helper (GPU)"]))
        payload = self.create(run)
        self.assertEqual([item["number"] for item in payload["items"]], ["A2"])
        self.assertIn("使えない文字", payload["excluded"][0]["reasons"][0])

    def test_process_name_starting_with_hyphen_is_excluded(self):
        """プロセス名が - で始まる項目は入れない。pgrep がオプションとして読むため (計画の R17)。"""
        run = self.prepare("A3", "A2", records=self.default_records(process_names=["-n"]))
        payload = self.create(run)
        self.assertEqual([item["number"] for item in payload["items"]], ["A2"])
        self.assertIn("- で始まる", payload["excluded"][0]["reasons"][0])

    def test_process_name_with_dot_is_included(self):
        """`.` は自分自身にも一致するので、`.` を含むプロセス名の項目は入れる (計画の R17)。"""
        run = self.prepare("A3", records=self.default_records(process_names=["com.example.App"]))
        payload = self.create(run)
        self.assertEqual([item["number"] for item in payload["items"]], ["A3"])

    def test_records_deletable(self):
        """判定表と同じ判定の項目は記録せず、それ以外のディレクトリの項目を「消してよい」と記録する (計画の R21)。"""
        developer_xcode = self.make_dir("user-home", "Library", "Developer", "Xcode")
        support = self.make_dir("user-home", "Library", "Developer", "Xcode", "iOS DeviceSupport")
        run = self.prepare(records=self.default_records(command=UV_PRUNE), developer=[("Xcode", 500)])
        self.du_responses([self.du(developer_xcode, [("iOS DeviceSupport", 400)])])
        self.scan_ok(run, "--item", "A5")
        self.select(run, "A1", "A2", "A3", "A4", "B1")
        code, _, stderr = self.cli("select", "remove", "--run", run, "A4")
        self.assertEqual(code, 0, stderr)
        payload = self.create(run)
        self.assertEqual(sorted(entry["number"] for entry in payload["recorded"]), ["A3", "B1"])
        stored = {r["target"]["path"]: r for r in self.read_home("records.json")["records"]}
        self.assertNotIn(self.paths["go-build"], stored, "判定表のツールのコマンドの「消してよい」は記録しない")
        self.assertNotIn(self.paths["Homebrew"], stored, "判定表の rm の「消してよい」は記録しない")
        example = stored[self.paths["com.example.app"]]
        self.assertEqual((example["judgment"], example["decided_by"]), ("deletable", "user"))
        self.assertEqual(example["command"], UV_PRUNE, "Claude が書いたコマンドを残す")
        self.assertEqual(example["reason"], "テストのアプリのキャッシュ")
        self.assertEqual((stored[support]["judgment"], stored[support]["decided_by"]), ("deletable", "user"),
                         "判定表で「確認が要る」の項目は記録する")
        self.assertEqual(stored[self.paths[SPECIAL]]["decided_by"], "claude", "選ぶのをやめた項目は記録しない")

    def test_recreate_before_run_and_refuse_after(self):
        """通常の実行をする前は作り直せ、実行した後 (results.tsv がある) は作らない (計画の R10)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        code, _, stderr = self.cli("select", "remove", "--run", run, "A1")
        self.assertEqual(code, 0, stderr)
        payload = self.create(run)
        self.assertEqual([item["number"] for item in payload["items"]], ["A2"])
        self.assertNotIn("item A1 ", self.script_text(run))
        self.assertEqual([item["id"] for item in self.read_home(os.path.join("runs", run, script.BEFORE))["items"]],
                         ["A2"])
        with open(self.run_file(run, script.RESULTS), "w", encoding="utf-8") as f:
            f.write("run-start\t1\t2\n")
        code, payload, _ = self.cli("script", "create", "--run", run)
        self.assertEqual(code, 3)
        self.assertIn("新しいトリアージ", payload["errors"][0])

    def test_new_record_keeps_parent_process_names(self):
        """親のディレクトリの記録 (プロセス名付き) で判定が決まった項目を記録すると、新しい記録にプロセス名と影響を
        引き継ぐ。作り直した削除のシェルスクリプトにも、アプリの起動の再確認が残る (計画の R21・R39)。"""
        example = self.paths["com.example.app"]
        child = self.make_dir("user-home", "Library", "Caches", "com.example.app", "Cache")
        run = self.prepare(records=self.default_records(process_names=["Example"]))
        self.du_responses([self.du(example, [("Cache", 50)])])
        self.scan_ok(run, "--item", "A3")
        self.select(run, "B1")
        self.create(run)
        stored = {r["target"]["path"]: r for r in self.read_home("records.json")["records"]}
        self.assertEqual((stored[child]["decided_by"], stored[child]["judgment"]), ("user", "deletable"))
        self.assertEqual(stored[child]["process_names"], ["Example"])
        self.assertEqual(stored[child]["impact"], "次に起動したときに作り直す")
        payload = self.create(run)  # 作り直すと、項目そのものの記録で判定が決まる
        self.assertEqual(payload["items"][0]["process_names"], ["Example"])
        self.assertRegex(self.script_text(run), r"(?m)^item B1 \S+ \S+ 1 Example \\$")

    def test_item_removed_during_create_is_excluded(self):
        """作るときの確認の後に項目のディレクトリが消えると、その項目だけを入れずに理由を返し、ほかの項目で作る
        (files.md の節「削除のシェルスクリプト」の「作る・作り直す」)。"""
        run = self.prepare("A2", "A3")
        original = lists.blockers

        def blockers(path, result, ctx, clock):  # A3 の下を探している間に、A2 のディレクトリが消える
            if path == self.paths["com.example.app"]:
                shutil.rmtree(self.paths["Homebrew"])
            return original(path, result, ctx, clock)

        with mock.patch.object(lists, "blockers", side_effect=blockers):
            result = script.create(run)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual([item["number"] for item in result["items"]], ["A3"])
        self.assertEqual([entry["number"] for entry in result["excluded"]], ["A2"])
        self.assertIn("無い", result["excluded"][0]["reasons"][0])
        self.assertNotIn("item A2 ", self.script_text(run))
        self.assertEqual([item["id"] for item in self.read_home(os.path.join("runs", run, script.BEFORE))["items"]],
                         ["A3"])

    def test_item_unselected_during_create_is_excluded(self):
        """作っている間に選んだ項目から外された項目は、入れずに理由を返す。外した項目を消さないため (計画の R10・R12)。"""
        run = self.prepare("A2", "A3")
        original = lists.blockers

        def blockers(path, result, ctx, clock):  # A3 の下を探している間に、A2 を選んだ項目から外す
            if path == self.paths["com.example.app"]:
                removed = lists.select_remove(run, ["A2"])
                self.assertEqual(removed["status"], "ok", removed["errors"])
            return original(path, result, ctx, clock)

        with mock.patch.object(lists, "blockers", side_effect=blockers):
            result = script.create(run)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual([item["number"] for item in result["items"]], ["A3"])
        self.assertEqual([entry["number"] for entry in result["excluded"]], ["A2"])
        self.assertIn("選んだ項目から外された", result["excluded"][0]["reasons"][0])
        self.assertNotIn("item A2 ", self.script_text(run))

    def test_item_kept_during_create_is_excluded(self):
        """作っている間に「残す」と記録された項目と、下のディレクトリに「残す」の記録が足された項目は、入れずに理由を返し、
        「残す」の記録を「消してよい」に置き換えない (計画の R12・R21)。"""
        keep_me = os.path.join(self.paths["Homebrew"], "keep-me")
        os.makedirs(keep_me)
        run = self.prepare("A3", "A2", "A1")
        original = lists.blockers
        added = []

        def blockers(path, result, ctx, clock):  # A1 の下を探している間に、A3 と、A2 の下のディレクトリを「残す」と記録する
            if path == self.paths["go-build"] and not added:
                added.append(lists.add_keep(run, "A3", self.write_input({"judgment": "keep", "reason": "設定を含む"})))
                added.append(records.add_user({"kind": "directory", "path": keep_me}, "keep",
                                              env=lists.load_context().env))
            return original(path, result, ctx, clock)

        with mock.patch.object(lists, "blockers", side_effect=blockers):
            result = script.create(run)
        self.assertEqual([entry["status"] for entry in added], ["ok", "ok"], [entry["errors"] for entry in added])
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual([item["number"] for item in result["items"]], ["A1"])
        excluded = {entry["number"]: entry["reasons"] for entry in result["excluded"]}
        self.assertEqual(sorted(excluded), ["A2", "A3"])
        self.assertIn("残す", excluded["A3"][0])
        self.assertIn("keep-me", excluded["A2"][0])
        text = self.script_text(run)
        self.assertNotIn("item A3 ", text)
        self.assertNotIn("item A2 ", text)
        stored = {record["target"]["path"]: record for record in records.load()}
        app = stored[os.path.realpath(self.paths["com.example.app"])]
        self.assertEqual((app["judgment"], app["decided_by"]), ("keep", "user"), "「残す」の記録を置き換えない")
        self.assertNotIn("A3", [entry["number"] for entry in result["recorded"]])

    def test_item_protected_during_create_is_excluded(self):
        """作っている間に設定が変わって保護の一覧に入った項目は、入れずに理由を返す (計画の R12・R14)。"""
        run = self.prepare("A2", "A3")
        original = lists.blockers

        def blockers(path, result, ctx, clock):  # A3 の下を探している間に、A2 のディレクトリを調べるディレクトリにする
            if path == self.paths["com.example.app"]:
                self.write_config(["~/Library/Caches/Homebrew", "~/Library/Developer"])
            return original(path, result, ctx, clock)

        with mock.patch.object(lists, "blockers", side_effect=blockers):
            result = script.create(run)
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual([item["number"] for item in result["items"]], ["A3"])
        self.assertEqual([entry["number"] for entry in result["excluded"]], ["A2"])
        self.assertIn("保護の一覧", result["excluded"][0]["reasons"][0])

    def test_item_selected_during_create_is_excluded(self):
        """作っている間に選んだ項目に足された項目は、入れずに理由を返す。選んだ項目に入っているのに削除のシェルスクリプトに
        無いことを、利用者に示すため (計画の R12)。"""
        run = self.prepare("A2", "A3")
        original = lists.blockers
        added = []

        def blockers(path, result, ctx, clock):  # A3 の下を探している間に、A1 を選ぶ
            if path == self.paths["com.example.app"] and not added:
                added.append(lists.select_add(run, ["A1"]))
            return original(path, result, ctx, clock)

        with mock.patch.object(lists, "blockers", side_effect=blockers):
            result = script.create(run)
        self.assertEqual(added[0]["status"], "ok", added[0]["errors"])
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual([item["number"] for item in result["items"]], ["A2", "A3"])
        self.assertEqual([entry["number"] for entry in result["excluded"]], ["A1"])
        self.assertIn("選んだ項目に足された", result["excluded"][0]["reasons"][0])
        self.assertNotIn("item A1 ", self.script_text(run))
        self.assertIn("A1", [item["number"] for item in lists.read_selection(run)], "足した項目は選んだ項目に残る")

    def test_item_reselected_with_other_number_is_excluded(self):
        """作っている間に、項目を外して同じパスを別の番号で選び直すと、前の番号の項目も選び直した項目も入れない。
        削除のシェルスクリプトと before.json に、選んだ項目に無い番号を書かないため (計画の R12)。"""
        example = self.paths["com.example.app"]
        self.make_dir("user-home", "Library", "Caches", "com.example.app", "Cache")
        run = self.prepare()
        self.du_responses([self.du(example, [("Cache", 50)])])
        self.scan_ok(run, "--item", "A3")
        self.scan_ok(run, "--item", "A3")  # 同じ項目をもう一度調べると、新しい一覧 C を作る
        self.select(run, "A2", "B1")
        original = lists.blockers
        changed = []

        def blockers(path, result, ctx, clock):  # A2 の下を探している間に、B1 を外し、同じパスの C1 を選ぶ
            if path == self.paths["Homebrew"] and not changed:
                changed.append(lists.select_remove(run, ["B1"]))
                changed.append(lists.select_add(run, ["C1"]))
            return original(path, result, ctx, clock)

        with mock.patch.object(lists, "blockers", side_effect=blockers):
            result = script.create(run)
        self.assertEqual([payload["status"] for payload in changed], ["ok", "ok"])
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual([item["number"] for item in result["items"]], ["A2"])
        self.assertEqual([entry["number"] for entry in result["excluded"]], ["B1", "C1"])
        self.assertIn("選んだ項目から外された", result["excluded"][0]["reasons"][0])
        self.assertIn("選んだ項目に足された", result["excluded"][1]["reasons"][0])
        self.assertEqual([item["id"] for item in self.read_home(os.path.join("runs", run, script.BEFORE))["items"]],
                         ["A2"])

    def test_failed_script_write_keeps_records(self):
        """削除のシェルスクリプトの書き込みが失敗すると、記録は変わらず、削除のシェルスクリプトも無い (計画の KTD13)。"""
        run = self.prepare("A3", "A2")
        before = self.read_home("records.json")
        with mock.patch.object(store.Transaction, "write_text", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                script.create(run)
        self.assertEqual(self.read_home("records.json"), before, "削除のシェルスクリプトの無い記録を残さない")
        self.assertFalse(os.path.exists(self.run_file(run, script.SCRIPT)))

    def test_failed_rewrite_removes_old_script(self):
        """作り直しで削除のシェルスクリプトの書き込みが失敗しても、古い削除のシェルスクリプトを、新しい before.json と組に
        して残さない (計画の KTD13)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        code, _, stderr = self.cli("select", "remove", "--run", run, "A1")
        self.assertEqual(code, 0, stderr)
        with mock.patch.object(store.Transaction, "write_text", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                script.create(run)
        self.assertFalse(os.path.exists(self.run_file(run, script.SCRIPT)))

    def test_failed_records_write_keeps_pair(self):
        """記録の書き込みが失敗しても、削除のシェルスクリプトと before.json は、同じ作成の組になっている (計画の KTD13)。"""
        run = self.prepare("A3", "A2")
        with mock.patch.object(records, "save", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                script.create(run)
        before = self.read_home(os.path.join("runs", run, script.BEFORE))
        self.assertEqual([item["id"] for item in before["items"]], ["A2", "A3"])
        text = self.script_text(run)
        self.assertIn("ITEM_IDS='A2 A3'", text)
        self.assertEqual(self.read_home("records.json")["records"][0]["decided_by"], "claude", "記録は変わらない")

    def test_selection_change_removes_script(self):
        """通常の実行をする前に選んだ項目を変えると、削除のシェルスクリプトと before.json を消す。実行した後は消さない
        (計画の R10)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        code, payload, stderr = self.cli("select", "remove", "--run", run, "A1")
        self.assertEqual(code, 0, stderr)
        self.assertTrue(payload["script_removed"])
        self.assertFalse(os.path.exists(self.run_file(run, script.SCRIPT)))
        self.assertFalse(os.path.exists(self.run_file(run, script.BEFORE)))
        self.create(run)
        self.assertTrue(self.select(run, "A3")["script_removed"])
        self.assertFalse(os.path.exists(self.run_file(run, script.SCRIPT)))
        self.create(run)
        with open(self.run_file(run, script.RESULTS), "w", encoding="utf-8") as f:
            f.write("run-start\t1\t2\n")
        code, payload, stderr = self.cli("select", "remove", "--run", run, "A3")
        self.assertEqual(code, 0, stderr)
        self.assertFalse(payload["script_removed"], "実行した後は、もう一度実行できるように残す (計画の R41)")
        self.assertTrue(os.path.exists(self.run_file(run, script.SCRIPT)))

    def test_failed_script_removal_keeps_selection(self):
        """選んだ項目を変えるときに削除のシェルスクリプトを消すのが失敗すると、選んだ項目も変えない。選ぶのをやめた項目を
        含む古い削除のシェルスクリプトだけが残る状態を作らないため (計画の R10)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        with mock.patch.object(store.os, "remove", side_effect=PermissionError(1, "Operation not permitted")):
            with self.assertRaises(PermissionError):
                lists.select_remove(run, ["A1"])
        selected = self.read_home(os.path.join("runs", run, "selection.json"))["items"]
        self.assertEqual([item["number"] for item in selected], ["A1", "A2"])
        self.assertTrue(os.path.exists(self.run_file(run, script.SCRIPT)))

    def test_before_json(self):
        """before.json に、入れた項目の ID・パス・一覧の使用量・一覧を作った時刻・種類を書く (計画の KTD13)。"""
        run = self.prepare("A2", "A1")
        self.create(run)
        before = self.read_home(os.path.join("runs", run, script.BEFORE))
        listed = self.read_home(os.path.join("runs", run, "lists", "A.json"))
        self.assertEqual(list(before), list(script.BEFORE_KEYS))
        self.assertEqual(before["items"], [
            {"id": "A1", "path": self.paths["go-build"], "bytes": 4000 * 1024, "measured_at": listed["created_at"],
             "kind": "tool"},
            {"id": "A2", "path": self.paths["Homebrew"], "bytes": 3000 * 1024, "measured_at": listed["created_at"],
             "kind": "rm"}])
        self.assertEqual(script.before_errors(before), [])

    def test_comment_escapes_control_characters(self):
        """コメントに書く文字列の改行は \\n の形にする。コメントの次の行が、コマンドとして実行されないため (計画の KTD7)。

        記録の理由 (Claude が書く) に改行とコマンドを入れて試す。名前に改行を含むディレクトリは、偽の du の出力 (1 行に 1 つの
        項目) で作れないので、関数 printable を直接試す。
        """
        victim = self.make_dir("victim")
        records = self.default_records()
        records[0]["reason"] = f"一行目\n/bin/rm -rf {victim}"
        run = self.prepare("A3", records=records)
        self.create(run)
        text = self.script_text(run)
        self.assertIn(f"一行目\\n/bin/rm -rf {victim}", text)
        for line in text.splitlines():
            self.assertFalse(line.startswith(f"/bin/rm -rf {victim}"), "理由の改行の後ろが、行の先頭に出ないこと")
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 0, output)
        self.assertTrue(os.path.isdir(victim))
        self.assertEqual(script.printable("a\nb\tc\x7fd\udcffe"), "a\\nb\\tc\\x7fd\\xffe")


class RefuseTest(ScriptCase):
    """冒頭の検査で、何も消さずに終了する (計画の R38)。"""

    def setUp(self):
        super().setUp()
        self.run_id = self.prepare("A2")
        self.create(self.run_id)

    def assert_nothing_done(self):
        self.assertTrue(os.path.isdir(self.paths["Homebrew"]))
        self.assertIsNone(self.results(self.run_id))

    def test_root(self):
        for args in ((), ("--dry-run",)):
            with self.subTest(args=args):
                completed = self.run_detached(self.run_id, *args, FAKE_ID_U="0")
                self.assertEqual(completed.returncode, 2, completed.stderr)
                self.assertIn("root", completed.stderr)
        self.assert_nothing_done()

    def test_claude_code(self):
        completed = self.dry_run(self.run_id, CLAUDECODE="1")
        self.assertEqual(completed.returncode, 2)
        self.assertIn("Claude Code の中から実行された", completed.stderr)
        self.assertNotIn("CLAUDECODE", completed.stderr + completed.stdout, "環境変数の名前を示さない (計画の R38)")
        code, output = self.run_terminal(self.run_id, "1", CLAUDECODE="1")
        self.assertEqual(code, 2, output)
        self.assert_nothing_done()

    def test_after_24_hours(self):
        created = self.created_at(self.run_id)
        completed = self.dry_run(self.run_id, FAKE_DATE_S=str(created + 86401))
        self.assertEqual(completed.returncode, 2)
        self.assertIn("24 時間", completed.stderr)
        self.assertIn("作り直す", completed.stderr)
        completed = self.dry_run(self.run_id, FAKE_DATE_S=str(created + 86400))
        self.assertEqual(completed.returncode, 0, "ちょうど 24 時間は、まだ過ぎていない")
        self.assert_nothing_done()

    def test_not_bash(self):
        shell = shutil.which("dash") or shutil.which("zsh")
        if shell is None:
            self.skipTest("dash も zsh も無い")
        completed = self.run_detached(self.run_id, shell=shell)
        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertIn("bash", completed.stderr)
        self.assert_nothing_done()

    def test_unknown_argument(self):
        for args in (("--force",), ("--dry-run", "--dry-run")):
            with self.subTest(args=args):
                completed = self.run_detached(self.run_id, *args)
                self.assertEqual(completed.returncode, 2)
        self.assert_nothing_done()

    def test_no_terminal(self):
        """制御端末の無い環境では、何も消さずに終了する (子プロセスを新しいセッションで起動して作る)。"""
        completed = self.run_detached(self.run_id)
        self.assertEqual(completed.returncode, 2)
        self.assertIn("端末", completed.stderr)
        self.assert_nothing_done()

    def test_changed_after_create(self):
        """作った後に、選んだ項目・記録・設定のどれかが変わると、何も消さずに終了し、作り直すよう示す (計画の R10)。"""
        for name in (os.path.join("runs", self.run_id, "selection.json"), "records.json", "config.json"):
            with self.subTest(name=name):
                path = os.path.join(self.home, name)
                with open(path, "rb") as f:
                    original = f.read()
                with open(path, "ab") as f:
                    f.write(b"\n")
                try:
                    completed = self.dry_run(self.run_id)
                    self.assertEqual(completed.returncode, 2, completed.stderr)
                    self.assertIn("作り直す", completed.stderr)
                    code, output = self.run_terminal(self.run_id, "1")
                    self.assertEqual(code, 2, output)
                finally:
                    with open(path, "wb") as f:
                        f.write(original)
        self.assertEqual(self.dry_run(self.run_id).returncode, 0, "元の中身に戻せば、実行できる")
        self.assert_nothing_done()

    def test_keep_recorded_after_create(self):
        """作った後に、入れた項目を「残す」と記録すると、何も消さずに終了する (計画の R10)。"""
        path = self.write_input({"judgment": "keep"}, "records-add.json")
        code, _, stderr = self.cli("records", "add", "--run", self.run_id, "--item", "A2", "--input-file", path)
        self.assertEqual(code, 0, stderr)
        code, output = self.run_terminal(self.run_id, "1")
        self.assertEqual(code, 2, output)
        self.assertIn("作り直す", output)
        self.assert_nothing_done()

    def test_wrong_count(self):
        for answer in ("2", "", "１"):
            with self.subTest(answer=answer):
                code, output = self.run_terminal(self.run_id, answer)
                self.assertEqual(code, 2, output)
        self.assert_nothing_done()


class RunTest(ScriptCase):
    """通常の実行と --dry-run (計画の R39〜R43・KTD7)。"""

    def test_unselected_while_waiting_for_answer(self):
        """端末からの入力待ちの間に選んだ項目から外すと、入力の後に何も消さずに終了し、results.tsv を書かない (計画の R10・R38)。"""
        run = self.prepare("A2", "A3")
        self.create(run)

        def unselect():
            code, _, stderr = self.cli("select", "remove", "--run", run, "A3")
            self.assertEqual(code, 0, stderr)

        code, output = self.run_terminal(run, "2", before_answer=unselect)
        self.assertEqual(code, 2, output)
        self.assertIn("消されたか作り直された", output)
        self.assertTrue(os.path.isdir(self.paths["Homebrew"]))
        self.assertTrue(os.path.isdir(self.paths["com.example.app"]))
        self.assertIsNone(self.results(run))

    def test_kept_while_waiting_for_answer(self):
        """端末からの入力待ちの間に「残す」と記録すると、入力の後に何も消さずに終了し、作り直すよう示す (計画の R10・R38)。"""
        run = self.prepare("A2", "A3")
        self.create(run)
        path = self.write_input({"judgment": "keep"}, "records-add.json")

        def keep():
            code, _, stderr = self.cli("records", "add", "--run", run, "--item", "A3", "--input-file", path)
            self.assertEqual(code, 0, stderr)

        code, output = self.run_terminal(run, "2", before_answer=keep)
        self.assertEqual(code, 2, output)
        self.assertIn("選んだ項目・記録・設定が変わった", output)
        self.assertIn("作り直す", output)
        self.assertTrue(os.path.isdir(self.paths["Homebrew"]))
        self.assertTrue(os.path.isdir(self.paths["com.example.app"]))
        self.assertIsNone(self.results(run))

    def test_recreated_while_waiting_for_answer(self):
        """端末からの入力待ちの間に作り直すと、古い削除のシェルスクリプトは何も消さずに終了し、作り直した削除のシェル
        スクリプトは実行できる。results.tsv の項目と before.json の項目が一致する (計画の R10・KTD13)。"""
        run = self.prepare("A2", "A3")
        self.create(run)
        code, output = self.run_terminal(run, "2", before_answer=lambda: self.create(run))
        self.assertEqual(code, 2, output)
        self.assertIn("消されたか作り直された", output)
        self.assertTrue(os.path.isdir(self.paths["Homebrew"]))
        self.assertTrue(os.path.isdir(self.paths["com.example.app"]))
        self.assertIsNone(self.results(run))
        code, output = self.run_terminal(run, "2")
        self.assertEqual(code, 0, output)
        self.assertFalse(os.path.exists(self.paths["Homebrew"]))
        self.assertFalse(os.path.exists(self.paths["com.example.app"]))
        with open(self.run_file(run, script.BEFORE), encoding="utf-8") as f:
            before = json.load(f)
        self.assertEqual(sorted(line[1] for line in self.results(run) if line[0] == "item"),
                         sorted(item["id"] for item in before["items"]))

    def run_before_start_line(self, run, answer, action):
        """通常の実行で、入力の後の検査の後、開始の行を書く前に、action を 1 回呼ぶ。返り値は run_terminal と同じ。

        入力を求める文が出た後から、偽の date を待機させる。入力の後の最初の date は開始の行の時刻なので、待機を始めたら
        action を呼び、待機を終了させる。
        """
        hold = os.path.join(self.root, "date.hold")
        called = []

        def start_holding():
            with open(hold, "w", encoding="utf-8"):
                pass

        def act_while_held():
            if not called and os.path.exists(hold + ".waiting"):
                called.append(True)
                try:
                    action()
                finally:
                    os.remove(hold)
            return bool(called)

        return self.run_terminal(run, answer, before_answer=start_holding, while_running=act_while_held,
                                 FAKE_DATE_HOLD=hold)

    def test_recreated_before_start_line(self):
        """入力の後の検査の後、開始の行を書く前に作り直すと、古い削除のシェルスクリプトは、書いた results.tsv を消して、何も
        消さずに終了する。作り直した削除のシェルスクリプトは、最初の通常の実行として実行できる (計画の R38・KTD13)。"""
        run = self.prepare("A2", "A3")
        self.create(run)
        code, output = self.run_before_start_line(run, "2", lambda: self.create(run))
        self.assertEqual(code, 2, output)
        self.assertIn("消されたか作り直された", output)
        self.assertIn("作り直すよう", output)
        self.assertTrue(os.path.isdir(self.paths["Homebrew"]))
        self.assertTrue(os.path.isdir(self.paths["com.example.app"]))
        self.assertIsNone(self.results(run))
        code, output = self.run_terminal(run, "2")
        self.assertEqual(code, 0, output)
        lines = self.results(run)
        self.assertEqual([line[0] for line in lines], ["run-start", "item", "item", "run-end"])
        self.assertEqual([line[2] for line in lines if line[0] == "item"], ["ok", "ok"])

    def test_unselected_before_start_line(self):
        """入力の後の検査の後、開始の行を書く前に選んだ項目から外すと、削除のシェルスクリプトは、書いた results.tsv を消して、
        何も消さずに終了する。results.tsv があるのに before.json が無い状態にならない (計画の R38・KTD13)。"""
        run = self.prepare("A2", "A3")
        self.create(run)
        removed = []
        code, output = self.run_before_start_line(
            run, "2", lambda: removed.append(self.cli("select", "remove", "--run", run, "A3")))
        self.assertEqual(code, 2, output)
        self.assertEqual(removed[0][0], 0, removed[0][2])
        self.assertTrue(removed[0][1]["script_removed"])
        self.assertIn("消されたか作り直された", output)
        self.assertTrue(os.path.isdir(self.paths["Homebrew"]))
        self.assertTrue(os.path.isdir(self.paths["com.example.app"]))
        self.assertIsNone(self.results(run))
        self.assertFalse(os.path.exists(self.run_file(run, script.BEFORE)))

    def test_kept_before_start_line_of_second_run_keeps_results(self):
        """もう一度実行するとき (results.tsv が前からある) は、入力の後の検査の後、開始の行を書く前に「残す」と記録しても、
        results.tsv を消さず、残りの項目を実行しない (計画の R38・R39)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        code, output = self.run_terminal(run, "2", FAKE_TOOL_EXIT="1")
        self.assertEqual(code, 1, output)
        first = self.results(run)
        path = self.write_input({"judgment": "keep"}, "records-add.json")
        kept = []
        code, output = self.run_before_start_line(
            run, "1", lambda: kept.append(self.cli("records", "add", "--run", run, "--item", "A1", "--input-file", path)))
        self.assertEqual(code, 0, output)
        self.assertEqual(kept[0][0], 0, kept[0][2])
        lines = self.results(run)
        self.assertEqual(lines[:len(first)], first)
        self.assertEqual([line[0] for line in lines[len(first):]], ["run-start", "item", "item", "run-end"])
        self.assertEqual(lines[len(first) + 1][1:3], ["A1", "skipped"])
        self.assertIn("選んだ項目・記録・設定が変わった", lines[len(first) + 1][5])
        self.assertEqual(len(self.tool_calls()), 1, "2 回目の実行では、ツールのコマンドを実行しない")

    def test_interrupt_before_start_line_check_is_ignored(self):
        """開始の行を書く直前から、書いた後の検査を終えるまでの間の Ctrl-C は無視し、実行を続ける (計画の KTD7)。"""
        run = self.prepare("A2", "A3")
        self.create(run)
        hold = os.path.join(self.root, "date.hold")
        sent = []

        def start_holding():
            with open(hold, "w", encoding="utf-8"):
                pass

        def interrupt_when_held():  # 偽の date が待機を始めたら、Ctrl-C を入力する
            if os.path.exists(hold + ".waiting"):
                sent.append(True)
            return bool(sent)

        def release_after_interrupt():  # Ctrl-C を入力した後に、待機を終了させる
            if sent:
                os.remove(hold)
            return bool(sent)

        code, output = self.run_terminal(run, "2", before_answer=start_holding, interrupt_when=interrupt_when_held,
                                         while_running=release_after_interrupt, FAKE_DATE_HOLD=hold)
        self.assertEqual(code, 0, output)
        self.assertEqual([line[0] for line in self.results(run)], ["run-start", "item", "item", "run-end"])
        self.assertFalse(os.path.exists(self.paths["Homebrew"]))
        self.assertFalse(os.path.exists(self.paths["com.example.app"]))

    def test_unselected_while_running_skips_rest(self):
        """消し始めた後に選んだ項目を変えると、残りの項目を実行せず skipped を書く。もう一度実行すると、新しいトリアージで
        調べ直すよう示す (計画の R10・R39)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        removed = []

        def unselect_while_tool_runs():  # A1 の偽のツールのコマンドが動いている間に、A2 を外す
            if not removed and self.tool_calls():
                removed.append(self.cli("select", "remove", "--run", run, "A2"))
            return bool(removed)

        code, output = self.run_terminal(run, "2", while_running=unselect_while_tool_runs, FAKE_TOOL_SLEEP="5")
        self.assertEqual(code, 0, output)
        self.assertEqual(removed[0][0], 0, removed[0][2])
        self.assertFalse(removed[0][1]["script_removed"], "実行が始まった後は、削除のシェルスクリプトを消さない")
        self.assertTrue(os.path.isdir(self.paths["Homebrew"]))
        lines = self.results(run)
        self.assertEqual([line[0] for line in lines], ["run-start", "item", "item", "run-end"])
        self.assertEqual(lines[1][1:3], ["A1", "ok"])
        self.assertEqual(lines[2][1:3], ["A2", "skipped"])
        self.assertIn("選んだ項目・記録・設定が変わった", lines[2][5])
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 2, output)
        self.assertIn("新しいトリアージ", output)

    def _start_run_when_script_removed(self, run):
        """store.Transaction の remove を、元の処理の後で、消したファイルが削除のシェルスクリプトなら results.tsv に開始の行を
        書く関数に置き換える。削除のシェルスクリプトを消した直後に、利用者が実行を始めた場合を作る。"""
        original = store.Transaction.remove

        def remove(tx, name):
            original(tx, name)
            if name == lists.run_file(run, script.SCRIPT):
                with open(self.run_file(run, script.RESULTS), "a", encoding="utf-8") as f:
                    f.write("run-start\t0\t0\n")

        return mock.patch.object(store.Transaction, "remove", remove)

    def test_create_refuses_when_run_started_after_removing_script(self):
        """script create が古い削除のシェルスクリプトを消した後に実行が始まっていれば、何も書かずに誤りを返す (計画の KTD13)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        with open(self.run_file(run, script.BEFORE), "rb") as f:
            before = f.read()
        with open(os.path.join(self.home, "records.json"), "rb") as f:
            stored = f.read()
        with self._start_run_when_script_removed(run):
            result = script.create(run)
        self.assertEqual(result["status"], "unsatisfied")
        self.assertIn("新しいトリアージ", result["errors"][0])
        with open(self.run_file(run, script.BEFORE), "rb") as f:
            self.assertEqual(f.read(), before)
        with open(os.path.join(self.home, "records.json"), "rb") as f:
            self.assertEqual(f.read(), stored)
        self.assertFalse(os.path.exists(self.run_file(run, script.SCRIPT)))

    def test_select_remove_keeps_before_when_run_started_after_removing_script(self):
        """select remove が削除のシェルスクリプトを消した後に実行が始まっていれば、before.json を消さない (計画の KTD13)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        with self._start_run_when_script_removed(run):
            result = lists.select_remove(run, ["A1"])
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertTrue(result["script_removed"])
        self.assertTrue(os.path.exists(self.run_file(run, script.BEFORE)))
        self.assertEqual([item["number"] for item in lists.read_selection(run)], ["A2"])

    def test_runs_items(self):
        run = self.prepare("A1", "A2", "A3")
        self.create(run)
        code, output = self.run_terminal(run, "3")
        self.assertEqual(code, 0, output)
        self.assertIn("次の 3 項目を消します", output)
        self.assertIn("A2  ~/Library/Caches/Homebrew", output, "入力の前に、項目ごとに 1 行を表示する")
        self.assertFalse(os.path.exists(self.paths["Homebrew"]))
        self.assertFalse(os.path.exists(self.paths["com.example.app"]))
        self.assertTrue(os.path.isdir(self.paths[SPECIAL]), "選んでいない項目は消さない")
        self.assertEqual(self.tool_calls(), [
            {"name": "go", "stdin": "notty", "env": {"GOCACHE": self.paths["go-build"], "GOMODCACHE": "<unset>",
                                                     "HOMEBREW_CACHE": "<unset>"}, "args": ["clean", "-cache"]}],
            "ツールのコマンドを、環境変数を付けて、標準入力を端末にせずに実行する")
        lines = self.results(run)
        self.assertEqual([line[0] for line in lines], ["run-start", "item", "item", "item", "run-end"])
        for line in (lines[0], lines[-1]):
            self.assertRegex(line[1], r"\A[0-9]+\Z")
            self.assertRegex(line[2], r"\A[0-9]+\Z", "ディスクの空きをバイトで書く")
        self.assertEqual([line[1:4] for line in lines[1:4]], [["A1", "ok", "0"], ["A2", "ok", "0"], ["A3", "ok", "0"]])
        self.assertEqual([line[5] for line in lines[1:4]], ["", "", ""])
        with open(self.run_file(run, script.LOG), encoding="utf-8") as f:
            log = f.read()
        self.assertRegex(log, r"=== [0-9]+ A1 /usr/bin/env GOCACHE=")
        self.assertIn("fake-tool: go の標準出力", log)
        self.assertIn("fake-tool: go の標準エラー出力", log)
        self.assertIn("成功: 3・失敗: 0・実行しなかった: 0", output)

    def test_special_characters(self):
        """空白・クォート・日本語を含むパスを、1 つの引数として消す。"""
        sibling = self.make_dir("user-home", "Library", "Caches", "it's a")
        run = self.prepare("A4")
        self.create(run)
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 0, output)
        self.assertFalse(os.path.exists(self.paths[SPECIAL]))
        self.assertTrue(os.path.isdir(sibling))

    def test_replaced_directories_stop_everything(self):
        """作った後にシンボリックリンクか、別のディレクトリに置き換わった項目があれば、--dry-run では実行しないと示し、通常の
        実行では全項目の再確認で何も消さずに終了する (計画の R38・R39)。"""
        run = self.prepare("A1", "A2", "A3")
        self.create(run)
        target = self.make_dir("elsewhere")
        with open(os.path.join(target, "keep.txt"), "w", encoding="utf-8") as f:
            f.write("keep")
        shutil.rmtree(self.paths["go-build"])
        os.symlink(target, self.paths["go-build"])
        os.rename(self.paths["Homebrew"], os.path.join(self.root, "old-homebrew"))
        os.mkdir(self.paths["Homebrew"])  # 元のディレクトリを残したまま作るので、inode 番号は違う
        completed = self.dry_run(run)
        self.assertEqual(completed.returncode, 0, "--dry-run の終了コードは、合わない項目があっても 0 (計画の R42)")
        self.assertIn("再確認に合った項目: 1・合わなかった項目: 2", completed.stdout)
        code, output = self.run_terminal(run, "3")
        self.assertEqual(code, 2, output)
        self.assertIn("再確認に合わない項目", output)
        self.assertIn("シンボリックリンク", output)
        self.assertIn("inode", output)
        self.assertNotIn("項目の数", output, "合わない項目があれば、端末からの入力をさせない")
        self.assertEqual(self.tool_calls(), [], "ツールのコマンドの項目も、ディレクトリを確認する")
        self.assertTrue(os.path.exists(os.path.join(target, "keep.txt")))
        self.assertTrue(os.path.isdir(self.paths["com.example.app"]), "合う項目も消さない")
        self.assertIsNone(self.results(run))

    def test_running_app_stops_everything(self):
        """全項目の再確認でアプリが起動していれば、何も消さずに終了し、終了してから実行し直すよう示す (計画の R38・R39)。"""
        records = self.default_records(process_names=["Example"])
        run = self.prepare("A3", "A2", records=records)
        self.create(run)
        code, output = self.run_terminal(run, "2", FAKE_PGREP_RUNNING="Example")
        self.assertEqual(code, 2, output)
        self.assertIn("終了してから", output)
        self.assertTrue(os.path.isdir(self.paths["com.example.app"]))
        self.assertTrue(os.path.isdir(self.paths["Homebrew"]), "合う項目も消さない")
        self.assertIsNone(self.results(run))
        with open(self.pgrep_log, encoding="utf-8") as f:
            self.assertEqual(f.read(), "Example\n")

    def test_unknown_app_state_stops_everything(self):
        records = self.default_records(process_names=["Example"])
        run = self.prepare("A3", records=records)
        self.create(run)
        code, output = self.run_terminal(run, "1", FAKE_PGREP_EXIT="2")
        self.assertEqual(code, 2, output)
        self.assertIn("確認できなかった", output)
        self.assertTrue(os.path.isdir(self.paths["com.example.app"]))
        self.assertIsNone(self.results(run))

    def test_app_started_during_run_is_skipped(self):
        """全項目の再確認の後にアプリが起動した項目は、実行せずに次の項目を続ける (計画の R39)。もう一度実行すると、前の
        実行で消した項目は実行せず、残りの項目を実行する (計画の R41)。"""
        records = self.default_records(process_names=["Example"])
        run = self.prepare("A3", "A2", records=records)
        self.create(run)
        code, output = self.run_terminal(run, "2", FAKE_PGREP_RUNNING="Example", FAKE_PGREP_RUNNING_FROM="2")
        self.assertEqual(code, 0, output)
        self.assertFalse(os.path.exists(self.paths["Homebrew"]))
        self.assertTrue(os.path.isdir(self.paths["com.example.app"]))
        items = {line[1]: line for line in self.results(run) if line[0] == "item"}
        self.assertEqual(items["A3"][2], "skipped")
        self.assertIn("終了してから", items["A3"][5])
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 0, output)
        self.assertIn("前の実行で消した", output)
        self.assertIn("次の 1 項目を消します", output)
        self.assertFalse(os.path.exists(self.paths["com.example.app"]))
        lines = self.results(run)
        self.assertEqual([line[0] for line in lines], ["run-start", "item", "item", "run-end"] * 2)
        second = {line[1]: line for line in lines[4:] if line[0] == "item"}
        self.assertEqual(second["A2"][2], "skipped")
        self.assertIn("前の実行で消した", second["A2"][5])
        self.assertEqual(second["A3"][2:4], ["ok", "0"])

    def test_failure_continues(self):
        """1 つの項目が失敗しても次の項目を続け、最後に数と失敗した項目を示す (計画の R40)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        code, output = self.run_terminal(run, "2", FAKE_TOOL_EXIT="7")
        self.assertEqual(code, 1, output)
        self.assertFalse(os.path.exists(self.paths["Homebrew"]))
        items = {line[1]: line for line in self.results(run) if line[0] == "item"}
        self.assertEqual(items["A1"][2:4], ["failed", "7"])
        self.assertEqual(items["A2"][2:4], ["ok", "0"])
        self.assertIn("成功: 1・失敗: 1・実行しなかった: 0", output)
        self.assertIn("失敗した項目", output)
        self.assertIn("終了コード 7", output)

    def test_interrupt(self):
        """実行中に Ctrl-C で中断すると、中断の行にディスクの空きを書いて終了する (計画の R41)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        code, output = self.run_terminal(run, "2", interrupt_when=lambda: bool(self.tool_calls()),
                                         FAKE_TOOL_SLEEP="30")
        self.assertEqual(code, 130, output)
        self.assertTrue(os.path.isdir(self.paths["Homebrew"]), "中断の後の項目は実行しない")
        lines = self.results(run)
        self.assertEqual([line[0] for line in lines], ["run-start", "interrupted"])
        self.assertRegex(lines[1][2], r"\A[0-9]+\Z")
        self.assertIn("中断しました", output)

    def test_interrupt_while_reading_item_time(self):
        """項目の行の時刻を読んでいる間に Ctrl-C で中断しても、時刻が空の項目の行を書かない。その項目の行を書かずに、中断の行を
        書いて終了する (計画の R41・KTD13)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        hold = os.path.join(self.root, "date.hold")
        sent = []

        def hold_while_tool_runs():  # 偽のツールのコマンドが動いている間に偽の date を待機させ、Ctrl-C の後に待機を終了させる
            if sent:
                os.remove(hold)
                return True
            if self.tool_calls() and not os.path.exists(hold):
                with open(hold, "w", encoding="utf-8"):
                    pass
            return False

        def interrupt_when_held():  # 項目の行の時刻を読む偽の date が待機を始めたら、Ctrl-C を入力する
            if os.path.exists(hold + ".waiting"):
                sent.append(True)
            return bool(sent)

        code, output = self.run_terminal(run, "2", interrupt_when=interrupt_when_held, while_running=hold_while_tool_runs,
                                         FAKE_TOOL_SLEEP="1", FAKE_DATE_HOLD=hold)
        self.assertEqual(code, 130, output)
        self.assertEqual([line[0] for line in self.results(run)], ["run-start", "interrupted"])
        with open(self.run_file(run, script.RESULTS), "rb") as f:
            compare.read_results(f.read(), {"A1", "A2"})  # 形の違う行が無い (Malformed を送出しない)

    def test_interrupt_while_writing_end_line_is_ignored(self):
        """終了の行の時刻を読んでいる間の Ctrl-C は無視し、終了の行を書いて終了する。書く間に中断すると、終了の行も中断の行も
        書かれず、比較がディスクの空きを比べられなくなるため (計画の R41・R46)。"""
        run = self.prepare("A2")
        self.create(run)
        hold = os.path.join(self.root, "date.hold")
        sent = []

        def start_holding():  # 入力の後の date の呼び出しは、開始の行・ログの行・項目の行・終了の行の順。4 回目で待機させる
            with open(hold, "w", encoding="utf-8"):
                pass

        def interrupt_when_held():
            if os.path.exists(hold + ".waiting"):
                sent.append(True)
            return bool(sent)

        def release_after_interrupt():
            if sent:
                os.remove(hold)
            return bool(sent)

        code, output = self.run_terminal(run, "1", before_answer=start_holding, interrupt_when=interrupt_when_held,
                                         while_running=release_after_interrupt, FAKE_DATE_HOLD=hold,
                                         FAKE_DATE_HOLD_SKIP="3")
        self.assertEqual(code, 0, output)
        self.assertTrue(sent, "終了の行の時刻を読む date が待機しなかった")
        lines = self.results(run)
        self.assertEqual([line[0] for line in lines], ["run-start", "item", "run-end"])
        self.assertRegex(lines[2][1], r"\A[0-9]+\Z")
        self.assertFalse(os.path.exists(self.paths["Homebrew"]))

    def test_interrupt_again_while_writing_interrupted_line(self):
        """中断の行を書いている間にもう一度中断しても、中断の行に時刻とディスクの空きを書く (計画の R41・KTD13)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        hold = os.path.join(self.root, "date.hold")
        sent = []

        def interrupt_while_tool_runs():  # 偽のツールのコマンドが動いている間に、偽の date を待機させてから Ctrl-C を入力する
            if not sent and self.tool_calls():
                with open(hold, "w", encoding="utf-8"):
                    pass
                sent.append(True)
            return bool(sent)

        def interrupt_again_while_held():  # 中断の行の時刻を読む偽の date が待機を始めたら、もう一度 INT を送り、待機を終了させる
            if not os.path.exists(hold + ".waiting"):
                return False
            with open(hold + ".waiting", encoding="utf-8") as f:
                pid = f.read().strip()
            if not pid:  # 偽の date がプロセス ID を書いている途中
                return False
            os.killpg(os.getpgid(int(pid)), signal.SIGINT)  # 端末の Ctrl-C と同じく、前面のプロセスグループに送る
            os.remove(hold)
            return True

        code, output = self.run_terminal(run, "2", interrupt_when=interrupt_while_tool_runs,
                                         while_running=interrupt_again_while_held, FAKE_TOOL_SLEEP="30",
                                         FAKE_DATE_HOLD=hold)
        self.assertEqual(code, 130, output)
        lines = self.results(run)
        self.assertEqual([line[0] for line in lines], ["run-start", "interrupted"])
        self.assertRegex(lines[1][1], r"\A[0-9]+\Z")
        self.assertRegex(lines[1][2], r"\A[0-9]+\Z")

    def test_dry_run(self):
        """--dry-run は、再確認の結果と実行するコマンドを示し、何も消さず、何も書かない (計画の R42)。"""
        run = self.prepare("A1", "A2", "A3")
        payload = self.create(run)
        moved = os.path.join(self.root, "moved")
        os.rename(self.paths["com.example.app"], moved)
        os.symlink(moved, self.paths["com.example.app"])
        completed = self.dry_run(run)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for item in payload["items"][:2]:
            self.assertIn(item["command_text"], completed.stdout)
        self.assertIn("シンボリックリンク", completed.stdout)
        self.assertIn("再確認に合った項目: 2・合わなかった項目: 1", completed.stdout)
        self.assertTrue(os.path.isdir(self.paths["Homebrew"]))
        self.assertEqual(self.tool_calls(), [])
        self.assertIsNone(self.results(run))
        self.assertFalse(os.path.exists(self.run_file(run, script.LOG)))

    def test_selection_change_after_run_is_refused(self):
        """通常の実行の後に選んだ項目から外した項目は、もう一度実行しても消さない。何も消さずに終了し、新しいトリアージで
        調べ直すよう示す (計画の R10)。"""
        records = self.default_records(process_names=["Example"])
        run = self.prepare("A3", "A2", records=records)
        self.create(run)
        self.assertEqual(self.run_terminal(run, "2", FAKE_PGREP_RUNNING="Example", FAKE_PGREP_RUNNING_FROM="2")[0], 0)
        code, payload, stderr = self.cli("select", "remove", "--run", run, "A3")
        self.assertEqual(code, 0, stderr)
        self.assertFalse(payload["script_removed"])
        code, output = self.run_terminal(run, "2")
        self.assertEqual(code, 2, output)
        self.assertIn("新しいトリアージ", output)
        self.assertTrue(os.path.isdir(self.paths["com.example.app"]))
        self.assertEqual([line[0] for line in self.results(run)], ["run-start", "item", "item", "run-end"])

    def test_item_gone_after_previous_run_does_not_stop(self):
        """もう一度実行するとき、前の実行の後に無くなった項目 (ok の行が無い) は、全項目の再確認で合わない項目に数えず、
        「前の実行の後に無くなった」と表示して実行しない。残りの項目は実行する (計画の R38・R41)。"""
        records = self.default_records(process_names=["Example"])
        run = self.prepare("A1", "A2", "A3", records=records)
        self.create(run)
        code, output = self.run_terminal(run, "3", FAKE_TOOL_EXIT="7", FAKE_PGREP_RUNNING="Example",
                                         FAKE_PGREP_RUNNING_FROM="2")
        self.assertEqual(code, 1, output)
        shutil.rmtree(self.paths["go-build"])  # 失敗したコマンドか利用者が、項目のディレクトリを消した
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 0, output)
        self.assertIn("前の実行の後に無くなった", output)
        self.assertIn("次の 1 項目を消します", output)
        self.assertFalse(os.path.exists(self.paths["com.example.app"]))
        second = {line[1]: line for line in self.results(run)[5:] if line[0] == "item"}
        self.assertEqual(second["A1"][2], "skipped")
        self.assertIn("前の実行の後に無くなった", second["A1"][5])
        self.assertIn("前の実行で消した", second["A2"][5])
        self.assertEqual(second["A3"][2:4], ["ok", "0"])

    def test_run_again_after_all_done(self):
        """すべての項目を前の実行で消していれば、もう一度実行しても、入力させずに何も書かずに終了する (計画の R38・R41)。"""
        run = self.prepare("A2")
        self.create(run)
        self.assertEqual(self.run_terminal(run, "1")[0], 0)
        code, output = self.run_terminal(run, "1")
        self.assertEqual(code, 0, output)
        self.assertIn("前の実行で消した", output)
        self.assertIn("実行する項目はありません", output)
        self.assertNotIn("項目の数", output)
        self.assertEqual([line[0] for line in self.results(run)], ["run-start", "item", "run-end"])


if __name__ == "__main__":
    unittest.main()
