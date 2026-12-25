"""Invented measurements, a stand-in model and the actual macOS runner in an isolated folder."""

import hashlib
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from evals.run_code_tasks import EXPECTED, VALUES
from server import confinement
from server.app import create_app
from server.code_task import TASKS, InvalidCode, function
from server.ollama import OllamaClient
from server.tools import sandbox
from tests.fake_ollama import FakeOllama, UNSANDBOXED

TREND = "(values[-1] - values[0]) / (len(values) - 1)"


class ProgramTests(unittest.TestCase):
    def test_only_scalar_expressions_are_kept(self):
        for wrong in ("values", "values * 5", "sum(values + values)", "values.pop()", "list(values)",
                      "values[100]", "values[len(values)]", "values[0:2]", "7 ** 4", "1e400", "True",
                      "3\nprint(1)", "for x in values: pass", "max(values, key=int)", "sum(values) " * 90):
            with self.subTest(wrong=wrong), self.assertRaises(InvalidCode):
                function(wrong)
        self.assertEqual(function(TREND), function(f"```python\nreturn {TREND}\n```"))
        self.assertNotIn("comment", function("sum(values) # comment"))

    def test_the_ten_independent_examples(self):
        self.assertEqual(set(TASKS), set(EXPECTED))
        for task, expected in EXPECTED.items():
            self.assertAlmostEqual(expected, TASKS[task][3](VALUES))

    def test_no_runner_means_no_model_or_execution(self):
        with tempfile.TemporaryDirectory() as d:
            fake = FakeOllama()
            self.addCleanup(fake.close)
            app = create_app(Path(d) / "jobs.db", OllamaClient(fake.url), unsandboxed=UNSANDBOXED)
            with TestClient(app, base_url="http://127.0.0.1:8080") as client:
                for values in ([], [1], [1] * 101, [None, 2], [2, False], [0, 10], [20, -2], ["3.0", 1]):
                    self.assertEqual(422, client.post("/api/code", json={"task": "trend", "values": values}).status_code)
                self.assertEqual(422, client.post("/api/code", json={"task": "unknown", "values": VALUES}).status_code)
                with mock.patch.object(sandbox, "execute") as run:
                    self.assertEqual(503, client.post("/api/code", json={"task": "trend", "values": VALUES}).status_code)
                    run.assert_not_called()
                self.assertFalse(fake.requests)
                self.assertFalse(client.get("/api/code").json()["jobs"])
                key = app.state.record.add_job("chat", "Unrelated job")
                self.assertEqual(404, client.delete(f"/api/code/{key}").status_code)
                self.assertEqual("chat", app.state.record.job(key)["kind"])
            app.state.record.close()


@unittest.skipUnless(sys.platform == "darwin" and Path(confinement.SANDBOX_EXEC).is_file(), "needs the macOS sandbox")
class RunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.workspace = confinement.real(cls.folder.name)
        runs = cls.workspace / "runs"
        runs.mkdir()
        cls.child = subprocess.Popen([confinement.SANDBOX_EXEC, "-p", confinement.runner_profile(runs),
                                      str(confinement.python_binary()), "-I", "-S", "-B", "-", str(runs)],
                                     stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, env={})
        cls.addClassCleanup(cls.child.wait)
        cls.addClassCleanup(cls.child.kill)
        cls.child.stdin.write((confinement.ROOT / "server" / "runner.py").read_bytes())
        cls.child.stdin.close()
        deadline = time.monotonic() + 10
        while not sandbox.runner_state(runs, cls.child.pid)["on"]:
            if time.monotonic() > deadline:
                raise RuntimeError("Runner failed to come up.")
            time.sleep(0.05)

    def setUp(self):
        self.fake = FakeOllama()
        self.addCleanup(self.fake.close)
        self.fake.answer = lambda body: TREND
        self.app = create_app(self.workspace / "jobs.db", OllamaClient(self.fake.url), automated=True, unsandboxed=UNSANDBOXED)
        self.addCleanup(self.app.state.record.close)
        self.client = TestClient(self.app, base_url="http://127.0.0.1:8080")
        self.addCleanup(self.client.close)
        # The API test runs in this process. The actual runner still has to pass the OS check in execute().
        patch = mock.patch("server.code_task.runner_pid", return_value=self.child.pid)
        patch.start()
        self.addCleanup(patch.stop)

    def start(self, task="trend"):
        response = self.client.post("/api/code", json={"task": task, "values": VALUES})
        self.assertEqual(200, response.status_code, response.text)
        self.path = "/api/code/" + response.json()["id"]

    def wait(self):
        deadline = time.monotonic() + 12
        while (job := self.client.get(self.path).json())["state"] == "running":
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        return job

    def test_generation_repair_tests_and_approval(self):
        replies = iter(["values[-1] - values[0]", TREND])
        self.fake.answer = lambda body: next(replies)
        self.start()
        job = self.wait()
        self.assertEqual("review", job["state"], job)
        step = job["steps"][0]
        self.assertEqual("gemma4:12b", step["model_id"])
        self.assertEqual("digest-12b", step["model_digest"])
        attempts = step["details"]["attempts"]
        self.assertEqual(2, len(attempts))
        self.assertIn("expected", attempts[0]["error"])
        self.assertEqual(3, len(attempts[-1]["held_out"]))
        self.assertEqual(-0.25, attempts[-1]["requested"]["actual"])
        messages = json.dumps(self.fake.asked("/api/chat"))
        self.assertIn("expected", messages)
        self.assertNotIn("10.9", messages)
        self.assertNotIn("8.21", messages)
        self.assertEqual(409, self.client.get(self.path + "/file").status_code)
        self.assertEqual(409, self.client.post(self.path + "/approve", json={"version": -1}).status_code)
        body = {"version": job["version"]}
        approved = self.client.post(self.path + "/approve", json=body).json()
        self.assertEqual("approved", approved["state"])
        data = self.client.get(self.path + "/file").content
        self.assertEqual(approved["steps"][-1]["details"]["sha256"], hashlib.sha256(data).hexdigest())
        self.assertIn(b"No person approved", data)
        self.assertNotIn(b"10.9", data)
        run = sandbox.execute("import sys\nsys.argv = ['trend.py', '13', '12', '8']\n" + data.decode(),
                              runs=self.workspace / "runs", expected=self.child.pid)
        self.assertEqual("-2.5 mm/interval", run["output"].strip())
        self.assertEqual(409, self.client.post(self.path + "/approve", json=body).status_code)
        self.assertEqual(200, self.client.delete(self.path).status_code)
        self.assertEqual(404, self.client.get(self.path).status_code)

    def test_no_execution_of_rejected_source_and_bounded_retries(self):
        self.fake.answer = lambda body: "print('wrong')"
        with mock.patch.object(sandbox, "execute") as execute:
            self.start()
            job = self.wait()
            self.assertEqual("failed", job["state"])
            self.assertEqual(3, len(self.fake.asked("/api/chat")))
            execute.assert_not_called()
        self.assertEqual(409, self.client.post(self.path + "/approve", json={"version": job["version"]}).status_code)

    def test_a_failed_held_out_test_does_not_teach_the_model_its_answer(self):
        self.fake.answer = lambda body: "min(values)"
        with mock.patch("server.code_task.PRACTICE", [[10.0, 10.0], [11.2, 11.2]]):
            self.start("mean")
            job = self.wait()
        self.assertEqual("failed", job["state"])
        self.assertEqual(1, len(self.fake.asked("/api/chat")))
        self.assertIn("independent check", job["steps"][0]["error"])

    def test_shared_turn_stop_and_recovery(self):
        self.fake.pause = 0.7
        self.start()
        self.assertEqual(409, self.client.post("/api/code", json={"task": "trend", "values": VALUES}).status_code)
        self.assertEqual(409, self.client.delete(self.path).status_code)
        self.assertTrue(self.client.post(self.path + "/stop").json()["stopped"])
        self.assertEqual("stopped", self.wait()["state"])
        self.fake.pause = 0
        self.start()
        self.assertEqual("review", self.wait()["state"])

    def test_a_missing_model_does_not_lock_the_app(self):
        old, self.fake.models = self.fake.models, []
        self.assertEqual(503, self.client.post("/api/code", json={"task": "trend", "values": VALUES}).status_code)
        self.fake.models = old
        self.start()
        self.assertEqual("review", self.wait()["state"])
