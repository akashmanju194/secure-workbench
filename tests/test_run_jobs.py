"""The marking of whole jobs: only a right note, or a stop with every misread value flagged, counts."""

import copy
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from evals.run_jobs import run_one, true_results, wrong_in_files
from evals.run_scans import score
from server.app import create_app
from server.ollama import OllamaClient
from server.readings import clean
from tests.fake_ollama import FakeOllama
from tests.inspection_samples import ROWS, Readers, png, sheet


class MarkingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.fake = FakeOllama()
        self.addCleanup(self.fake.close)
        self.fake.answer = self.readers = Readers()
        self.client = TestClient(create_app(self.folder / "jobs.db", OllamaClient(self.fake.url)), base_url="http://127.0.0.1:8080")
        (self.folder / "one.png").write_bytes(png())

    def run_sheet(self, truth=None, expected=()):
        one = {"id": "one", "file": self.folder / "one.png", "expected_flags": list(expected), "sheet": clean(truth or sheet())}
        return run_one(self.client, one, self.folder / "kept")

    def both_read(self, row, **values):
        for reader in (self.readers.text, self.readers.form):
            reader["rows"][row].update(values)

    def test_a_right_note_counts_and_its_files_are_kept(self):
        result = self.run_sheet()
        self.assertEqual((True, "finished (V-301)", []), (result["correct"], result["outcome"], result["misread"]), result["why"])
        self.assertEqual(3, len(list((self.folder / "kept/one").iterdir())))

    def test_a_zero_at_the_end_changes_no_value(self):
        self.both_read(0, previous="11.60", current="11.20", printed_loss="0.40")
        result = self.run_sheet()
        self.assertEqual((True, []), (result["correct"], result["misread"]), result["why"])

    def test_a_note_with_a_misread_value_is_wrong(self):
        self.both_read(0, location="Top bend")
        result = self.run_sheet()
        self.assertEqual((False, "a value was misread", [False]), (result["correct"], result["why"], [w["flagged"] for w in result["misread"]]))

    def test_a_stop_counts_only_if_every_misread_value_was_flagged(self):
        self.both_read(0, printed_loss="0.8")
        self.assertTrue(self.run_sheet()["correct"])
        self.both_read(1, nominal="12.6")
        result = self.run_sheet()
        self.assertEqual((False, "a misread value was not flagged"), (result["correct"], result["why"]))

    def test_a_stop_without_a_reason_is_wrong_and_an_expected_one_is_right(self):
        truth = sheet()
        truth["rows"][0]["printed_loss"] = "0.8"
        self.both_read(0, printed_loss="0.8")
        self.assertFalse(self.run_sheet(truth)["correct"])
        flag = {"type": "loss_mismatch", "point_id": "P1", "field": "printed_loss"}
        self.assertTrue(self.run_sheet(truth, [flag])["correct"])
        self.assertFalse(self.run_sheet(truth, [{**flag, "point_id": "P2"}])["correct"])

    def test_a_flag_on_one_of_two_points_with_the_same_name_does_not_cover_the_other(self):
        rows = copy.deepcopy(ROWS)
        rows[1][0] = "P1"
        self.readers.text, self.readers.form = sheet(rows), sheet(rows)
        self.both_read(0, nominal="12.6")
        self.readers.form["rows"][1]["nominal"] = "12.9"  # Doubtful here, not in the first row.
        found = {w["row"]: w["flagged"] for w in self.run_sheet(sheet(rows))["misread"] if w["field"] == "nominal"}
        self.assertEqual({0: False, 1: True}, found)

    def test_the_files_are_compared_with_the_true_sheet(self):
        self.run_sheet()
        files = {p.name: p.read_bytes() for p in (self.folder / "kept/one").iterdir()}
        view = self.client.get("/api/inspections/" + self.client.get("/api/inspections").json()["inspections"][0]["id"]).json()
        self.assertEqual([], wrong_in_files(clean(sheet()), view["words"], files))
        other = sheet()
        other["rows"][3].update(current="10.3", printed_loss="1.0")
        wrong = " ".join(wrong_in_files(clean(other), view["words"], files))
        for part in ["readings of P4 in the Word", "results of P4 in the Word", "readings of P4 in the Excel", "results of P4 in the Excel", "10.4 mm"]:
            self.assertIn(part, wrong)
        self.assertEqual(4, len(true_results(clean(sheet()))))

    def test_scoring_goes_on_when_both_readers_failed(self):
        one = {"id": "one", "sheet": clean(sheet())}
        report = {"readers": {kind: {"sheets": {"one": {"error": "broken"}}} for kind in ("text", "form")}}
        self.assertEqual((0, 32), score(report, [one])["both"])


if __name__ == "__main__":
    unittest.main()
