import json
import unittest
from collections import Counter
from datetime import date
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1] / "evals/scans"
MIX = [
    ["clean"], ["clean", "inches"], ["tilted"], ["photo"],
    ["handwriting"], ["handwriting", "noise"], ["damaged"], ["blank"],
    ["conflict"], ["growth", "minimum_absent"],
]
ISSUES = [
    {}, {}, {}, {}, {}, {}, {"unreadable": 2}, {"missing": 2},
    {"loss_mismatch": 1}, {"thickness_grew": 1, "required_thickness_missing": 1},
]


class TestDevSheets(unittest.TestCase):
    def test_sheets(self):
        data = json.loads((ROOT / "dev_answers.json").read_text())
        self.assertEqual(data["set"], "dev")
        self.assertIs(data["invented"], True)
        sheets = data["sheets"]
        self.assertEqual(len(sheets), 10)
        self.assertEqual(len({s["id"] for s in sheets}), 10)
        for index, sheet in enumerate(sheets):
            with self.subTest(sheet=sheet["id"]):
                self.check_sheet(index, sheet)

    def check_sheet(self, index, sheet):
        conditions = MIX[index]
        self.assertEqual(sheet["conditions"], conditions)
        self.assertIs(sheet["simulated_handwriting"], "handwriting" in conditions)
        self.assertEqual(sheet["id"], f"dev_{index + 1:02}")
        photo = "photo" in conditions
        extension = "jpg" if photo else "png"
        self.assertEqual(sheet["file"], f"dev/{sheet['id']}.{extension}")
        with Image.open(ROOT / sheet["file"]) as image:
            self.assertEqual(image.format, "JPEG" if photo else "PNG")
            image.load()

        header = sheet["header"]
        for key in ("organisation", "equipment_tag", "equipment_type", "material"):
            self.assertTrue(header[key].strip())
        self.assertEqual(header["unit"], "in" if "inches" in conditions else "mm")
        self.assertLess(date.fromisoformat(header["previous_date"]),
                        date.fromisoformat(header["current_date"]))
        expected = []
        if header["required_thickness"] is None:
            expected.append(("required_thickness_missing", None, "required_thickness"))
        else:
            self.assertGreater(header["required_thickness"], 0)

        rows = sheet["readings"]
        self.assertTrue(4 <= len(rows) <= 8)
        self.assertEqual(len({r["point_id"] for r in rows}), len(rows))
        for row in rows:
            point = row["point_id"]
            self.assertTrue(point.strip())
            self.assertTrue(row["location"].strip())
            for field in ("nominal", "previous", "current", "printed_loss"):
                if row[field] is None:
                    kind = "unreadable" if "damaged" in conditions else "missing"
                    expected.append((kind, point, field))
                else:
                    self.assertIsInstance(row[field], (float, int))
            if None in (row["previous"], row["current"]):
                self.assertIsNone(row["printed_loss"])
                continue
            difference = row["previous"] - row["current"]
            if difference < 0:
                expected.append(("thickness_grew", point, "current"))
            tolerance = 0.0005 if header["unit"] == "in" else 0.005
            if abs(difference - row["printed_loss"]) > tolerance:
                expected.append(("loss_mismatch", point, "printed_loss"))
        flags = [(f["type"], f["point_id"], f["field"]) for f in sheet["expected_flags"]]
        self.assertCountEqual(flags, expected)
        self.assertEqual(Counter(kind for kind, _, _ in flags), ISSUES[index])
