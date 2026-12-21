"""The answer files of the used unseen sheets and of the nine layouts agree with the app's own checks."""

import json
import unittest
from pathlib import Path

from PIL import Image

from evals.run_jobs import expected_rows, flag_name, sheets_in
from evals.run_scans import answers, wrong_values
from server.reader import sheet_in
from server.readings import check, clean, limits, merge

SCANS = Path(__file__).resolve().parent.parent / "evals" / "scans"


class LayoutSheetTests(unittest.TestCase):
    def test_every_development_sheet_is_whole(self):
        sheets = answers()
        self.assertEqual((42, 42), (len(sheets), len({s["id"] for s in sheets})))
        for one in sheets:
            with Image.open(one["file"]) as image:
                image.load()

    def test_the_flags_in_the_answers_are_those_the_checks_raise(self):
        for folder, name in [("holdout_1", "holdout_1_answers.json"), ("layouts", "layout_answers.json"), ("holdout_2", "holdout_2_answers.json")]:
            for one in sheets_in(SCANS / folder, SCANS / name):
                with self.subTest(one["id"]):
                    raised = {flag_name(f["type"], f["row"], f["field"]) for f in check(one["sheet"], limits())}
                    self.assertEqual(set(expected_rows(one, one["sheet"])), raised)

    def test_what_the_models_answered_is_read_without_a_mistake(self):
        """The saved answers of both models to all 29 sheets, read by the code of today."""
        truth = {one["id"]: one for one in answers()}
        for name in ["holdout_1_readings.json", "layout_readings.json", "holdout_2_readings.json"]:
            for key, saved in json.loads((SCANS / name).read_text(encoding="utf-8")).items():
                with self.subTest(key):
                    text = clean(sheet_in(saved["page"], saved["table"]))
                    missed = [w for w in wrong_values(truth[key]["sheet"], text)[0] if w["field"] != "organisation"]
                    self.assertEqual([], missed)
                    both = merge(clean(json.loads(saved["form"])), text)
                    self.assertEqual([], wrong_values(truth[key]["sheet"], both["sheet"])[0])


if __name__ == "__main__":
    unittest.main()
