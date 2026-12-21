"""Heading facts in the text GLM-OCR writes: every form they come in, and what must never be taken for one."""

import json
import time
import unittest
from pathlib import Path

from server.heading import column_of, facts_in, field_of
from server.reader import rows_in, sheet_in
from server.readings import check, clean, limits, merge

SCANS = Path(__file__).resolve().parent.parent / "evals" / "scans"
WANTED = {"equipment_tag": "K92", "equipment_type": "Knockout drum", "material": "Mild steel", "unit": "mm",
          "previous_date": "2020-01-23", "current_date": "2022-11-17", "required_thickness": "14.10"}
ROWS = ("<tr><th>Zone</th><th>Ref</th><th>Nominal</th><th>Earlier</th><th>Wall loss</th><th>Latest</th></tr>"
        "<tr><td>End B</td><td>Q-11</td><td>19.00</td><td>18.22</td><td>0.36</td><td>17.86</td></tr>")
table = lambda *rows: "<table>" + "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows) + "</table>"


class HeadingFormTests(unittest.TestCase):
    def test_name_colon_value(self):
        self.assertEqual(WANTED, facts_in("Tag: K92  Type: Knockout drum  Material: Mild steel\nUnit: mm Previous: 2020-01-23 Current: 2022-11-17\n"
                                          "Required min.: 14.10"))

    def test_label_above_value_on_separate_lines(self):
        self.assertEqual(WANTED, facts_in("ASSET\nK92\nEQUIPMENT\nKnockout drum\nMETAL\nMild steel\nUNITS\nmm\nEARLIER INSPECTION\n2020-01-23\n"
                                          "LATEST INSPECTION\n2022-11-17\nMINIMUM REQUIRED\n14.10\nZone\nRef\nNominal\nEarlier\nWall loss\nLatest\nEnd B\nQ-11\n19.00"))
        self.assertEqual(WANTED, facts_in("Tag:\nK92\n\nEquipment:\nKnockout drum\nMaterial:\nMild steel\nUnit:\nmm\nLast inspected:\n2020-01-23\nInspected:\n"
                                          "2022-11-17\nMinimum:\n14.10"))

    def test_all_labels_first_and_then_all_values(self):
        self.assertEqual(WANTED, facts_in("ASSET NO.\nTYPE\nMATERIAL\nUNIT\nK92\nKnockout drum\nMild steel\nmm\nPREVIOUS DATE\nCURRENT DATE\nMIN. REQ.\n"
                                          "2020-01-23\n2022-11-17\n14.10"))

    def test_label_beside_value_without_a_colon(self):
        self.assertEqual(WANTED, facts_in("Equipment ID K92\nEquipment type Knockout drum\nMaterial Mild steel\nDimensions mm\nPrevious survey 2020-01-23\n"
                                          "Present survey 2022-11-17\nMinimum thickness 14.10"))
        self.assertEqual(WANTED, facts_in("Equip. no. K92 Equip. type Knockout drum\nMatl. Mild steel Units mm\nPrevious 2020-01-23 Current 2022-11-17\nT min 14.10"))

    def test_label_and_value_in_one_cell(self):
        html = ("<table><tr><td>ASSET<br>K92</td><td>EQUIPMENT<br/>Knockout drum</td><td colspan=2>METAL<br>Mild steel</td><td>UNITS<br>mm</td></tr>"
                "<tr><td colspan='2'>EARLIER INSPECTION<br>2020-01-23</td><td>LATEST INSPECTION<br>2022-11-17</td><td>MINIMUM REQUIRED<br>14.10</td></tr>" + ROWS + "</table>")
        self.assertEqual(WANTED, facts_in(html))
        self.assertEqual(["Q-11"], [r["point_id"] for r in rows_in(html)])

    def test_label_and_value_in_cells_side_by_side(self):
        self.assertEqual(WANTED, facts_in(table(["Equipment No.", "K92", "Description", "Knockout drum"], ["Material of construction", "Mild steel", "Units of measurement", "mm"],
                                                ["Date of last inspection", "2020-01-23", "Date of this inspection", "2022-11-17"], ["Min. allowable thickness", "14.10", "Drawing", "None"])))
        self.assertEqual(WANTED, facts_in("| Tag no. | K92 |\n| --- | --- |\n| Type | Knockout drum |\n| Material | Mild steel |\n| Unit | mm |\n| Previous | 2020-01-23 |\n"
                                          "| Current | 2022-11-17 |\n| Required min. | 14.10 |"))

    def test_a_row_of_labels_above_a_row_of_values(self):
        self.assertEqual(WANTED, facts_in(table(["Tag no.", "Type", "Material", "Unit", "Previous date", "Current date", "Min. req."], list(WANTED.values()))))
        self.assertEqual(WANTED, facts_in(table(["ASSET", "EQUIPMENT", "METAL", "UNITS"], list(WANTED.values())[:4],
                                                ["EARLIER INSPECTION", "LATEST INSPECTION", "MINIMUM REQUIRED"], list(WANTED.values())[4:])))

    def test_a_line_of_labels_above_a_line_of_values(self):
        found = facts_in("Tag no. Type Material Unit Previous date Current date Min. req.\nC-63 Column overhead line Stainless steel in 14-12-2018 15-12-2022 0.280")
        self.assertEqual({"equipment_tag": "C-63", "unit": "in", "previous_date": "14-12-2018", "current_date": "15-12-2022", "required_thickness": "0.280"}, found)
        self.assertEqual({"previous_date": "12 Mar 2020", "equipment_type": "Wash drum", "current_date": "9 May 2024"},
                         facts_in("Previous inspection Equipment type Current inspection\n12 Mar 2020 Wash drum 9 May 2024"))
        for line in ["C-63 14-12-2018 0.280", "C-63 in 14-12-2018", "in 14-12-2018 0.280", "", "C-63 in 14-12-2018 0.280 0.500"]:  # One value is missing, or one is too many.
            self.assertEqual({}, facts_in("Tag no. Unit Previous date Min. req.\n" + line), line)

    def test_facts_below_the_readings_and_the_unit_in_a_sentence(self):
        found = facts_in("Spot Place Original Earlier Latest Metal loss\nP-1 Bottom 9.00 8.55 8.38 0.17\nAll thicknesses are in millimetres.\n"
                         "Line no.: P-560 Type: Cooling water piping Material: Carbon steel\nEarlier inspection: 25 January 2020 Latest inspection: 17 January 2024\n"
                         "Minimum required wall: 5.80 mm")
        self.assertEqual({"unit": "mm", "equipment_tag": "P-560", "equipment_type": "Cooling water piping", "material": "Carbon steel",
                          "previous_date": "25 January 2020", "current_date": "17 January 2024", "required_thickness": "5.80 mm"}, found)

    def test_dates_and_unit_in_the_headings_of_the_columns(self):
        html = ("<table><tr><th>CML</th><th>Location</th><th>Nominal<br>(mm)</th><th>Previous (mm)<br>22-Jul-2019</th><th>Current (mm)<br>14-Sep-2023</th><th>Loss<br>(mm)</th></tr>"
                "<tr><td>V-1</td><td>Top</td><td>20.00</td><td>19.67</td><td>19.44</td><td>0.23</td></tr></table>")
        found = clean(sheet_in("Asset no.: V-902", html))
        self.assertEqual(("2019-07-22", "2023-09-14", "mm", "V-902"), tuple(found["header"][f] for f in ("previous_date", "current_date", "unit", "equipment_tag")))
        self.assertEqual([{"point_id": "V-1", "location": "Top", "nominal": "20.00", "previous": "19.67", "current": "19.44", "printed_loss": "0.23"}], found["rows"])

    def test_date_styles(self):
        for date in ["12 Mar 2020", "12-Mar-2020", "March 12, 2020", "2020/03/12", "Mar 12, 2020", "12th March 2020", "Thu 12 Mar 2020", "2020 - 03 - 12", "2020-Mar-12"]:
            for text in [f"Previous inspection: {date}", f"PREVIOUS INSPECTION\n{date}", table(["Previous inspection", date])]:
                self.assertEqual("2020-03-12", clean({"header": facts_in(text)})["header"]["previous_date"], text)


class NeverTakenTests(unittest.TestCase):
    def test_no_html_label_or_reading_becomes_a_value(self):
        for text in ["UNITS\nEARLIER INSPECTION\nLATEST INSPECTION\nMINIMUM REQUIRED\nZone\nRef\nNominal\n19.00", "<table><tr><td>ASSET<br></td><td>UNITS</td></tr>" + ROWS + "</table>",
                     "Required minimum:\nPoint Location Nominal Previous Current Loss\nP1 Top 12.0 11.6 11.2 0.4",
                     table(["Required minimum", ""], ["12.00", "11.60"]), "Minimum 8.32 8.20 0.12", "Required min.\nP1\n12.0", "Current 11.2 Previous 11.6",
                     "Point\nLocation\nNominal\nPrevious\nCurrent\nMin. req.\n1\nTop\n12.0"]:
            found = facts_in(text)
            self.assertEqual({}, {k: v for k, v in found.items() if k != "organisation"}, text)

    def test_an_unclosed_or_broken_table_gives_no_tags(self):
        for text in ["<table><tr><td>ASSET<br>K92<td>UNITS<br>mm", "<table><tr><td>ASSET<br>K92</td><td>UNITS<br>mm</td></tr>", "<p>ASSET</p><p>K92</p><p>UNITS</p><p>mm</p>"]:
            self.assertEqual({"equipment_tag": "K92", "unit": "mm"}, facts_in(text), text)

    def test_a_lowest_reading_is_not_the_required_minimum(self):
        for text in ["Point Location Nominal Previous Current Loss\nP1 Top 12.0 11.6 11.2 0.4\nMinimum: 11.2", table(["Point", "Nominal", "Previous", "Current"], ["P1", "12.0", "11.6", "11.2"], ["Minimum", "", "", "11.2"]),
                     "Minimum reading: 11.2", "Min. measured thickness: 11.2"]:
            self.assertNotIn("required_thickness", facts_in(text), text)

    def test_labels_about_something_else(self):
        found = facts_in("Next inspection: 2028-01-01\nNext inspection due: 2028-01-01\nReport no.: R-17\nDate of issue: 2024-01-01\nReport date: 2024-01-02\nCalibration date: 2024-01-03\n"
                         "Corrosion allowance: 3.0 mm\nNominal thickness: 12.0 mm\nMax. allowable pressure: 16\nMin. design temperature: 14\nInspected by: A. Person\nType of inspection: Routine\nDate installed: 2001-01-01")
        self.assertEqual({}, found)

    def test_an_empty_place_is_not_filled_from_the_next_one(self):
        self.assertEqual({}, facts_in("Previous inspection:\nCurrent inspection:\n2022-11-17\n"))
        self.assertEqual({}, facts_in("PREVIOUS DATE\nCURRENT DATE\n2022-11-17"))  # It may belong to either.
        self.assertEqual({"unit": "mm"}, facts_in(table(["Tag no.", "Unit", "Min. req."], ["", "mm", ""])))
        self.assertEqual({"unit": "mm"}, facts_in(table(["Required min.", "", "Unit", "mm"], ["14.10", "", "", ""])))

    def test_two_different_values_cancel_each_other(self):
        self.assertNotIn("equipment_tag", facts_in("Tag: K92\nTag no.: K93"))
        self.assertNotIn("required_thickness", facts_in("Required minimum: 14.1", "Required minimum: 11.0"))
        self.assertEqual("14.1 mm", facts_in("Required minimum: 14.1 mm", "Required minimum: 14.10")["required_thickness"])
        self.assertEqual("2022-11-17", facts_in("Date: 2022-12-01\nCurrent inspection: 2022-11-17")["current_date"])  # The clearer label counts.

    def test_labels(self):
        for label, field in [("Equipment Tag No.", "equipment_tag"), ("Vessel No.", "equipment_tag"), ("Date of previous inspection", "previous_date"), ("Last UT survey date", "previous_date"),
                             ("This visit", "current_date"), ("Inspection date", "current_date"), ("t-min", "required_thickness"), ("Min. req'd thickness (mm)", "required_thickness"),
                             ("Retirement limit", "required_thickness"), ("Measurement unit", "unit"), ("All readings in", "unit"), ("Plant / Site", "organisation"), ("Shell material", "material"),
                             ("Metal loss", None), ("Asset designation", "equipment_tag"), ("Vessel ID", "equipment_tag"), ("Item under inspection", "equipment"), ("Construction material", "material"),
                             ("Wall material", "material"), ("Values are in", "unit"), ("Measured in", "unit"), ("Previous campaign", "previous_date"), ("Inspected on", "current_date"),
                             ("Minimum permitted wall", "required_thickness"), ("Least allowable thickness", "required_thickness"), ("Lowest thickness", None), ("Lowest reading", None),
                             ("Baseline survey", "previous_date"), ("Name of company", "organisation"), ("Inspection company", None), ("Last calibration", "other"),
                             ("Allowable pressure", None), ("Allowable", None), ("Previous and current inspection", None), ("Remaining life", None), ("in", None), ("", None)]:
            self.assertEqual(field, field_of(label), label)

    def test_columns(self):
        for heading, field in [("Previous reading (mm)", "previous"), ("This visit", "current"), ("2020 survey", None), ("Wastage", "printed_loss"), ("Design thk.", "nominal"), ("Spot", "point_id"),
                               ("TML No.", "point_id"), ("Test area", "location"), ("Point location", "location"), ("Location no.", "point_id"), ("Last, in", "previous"), ("Corrosion rate", None),
                               ("Remaining life", None), ("Min. required", None), ("Loss since last", "printed_loss"), ("Remarks", None), ("Measured", "current"), ("Measuring point", "point_id"), ("Check point", "point_id"), ("Where measured", "location"),
                               ("Previous minus current", "printed_loss"), ("Loss (prev. - curr.)", "printed_loss"), ("Previous loss", None), ("Initial thickness", "nominal"), ("t act", "current"),
                               ("Position no.", "point_id"), ("Nominal wall, mm", "nominal"), ("Reading now", "current"), ("Wall lost", "printed_loss")]:
            self.assertEqual(field, column_of(heading), heading)


class TableTests(unittest.TestCase):
    def test_a_heading_of_two_rows(self):
        right = [{"point_id": "A1", "location": "Top", "nominal": "12.0 mm", "previous": "11.6 mm", "current": "11.2 mm", "printed_loss": "0.4"}]
        spans = ("<table><tr><th rowspan=2>Point</th><th rowspan=2>Location</th><th colspan=3>Thickness (mm)</th><th rowspan=2>Loss</th></tr>"
                 "<tr><th>Nominal</th><th>Previous</th><th>Current</th></tr><tr><td>A1</td><td>Top</td><td>12.0</td><td>11.6</td><td>11.2</td><td>0.4</td></tr></table>")
        self.assertEqual(right, rows_in(spans))
        self.assertEqual(right, rows_in(spans.replace(" rowspan=2", "")))  # The reader forgot that they reach down.
        # Without any span, which number belongs to which heading is not sure.
        self.assertEqual([], rows_in(spans.replace(" rowspan=2", "").replace(" colspan=3", "")))

    def test_facts_in_the_same_table_are_not_readings(self):
        html = "<table>" + ROWS + "<tr><td colspan=2>Minimum required</td><td>14.10</td></tr><tr><td colspan=6>All readings in mm</td></tr></table>"
        self.assertEqual(1, len(rows_in(html)))
        self.assertEqual({"required_thickness": "14.10", "unit": "mm"}, facts_in(html))

    def test_a_running_number_beside_the_point(self):
        self.assertEqual([{"point_id": "A1", "previous": "9.7", "current": "9.4"}], rows_in(table(["No.", "Point", "Previous", "Current"], ["1", "A1", "9.7", "9.4"])))

    def test_columns_headed_only_by_a_date(self):
        html = table(["Point", "Nominal", "14 Sep 2023", "22 Jul 2019"], ["A1", "12.0", "11.2", "11.6"])
        self.assertEqual([{"point_id": "A1", "nominal": "12.0", "previous": "11.6", "current": "11.2"}], rows_in(html))

    def test_more_values_than_columns_are_not_shifted_into_place(self):
        rows = rows_in(table(["Point", "Previous", "Current"], ["A1", "9.7", "9.4"], ["A2", "9.6", "9.5"], ["A3", "9.6", "9.5", "9.1"]))
        self.assertEqual(["9.4", "9.5", "unreadable"], [r["current"] for r in rows])


class LinesTests(unittest.TestCase):
    HEAD = "Point Location Nominal (mm) Previous reading Current reading Loss\n"

    def test_readings_in_the_text_when_the_table_answer_holds_another_table(self):
        found = sheet_in("Tag no. Unit\nC-63 mm\n" + self.HEAD + "1A North side 12.00 11.60 11.20 0.40\n2A Seam 1 12.00 11.50 11.40 0.10\nChecked by A. Person",
                         table(["Tag no.", "Unit"], ["C-63", "mm"]))
        self.assertEqual({"equipment_tag": "C-63", "unit": "mm"}, found["header"])
        self.assertEqual([("1A", "North side", "12.00 mm", "11.60", "11.20", "0.40"), ("2A", "Seam 1", "12.00 mm", "11.50", "11.40", "0.10")], [tuple(r.values()) for r in found["rows"]])

    def test_a_line_with_an_empty_cell_is_never_shifted_into_place(self):
        for line in ["1A North side 12.00 11.60 11.20", "1A Seam 1 12.00 11.60 11.20", "1A North side 12.00 11.60 11.20 ok", "12.00 11.60 11.20 0.40", "1A 12.00 11.60 11.20 0.40"]:
            self.assertEqual([], sheet_in(self.HEAD + line, "")["rows"], line)


class OneReaderTests(unittest.TestCase):
    def test_used_sheet_8_has_no_minimum_and_a_guess_is_only_a_suggestion(self):
        """On this sheet Gemma gave 11.00, the nominal thickness, as the required minimum. GLM-OCR saw none."""
        saved = json.loads((SCANS / "holdout_1_readings.json").read_text())["holdout_08"]
        form = json.loads(saved["form"])
        self.assertEqual("11.00", form["header"]["required_thickness"])
        text = clean(sheet_in(saved["page"], saved["table"]))
        self.assertIsNone(text["header"]["required_thickness"])
        both = merge(clean(form), text)
        self.assertIsNone(both["sheet"]["header"]["required_thickness"])
        doubt = next(d for d in both["doubts"] if d["field"] == "required_thickness")
        self.assertEqual(("11.00", ["11.00", None]), (doubt["suggestion"], doubt["seen"]))
        self.assertIn(("required_thickness_missing", True), [(f["type"], f["fix"]) for f in check(both["sheet"], limits())])


class ReviewFindingTests(unittest.TestCase):
    """What a second look at the code found: each of these once gave a wrong value, or lost one."""

    def test_the_minimum_keeps_the_unit_beside_it_or_in_its_label(self):
        for text in ["Required minimum (in): 0.25", "Required minimum: 0.25 (in)", "Required minimum: 0.25 in"]:
            with self.subTest(text):
                found = facts_in(text + "\nUnit: mm")
                self.assertEqual("0.25 in", found["required_thickness"])
                flags = check(clean({"header": found, "rows": []}), limits())
                self.assertIn(("mixed_units", "required_thickness"), [(f["type"], f["field"]) for f in flags])
        self.assertEqual({"required_thickness": "14.10 mm"}, facts_in("Minimum required\n(mm)\n14.10"))

    def test_only_one_whole_positive_number_is_a_minimum(self):
        for value in ["6,5 mm", "-6.5 mm", "5.5, 6.5 mm", "5.5 / 6.5", ">11.2", "min.5 mm", "6 MPa", "6 C", "5-6"]:
            with self.subTest(value):
                self.assertNotIn("required_thickness", facts_in(f"Required minimum: {value}"))
        self.assertEqual("6.0", facts_in("Required minimum: 6.0 min.")["required_thickness"])

    def test_a_minimum_of_something_else_is_not_the_required_thickness(self):
        for line in ["Design pressure (min): 6", "Design temp. (min): 16", "Observed minimum thickness: 10.4 mm", "Measured minimum: 11.2", "Alert limit: 7.0"]:
            with self.subTest(line):
                self.assertEqual({}, facts_in(line))

    def test_a_table_whose_readings_are_named_by_dates_only(self):
        text = table(["Point", "Location", "Nominal", "2021-03-12", "2025-01-12", "Minimum"], ["P1", "Top", "12.0", "11.6", "11.2", "10.0"])
        found = sheet_in("", text)
        self.assertEqual({"previous_date": "2021-03-12", "current_date": "2025-01-12"}, found["header"])
        self.assertEqual(("11.6", "11.2"), (found["rows"][0]["previous"], found["rows"][0]["current"]))
        for first, second in [("2021", "2025"), ("2021 reading", "2025 reading"), ("Mar 2021 (mm)", "Jan 2025 (mm)"), ("Reading 2021-03-12", "Reading 2025-01-12")]:
            with self.subTest(first):
                row = rows_in(table(["Point", "Location", "Nominal", second, first], ["P1", "Top", "12.0", "11.2", "11.6"]))[0]
                self.assertEqual(("11.6", "11.2"), (row["previous"][:4], row["current"][:4]))
        self.assertEqual([], rows_in(table(["Point", "Location", "2019", "2021", "2025"], ["P1", "Top", "12.0", "11.6", "11.2"])))

    def test_two_different_values_or_units_cancel_each_other(self):
        for text, field in [("Required minimum: 6.0 mm\nRequired minimum: 6.0 cm", "required_thickness"), ("Unit: mm\nUnit: in", "unit"), ("Unit: mm (in)", "unit"),
                            ("Material: steel\nMaterial: brass", "material"), ("Type: Drum\nType: Tower", "equipment_type")]:
            with self.subTest(text):
                self.assertNotIn(field, facts_in(text))
        self.assertEqual("6.0 in", facts_in("Required minimum: 6.0\nMinimum required: 6.0 in")["required_thickness"])
        # The unit of the columns does not settle what the heading leaves open.
        rows = table(["Point", "Location", "Nominal (mm)", "Previous (mm)", "Current (mm)"], ["P1", "Top", "12.0", "11.6", "11.2"])
        self.assertNotIn("unit", sheet_in("Unit: mm\nUnit: in", rows)["header"])

    def test_a_number_that_covers_several_cells_is_not_copied_into_each(self):
        text = table(["Point", "Location", "Nominal", "Previous", "Current", "Loss"], ["P2", "Side", "12.0", "11.6", "11.2", "0.4"]).replace(
            "</table>", "<tr><td>P1</td><td>Top</td><td colspan=2>12.0</td><td>11.2</td><td>0.4</td></tr></table>")
        row = rows_in(text)[1]
        self.assertEqual(("unreadable", "unreadable", "11.2"), (row["nominal"], row["previous"], row["current"]))

    def test_an_empty_cell_moves_no_number(self):
        pipes = "| Point | Location | Nominal | Previous | Current | Loss |\n|---|---|---|---|---|---|\n|| Top | 12.0 | 11.6 | 11.2 | 0.4 |\n| P2 | Side | 12.0 || 11.2 | 0.4 |"
        first, second = rows_in(pipes)
        self.assertEqual(("", "12.0", "11.2"), (first["point_id"], first["nominal"], first["current"]))
        self.assertEqual(("", "11.2"), (second["previous"], second["current"]))
        short = rows_in(table(["Point", "Location", "Nominal", "Previous", "Current", "Loss"], ["P1", "Top", "12.0", "11.6", "11.2", "0.4"], ["P2", "Side", "11.6", "11.2", "0.4"]))[1]
        self.assertEqual({"unreadable"}, {short[f] for f in ("nominal", "previous", "current", "printed_loss")})
        self.assertNotIn("previous_date", facts_in("| Previous | Current | Tag |\n|| 2021-03-12 | V-301 |"))

    def test_other_dates_and_two_dates_are_not_inspection_dates(self):
        for line in ["Next scheduled inspection date: 2027-01-01", "Report submission date: 2025-01-01", "Previous inspection: 2024-01-01 / 2025-01-01"]:
            with self.subTest(line):
                self.assertEqual({}, facts_in(line))

    def test_more_ways_to_write_a_date_and_a_unit(self):
        for written in ["1Jan2025", "2025 01 01", "1 January 2025", "01-Jan-2025"]:
            with self.subTest(written):
                self.assertEqual("2025-01-01", clean({"header": facts_in(f"Current inspection: {written}"), "rows": []})["header"]["current_date"])
        for written in ["(mm)", "[mm]", "millimetres"]:
            self.assertEqual({"unit": "mm"}, facts_in(f"Unit: {written}"))

    def test_words_run_together_and_short_names(self):
        self.assertEqual({"equipment_tag": "V-301", "previous_date": "2021-03-12", "required_thickness": "6.0"},
                         facts_in("TagNo: V-301\nPreviousInspectionDate: 2021-03-12\nrequiredmin: 6.0"))
        for heading, field in [("Tnom", "nominal"), ("Tprev", "previous"), ("Tact", "current"), ("previousreading", "previous"), ("\u0394 (mm)", "printed_loss"),
                               ("Prev - curr", "printed_loss"), ("Remaining thickness", "current")]:
            self.assertEqual(field, column_of(heading), heading)
        self.assertIsNone(column_of("Remaining life"))
        for label, field in [("Retirement thickness", "required_thickness"), ("MAWT", "required_thickness"), ("Least permitted", "required_thickness"),
                             ("Previously inspected", "previous_date"), ("Measured on", "current_date"), ("Made of", "material"), ("Plant owner", "organisation")]:
            self.assertEqual(field, field_of(label), label)
        for label in ["Lowest reading", "Minimum found", "ID", "Ref"]:
            self.assertIsNone(field_of(label), label)

    def test_dates_and_units_on_a_row_of_their_own_below_the_columns(self):
        text = table(["Point", "Location", "Nominal", "Previous", "Current", "Loss"], ["", "", "mm", "2021-03-12", "2025-01-12", "mm"], ["P1", "Top", "12.0", "11.6", "11.2", "0.4"])
        found = clean(sheet_in("", text))
        self.assertEqual(("mm", "2021-03-12", "2025-01-12"), tuple(found["header"][f] for f in ("unit", "previous_date", "current_date")))
        self.assertEqual(["P1"], [row["point_id"] for row in found["rows"]])

    def test_readings_in_two_parts(self):
        heading = ["Point", "Location", "Nominal", "Previous", "Current", "Loss"]
        first, second = ["P1", "Top", "12.0", "11.6", "11.2", "0.4"], ["P2", "Side", "12.0", "11.5", "11.1", "0.4"]
        self.assertEqual(["P1", "P2"], [r["point_id"] for r in rows_in(table(heading, first) + table(heading, second))])
        lines = "\n".join(" ".join(row) for row in (heading, first, heading, second))
        self.assertEqual(["P1", "P2"], [r["point_id"] for r in sheet_in(lines, "")["rows"]])

    def test_columns_readings_and_html_are_never_a_value(self):
        for text in ["Tag:\nPOINT ID", "Tag:\nP1 Top 12.0 11.6 11.2", "Tag: &lt;td&gt;", "Material: &lt;b&gt;steel"]:
            with self.subTest(text):
                self.assertEqual({}, facts_in(text))

    def test_a_cell_with_a_broken_tag_is_not_sure(self):
        text = table(["Point", "Location", "Nominal", "Previous", "Current"], ["P1", "Top", "12.0", "11.6", "11.2"])
        self.assertEqual("unreadable", rows_in(text.removesuffix("td></tr></table>"))[0]["current"])

    def test_odd_text_takes_no_long_time_and_breaks_nothing(self):
        began = time.monotonic()
        facts_in("Report " * 24)
        facts_in("<table><tr><td colspan=" + "9" * 4301 + ">x</td></tr></table>")
        self.assertLess(time.monotonic() - began, 5)


class SecondReviewTests(unittest.TestCase):
    """What the check of those fixes found."""

    def test_lines_that_give_no_fact(self):
        for line in ["Least allowable pressure: 6", "Instrument tag: G-07", "Gauge tag: G-07", "Measured minimum 8.7 mm", "Wall loss limit 0.50 mm", "Alert limit 7.0",
                     "Required minimum: 6.0 mm (shell) / 8.0 mm (head)", "Required minimum: 6.0 OR 8.0", "Tag: V-301 / V-302", "Tag: V-301, V-302", "Required minimum (mm/in): 6.0",
                     "Measured on: 2024-06-15\nCurrent inspection: 2023-03-15"]:
            with self.subTest(line):
                self.assertEqual({}, facts_in(line))
        self.assertEqual({"equipment_tag": "V-301"}, facts_in("Tag: V-301\nInstrument tag: G-07"))

    def test_the_unit_of_the_minimum_is_never_lost(self):
        for text in ["Minimum required in inches: 0.25", "Tag No.   Required minimum (in)\nP-100   0.25", "Required minimum: 0.25000\nRequired minimum: 0.25 in",
                     "Required minimum: 0.25 in\nRequired minimum: 0.25000"]:
            with self.subTest(text):
                self.assertEqual("0.25 in", facts_in("Unit: mm\n" + text)["required_thickness"])

    def test_facts_that_are_there(self):
        for text, wanted in [("MeasuredOn: 2024-02-18", {"current_date": "2024-02-18"}), ("NewInspectionDate: 2024-03-15", {"current_date": "2024-03-15"}),
                             ("Inspection date (YYYY-MM-DD): 2024-02-12", {"current_date": "2024-02-12"}), ("Required minimum:\n(mm)\n6.0", {"required_thickness": "6.0 mm"}),
                             ("Tag V-301 Unit mm Required min 6.0", {"equipment_tag": "V-301", "unit": "mm", "required_thickness": "6.0"}),
                             ("Example Works Inspection date: 2024-02-12", {"current_date": "2024-02-12"}), ("Tag: P-101 A/B", {"equipment_tag": "P-101 A/B"}),
                             ("Date: 2024-01-01\nCurrent inspection: 2024-01-02", {"current_date": "2024-01-02"})]:
            with self.subTest(text):
                self.assertEqual(wanted, {k: v for k, v in facts_in(text).items() if k != "organisation"})
        labels = "|Tag|Unit|Required minimum|Previous inspection date|Current inspection date|\n|V-301|mm|6.0|2020-03-12|2024-03-12|"
        self.assertEqual({"header": {"equipment_tag": "V-301", "unit": "mm", "required_thickness": "6.0", "previous_date": "2020-03-12", "current_date": "2024-03-12"}, "rows": []},
                         sheet_in(labels, ""))

    def test_a_row_of_labels_with_dates_below_is_not_the_heading_of_the_readings(self):
        text = table(["Tag", "Prior survey", "This survey", "Description"], ["HX12", "May 13, 2015", "2025/09/19", "Cooling water header"])
        rows = table(["Point", "Location", "Nominal", "Previous", "Current"], ["P1", "Top", "12.0", "11.6", "11.2"])
        found = clean(sheet_in(text + rows, text))
        self.assertEqual(("HX12", "2015-05-13", "2025-09-19", "Cooling water header"), tuple(found["header"][f] for f in ("equipment_tag", "previous_date", "current_date", "equipment_type")))
        self.assertEqual(["P1"], [row["point_id"] for row in found["rows"]])

    def test_inches_in_the_headings_do_not_make_them_labels_of_the_unit(self):
        row = rows_in(table(["Test point", "Description", "Design wall (in)", "Reading (in)", "Earlier (in)"], ["P1", "Top", "0.625", "0.508", "0.525"]))[0]
        self.assertEqual(("0.525 in", "0.508 in"), (row["previous"], row["current"]))

    def test_inches_below_their_label_in_one_cell(self):
        for label in ["Measured in", "Units of measure", "All thickness in"]:
            self.assertEqual({"unit": "in", "equipment_tag": "K92"}, facts_in(table([f"{label}<br>in", "Tag<br>K92"], ["Material<br>(mm)", ""])))

    def test_columns_named_by_months_are_put_in_the_right_order(self):
        for late, early in [("2024-12", "Mar 2024"), ("12/2024", "03/2024"), ("Dec 2024", "2024-03-01")]:
            with self.subTest(late):
                row = rows_in(f"|Point|Location|Nominal|{late}|{early}|Loss|\n|P1|Top|12|11.2|11.6|0.4|")[0]
                self.assertEqual(("11.6", "11.2"), (row["previous"], row["current"]))
        for heading in ["2021-01-15 / 2023-11-20|2022-01-23", "15/02/2021|03/04/2023|15/02/2025", "2024|Mar 2024"]:
            with self.subTest(heading):
                self.assertEqual({"header": {}, "rows": []}, sheet_in(f"|Point|{heading}|\n|P1|11.6|11.4|11.2|", ""))

    def test_two_units_for_one_column_leave_its_readings_unsure(self):
        found = sheet_in("|Point|Location|Nominal|Previous (mm)|Current (mm)|Loss|\n||||in|in||\n|P1|Top|12|11.6|11.2|0.4|", "")
        self.assertEqual(({}, "unreadable", "unreadable"), (found["header"], found["rows"][0]["previous"], found["rows"][0]["current"]))

    def test_dates_with_units_and_units_alone_below_the_columns(self):
        for below in ["||2021-01-15 (mm)|2024-09-14 (mm)|", "||2021-01-15|2024-09-14|\n||mm|mm|"]:
            found = clean(sheet_in(f"|Point|Previous|Current|\n{below}\n|P1|11.6|11.2|", ""))
            self.assertEqual(("2021-01-15", "2024-09-14", "mm", 1), (*(found["header"][f] for f in ("previous_date", "current_date", "unit")), len(found["rows"])))

    def test_headings_in_plain_text_that_explain_each_other(self):
        for text, wanted in [("Point Location Old New Loss\nP1 Top 11.5 11.2 0.3", ("11.5", "11.2")), ("Position Zone Old New\nP1 Top 11.6 11.2", ("11.6", "11.2")),
                             ("Point 2021 2024\nP1 11.6 11.2", ("11.6", "11.2")), ("Point Location Nominal Old New\nP1 Top 12.0 11.5 11.2", ("11.5", "11.2")),
                             ("|Point|OldThickness|NewThickness|\n|P1|11.6|11.2|", ("11.6", "11.2"))]:
            with self.subTest(text):
                row = sheet_in(text, "")["rows"][0]
                self.assertEqual(wanted, (row["previous"], row["current"]))

    def test_a_raised_or_crossed_out_digit_is_not_a_part_of_the_reading(self):
        for cell in ["11.2<sup>1</sup>", "11.<del>3</del>2"]:
            self.assertEqual("unreadable", rows_in(table(["Point", "Previous", "Current"], ["P1", "11.6", cell]))[0]["current"])

    def test_a_second_table_that_only_the_page_has_is_kept(self):
        first, second = table(["Point", "Previous", "Current"], ["P1", "11.6", "11.2"]), table(["Point", "Previous", "Current"], ["P2", "11.2", "11.1"])
        self.assertEqual(["P1", "P2"], [r["point_id"] for r in sheet_in(first + second, first)["rows"]])
        self.assertEqual(["P1"], [r["point_id"] for r in sheet_in(second, first)["rows"]])  # Another name may be a misread one.


class InchUnitTests(unittest.TestCase):
    """On second-set sheets 06 and 09, GLM-OCR wrote "Thickness unit in" and "Units in". The code took "in" for the end of the label."""

    def test_a_bare_in_after_a_label_of_the_unit_is_the_unit(self):
        for line in ["Thickness unit in", "Units in", "Unit in", "UNITS in", "Thickness unit\tin", "Units in\tThis inspection 22/12/2023"]:
            self.assertEqual("in", facts_in(line).get("unit"), line)
        self.assertEqual({"unit": "in", "required_thickness": "0.270"}, facts_in("Thickness unit in Required thickness 0.270"))

    def test_a_label_that_ends_in_in_still_takes_the_unit_after_it(self):
        for line, unit in [("Units in mm", "mm"), ("Units in: mm", "mm"), ("Thickness in mm", "mm"), ("Readings in inches", "in"), ("Thickness unit mm", "mm")]:
            self.assertEqual({"unit": unit}, facts_in(line), line)
        self.assertEqual({}, facts_in("Measured in"))

    def test_equipment_without_a_colon_names_the_type_only_when_a_plant_item_follows(self):
        """Sheet 09 also has "Equipment Wash column". A title like "Equipment thickness survey" is not a type."""
        for line, found in [("Equipment Wash column", {"equipment_type": "Wash column"}), ("Equipment Air receiver", {"equipment_type": "Air receiver"}),
                            ("Equipment V-101", {"equipment_tag": "V-101"}), ("Equipment thickness survey", {}), ("Equipment inspection record", {}),
                            ("Equipment List of vessels", {}), ("Equipment register for drums", {})]:
            self.assertEqual(found, facts_in(line), line)

    def test_both_sheets_read_whole_by_glm_ocr_and_the_one_reader_rule_still_holds(self):
        saved = json.loads((SCANS / "holdout_2_readings.json").read_text(encoding="utf-8"))
        for key in ["holdout2_06", "holdout2_09"]:
            with self.subTest(key):
                text = clean(sheet_in(saved[key]["page"], saved[key]["table"]))
                self.assertEqual("in", text["header"]["unit"])
                both = merge(clean(json.loads(saved[key]["form"])), text)
                self.assertEqual("in", both["sheet"]["header"]["unit"])
                self.assertNotIn("unit", [d["field"] for d in both["doubts"]])
                # Had GLM-OCR missed it again, the unit would stay empty, with Gemma's "in" only a suggestion.
                text["header"]["unit"] = None
                alone = merge(clean(json.loads(saved[key]["form"])), text)
                self.assertIsNone(alone["sheet"]["header"]["unit"])
                self.assertEqual("in", next(d for d in alone["doubts"] if d["field"] == "unit")["suggestion"])


class ThirdReviewTests(unittest.TestCase):
    """What the review of the inch fix and the second set found."""

    def test_a_bare_in_is_the_unit_only_when_no_other_unit_or_word_follows(self):
        for line, found in [("Units in\nmm", {"unit": "mm"}), ("Units in\tMM", {"unit": "mm"}), ("Units in\n(mm)", {"unit": "mm"}),
                            ("Units in Stock", {}), ("Units in\tstock", {}), ("Units in\nmm\nTag: V-1", {"unit": "mm", "equipment_tag": "V-1"})]:
            self.assertEqual(found, facts_in(line), line)
        self.assertEqual({"unit": "mm", "equipment_tag": "V-1"}, facts_in(table(["Units in<br>mm", "Tag<br>V-1"])))

    def test_rows_of_readings_below_fact_labels_stay_readings(self):
        text = table(["Tag", "Previous", "Current", "Unit", "Minimum"], ["P1", "11.6", "11.2", "mm", "11.2"], ["P2", "11.8", "11.3", "mm", "11.3"])
        found = sheet_in(text, text)
        self.assertEqual(["P1", "P2"], [row["point_id"] for row in found["rows"]])
        self.assertNotIn("required_thickness", found["header"])
        self.assertNotIn("equipment_tag", found["header"])

    def test_a_raised_or_crossed_out_digit_after_a_label_spoils_the_value(self):
        for cell in ["Required minimum: 6.0<sup>1</sup>", "Required minimum: <del>6.0</del> 7.0", "Required minimum: 6<sub>.0</sub>"]:
            self.assertNotIn("required_thickness", facts_in(table([cell, "Tag: V-1"])), cell)
        self.assertEqual("6.0", facts_in(table(["Required minimum (mm<sup>*</sup>): 6.0", "Tag: V-1"]))["required_thickness"])  # A mark beside no number.

    def test_a_repeated_unit_below_the_headings_keeps_the_readings(self):
        text = table(["Point", "Previous (mm)", "Current (mm)"], ["", "mm", "mm"], ["P1", "11.6", "11.2"])
        self.assertEqual([("P1", "11.6", "11.2")], [(r["point_id"], r["previous"], r["current"]) for r in clean(sheet_in(text, text))["rows"]])

    def test_equipment_titles_and_next_cells_are_not_types(self):
        for line, found in [("Equipment in this column", {}), ("Equipment Wash column\tVent line", {}),
                            ("Equipment Wash column\tUnit mm", {"equipment_type": "Wash column", "unit": "mm"})]:
            self.assertEqual(found, facts_in(line), line)

    def test_two_tags_or_two_minimums_give_none(self):
        for line in ["Tag: V-301 OR V-302", "Tag: V-301, V-302.", "Required minimum: 6 mm (Shell) 8 mm (Head)"]:
            self.assertEqual({}, facts_in(line), line)
        self.assertEqual({"equipment_tag": "V-301", "equipment_type": "Knockout drum"}, facts_in("Tag: V-301, Knockout drum"))

    def test_an_organisation_found_without_a_label_is_never_html(self):
        for line in ["ABC Works &lt;td&gt;\nTag: V-1", "ABC Works <td\nTag: V-1"]:
            self.assertEqual({"equipment_tag": "V-1"}, facts_in(line), line)


if __name__ == "__main__":
    unittest.main()
