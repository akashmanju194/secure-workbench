"""What the readers write is turned into fixed fields by code, and nothing else in it is used."""

import unittest

from server.reader import facts_in, rows_in


class TextReaderTests(unittest.TestCase):
    def test_facts_on_shared_lines(self):
        self.assertEqual(
            {"equipment_tag": "L-227", "equipment_type": "Return piping", "material": "Stainless steel", "unit": "mm",
             "previous_date": "2018-08-12", "current_date": "2025-09-08", "required_thickness": "6.80", "organisation": "Example Works (invented)"},
            facts_in("Example Works (invented)\nTag: L-227 Type: Return piping Material: Stainless steel\n"
                     "Unit: mm Previous: 2018-08-12 Current: 2025-09-08 Required min.: 6.80\nPoint Previous Current"))

    def test_handwritten_layout(self):
        found = facts_in("Equipment! V-301, separator drum\nMaterial: Carbon steel unit: mm\nPrevious inspection: 2021-03-12\n"
                         "Current inspection! 2025-03-10\nRequired minimum 6.0 mm")
        self.assertEqual(("V-301", "separator drum", "2021-03-12", "2025-03-10", "6.0 mm"), tuple(found[k] for k in (
            "equipment_tag", "equipment_type", "previous_date", "current_date", "required_thickness")))

    def test_columns_are_found_by_heading_in_any_order(self):
        rows = rows_in("<table><tr><th>Test area</th><th>ID</th><th>Now (mm)</th><th>Prior</th><th>Nom.</th><th>Remarks</th></tr>"
                       "<tr><td>Elbow</td><td>L01</td><td>9.69</td><td></td><td>10.00</td><td>ok</td></tr></table>")
        self.assertEqual([{"location": "Elbow", "point_id": "L01", "current": "9.69 mm", "previous": "", "nominal": "10.00"}], rows)

    def test_a_unit_in_a_heading_stays_with_its_numbers(self):
        for heading in ["Current (in)", "Current [in]", "Current in", "Current, in."]:
            rows = rows_in(f"<table><tr><th>Point</th><th>Previous (mm)</th><th>{heading}</th></tr><tr><td>A1</td><td>9.7</td><td>0.37</td></tr></table>")
            self.assertEqual([("9.7 mm", "0.37 in")], [(r["previous"], r["current"].rstrip(".")) for r in rows], heading)

    def test_a_unit_survives_however_the_cell_is_written(self):
        read = lambda heading, cell: rows_in(f"<table><tr><th>Point</th><th>Previous</th><th>{heading}</th></tr><tr><td>A1</td><td>9</td><td>{cell}</td></tr></table>")[0]["current"]
        for heading, cell in [("Current (in)", "11.2 "), ("Current (in)", "\uff11\uff11\uff0e\uff12"), ("Current \u2033", "11.2"), ("Current (inch)", "11.2")]:
            self.assertIn(read(heading, cell), ["11.2 in", "11.2 \u2033", "11.2 inch"])
        self.assertEqual("unreadable", read("Current (in)", "11.2 mm"))  # Which unit is right is not sure.
        self.assertEqual("11.2 mm", read("Current (mm)", "11.2 mm"))

    def test_pipe_table(self):
        rows = rows_in("Sheet 2\n| Point | Previous | Current | Loss |\n| :--- | --- | --- | --- |\n| A1 | 9.7 | 9.4 | |\n")
        self.assertEqual([{"point_id": "A1", "previous": "9.7", "current": "9.4", "printed_loss": ""}], rows)

    def test_short_row_is_never_shifted_into_place(self):
        rows = rows_in("<table><tr><th>Point</th><th>Previous</th><th>Current</th></tr><tr><td>A1</td><td>9.4</td></tr></table>")
        self.assertEqual("unreadable", rows[0]["current"])

    def test_unknown_or_repeated_headings_give_no_rows(self):
        for heading in ["<th>A</th><th>B</th><th>C</th>", "<th>Point</th><th>Current</th><th>Now</th>"]:
            self.assertEqual([], rows_in(f"<table><tr>{heading}</tr><tr><td>1</td><td>2</td><td>3</td></tr></table>"))


if __name__ == "__main__":
    unittest.main()
