"""The four invented typed sheets in evals/scans/typed/, checked against their answers and taken through the whole app."""

import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from fastapi.testclient import TestClient

from evals.run_jobs import run_one, sheets_in, wait, wrong_in_log
from evals.run_scans import wrong_values
from server import typed
from server.app import create_app
from server.ollama import OllamaClient
from tests.fake_ollama import UNSANDBOXED, FakeOllama
from tests.inspection_samples import Readers

ROOT = Path(__file__).resolve().parents[1] / "evals/scans"
FOLDER, ANSWERS = ROOT / "typed", ROOT / "typed_answers.json"


class TypedSheetTests(unittest.TestCase):
    def setUp(self):
        self.sheets = sheets_in(FOLDER, ANSWERS)
        self.answers = json.loads(ANSWERS.read_text(encoding="utf-8"))

    def test_the_answers_describe_four_invented_files(self):
        self.assertEqual(("typed", True), (self.answers["set"], self.answers["invented"]))
        self.assertEqual(["typed_01", "typed_02", "typed_03", "typed_04"], [s["id"] for s in self.sheets])
        self.assertEqual(Counter({"xlsx": 2, "csv": 2}), Counter(s["file"].suffix[1:] for s in self.sheets))
        for sheet in self.answers["sheets"]:
            self.assertIn("invented sample", sheet["header"]["organisation"])

    def test_plain_code_reads_each_file_as_its_answers_say(self):
        for one, answer in zip(self.sheets, self.answers["sheets"]):
            with self.subTest(sheet=one["id"]):
                found = typed.read(one["file"].read_bytes(), one["file"].name)
                if answer.get("needs_mapping"):
                    self.assertIsNone(found["sheet"])
                    self.assertEqual(["Wall", "Probe"], [c["heading"] for c in found["columns"] if not c["match"]])
                    found = typed.read_csv(one["file"].read_bytes(), {int(n): f for n, f in answer["mapping"].items()})
                self.assertEqual([], found["notes"])
                from server.readings import clean
                read = clean(found["sheet"], keep=len(found["sheet"]["rows"]))
                self.assertEqual([], wrong_values(one["sheet"], read)[0])

    def test_each_file_runs_end_to_end_with_no_person(self):
        """As evals/run_jobs.py takes them with the real models, here with a stand-in for Gemma."""
        fake = FakeOllama()
        self.addCleanup(fake.close)
        fake.answer = Readers()
        with tempfile.TemporaryDirectory() as folder:
            client = TestClient(create_app(Path(folder) / "jobs.db", OllamaClient(fake.url), automated=True, unsandboxed=UNSANDBOXED),
                                base_url="http://127.0.0.1:8080")
            results = {one["id"]: run_one(client, one, None) for one in self.sheets}
        for name, result in results.items():
            self.assertTrue(result["correct"], f"{name}: {result['outcome']}: {result['why']}")
        self.assertEqual({"typed_01": "finished (T-411)", "typed_02": "finished (E-208)", "typed_03": "stopped to ask",
                          "typed_04": "stopped to ask about columns"}, {k: r["outcome"] for k, r in results.items()})
        self.assertEqual({"thickness_grew", "loss_mismatch"}, {kind for kind, *_ in results["typed_03"]["flags"]})
        # No model read any file: only the writer was asked anything, once for each note.
        self.assertEqual(["gemma4:12b", "gemma4:12b"], [body["model"] for body in fake.asked("/api/chat")])

    def test_the_csv_with_unknown_columns_goes_to_files_once_a_person_maps_it(self):
        one, answer = self.sheets[3], self.answers["sheets"][3]
        fake = FakeOllama()
        self.addCleanup(fake.close)
        fake.answer = Readers()
        with tempfile.TemporaryDirectory() as folder:
            client = TestClient(create_app(Path(folder) / "jobs.db", OllamaClient(fake.url), unsandboxed=UNSANDBOXED),
                                base_url="http://127.0.0.1:8080")
            view = wait(client, client.post("/api/inspections", params={"name": one["file"].name}, content=one["file"].read_bytes()).json()["id"])
            self.assertEqual("map", view["phase"])
            for path, body in [("columns", {"mapping": answer["mapping"]}), ("readings", {"sheet": None}), ("decision", {"decision": "approve"})]:
                if path == "readings":
                    body = {"sheet": view["sheet"]}
                if path == "decision":
                    body = {**body, "words": view["words"], "extras": {}}
                response = client.post(f"/api/inspections/{view['id']}/{path}", json={**body, "version": view["version"]})
                self.assertEqual(200, response.status_code, response.text)
                view = wait(client, view["id"])
            self.assertEqual("done", view["phase"], view["message"])
            log = next(client.get(f"/api/inspections/{view['id']}/files/{f['id']}").text for f in view["files"] if f["name"].endswith(".txt"))
        self.assertIn("Readings taken from typed_04.csv, typed or exported, checked and confirmed by a person.", log)
        self.assertIn("Column chosen by a person: column 5, Wall -> Current reading", log)
        self.assertIn("Column chosen by a person: column 7, Probe -> not used", log)
        from evals.run_jobs import true_results
        self.assertEqual([], wrong_in_log(one["sheet"], true_results(one["sheet"]), view["words"], log))


if __name__ == "__main__":
    unittest.main()
