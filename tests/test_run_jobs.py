"""The marking of whole jobs: a sheet without a problem needs a right note, and one with a problem needs its flags."""

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl
from docx import Document
from fastapi.testclient import TestClient

from evals.run_jobs import ROOT, checked_files, claimed, main, mark_again, run_one, sheets_in, summary, wait, wrong_in_files
from evals.run_scans import rows_beside, score, wrong_values
from server.app import create_app
from server.ollama import OllamaClient
from server.readings import clean
from tests.fake_ollama import UNSANDBOXED, FakeOllama
from tests.inspection_samples import ROWS, Readers, png, sheet


class MarkingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.fake = FakeOllama()
        self.addCleanup(self.fake.close)
        self.fake.answer = self.readers = Readers()
        self.client = TestClient(create_app(self.folder / "jobs.db", OllamaClient(self.fake.url), automated=True, unsandboxed=UNSANDBOXED), base_url="http://127.0.0.1:8080")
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

    def test_a_stop_caused_by_a_misreading_is_wrong_even_when_it_was_flagged(self):
        self.both_read(0, printed_loss="0.8")
        result = self.run_sheet()
        self.assertEqual((False, "the sheet has no problem, but the app misread it and stopped", [True]),
                         (result["correct"], result["why"], [w["flagged"] for w in result["misread"]]))

    def test_a_real_problem_needs_its_flag_and_every_misread_value_flagged(self):
        truth = sheet()
        truth["rows"][0]["printed_loss"] = "0.8"
        self.both_read(0, printed_loss="0.8")
        flag = {"type": "loss_mismatch", "point_id": "P1", "field": "printed_loss"}
        self.both_read(1, nominal="12.6")
        result = self.run_sheet(truth, [flag])
        self.assertEqual((False, "a misread value was not flagged"), (result["correct"], result["why"]))

    def test_with_two_points_of_one_name_the_flag_must_be_on_the_right_row(self):
        rows = copy.deepcopy(ROWS)
        rows[1][0] = "P1"
        truth = sheet(rows)
        truth["rows"][1]["printed_loss"] = "0.2"
        wanted = [{"type": "duplicate_point", "point_id": "P1", "row": 2, "field": "point_id"},
                  {"type": "loss_mismatch", "point_id": "P1", "row": 2, "field": "printed_loss"}]
        self.readers.text, self.readers.form = copy.deepcopy(truth), copy.deepcopy(truth)
        self.assertTrue(self.run_sheet(truth, wanted)["correct"])
        wanted[1]["row"] = 1
        result = self.run_sheet(truth, wanted)
        self.assertEqual((False, ["loss_mismatch at P1, row 1, printed_loss"]), (result["correct"], result["missing_flags"]))
        with self.assertRaisesRegex(ValueError, "which row P1 is"):  # The name alone is not enough.
            self.run_sheet(truth, [{k: v for k, v in wanted[1].items() if k != "row"}])

    def test_rows_are_matched_by_their_place_and_not_only_by_name(self):
        rows = copy.deepcopy(ROWS)
        rows[2][0] = "P1"  # The first and the third point share a name, and the reader left out the first.
        truth, read = clean(sheet(rows)), clean(sheet(rows[1:]))
        self.assertEqual([None, 0, 1, 2], [n for _, n in rows_beside(truth["rows"], read["rows"])])
        self.assertEqual({"missing"}, {w["row"] for w in wrong_values(truth, read)[0]})
        read = clean(sheet([ROWS[1], ROWS[0], *ROWS[2:]]))  # Two rows the other way round are still the same rows.
        self.assertEqual([], wrong_values(clean(sheet()), read)[0])

    def test_rows_with_one_name_are_never_matched_past_each_other(self):
        rows = [["P1", "Top", "12.0", "11.6", "11.2", "0.4"], ["P1", "Side", "14.0", "13.3", "12.6", "0.4"], ["P1", "Side", "16", "15.1", "14.8", "0.3"]]
        truth = clean(sheet(rows))
        self.assertTrue(wrong_values(truth, clean(sheet([rows[0], rows[2], rows[1]])))[0])
        # Two points with the same readings but their own names are the same points in any order.
        rows = [["P1", *rows[0][1:]], ["P2", *rows[0][1:]]]
        self.assertEqual([], wrong_values(clean(sheet(rows)), clean(sheet(rows[::-1])))[0])

    def test_only_what_is_said_to_be_done_is_a_claim(self):
        for claim in ["The inspector confirms the readings.", "Before filing, the supervisor checked and approved the note.", "The note was approved.",
                      "It is not disputed that a person approved the note.", "If in doubt consult the engineer who approved the note.",
                      "Ask the person that has already confirmed the readings."]:
            self.assertTrue(claimed(claim), claim)
        for plain in ["A qualified engineer should review the method before the note is approved.", "The calculation should be reviewed by a person.",
                      "The readings should be checked and approved.", "If approved, file the record.", "Approval is sought to accept the readings."]:
            self.assertEqual([], claimed(plain), plain)

    def test_a_flag_on_a_point_without_a_name_is_found_by_its_row(self):
        rows = copy.deepcopy(ROWS)
        rows[1][0] = None
        self.readers.text, self.readers.form = sheet(rows), sheet(rows)
        flag = {"type": "missing", "point_id": None, "row": 2, "field": "point_id"}
        self.assertTrue(self.run_sheet(sheet(rows), [flag])["correct"])
        self.assertEqual(["missing at a point with no name, row 2, location"], self.run_sheet(sheet(rows), [flag, {**flag, "field": "location"}])["missing_flags"])

    def test_a_saved_run_is_compared_again_and_not_trusted(self):
        truth = sheet()
        truth["rows"][0]["printed_loss"] = "0.8"
        self.both_read(0, printed_loss="0.8")
        self.both_read(1, nominal="12.6")  # Wrong, and not flagged.
        flag = {"type": "loss_mismatch", "point_id": "P1", "field": "printed_loss"}
        saved = self.run_sheet(truth, [flag])
        one = {"id": "one", "expected_flags": [flag], "sheet": clean(truth)}
        again = mark_again({"sheets": [{**saved, "misread": [], "correct": True}]}, [one])[0]
        self.assertEqual((False, "a misread value was not flagged"), (again["correct"], again["why"]))

    def test_the_name_of_the_scan_may_hold_any_words(self):
        one = {"id": "one", "file": self.folder / "read by a person.png", "expected_flags": [], "sheet": clean(sheet())}
        one["file"].write_bytes(png())
        result = run_one(self.client, one, None)
        self.assertTrue(result["correct"], result["why"])

    def test_a_flag_on_a_row_the_app_did_not_read_is_missing(self):
        truth = sheet()
        truth["rows"][3]["printed_loss"] = "0.2"
        for reader in (self.readers.text, self.readers.form):
            reader["rows"].pop()
        result = self.run_sheet(truth, [{"type": "loss_mismatch", "point_id": "P4", "field": "printed_loss"}])
        self.assertEqual((False, ["loss_mismatch at P4, printed_loss"]), (result["correct"], result["missing_flags"]))

    def test_the_first_unseen_run_is_4_of_10_by_these_rules(self):
        saved = json.loads((ROOT / "results/holdout-20261217T172412Z.json").read_text())
        results = mark_again(saved, sheets_in(ROOT / "scans/holdout_1", ROOT / "scans/holdout_1_answers.json"))
        self.assertEqual(["holdout_02", "holdout_05", "holdout_08", "holdout_10"], [r["id"] for r in results if r["correct"]])
        self.assertEqual("4 of 10 correct. Every value was read correctly on 0 of 10 sheets. 49 values misread, 0 of them not flagged.", summary(results))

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

    def finished(self, truth=None):
        self.run_sheet(truth)
        files = {p.name: p.read_bytes() for p in (self.folder / "kept/one").iterdir()}
        view = self.client.get("/api/inspections/" + self.client.get("/api/inspections").json()["inspections"][0]["id"]).json()
        return view["words"], files

    def test_the_files_are_compared_with_the_true_sheet(self):
        words, files = self.finished()
        self.assertEqual([], wrong_in_files(clean(sheet()), words, files))
        other = sheet()
        other["rows"][3].update(current="10.3", printed_loss="1.0")
        wrong = " ".join(wrong_in_files(clean(other), words, files))
        for part in ["10.4 cannot be traced", "10.3' in the readings in the Word", "in the results in the Word", "in the calculation in the Excel", "in the app results in the Excel"]:
            self.assertIn(part, wrong)

    def test_every_kind_of_fault_in_a_file_is_found(self):
        words, files = self.finished()
        name = {n.rsplit(".")[-1]: n for n in files}

        def changed(kind, change):
            opened = Document(io.BytesIO(files[name[kind]])) if kind == "docx" else openpyxl.load_workbook(io.BytesIO(files[name[kind]]))
            change(opened)
            out = io.BytesIO()
            opened.save(out)
            return checked_files(clean(sheet()), words, {**files, name[kind]: out.getvalue()})

        # A note that passes for a person's work is wrong too.
        pretend = files[name["txt"]].replace(b"confirmed automatically for a test", b"confirmed by a person")
        self.assertEqual(["who confirmed and approved it, in the log"], checked_files(clean(sheet()), words, {**files, name["txt"]: pretend}))
        for old, new in [(b"No person approved the note.", b"A person approved the note."), (b"current 11.2, loss", b"current 11.3, loss"),
                         (b"  Unit: mm", b"  Unit: in"), (b"  Unit: mm", b"  Unit: mm\n  Unit: in"), (b"applies from: To be filled", b"applies from: 1980-01-01"),
                         (b"The Separator drum V-301", b"The Separator drum V-999"), (b"long-term None", b"long-term 0.1")]:
            self.assertIn(old, files[name["txt"]])
            found = checked_files(clean(sheet()), words, {**files, name["txt"]: files[name["txt"]].replace(old, new)})
            self.assertTrue(found and all("in the log" in one for one in found), found)
        self.assertIn('"confirmed" in the background of the note', checked_files(clean(sheet()), {**words, "background": words["background"] + " A person confirmed it."}, files))
        tables = lambda d: [t for t in d.tables if t.cell(0, 0).text == "Point"]
        self.assertEqual(["who confirmed and approved it, in the log", "the label or a fingerprint in the log"], checked_files(clean(sheet()), words, {**files, name["txt"]: b"EVIDENCE LOG"})[:2])
        fault = lambda found: [w for w in found if "fingerprint" not in w]
        self.assertEqual([], fault(changed("docx", lambda d: None)))
        self.assertEqual([], fault(changed("xlsx", lambda b: None)))
        for change in [lambda d: setattr(tables(d)[0].cell(1, 2), "text", "987"), lambda d: setattr(tables(d)[0].cell(1, 1), "text", "Elsewhere"),
                       lambda d: setattr(tables(d)[0].cell(0, 4), "text", "Current (in)"), lambda d: tables(d)[0].add_row(),
                       lambda d: setattr(tables(d)[1].cell(2, 4), "text", "99.0")]:
            self.assertTrue(fault(changed("docx", change)))
        for page, cell, value in [("Calculation", "C3", 100), ("Calculation", "C6", 999), ("Calculation", "C10", 888), ("Calculation", "F10", "=999"),
                                  ("Calculation", "J11", "=999"), ("Calculation", "G10", 0.1), ("App results", "D5", 666), ("App results", "C5", None),
                                  ("Calculation", "A2", "Reviewed"), ("Calculation", "A1", "Corrosion rate and remaining life: V-999"), ("About", "B4", "V-999"), ("About", "B7", "in")]:
            with self.subTest(cell):
                self.assertTrue(fault(changed("xlsx", lambda b: b[page].__setitem__(cell, value))))
        self.assertIn("cannot be checked", checked_files(clean(sheet()), words, {**files, name["docx"]: b"bad"})[0])
        self.assertIn("in the note", " ".join(checked_files(clean(sheet()), {**words, "findings": "All is recorded."}, files)))

    def test_capitals_and_a_stain_on_an_empty_cell_make_no_difference(self):
        self.both_read(3, point_id="p4")
        self.assertTrue(self.run_sheet()["correct"])
        truth = sheet(required_thickness=None)
        for reader in (self.readers.text, self.readers.form):
            reader["header"]["required_thickness"] = "unreadable"
        flag = {"type": "required_thickness_missing", "point_id": None, "field": "required_thickness"}
        result = self.run_sheet(truth, [flag])
        self.assertEqual((True, "stopped to ask"), (result["correct"], result["outcome"]), result["why"])

    def test_a_very_small_loss_is_marked_right(self):
        rows = [["P1", "Shell", "32", "31.03430", "31.03429", "0.00001"]]
        self.readers.text = self.readers.form = sheet(rows)
        result = self.run_sheet(sheet(rows))
        self.assertTrue(result["correct"], result["why"])

    def test_a_job_that_never_ends_is_given_up(self):
        class Stuck:
            asked = 0

            def get(self, url):
                return mock.Mock(json=lambda: {"busy": True})

            def post(self, url):
                self.asked += 1
        stuck = Stuck()
        with mock.patch("evals.run_jobs.TIME_LIMIT", -30), mock.patch("evals.run_jobs.time.sleep"), \
                mock.patch("evals.run_jobs.time.monotonic", side_effect=range(0, 10000, 10)), self.assertRaises(TimeoutError):
            wait(stuck, "x")
        self.assertEqual(1, stuck.asked)

    def test_one_broken_sheet_does_not_end_the_run(self):
        answers = {"sheets": [{"id": name, "file": f"{name}.png", "expected_flags": [], "header": {**sheet()["header"]},
                               "readings": sheet()["rows"]} for name in ("gone", "one")]}
        (self.folder / "answers.json").write_text(json.dumps(answers))
        with mock.patch("sys.argv", ["run_jobs", "--folder", str(self.folder), "--answers", str(self.folder / "answers.json")]), \
                mock.patch("evals.run_jobs.create_app", lambda path, automated, unsandboxed: create_app(path, OllamaClient(self.fake.url), automated, unsandboxed)), \
                mock.patch("evals.run_jobs.RESULTS", self.folder), contextlib.redirect_stdout(io.StringIO()) as shown:
            main()
        self.assertIn("1 of 2 correct", shown.getvalue())
        self.assertIn("broke down", shown.getvalue())

    def test_scoring_goes_on_when_both_readers_failed(self):
        one = {"id": "one", "sheet": clean(sheet())}
        report = {"readers": {kind: {"sheets": {"one": {"error": "broken"}}} for kind in ("text", "form")}}
        with contextlib.redirect_stdout(io.StringIO()):
            total = score(report, [one])["both"]
        self.assertEqual((0, 32), total)


if __name__ == "__main__":
    unittest.main()
