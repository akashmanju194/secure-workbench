import json
import unittest
from collections import Counter
from datetime import date
from hashlib import sha256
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

# Each image was compared with its answers by eye. If one is changed or rebuilt
# differently, look at it again before updating its fingerprint here.
CHECKED = [
    "640235c7219cb37c5191aba9dca89208e4b7ed37fbd42d107e4716084f267ea0",  # dev_01.png
    "73bfc2c466c21f243615702f88ffde69593a0cdb115ee6d7c3f5425efe7708aa",  # dev_02.png
    "cf65bbebff7fe0cfcfc0280f1c8337e533552c5d2e1ed28278ce1297405d9d64",  # dev_03.png
    "9eca88aba86b6a30054b00cae5c98d42920cda70a1a47514ee29521a3682f337",  # dev_04.jpg
    "e0fcb1818341ccccb334408f6f14e05d956083b6a9c0a0b0ac539d33aacf2fe2",  # dev_05.png
    "d03f6853f9a2e7c2589fcd72f43081c9c0829bb5e7830c4954129a2287ae778e",  # dev_06.png
    "3bc3057c93b419e88138e3e6c68a2741f7dfeba4797d45c9dfc33d323b6f4406",  # dev_07.png
    "1cbb2aab4afbaa6a40660a4e3bc9653699a039ebd91f9b4f9326a4575fcd73aa",  # dev_08.png
    "8b8c1123921ae8cc3c6e88204fbf11b82656bdbc6e6256dc42b57bc73099df51",  # dev_09.png
    "f0388d13542410bd465f74f054a62f4646a0556204c6f89fb789efe8f9b059d7",  # dev_10.png
]
ANSWERS = "0335a52adb7749642290742b132183c10587f91e1ebb7490a3c08f1f061ab710"


class TestDevSheets(unittest.TestCase):
    def test_answers_are_the_checked_ones(self):
        self.assertEqual(ANSWERS, sha256((ROOT / "dev_answers.json").read_bytes()).hexdigest())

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
        self.assertEqual(sha256((ROOT / sheet["file"]).read_bytes()).hexdigest(), CHECKED[index])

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
