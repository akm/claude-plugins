"""テストで偽の docker (ファイル `disk-usage-triage/tests/fakebin/docker`) を使うための補助。

偽の docker を起動するシェルスクリプト (名前は docker) を作るディレクトリを、環境変数 PATH の先頭に足す。偽の docker は、Docker
の状態を書いた JSON のファイル (環境変数 FAKE_DOCKER_STATE) から出力を作り、削除のコマンドでその状態を書き換える。状態の
初めの値は、固定データ (ディレクトリ `disk-usage-triage/tests/fixtures/docker/`) から作る。

偽の docker は、テストを実行している Python (`sys.executable`) で起動する。偽の du (ファイル `disk-usage-triage/tests/fakedu_case.py`)
と同じく、PATH の `python3` が asdf の shim のとき、テストが環境変数 HOME を一時ディレクトリに変えているので、shim が版を決め
られずに起動に失敗するため。
"""

import json
import os
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FAKE_DOCKER = os.path.join(HERE, "fakebin", "docker")
FIXTURES = os.path.join(HERE, "fixtures", "docker")
ENGINE_ID = "6f2c1d0e-8a4b-4c3d-9e7f-0a1b2c3d4e5f"  # 固定データの Docker Engine の ID (公開してよい値)

_ENV_KEYS = ("PATH", "FAKE_DOCKER_STATE", "FAKE_DOCKER_LOG")


def _read(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


def initial_state():
    """固定データから作った、偽の docker の状態の初めの値。"""
    return {"version": json.loads(_read("version.json")), "engine_id": ENGINE_ID,
            "df": json.loads(_read("system-df.json")),
            "images": [json.loads(line) for line in _read("image-ls.jsonl").splitlines() if line.strip()],
            "volumes": json.loads(_read("volume-inspect.json")),
            "containers": json.loads(_read("container-inspect.json")), "fail": {}, "hang": []}


class FakeDocker:
    """偽の docker の状態のファイルと、受けた引数の記録のファイル。root の下にファイルを作る。"""

    def __init__(self, root):
        self.state_file = os.path.join(root, "docker-state.json")
        self.log_file = os.path.join(root, "docker-log.jsonl")
        self.bin = os.path.join(root, "fake-docker-bin")
        os.makedirs(self.bin, exist_ok=True)
        command = os.path.join(self.bin, "docker")
        with open(command, "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(FAKE_DOCKER)} "$@"\n')
        os.chmod(command, 0o755)
        self.write(initial_state())

    def state(self):
        with open(self.state_file, encoding="utf-8") as f:
            return json.load(f)

    def write(self, state):
        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)

    def update(self, change):
        """状態を読み、change (状態を受け取って書き換える関数) を呼んで書き戻す。"""
        state = self.state()
        change(state)
        self.write(state)

    def calls(self):
        """受けた引数の配列の配列。"""
        if not os.path.exists(self.log_file):
            return []
        with open(self.log_file, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def env(self):
        """削除のシェルスクリプトに渡す環境変数。"""
        return {"FAKE_DOCKER_STATE": self.state_file, "FAKE_DOCKER_LOG": self.log_file}


class FakeDockerMixin:
    """setUp で偽の docker を用意し、環境変数 PATH の先頭に足す。self.root (クラス TriageCase の一時ディレクトリ) を使う。"""

    def setUp(self):
        super().setUp()
        self._docker_saved = {k: os.environ.get(k) for k in _ENV_KEYS}
        self.docker = FakeDocker(self.root)
        os.environ["PATH"] = self.docker.bin + os.pathsep + os.environ.get("PATH", "")
        os.environ.update(self.docker.env())

    def tearDown(self):
        for k, v in self._docker_saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        super().tearDown()
