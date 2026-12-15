"""Office files must hold only what the caller supplied."""

import tempfile
import unittest

import openpyxl
from docx import Document
from pptx import Presentation

from server.tools.docx_generator import METHOD_LABEL, TO_BE_FILLED, DocxApprovalNoteGenerator
from server.tools.excel_generator import ExcelWorkbookGenerator
from server.tools.pptx_generator import PptxPresentationGenerator

ROW = {"point_id": "X-1", "desc": "Shell", "nominal_thk": 12.0, "t_min_req": 4.5,
       "measured_thk": 6.0, "corrosion_rate": 0.5}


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
        text = word_text(DocxApprovalNoteGenerator(self.folder).generate_note(subject="Test")["file_path"])
        for line in ["Organisation", "Ref file no", "Department"]:
            self.assertIn(f"{line}: {TO_BE_FILLED}", text)
        # 3 header lines, 6 empty sections, and a name and title for 3 signatures.
        self.assertEqual(15, text.count(TO_BE_FILLED))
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

    def make_sheet(self, row):
        return ExcelWorkbookGenerator(self.folder).generate_calculation_workbook(
            title="Test", system_tag="T-1", design_parameters={"pressure": "4.0 MPa"}, calculation_rows=[row])

    def test_sheet_keeps_live_formula_and_gives_no_verdict(self):
        book = openpyxl.load_workbook(self.make_sheet(ROW)["file_path"])
        sheet = book["Calculations & Evaluation"]
        self.assertEqual("=IF(E4<=D4, 0, ROUND((E4-D4)/F4, 2))", sheet["G4"].value)
        self.assertEqual([6.0, 4.5, 0.5], [sheet["E4"].value, sheet["D4"].value, sheet["F4"].value])
        self.assertIsNone(sheet["H3"].value)
        for page in book:
            self.assertIn(METHOD_LABEL, [cell.value for row in page for cell in row])

    def test_sheet_refuses_missing_values(self):
        for key in ROW:
            with self.subTest(key), self.assertRaisesRegex(ValueError, key):
                self.make_sheet({**ROW, key: None})

    def test_sheet_refuses_impossible_corrosion_rate(self):
        for rate in [0, -0.5, float("nan")]:
            with self.subTest(rate), self.assertRaises(ValueError):
                self.make_sheet({**ROW, "corrosion_rate": rate})

    def test_slides_mark_missing_facts(self):
        result = PptxPresentationGenerator(self.folder).generate_inspection_deck(
            title="Test", subtitle="Review", slides_data=[{"title": "First"}])
        text = "\n".join(s.text_frame.text for slide in Presentation(result["file_path"]).slides
                         for s in slide.shapes if s.has_text_frame)
        self.assertIn(f"Organisation: {TO_BE_FILLED}", text)
        self.assertIn("FIRST", text)
        self.assertEqual(3, text.count(TO_BE_FILLED))


if __name__ == "__main__":
    unittest.main()
