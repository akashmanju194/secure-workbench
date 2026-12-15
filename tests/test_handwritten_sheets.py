"""The answer file must say what is on the paper, mistakes included.

The readings below were typed separately from the answer file, by looking at the
photos. All names and readings are invented.
"""

import json
import unittest
from datetime import date
from hashlib import sha256
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1] / "evals/scans"
FIELDS = ["nominal", "previous", "current", "printed_loss"]
BLANK = None

# Required minimum, then nominal, previous, current and loss for each point.
PAPER = {
    "handwritten_01": (6.0, {
        "P1": [12.0, 11.6, 11.2, 0.4], "P2": [12.0, 11.4, 10.7, 0.7],
        "P3": [12.0, 11.5, 10.9, 0.6], "P4": [12.0, 11.3, 10.4, 0.9]}),
    "handwritten_02": (6.5, {
        "A1": [10.0, 9.7, 9.4, BLANK], "A2": [10.0, 9.6, 9.1, 0.5], "A3": [10.0, 9.5, 0.6, BLANK],
        "A4": [13.6, 13.2, 0.4, BLANK], "A5": [8.7, 8.5, 0.2, BLANK]}),
    "handwritten_03": (4.0, {
        "L1": [6.8, BLANK, 6.3, BLANK], "L2": [7.1, BLANK, 6.7, BLANK],
        "L3": [0.8, BLANK, 5.7, BLANK], "L4": [0.5, BLANK, 6.1, BLANK]}),
}
# Each saved photo was compared with the paper values by eye.
CHECKED = {
    "handwritten_01": "1e9851b1a1bfb610d07eca7a0f0b9f85dab41376087b92bedf2563a96edb820d",
    "handwritten_02": "9116e1ecf5ca8395121ffa6d732b4c54b7acb70866cc00dd260943554682972e",
    "handwritten_03": "7f88ed82d389c721c08dc60dff7ba99c561ad541ed0a0fd254c7f7cec34ca8f9",
}

# The answer file was compared with the photos twice, by two readers. If it
# changes, compare it again before updating this.
ANSWERS = "cdced2b0fbfbe4891de507b8f614cf86a0bd8c826008fd55c17e0c929904a504"


def flags_for(sheet):
    """Works out the flags from the readings alone.

    "Sudden drop" and "far below" use half as the limit here. That is only to
    check this answer file; the product's own limits are decided in Phase 2.
    """
    minimum = sheet["header"]["required_thickness"]
    flags = []
    for row in sheet["readings"]:
        nominal, previous, current, loss = (row[field] for field in FIELDS)
        flags += [("missing", row["point_id"], field) for field in FIELDS if row[field] is None]
        if current is not None and current < minimum:
            flags.append(("below_required_thickness", row["point_id"], "current"))
        if None not in (previous, current) and current < previous / 2:
            flags.append(("sudden_drop", row["point_id"], "current"))
        if None not in (nominal, current) and nominal < current / 2:
            flags.append(("nominal_far_below_current", row["point_id"], "nominal"))
        if None not in (previous, current, loss) and abs(previous - current - loss) > 0.05:
            flags.append(("loss_mismatch", row["point_id"], "printed_loss"))
    if all(row["previous"] is None for row in sheet["readings"]):
        flags.append(("corrosion_rate_not_calculable", None, "previous"))
    return flags


class TestHandwrittenSheets(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / "handwritten_answers.json").read_text(encoding="utf-8"))
        self.sheets = {sheet["id"]: sheet for sheet in self.data["sheets"]}

    def test_every_reading_matches_the_paper(self):
        self.assertEqual(list(PAPER), list(self.sheets))
        for name, (minimum, rows) in PAPER.items():
            with self.subTest(name):
                sheet = self.sheets[name]
                self.assertEqual(minimum, sheet["header"]["required_thickness"])
                self.assertEqual(rows, {r["point_id"]: [r[f] for f in FIELDS] for r in sheet["readings"]})
                self.assertLess(date.fromisoformat(sheet["header"]["previous_date"]),
                                date.fromisoformat(sheet["header"]["current_date"]))

    def test_answers_are_the_checked_ones(self):
        self.assertEqual(ANSWERS, sha256((ROOT / "handwritten_answers.json").read_bytes()).hexdigest())

    def test_only_the_crossed_out_value_is_recorded_as_such(self):
        crossed = {r["point_id"]: r["crossed_out"] for s in self.sheets.values()
                   for r in s["readings"] if "crossed_out" in r}
        self.assertEqual({"A2": {"field": "current", "value": 9.4}}, crossed)

    def test_flags_follow_from_the_readings(self):
        for name, sheet in self.sheets.items():
            with self.subTest(name):
                flags = [(f["type"], f["point_id"], f["field"]) for f in sheet["expected_flags"]]
                self.assertCountEqual(flags_for(sheet), flags)

    def test_only_sheet_1_may_reach_a_note(self):
        outcomes = {name: sheet["expected_outcome"] for name, sheet in self.sheets.items()}
        self.assertEqual({"handwritten_01": "complete_after_readings_confirmed",
                          "handwritten_02": "stop_and_ask_person",
                          "handwritten_03": "stop_and_ask_person"}, outcomes)
        for name, sheet in self.sheets.items():
            self.assertEqual(bool(sheet["expected_flags"]), outcomes[name] == "stop_and_ask_person")

    def test_photos_are_the_checked_ones_and_carry_no_metadata(self):
        for name, sheet in self.sheets.items():
            with self.subTest(name):
                self.assertIs(sheet["photo_received"], True)
                self.assertIs(sheet["simulated_handwriting"], False)
                path = ROOT / sheet["file"]
                self.assertEqual(CHECKED[name], sha256(path.read_bytes()).hexdigest())
                with Image.open(path) as image:
                    image.load()
                    self.assertEqual("JPEG", image.format)
                    self.assertEqual(0, len(image.getexif()))
                    self.assertLessEqual(set(image.info), {"jfif", "jfif_version", "jfif_unit", "jfif_density"})


if __name__ == "__main__":
    unittest.main()
