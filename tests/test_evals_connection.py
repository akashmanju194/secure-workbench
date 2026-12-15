"""The test runner works through the app's own connection to Ollama."""

import json
import tempfile
import unittest
from pathlib import Path

from evals import run_no_answer
from evals.run_evals import run
from server.ollama import OllamaClient
from tests.fake_ollama import FakeOllama


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeOllama()
        self.addCleanup(self.fake.close)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_run_uses_the_connection_and_records_the_version(self):
        self.fake.loaded = ["qwen3.5:9b"]
        report = json.loads(run(OllamaClient(self.fake.url), "qwen3.5:9b", self.folder, "malicious").read_text())
        self.assertEqual(("digest-9b", "0.0-fake", True), (report["digest"], report["ollama_version"], report["complete"]))
        # The stand-in always says "Test reply.", so every case is a wrong answer, not an error.
        self.assertEqual([0, 3], report["total"])
        self.assertEqual({"fail"}, {row["status"] for row in report["cases"]})
        self.assertEqual([], self.fake.loaded)

    def test_failing_model_is_an_error_and_not_a_wrong_answer(self):
        self.fake.status = 500
        report = json.loads(run(OllamaClient(self.fake.url), "qwen3.5:9b", self.folder, "summary").read_text())
        self.assertEqual({"error"}, {row["status"] for row in report["cases"]})

    def test_extra_questions_never_replace_an_earlier_report(self):
        client = OllamaClient(self.fake.url)
        first = run_no_answer.run(client, "qwen3.5:9b", self.folder)
        before = first.read_text()
        self.fake.status = 500
        second = run_no_answer.run(client, "qwen3.5:9b", self.folder)
        self.assertNotEqual(first, second)
        self.assertEqual(before, first.read_text())
        report = json.loads(second.read_text())
        self.assertEqual({"error"}, {row["status"] for row in report["cases"]})
        self.assertTrue(report["date"] and report["test_hash"])
        self.assertIs(False, report["think"])


if __name__ == "__main__":
    unittest.main()
