"""Office files must hold only what the caller supplied.

Every name and reading in this file is invented for testing.
"""

import os
import tempfile
import unittest

import openpyxl
from docx import Document
from pptx import Presentation

from server.tools.checks import METHOD_LABEL, TO_BE_FILLED
from server.tools.docx_generator import DocxApprovalNoteGenerator
from server.tools.excel_generator import ExcelWorkbookGenerator
from server.tools.pptx_generator import PptxPresentationGenerator

ROW = {"point_id": "X-1", "desc": "Shell", "unit": "mm", "nominal_thk": 12.0, "t_min_req": 4.5,
       "measured_thk": 6.0, "corrosion_rate": 0.5}
INCH_ROW = {**ROW, "unit": "in", "nominal_thk": 0.5, "t_min_req": 0.2, "measured_thk": 0.3, "corrosion_rate": 0.01}


def word_text(path):
    document = Document(path)
    parts = [p.text for p in document.paragraphs]
    parts += [cell.text for table in document.tables for row in table.rows for cell in row.cells]
    return "\n".join(parts)


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def test_empty_note_is_marked_to_be_filled(self):
        result = DocxApprovalNoteGenerator(self.folder).generate_note(subject="Test")
        text = word_text(result["file_path"])
        for line in ["Organisation", "Ref file no", "Department"]:
            self.assertIn(f"{line}: {TO_BE_FILLED}", text)
        # 3 header lines, 6 empty sections, and the name of 3 signatures. No job title is asked for, so none is shown.
        self.assertEqual(12, text.count(TO_BE_FILLED))
        names = [cell.text for cell in Document(result["file_path"]).tables[-1].rows[1].cells]
        self.assertEqual([TO_BE_FILLED] * 3, names)
        self.assertIn("NOT APPROVED", text)
        self.assertIn(METHOD_LABEL, text)

    def test_note_holds_supplied_facts(self):
        result = DocxApprovalNoteGenerator(self.folder).generate_note(
            subject="Test note", organisation="Example Works", department="Testing", ref_no="T/1",
            background="Some background.", findings_table_data=[{"point": "X-1", "reading": "6.5 mm"}],
            calculations_text="Some working.", references="A source.", financial_implication="None.",
            recommendation="Approve the test.", approvers=[{"role": "Checked by", "name": "N. One", "title": "Tester"}])
        text = word_text(result["file_path"])
        for fact in ["Example Works", "Testing", "T/1", "X-1", "6.5 mm", "Some working.", "A source.", "N. One"]:
            self.assertIn(fact, text)
        self.assertNotIn(TO_BE_FILLED, text)
        self.assertIn(METHOD_LABEL, text)

    def test_note_shows_every_gap_and_keeps_zero(self):
        result = DocxApprovalNoteGenerator(self.folder).generate_note(
            subject="Test", organisation="   ", department=float("nan"), financial_implication=0,
            findings_table_data=[{"point": "X-1"}, {"point": "X-2", "reading": None, "remark": "late column"}])
        document = Document(result["file_path"])
        self.assertEqual([["point", "reading", "remark"], ["X-1", TO_BE_FILLED, TO_BE_FILLED],
                          ["X-2", TO_BE_FILLED, "late column"]],
                         [[cell.text for cell in row.cells] for row in document.tables[1].rows])
        text = word_text(result["file_path"])
        self.assertIn(f"Organisation: {TO_BE_FILLED}", text)
        self.assertIn(f"Department: {TO_BE_FILLED}", text)
        paragraphs = [p.text for p in document.paragraphs]
        self.assertEqual("0", paragraphs[paragraphs.index("5.0 COST AND SHUTDOWN IMPACT") + 1])
        self.assertNotIn("nan", text)
        self.assertNotIn("None", text)

    def test_facts_must_be_named_so_they_cannot_swap_places(self):
        with self.assertRaises(TypeError):
            DocxApprovalNoteGenerator(self.folder).generate_note("T/1", "Testing")
        with self.assertRaises(TypeError):
            ExcelWorkbookGenerator(self.folder).generate_calculation_workbook("Test", "T-1", {}, [ROW])
        with self.assertRaises(TypeError):
            PptxPresentationGenerator(self.folder).generate_inspection_deck("Test", "Review", [])

    def make_sheet(self, *rows, **changes):
        facts = {"title": "Test", "system_tag": "T-1", "unit": "mm", "design_parameters": {"pressure": "4.0 MPa"}, **changes}
        return ExcelWorkbookGenerator(self.folder).generate_calculation_workbook(calculation_rows=list(rows), **facts)

    def test_sheet_keeps_live_formula_and_gives_no_verdict(self):
        book = openpyxl.load_workbook(self.make_sheet(ROW)["file_path"])
        sheet = book["Calculations & Evaluation"]
        formula = ('=IF(OR(COUNT(C4:F4)<4, MIN(C4:F4)<=0, TRIM(A4)="", TRIM(B4)=""), "Check inputs", '
                   'IF(E4<=D4, 0, ROUND((E4-D4)/F4, 2)))')
        # The whole data row: anything added, such as a verdict, fails here.
        self.assertEqual(["X-1", "Shell", 12.0, 4.5, 6.0, 0.5, formula], [cell.value for cell in sheet[4]])
        self.assertEqual(4, sheet.max_row)
        for page in book:
            self.assertIn(METHOD_LABEL, [cell.value for row in page for cell in row])

    def test_sheet_takes_its_unit_from_the_job(self):
        for unit, row in [("mm", ROW), ("in", INCH_ROW)]:
            with self.subTest(unit):
                book = openpyxl.load_workbook(self.make_sheet(row, unit=unit)["file_path"])
                sheet = book["Calculations & Evaluation"]
                self.assertEqual([f"Nominal Thk ({unit})", f"Min Required Thk ({unit})", f"Measured Thk ({unit})",
                                  f"Corrosion Rate ({unit}/yr)"], [cell.value for cell in sheet[3][2:6]])
                # The numbers are written as supplied, never converted.
                self.assertEqual([row[key] for key in ["nominal_thk", "t_min_req", "measured_thk", "corrosion_rate"]],
                                 [cell.value for cell in sheet[4][2:6]])
                other = {"mm": "(in", "in": "(mm"}[unit]
                self.assertNotIn(other, " ".join(str(cell.value) for page in book for line in page for cell in line))

    def test_sheet_refuses_a_missing_unknown_or_mixed_unit(self):
        for unit in [None, "", "  ", "cm", "mils", "MM", 25.4]:
            with self.subTest(job=unit), self.assertRaisesRegex(ValueError, "unit"):
                self.make_sheet(ROW, unit=unit)
            with self.subTest(row=unit), self.assertRaisesRegex(ValueError, "Row 2: unit"):
                self.make_sheet(ROW, {**ROW, "unit": unit})
        for rows, unit in [([ROW, INCH_ROW], "mm"), ([ROW], "in"), ([INCH_ROW], "mm")]:
            with self.subTest(rows=rows, unit=unit), self.assertRaisesRegex(ValueError, "unit"):
                self.make_sheet(*rows, unit=unit)
        facts = {"title": "Test", "system_tag": "T-1", "design_parameters": {}, "calculation_rows": [ROW]}
        with self.assertRaises(TypeError):
            ExcelWorkbookGenerator(self.folder).generate_calculation_workbook(**facts)
        self.assertEqual([], os.listdir(self.folder))

    def test_sheet_refuses_a_thickness_in_another_unit_in_its_summary(self):
        for facts in [{"unit": "mm"}, {"measured_thk": "7 mm"}, {"wall_thickness_mm": 7}, {"Corrosion rate": "0.1 mm/yr"},
                      {"Thickness (mm)": 7}, {"nominal thickness": "7 millimetres"}]:
            with self.subTest(facts), self.assertRaisesRegex(ValueError, "job's unit"):
                self.make_sheet(INCH_ROW, unit="in", design_parameters=facts)
        for facts in [{"unit": "in"}, {"wall_thickness_in": 7}, {"thickness": '0.5"'}, {"thickness": "0.5 inches"},
                      {"t_min_req": "0.25 in"}, {"thickness": "0.25\u2033"}, {"thickness [in]": 0.25}, {"thickness": "2 cm"},
                      {"corrosion_rate_in_per_year": 0.2}, {"thickness": "0.5inches"}, {"thickness": "\u00bc\u2033"},
                      {"wall_thickness": "0.006 m"}, {"thickness": "6 \u00b5m"}, {"corrosion_rate_in_yr": 0.02},
                      {"wall_thickness": "-4 mm"}, {"wall_thickness": -4}, {"thickness_cm": 1}, {"thickness (m)": 0.006},
                      {"thickness_centimetres": 1}, {"thickness (\u2033)": 0.25}, {"wall thickness unit": "in"},
                      {"t-min": -1}, {"corrosion rate (mpy)": 5}, {"wall thickness": "6 mm/yr"},
                      {"wall thickness (mm/yr)": 6}, {"corrosion rate": "0.1 mm"}, {"thickness_0.5in": 1},
                      {"thickness (\u339b)": 6000}, {"thickness (ft)": 1}, {"thickness (microns)": 6000},
                      {"thickness in.": 0.3}, {"corrosion rate m/yr": 0.006}, {"t.min": "0.4 in"}]:
            with self.subTest(facts), self.assertRaisesRegex(ValueError, "job's unit"):
                self.make_sheet(ROW, design_parameters=facts)
        # A pipe size in inches is normal on a metric job, and "in" is also a word.
        self.make_sheet(ROW, design_parameters={"thickness": "6.5 mm", "corrosion allowance": 0, "thk": "7mm",
                                                "corrosion rate": "0.1 mm/yr", "t_min_req": None})
        self.make_sheet(INCH_ROW, unit="in", design_parameters={"thickness": '0.5"', "corrosion rate (in/yr)": 0.01})
        self.make_sheet(ROW, design_parameters={"unit": "mm", "pipe size": "6 in", "thickness basis": "Measured in service",
                                                "pressure unit": "bar", "thickness unit": "mm", "t-min (mm)": 4,
                                                "thickness (at elbow)": 6, "corrosion_rate_mm_per_year": 0.1,
                                                "corrosion rate": 0, "thickness measured in March": 6})

    def test_supplied_text_keeps_its_case_so_units_survive(self):
        name = "pA-7 6 mm 0.5 in 4 MPa"
        note = DocxApprovalNoteGenerator(self.folder).generate_note(
            subject=name, findings_table_data=[{"reading_mm": 6, "reading_Mm": 7}])
        book = openpyxl.load_workbook(self.make_sheet(ROW, title=name, design_parameters={"pressure_MPa": 4})["file_path"])
        deck = PptxPresentationGenerator(self.folder).generate_inspection_deck(
            title="Test", subtitle="Review", slides_data=[{"title": name}])
        self.assertIn(name, word_text(note["file_path"]))
        self.assertEqual(["reading mm", "reading Mm"],
                         [cell.text for cell in Document(note["file_path"]).tables[1].rows[0].cells])
        self.assertEqual((name, "pressure MPa"), (book["Summary"]["A2"].value, book["Summary"]["A6"].value))
        self.assertIn(name, [s.text_frame.text for s in Presentation(deck["file_path"]).slides[1].shapes if s.has_text_frame])

    def test_word_and_slides_add_no_unit_of_their_own(self):
        note = DocxApprovalNoteGenerator(self.folder).generate_note(
            subject="Test", findings_table_data=[{"point": "X-1", "reading": 0.3}, {"point": "X-2", "reading": "0.4 in"}])
        deck = PptxPresentationGenerator(self.folder).generate_inspection_deck(
            title="Test", subtitle="Review", slides_data=[{"title": "First", "bullets": ["X-2: 0.4 in", 0.3]}])
        slides = " ".join(shape.text_frame.text for slide in Presentation(deck["file_path"]).slides
                          for shape in slide.shapes if shape.has_text_frame)
        for text in [word_text(note["file_path"]), slides]:
            self.assertIn("0.4 in", text)
            self.assertNotRegex(text, r"(?i)\bmm\b|millimet|\binch")

    def test_sheet_refuses_missing_values(self):
        for key in ROW:
            for empty in [None, "", "  ", "\u200b", "\u2800", "\u034f", "\ufe0f", float("nan")]:
                with self.subTest(key, empty=empty), self.assertRaisesRegex(ValueError, f"Row 2: {key} is missing"):
                    self.make_sheet(ROW, {**ROW, key: empty})
        with self.assertRaises(ValueError):
            self.make_sheet()

    def test_sheet_refuses_impossible_numbers(self):
        for key in ["nominal_thk", "t_min_req", "measured_thk", "corrosion_rate"]:
            for value in [0, -0.5, float("inf"), 1e15, 1e-320, True, "6.0"]:
                with self.subTest(key, value=value), self.assertRaisesRegex(ValueError, key):
                    self.make_sheet({**ROW, key: value})
        self.assertEqual([], os.listdir(self.folder))

    def test_sheet_never_runs_supplied_text_as_a_formula(self):
        trap = "=1+1"
        result = self.make_sheet({**ROW, "point_id": trap, "desc": trap}, title=trap, system_tag=trap,
                                 design_parameters={trap: trap}, organisation=trap, standard=trap)
        formulas = [cell.coordinate for page in openpyxl.load_workbook(result["file_path"])
                    for row in page for cell in row if cell.data_type == "f"]
        self.assertEqual(["G4"], formulas)

    def test_sheet_refuses_text_too_long_for_a_cell(self):
        with self.assertRaisesRegex(ValueError, "too long"):
            self.make_sheet({**ROW, "point_id": "A" * 32768})

    def test_slides_mark_missing_facts(self):
        result = PptxPresentationGenerator(self.folder).generate_inspection_deck(
            title="Test", subtitle=" ", slides_data=[{"title": "First"}, {"title": "Second", "bullets": ["2 + 2 = 4", None]}])
        slides = ["\n".join(s.text_frame.text for s in slide.shapes if s.has_text_frame)
                  for slide in Presentation(result["file_path"]).slides]
        self.assertIn(f"Organisation: {TO_BE_FILLED}", slides[0])
        self.assertEqual([2, 2, 2], [slide.count(TO_BE_FILLED) for slide in slides])
        self.assertEqual([0, 1, 1], [slide.count(METHOD_LABEL) for slide in slides])
        self.assertIn("2 + 2 = 4", slides[2])

    def test_slides_refuse_text_in_place_of_a_list(self):
        for wrong in ["oops", "", 0, False]:
            with self.subTest(wrong), self.assertRaises(ValueError):
                PptxPresentationGenerator(self.folder).generate_inspection_deck(
                    title="Test", subtitle="Review", slides_data=[{"title": "First", "bullets": wrong}])


if __name__ == "__main__":
    unittest.main()
