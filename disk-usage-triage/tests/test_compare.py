#!/usr/bin/env python3
"""比較 (ファイル `disk-usage-triage/scripts/disk_usage_triage/compare.py`) のテスト (計画
docs/plans/2026-11-22-1630-feat-disk-usage-triage-plan.md の U9)。

- 結果のファイル `results.tsv` の読み方 (実行の区切り・項目の結果・ディスクの空き・形の違う行) は、中身を手で書いて検査する。
- 実行の後の使用量は、偽の du (ファイル `disk-usage-triage/tests/fakebin/du`) で測る。
- サブコマンド compare は、入口のファイルをサブプロセスで実行して検査する。削除のシェルスクリプトが書く形と compare が読む形が
  一致することは、U7 のテストの仕組み (疑似端末) で削除のシェルスクリプトを実際に実行して確認する。

  python3 -m unittest discover -s disk-usage-triage/tests
"""

import datetime
import json
import os
import shutil
import unittest

from fakedu_case import FakeDuCase, du_args
from test_script import SPECIAL, ScriptCase

from disk_usage_triage import compare, lists, script  # noqa: E402

KIB = 1024

IDS = ("A1", "A2", "A3")


def tsv(*lines):
    """results.tsv の中身。lines はタブで区切る列の配列の配列。"""
    return "".join("\t".join(str(cell) for cell in line) + "\n" for line in lines).encode("utf-8")


def start(time=100, free=1000):
    return ["run-start", time, free]


def end(time=200, free=3000, kind="run-end"):
    return [kind, time, free]


def ok(number, time=150):
    return ["item", number, "ok", 0, time, ""]


def failed(number, code=1, time=150):
    return ["item", number, "failed", code, time, ""]


def skipped(number, reason="アプリ Example が起動している。アプリを終了してから、もう一度実行する", time=150):
    return ["item", number, "skipped", "", time, reason]


class ReadResultsTest(unittest.TestCase):
    """results.tsv の読み方 (計画の R41・R46・KTD13)。"""

    def read(self, *lines, ids=IDS):
        return compare.read_results(tsv(*lines), ids)

    def assert_malformed(self, data, *fragments, ids=IDS):
        with self.assertRaises(compare.Malformed) as caught:
            compare.read_results(data, ids)
        text = "\n".join(caught.exception.errors)
        for fragment in fragments:
            self.assertIn(fragment, text)
        return caught.exception.errors

    def test_one_run(self):
        results = self.read(start(100, 1000), ok("A1"), failed("A2", 3), skipped("A3"), end(200, 3000))
        self.assertFalse(results["before_start"])
        self.assertFalse(results["parallel"])
        self.assertEqual(results["runs"], [{"start": {"time": 100, "free": 1000},
                                            "end": {"kind": "run-end", "time": 200, "free": 3000}}])
        self.assertEqual(compare.outcome(results["lines"]["A1"]), {"result": "ok", "exit_code": 0, "reason": None})
        self.assertEqual(compare.outcome(results["lines"]["A2"]), {"result": "failed", "exit_code": 3, "reason": None})
        self.assertEqual(compare.outcome(results["lines"]["A3"]),
                         {"result": "skipped", "exit_code": None,
                          "reason": "アプリ Example が起動している。アプリを終了してから、もう一度実行する"})
        self.assertEqual(compare.disk_free(results), {"before": 1000, "after": 3000, "error": None})

    def test_item_without_lines_has_no_result(self):
        """どの実行にも行が無い項目は、結果が無い項目 (計画の R46)。"""
        results = self.read(start(), ok("A1"), end(kind="interrupted"))
        self.assertEqual(compare.outcome(results["lines"].get("A2", [])),
                         {"result": "none", "exit_code": None, "reason": None})

    def test_two_runs(self):
        """1 回目に skipped・2 回目に ok の項目も、1 回目に ok・2 回目に skipped の項目も ok。ディスクの空きは、1 回目の
        開始の行と 2 回目の終了の行の値で比べる (計画の U9 のテストのシナリオ・KTD13)。"""
        results = self.read(start(100, 1000), ok("A1"), skipped("A2"), end(200, 2000),
                            start(300, 1900), skipped("A1", "前の実行で消した"), ok("A2"), end(400, 2500))
        self.assertEqual(len(results["runs"]), 2)
        self.assertEqual(compare.outcome(results["lines"]["A1"])["result"], "ok")
        self.assertEqual(compare.outcome(results["lines"]["A2"])["result"], "ok")
        self.assertEqual(compare.disk_free(results), {"before": 1000, "after": 2500, "error": None})

    def test_last_run_interrupted(self):
        """最後の実行が中断していれば、その中断の行の値を使う (計画の U9 のテストのシナリオ)。"""
        results = self.read(start(100, 1000), ok("A1"), end(200, 2000),
                            start(300, 1900), end(350, 2200, kind="interrupted"))
        self.assertEqual(results["runs"][-1]["end"]["kind"], "interrupted")
        self.assertEqual(compare.disk_free(results), {"before": 1000, "after": 2200, "error": None})

    def test_last_line_of_item_wins(self):
        """ok の行が無い項目は、その項目の最後の行の結果。最後の実行がその項目に進む前に中断していても、前の実行の結果を
        示す (計画の KTD13)。"""
        results = self.read(start(), failed("A1", 2), skipped("A2"), end(),
                            start(300), skipped("A2", "パスが無い"), end(350, kind="interrupted"))
        self.assertEqual(compare.outcome(results["lines"]["A1"]), {"result": "failed", "exit_code": 2, "reason": None})
        self.assertEqual(compare.outcome(results["lines"]["A2"]),
                         {"result": "skipped", "exit_code": None, "reason": "パスが無い"})

    def test_last_run_without_end(self):
        """最後の実行に終了の行も中断の行も無ければ、ディスクの空きを比べない (計画の R46)。"""
        results = self.read(start(100, 1000), ok("A1"), end(200, 2000), start(300, 1900), ok("A2"))
        self.assertIsNone(results["runs"][-1]["end"])
        free = compare.disk_free(results)
        self.assertIsNone(free["after"])
        self.assertIn("最後の実行に、終了の行も中断の行も無い", free["error"])

    def test_lines_before_first_start(self):
        """最初の開始の行より前の行は、形の違う行に数えず、項目の結果には使い、ディスクの空きは比べない (計画の R46・KTD13)。
        1 行目が開始の行であることを前提にしない (U7 のレビューの 23 回目に利用者が却下した競合で起こりうる)。"""
        results = self.read(ok("A1"), end(200, 2000), start(300, 1900), ok("A2"), end(400, 2500))
        self.assertTrue(results["before_start"])
        self.assertEqual(compare.outcome(results["lines"]["A1"])["result"], "ok")
        self.assertEqual(compare.outcome(results["lines"]["A2"])["result"], "ok")
        free = compare.disk_free(results)
        self.assertIsNone(free["before"])
        self.assertIn("最初の開始の行より前に", free["error"])

    def test_parallel_runs(self):
        """同じ削除のシェルスクリプトを 2 つの端末で並行して実行すると、2 つの実行の行が交互に並ぶ。実行の終了の行の後の、開始の
        行の無い行と、終了の行も中断の行も無い実行の後の開始の行は、形の違う行に数えず、項目の結果には使い、ディスクの空きは
        比べない (計画の R46・KTD13)。片方が終了した後、もう片方が次の行を書く前の形も含む。"""
        cases = [
            (start(100, 1000), start(110, 1000), ok("A1"), skipped("A1", "前の実行で消した"), end(200, 2000), ok("A2"),
             end(300, 2500)),
            (start(100, 1000), ok("A1"), end(200, 2000), end(210, 2100, kind="interrupted")),
            (start(100, 1000), ok("A1"), start(110, 1000), end(200, 2000)),
            (start(100, 1000), start(110, 1000), ok("A1"), end(200, 2000)),
        ]
        for lines in cases:
            with self.subTest(lines=lines):
                results = self.read(*lines)
                self.assertTrue(results["parallel"])
                self.assertEqual(compare.outcome(results["lines"]["A1"])["result"], "ok")
                free = compare.disk_free(results)
                self.assertEqual(free["before"], 1000)
                self.assertIsNone(free["after"])
                self.assertIn("並行して実行した", free["error"])

    def test_no_start_line_at_all(self):
        results = self.read(ok("A1"), end(200, 2000))
        self.assertEqual(results["runs"], [])
        self.assertIn("最初の開始の行より前に", compare.disk_free(results)["error"])

    def test_empty_free(self):
        """ディスクの空きを読めなかった行 (空きが空) を使うときは、比べない (計画の R46)。"""
        for lines in ((start(100, ""), ok("A1"), end(200, 2000)), (start(100, 1000), ok("A1"), end(200, ""))):
            with self.subTest(lines=lines):
                results = self.read(*lines)
                free = compare.disk_free(results)
                self.assertIn("ディスクの空きを読めなかった", free["error"])

    def test_empty_free_in_unused_line_is_fine(self):
        """使わない行 (途中の実行の開始と終了) の空きが空でも、比べる。"""
        results = self.read(start(100, 1000), ok("A1"), end(200, ""), start(300, ""), ok("A2"), end(400, 2500))
        self.assertEqual(compare.disk_free(results), {"before": 1000, "after": 2500, "error": None})

    def test_malformed_lines(self):
        """形の違う行が 1 つでもあれば、行番号と理由を示す (計画の KTD13)。"""
        cases = [
            (tsv(start(), ["unknown", 1, 2], end()), "2 行目: 知らない行の種類"),
            (tsv(start(), ["item", "A1", "ok", 0, 150], end()), "2 行目: 列の数が"),
            (tsv(start(), ok("A1"), ["run-end", 200]), "3 行目: 列の数が"),
            (tsv(["run-start", "x", 1000], ok("A1"), end()), "1 行目: 時刻が"),
            (tsv(start(), ok("A1"), ["run-end", 200, "1e3"]), "3 行目: ディスクの空きが"),
            (tsv(start(), ["item", "A1", "done", 0, 150, ""], end()), "2 行目: 知らない結果"),
            (tsv(start(), ok("B9"), end()), "2 行目: 項目の ID (B9) が、before.json に無い"),
            (tsv(start(), ["item", "A1", "ok", 1, 150, ""], end()), "2 行目: ok の行の終了コードが 0 でない"),
            (tsv(start(), ["item", "A1", "failed", 0, 150, ""], end()), "2 行目: failed の行の終了コードが"),
            (tsv(start(), ["item", "A1", "failed", "", 150, ""], end()), "2 行目: failed の行の終了コードが"),
            (tsv(start(), ["item", "A1", "ok", 0, 150, "理由"], end()), "2 行目: ok の行に理由がある"),
            (tsv(start(), ["item", "A1", "skipped", "", 150, ""], end()), "2 行目: skipped の行に理由が無い"),
            (tsv(start(), ["item", "A1", "skipped", 1, 150, "理由"], end()), "2 行目: skipped の行に終了コードがある"),
            (tsv(start(), ["item", "A1", "ok", 0, "", ""], end()), "2 行目: 時刻が"),
            (tsv(start(), ok("A1")) + b"run-end\t200\t30", "3 行目: 末尾に改行が無い"),
        ]
        for data, fragment in cases:
            with self.subTest(fragment=fragment):
                self.assert_malformed(data, fragment)

    def test_numbers_out_of_range(self):
        """数を書く列の値は、削除のシェルスクリプトが書く範囲 (64 ビットの符号付き整数と、表せる時刻) の外なら、形の違う行に
        する。int への変換と表示の関数が例外を送出して、トレースバックで終了しないようにするため (計画の KTD13)。"""
        huge = "9" * 5000  # int への変換の桁数の上限 (4300 桁) を越える
        cases = [
            (tsv(start(time=99999999999999999999), ok("A1"), end()), "1 行目: 時刻が、数字でないか、表せる範囲の外"),
            (tsv(start(time=huge), ok("A1"), end()), "1 行目: 時刻が、数字でないか、表せる範囲の外"),
            (tsv(start(), ok("A1"), end(time=10 ** 13)), "3 行目: 時刻が、数字でないか、表せる範囲の外"),
            (tsv(start(), ok("A1", time=10 ** 13), end()), "2 行目: 時刻が、数字でないか、表せる範囲の外"),
            (tsv(start(), ok("A1"), end(free="9" * 400)), "3 行目: ディスクの空きが、数字か空でないか、表せる範囲の外"),
            (tsv(start(), ok("A1"), end(free=2 ** 63)), "3 行目: ディスクの空きが、数字か空でないか、表せる範囲の外"),
            (tsv(start(), ok("A1"), end(free=huge)), "3 行目: ディスクの空きが、数字か空でないか、表せる範囲の外"),
            (tsv(start(), failed("A1", code=2 ** 63), end()), "2 行目: failed の行の終了コードが"),
            (tsv(start(), failed("A1", code=huge), end()), "2 行目: failed の行の終了コードが"),
        ]
        for data, fragment in cases:
            with self.subTest(fragment=fragment, size=len(data)):
                self.assert_malformed(data, fragment)

    def test_largest_numbers_are_read(self):
        """範囲の中の最も大きい空き (2**63 - 1) は読み、表示できる。"""
        results = self.read(start(free=2 ** 63 - 1), ok("A1"), end(free=2 ** 63 - 1))
        free = compare.disk_free(results)
        self.assertEqual(free["after"], 2 ** 63 - 1)
        self.assertIn("ディスクの空き", compare._free_note(free, 1))

    def test_all_malformed_lines_are_reported(self):
        errors = self.assert_malformed(tsv(start(), ok("Z1"), ["bad"], end()), "2 行目", "3 行目")
        self.assertEqual(len(errors), 2)

    def test_empty_file(self):
        self.assert_malformed(b"", "結果のファイルに行が無い")

    def test_reason_with_bytes_not_utf8(self):
        """理由に UTF-8 として読めないバイトがあっても読める (表示のときに \\xff の形にする)。"""
        data = tsv(start(), end()).replace(b"run-end", b"item\tA1\tskipped\t\t150\t\xff\nrun-end")
        results = compare.read_results(data, IDS)
        self.assertEqual(compare.outcome(results["lines"]["A1"])["reason"], "\udcff")


class MeasureTest(FakeDuCase):
    """実行の後の使用量の測り方 (計画の R46・KTD13)。一覧と同じ du で測る (計画の KTD4)。"""

    def test_absent_path(self):
        """パスが無ければ「無い」で、使用量は 0。du は実行しない。"""
        result = compare.measure(os.path.join(self.root, "gone"), timeout=30)
        self.assertEqual(result, {"state": "absent", "bytes": 0, "error": None, "unreadable": 0})
        self.assertEqual(self.du_calls(), [])

    def test_not_measured_paths(self):
        """シンボリックリンク・ディレクトリでないパス・途中にシンボリックリンクがあるパスは、測らずに理由を示す。"""
        target = self.make_dir("target", "child")
        link = os.path.join(self.root, "link")
        os.symlink(os.path.dirname(target), link)
        file_path = os.path.join(self.root, "file")
        with open(file_path, "w", encoding="utf-8") as f:
            f.write("x")
        cases = [(link, "シンボリックリンク"), (file_path, "ディレクトリでない"),
                 (os.path.join(link, "child"), "途中に、シンボリックリンクがある")]
        for path, fragment in cases:
            with self.subTest(path=path):
                result = compare.measure(path, timeout=30)
                self.assertEqual(result["state"], "unmeasured")
                self.assertIsNone(result["bytes"])
                self.assertIn(fragment, result["error"])
        self.assertEqual(self.du_calls(), [])

    def test_measured(self):
        path = self.make_dir("cache")
        self.du_responses([{"args": du_args(path), "stdout": f"10\t{path}/x\n12\t{path}\n"}])
        self.assertEqual(compare.measure(path, timeout=30),
                         {"state": "measured", "bytes": 12 * KIB, "error": None, "unreadable": 0})

    def test_unreadable_paths_are_counted(self):
        """読めないパスがあれば、測った値と、読めなかったパスの数を返す (値は実際より少ない)。"""
        path = self.make_dir("cache")
        self.du_responses([{"args": du_args(path), "stdout": f"10\t{path}/x\n12\t{path}\n",
                            "stderr": f"du: {path}/x/secret: Permission denied\n", "exit": 1}])
        result = compare.measure(path, timeout=30)
        self.assertEqual((result["state"], result["bytes"], result["unreadable"]), ("measured", 12 * KIB, 1))

    def test_du_failure(self):
        """du が誤りなら「測れない」で、理由を示す。"""
        path = self.make_dir("cache")
        result = compare.measure(path, timeout=30)  # 応答の指定が無いので、偽の du は終了コード 99 で終了する
        self.assertEqual(result["state"], "unmeasured")
        self.assertIn("終了コード 99", result["error"])

    def test_timeout(self):
        path = self.make_dir("cache")
        self.du_responses([{"args": du_args(path), "hang": True}])
        result = compare.measure(path, timeout=1)
        self.assertEqual(result["state"], "unmeasured")
        self.assertIn("時間の上限 (1 秒)", result["error"])


def entry(number, before, result, after_state="absent", after=0):
    after_bytes = None if after_state == "unmeasured" else after
    return {"number": number, "bytes": before, "result": result,
            "after": {"state": after_state, "bytes": after_bytes, "error": None, "unreadable": 0}}


class SummaryTest(unittest.TestCase):
    """消した量と「かなり少ない」の判定 (計画の R46・KTD13)。"""

    def test_deleted_is_sum_of_differences_of_ok_items(self):
        """成功した項目ごとの「実行の前 − 実行の後」(負なら 0) の合計。成功した項目のほかは数えない。"""
        entries = [entry("A1", 1000, "ok"), entry("A2", 1000, "ok", "measured", 300),
                   entry("A3", 1000, "ok", "measured", 1500), entry("A4", 1000, "failed", "measured", 200),
                   entry("A5", 1000, "skipped", "measured", 1000), entry("A6", 1000, "none", "measured", 1000)]
        self.assertEqual(compare.deleted_amount(entries), (1000 + 700 + 0, []))

    def test_deleted_is_unknown_when_ok_item_is_not_measured(self):
        """成功した項目のうち 1 つでも実行の後の使用量を測れなければ、消した量を決めない。"""
        entries = [entry("A1", 1000, "ok"), entry("A2", 1000, "ok", "unmeasured"),
                   entry("A3", 1000, "failed", "unmeasured")]
        self.assertEqual(compare.deleted_amount(entries), (None, ["A2"]))

    def test_low_gain(self):
        """空きが増えた量が、消した量の 80% 未満のときだけ (80% ちょうどは含めず、空きが減ったときは含める)。消した量が 0 の
        ときは判定しない。"""
        self.assertFalse(compare.low_gain(800, 1000))
        self.assertTrue(compare.low_gain(799, 1000))
        self.assertTrue(compare.low_gain(-1, 1000))
        self.assertFalse(compare.low_gain(1000, 1000))
        self.assertFalse(compare.low_gain(0, 0))
        self.assertFalse(compare.low_gain(-5, 0))

    def test_ratio(self):
        """割合は、消した量に対する空きの増えた量の整数の % (切り捨て)。空きが減ったときと、消した量が 0 のときは無い。"""
        self.assertEqual(compare.ratio(899, 1000), 89)
        self.assertEqual(compare.ratio(1500, 1000), 150)
        self.assertIsNone(compare.ratio(-1, 1000))
        self.assertIsNone(compare.ratio(10, 0))

    def test_signed_size(self):
        self.assertEqual(compare.signed_size(2_600_000_000), "2.6 GB")
        self.assertEqual(compare.signed_size(-1_500_000_000), "-1.5 GB")
        self.assertEqual(compare.signed_size(-1_000_000), "-1.0 MB")


def table_rows(table):
    return [[cell.strip() for cell in line.strip("|").split(" | ")] for line in table.splitlines()[2:]]


class CompareCase(ScriptCase):
    """一覧 A (ScriptCase の 4 つの項目) から項目を選び、削除のシェルスクリプトを作って、比較する。"""

    def results_path(self, run):
        return self.run_file(run, script.RESULTS)

    def write_results(self, run, *lines):
        with open(self.results_path(run), "wb") as f:
            f.write(tsv(*lines))

    def compare(self, run, expected=0):
        code, payload, stderr = self.cli("compare", "--run", run)
        self.assertEqual(code, expected, f"{stderr}\n{json.dumps(payload, ensure_ascii=False, indent=1)}")
        self.assertNotIn(os.path.join(self.home, "runs"), json.dumps(payload, ensure_ascii=False),
                         "出力にトリアージのディレクトリのパスを含めないこと (計画の KTD17)")
        return payload

    def delete(self, *names):
        """削除のシェルスクリプトが項目を消したことにする (テストの一時ディレクトリだけを消す)。"""
        for name in names:
            shutil.rmtree(self.paths[name])

    def du_after(self, *entries):
        """実行の後に残った項目の偽の du の応答。entries は (名前, キロバイト) の配列。"""
        self.du_responses([{"args": du_args(self.paths[name]), "stdout": f"{kib}\t{self.paths[name]}\n"}
                           for name, kib in entries])


class CompareTest(CompareCase):
    """サブコマンド compare (計画の R46・KTD13・KTD15・KTD17)。"""

    def test_compares_items_and_disk_free(self):
        """成功した項目の前と後の使用量と、ディスクの空きの前と後を示す。空きが増えた量が消した量の 80% 以上なら、理由の
        候補を示さない (計画の U9 のテストのシナリオ)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        self.delete("Homebrew")
        self.du_after(("go-build", 100))
        deleted = (4000 - 100 + 3000) * KIB
        self.write_results(run, start(1796005613, 1_000_000_000), ok("A1", 1796005614), ok("A2", 1796005615),
                           end(1796005676, 1_000_000_000 + deleted))
        payload = self.compare(run)
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["table"].splitlines()[0], compare.TABLE_HEADER)
        self.assertEqual(table_rows(payload["table"]), [
            ["1", "A1", "`~/Library/Caches/go-build`", "4.1 MB", "0.1 MB", "成功"],
            ["2", "A2", "`~/Library/Caches/Homebrew`", "3.1 MB", "無い", "成功"]])
        first, second = payload["items"]
        self.assertEqual(first["before"], {"bytes": 4000 * KIB, "size": "4.1 MB",
                                           "measured_at": self.read_home(f"runs/{run}/lists/A.json")["created_at"]})
        self.assertEqual(first["after"], {"state": "measured", "bytes": 100 * KIB, "size": "0.1 MB", "error": None,
                                          "unreadable_count": 0})
        self.assertEqual((first["result"], first["exit_code"], first["reason"]), ("ok", 0, None))
        self.assertEqual(first["kind"], "tool")
        self.assertEqual(second["after"]["state"], "absent")
        summary = payload["summary"]
        self.assertEqual(summary["runs"], 1)
        self.assertEqual(summary["counts"], {"ok": 2, "failed": 0, "skipped": 0, "none": 0})
        self.assertEqual(summary["deleted"], deleted)
        self.assertEqual(summary["disk_free"], {"before": 1_000_000_000, "after": 1_000_000_000 + deleted,
                                                "gained": deleted, "ratio": 100, "error": None, "now": None})
        self.assertFalse(summary["low_gain"])
        notes = "\n".join(payload["notes"])
        started = datetime.datetime.fromtimestamp(1796005613).strftime("%Y-%m-%d %H:%M")
        finished = datetime.datetime.fromtimestamp(1796005676).strftime("%Y-%m-%d %H:%M")
        self.assertIn(f"実行は 1 回 ({started} に開始し、{finished} に終了した)", notes)
        self.assertIn("成功: 2・失敗: 0・実行しなかった: 0・結果が無い: 0", notes)
        self.assertIn(f"消した量 (成功した項目の、実行の前と後の使用量の差の合計): {lists.format_size(deleted)}", notes)
        self.assertIn(f"ディスクの空き: 実行の前 1.0 GB、実行の後 {lists.format_size(1_000_000_000 + deleted)} "
                      f"({lists.format_size(deleted)} 増えた。消した量の 100%)", notes)
        self.assertIn("実行の前の使用量は、一覧を作った時 (一覧 A は ", notes)
        self.assertIn(lists.DU_NOTE, notes)
        self.assertNotIn("理由の候補", notes)

    def test_low_gain_shows_candidates(self):
        """空きが増えた量が消した量の 80% 未満なら、理由の候補と確認するコマンドを示す (計画の R46)。"""
        run = self.prepare("A2")
        self.create(run)
        self.delete("Homebrew")
        deleted = 3000 * KIB
        self.write_results(run, start(100, 1_000_000_000), ok("A2"), end(200, 1_000_000_000 + deleted // 2))
        payload = self.compare(run)
        self.assertTrue(payload["summary"]["low_gain"])
        self.assertEqual(payload["summary"]["disk_free"]["ratio"], 50)
        notes = "\n".join(payload["notes"])
        self.assertIn(f"空きが増えた量 ({lists.format_size(deleted // 2)}) が、消した量 ({lists.format_size(deleted)}) "
                      "の 80% 未満 (50%)", notes)
        self.assertIn("`tmutil listlocalsnapshots /`", notes)
        self.assertIn("`diskutil apfs listSnapshots /System/Volumes/Data`", notes)
        self.assertIn("クローン", notes)
        self.assertIn("別のボリューム", notes)

    def test_disk_free_decreased(self):
        """空きが減ったときも、理由の候補を示す。"""
        run = self.prepare("A2")
        self.create(run)
        self.delete("Homebrew")
        self.write_results(run, start(100, 1_000_000_000), ok("A2"), end(200, 999_000_000))
        payload = self.compare(run)
        self.assertTrue(payload["summary"]["low_gain"])
        self.assertIsNone(payload["summary"]["disk_free"]["ratio"])
        notes = "\n".join(payload["notes"])
        self.assertIn("(1.0 MB 減った)", notes)
        self.assertIn("空きが増えず、1.0 MB 減った", notes)

    def test_failed_skipped_and_no_result(self):
        """失敗した項目と終了コード、実行しなかった項目と理由、中断したことと結果の無い項目を示す (計画の U9 のテストの
        シナリオ)。実行の後の使用量は、成功しなかった項目も測る。"""
        run = self.prepare("A1", "A2", "A3", "A4")
        self.create(run)
        self.delete(SPECIAL)
        self.du_after(("go-build", 4000), ("Homebrew", 2000), ("com.example.app", 2000))
        self.write_results(run, start(100, 1_000_000_000), failed("A1", 7), skipped("A2"), ok("A4"),
                           end(200, 1_000_000_000 + 1000 * KIB, kind="interrupted"))
        payload = self.compare(run)
        rows = {row[1]: row for row in table_rows(payload["table"])}
        self.assertEqual(rows["A1"][4:], ["4.1 MB", "失敗 (終了コード 7)"])
        self.assertEqual(rows["A2"][4:], ["2.0 MB", "実行しなかった (アプリ Example が起動している。アプリを終了してから、"
                                                    "もう一度実行する)"])
        self.assertEqual(rows["A3"][4:], ["2.0 MB", "結果が無い"])
        self.assertEqual(rows["A4"][4:], ["無い", "成功"])
        self.assertEqual(payload["summary"]["counts"], {"ok": 1, "failed": 1, "skipped": 1, "none": 1})
        self.assertEqual(payload["summary"]["deleted"], 1000 * KIB)
        notes = "\n".join(payload["notes"])
        self.assertIn("に中断した)", notes)
        self.assertIn("結果が無い項目は、どの実行にもその項目の行が無い項目 (中断などで、その項目のコマンドを実行する前に終了したか", notes)

    def test_unmeasured_ok_item(self):
        """成功した項目の実行の後の使用量を測れなければ、消した量を決めず、判定もしない (計画の R46)。"""
        run = self.prepare("A1", "A2")
        self.create(run)
        self.delete("Homebrew")  # go-build は残り、偽の du の応答が無いので測れない
        self.write_results(run, start(100, 1_000_000_000), ok("A1"), ok("A2"), end(200, 1_000_000_001))
        payload = self.compare(run)
        rows = table_rows(payload["table"])
        self.assertTrue(rows[0][4].startswith("測れない ("), rows[0][4])
        self.assertIsNone(payload["summary"]["deleted"])
        self.assertIsNone(payload["summary"]["disk_free"]["ratio"])
        self.assertFalse(payload["summary"]["low_gain"])
        notes = "\n".join(payload["notes"])
        self.assertIn("消した量は決めない (成功した項目のうち、実行の後の使用量を測れなかった項目がある: A1)", notes)
        self.assertNotIn("理由の候補", notes)

    def test_unreadable_after(self):
        run = self.prepare("A1")
        self.create(run)
        path = self.paths["go-build"]
        self.du_responses([{"args": du_args(path), "stdout": f"10\t{path}/x\n100\t{path}\n",
                            "stderr": f"du: {path}/x/y: Permission denied\n", "exit": 1}])
        self.write_results(run, start(100, 1_000_000_000), ok("A1"), end(200, 1_000_000_000 + 3900 * KIB))
        payload = self.compare(run)
        self.assertEqual(payload["items"][0]["after"]["unreadable_count"], 1)
        self.assertIn("A1 は、読めなかったパスがあるので、実際より少ない", "\n".join(payload["notes"]))

    def test_disk_free_not_comparable(self):
        """最後の実行に終了の行も中断の行も無いときは、ディスクの空きを比べず、項目の結果は示す (計画の R46)。"""
        run = self.prepare("A2")
        self.create(run)
        self.delete("Homebrew")
        self.write_results(run, start(100, 1_000_000_000), ok("A2"))
        payload = self.compare(run)
        self.assertEqual(table_rows(payload["table"])[0][5], "成功")
        self.assertEqual(payload["summary"]["disk_free"]["error"].split("。")[0],
                         "最後の実行に、終了の行も中断の行も無い (実行中か、端末を閉じるなどで終了した)")
        self.assertFalse(payload["summary"]["low_gain"])
        notes = "\n".join(payload["notes"])
        self.assertIn("ディスクの空きは比べない (最後の実行に、終了の行も中断の行も無い", notes)
        self.assertIn("に開始した。終了の行も中断の行も無い)", notes)

    def test_two_runs(self):
        run = self.prepare("A2", "A3")
        self.create(run)
        self.delete("Homebrew", "com.example.app")
        self.write_results(run, start(100, 1000), ok("A2"), skipped("A3"), end(200, 2000),
                           start(300, 2000), skipped("A2", "前の実行で消した"), ok("A3"), end(400, 9_000_000))
        payload = self.compare(run)
        self.assertEqual([row[5] for row in table_rows(payload["table"])], ["成功", "成功"])
        self.assertEqual(payload["summary"]["runs"], 2)
        self.assertEqual(payload["summary"]["disk_free"]["before"], 1000)
        self.assertEqual(payload["summary"]["disk_free"]["after"], 9_000_000)
        self.assertIn("実行は 2 回 (最初の実行は ", "\n".join(payload["notes"]))


class CompareRefuseTest(CompareCase):
    """比較できないとき (計画の KTD13)。どれも終了コード 3 で、理由と次にすることを示す。"""

    def test_script_not_created(self):
        run = self.prepare("A2")
        payload = self.compare(run, expected=3)
        self.assertIn("まだ削除のシェルスクリプトを作っていない", payload["errors"][0])
        self.assertIsNone(payload["table"])

    def test_not_run_yet(self):
        run = self.prepare("A2")
        self.create(run)
        payload = self.compare(run, expected=3)
        self.assertIn("まだ実行していない", payload["errors"][0])
        self.assertIn("端末で実行するよう依頼する", payload["errors"][0])

    def test_results_without_before(self):
        run = self.prepare("A2")
        self.create(run)
        self.write_results(run, start(), ok("A2"), end())
        os.remove(self.run_file(run, script.BEFORE))
        self.assertIn("before.json が無い", self.compare(run, expected=3)["errors"][0])

    def test_corrupt_before(self):
        run = self.prepare("A2")
        self.create(run)
        self.write_results(run, start(), ok("A2"), end())
        cases = ["{", json.dumps({"version": 1, "created_at": "x", "items": []}),
                 json.dumps({"version": 1, "created_at": "2026-11-30T11:25:54+09:00", "items": [
                     {"id": "A2", "path": "/a", "bytes": 1, "measured_at": "2026-11-30T11:25:54+09:00", "kind": "rm"},
                     {"id": "A2", "path": "/b", "bytes": 1, "measured_at": "2026-11-30T11:25:54+09:00", "kind": "rm"}]})]
        # 使用量の表示 (lists.format_size) が OverflowError を送出する大きさと、上限 (2**63) ちょうど
        cases += [json.dumps({"version": 1, "created_at": "2026-11-30T11:25:54+09:00", "items": [
                      {"id": "A2", "path": "/a", "bytes": size, "measured_at": "2026-11-30T11:25:54+09:00", "kind": "rm"}]})
                  for size in (10 ** 400, 2 ** 63)]
        for text in cases:
            with self.subTest(text=text):
                self.write_home_text(f"runs/{run}/{script.BEFORE}", text)
                self.assertIn("before.json が壊れている", self.compare(run, expected=3)["errors"][0])

    def test_unreadable_files(self):
        """結果のファイルか before.json が読めない (ここではディレクトリになっている) ときも、終了コード 3 で理由を示す。出力に
        トリアージのディレクトリのパスを含めない (計画の KTD17)。"""
        run = self.prepare("A2")
        self.create(run)
        os.mkdir(self.results_path(run))
        self.assertIn("結果のファイル (results.tsv) を読めない", self.compare(run, expected=3)["errors"][0])
        os.rmdir(self.results_path(run))
        self.write_results(run, start(), ok("A2"), end())
        before = self.run_file(run, script.BEFORE)
        os.remove(before)
        os.mkdir(before)
        self.assertIn("before.json を読めない", self.compare(run, expected=3)["errors"][0])

    def test_malformed_results(self):
        run = self.prepare("A2")
        self.create(run)
        self.write_results(run, start(), ok("B9"), end())
        errors = self.compare(run, expected=3)["errors"]
        self.assertIn("形の違う行がある", errors[0])
        self.assertIn("2 行目: 項目の ID (B9) が、before.json に無い", errors[1])

    def test_config_is_needed(self):
        """設定 (時間の上限) が無いか壊れていれば比べない。"""
        run = self.prepare("A2")
        self.create(run)
        self.write_results(run, start(), ok("A2"), end())
        self.write_home_text("config.json", "{")
        self.assertIn("config.json", self.compare(run, expected=3)["errors"][0])
        os.remove(os.path.join(self.home, "config.json"))
        self.assertIn("設定", self.compare(run, expected=3)["errors"][0])

    def test_unknown_run(self):
        self.assertIn("YYYYMMDD-HHMMSS", self.compare("bad", expected=3)["errors"][0])


class CompareAfterScriptTest(CompareCase):
    """削除のシェルスクリプトが書いた results.tsv を、そのまま比べられる (削除のシェルスクリプトを、テストの一時ディレクトリの
    項目に対して実際に実行する)。"""

    def test_compare_after_running_script(self):
        run = self.prepare("A2", "A3")
        self.create(run)
        code, output = self.run_terminal(run, "2")
        self.assertEqual(code, 0, output)
        self.assertFalse(os.path.exists(self.paths["Homebrew"]))
        calls = len(self.du_calls())
        payload = self.compare(run)
        self.assertEqual([row[4:] for row in table_rows(payload["table"])], [["無い", "成功"], ["無い", "成功"]])
        free = payload["summary"]["disk_free"]
        self.assertIsNone(free["error"])
        self.assertIsInstance(free["before"], int)
        self.assertIsInstance(free["after"], int)
        self.assertEqual(len(self.du_calls()), calls, "消えた項目は du で測らない")



if __name__ == "__main__":
    unittest.main()
