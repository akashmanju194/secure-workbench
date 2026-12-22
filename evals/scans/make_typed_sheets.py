"""Makes the four invented typed sheets in evals/scans/typed/ and their answers.

    python3 evals/scans/make_typed_sheets.py

Every organisation, piece of equipment and reading is invented. Two files are the app's Excel
template filled in, and two are CSV files laid out as a thickness gauge might export them.

- typed_01.xlsx: a clean metric sheet. It should become a note.
- typed_02.csv:  a clean gauge export in inches, with its columns in a shuffled order and the job's
                 facts repeated on every line. It should become a note.
- typed_03.xlsx: a typing mistake: one current reading is thicker than the previous one, so its
                 printed loss does not add up either. The app must stop and flag both.
- typed_04.csv:  a gauge export with two headings the app does not know, "Wall" and "Probe". The
                 app must stop and ask a person what each column holds. Wall is the current reading,
                 and Probe is not used.
"""

import io
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))

import openpyxl  # noqa: E402

from server.typed import FACTS, FACTS_FROM, TABLE_AT, template  # noqa: E402

FIELDS = ["point_id", "location", "nominal", "previous", "current", "printed_loss"]


def loss(previous, current, places):
    return round(previous - current, places)


def rows(points, places):
    return [dict(zip(FIELDS, [p, where, nominal, previous, current, loss(previous, current, places)]))
            for p, where, nominal, previous, current in points]


SHEETS = [
    {"id": "typed_01", "file": "typed/typed_01.xlsx", "conditions": ["typed", "clean"],
     "header": {"organisation": "Example Refining Works (invented sample)", "equipment_tag": "T-411", "equipment_type": "Storage tank",
                "material": "Carbon steel", "unit": "mm", "previous_date": "2020-05-14", "current_date": "2024-05-20",
                "required_thickness": 7.5},
     "readings": rows([("S1", "Shell course 1 north", 12.0, 11.62, 11.31), ("S2", "Shell course 1 south", 12.0, 11.58, 11.22),
                       ("S3", "Shell course 2 east", 10.0, 9.71, 9.48), ("S4", "Shell course 2 west", 10.0, 9.66, 9.40),
                       ("R1", "Roof centre", 10.0, 9.62, 9.41), ("N1", "Inlet nozzle", 8.0, 7.74, 7.51)], 2),
     "expected_flags": []},
    {"id": "typed_02", "file": "typed/typed_02.csv", "conditions": ["gauge csv", "inches", "shuffled columns"],
     "header": {"organisation": "Example Gas Plant (invented sample)", "equipment_tag": "E-208", "equipment_type": "Heat exchanger shell",
                "material": "Carbon steel", "unit": "in", "previous_date": "2021-09-02", "current_date": "2025-09-15",
                "required_thickness": 0.28},
     "readings": rows([("TML-01", "Inlet channel", 0.5, 0.471, 0.452), ("TML-02", "Shell top", 0.5, 0.468, 0.447),
                       ("TML-03", "Shell bottom", 0.5, 0.462, 0.433), ("TML-04", "Outlet channel", 0.5, 0.475, 0.461),
                       ("TML-05", "Rear head", 0.5, 0.473, 0.455)], 3),
     "expected_flags": []},
    {"id": "typed_03", "file": "typed/typed_03.xlsx", "conditions": ["typed", "typing mistake"],
     "header": {"organisation": "Example Refining Works (invented sample)", "equipment_tag": "V-117", "equipment_type": "Knockout drum",
                "material": "Killed carbon steel", "unit": "mm", "previous_date": "2019-11-04", "current_date": "2024-11-12",
                "required_thickness": 9.0},
     "readings": [*rows([("K1", "Top head", 16.0, 15.42, 15.05), ("K2", "Shell north", 16.0, 15.37, 14.96)], 2),
                  # Typed as 15.91 instead of 14.91. The loss beside it was typed right, so it no longer adds up.
                  {"point_id": "K3", "location": "Shell south", "nominal": 16.0, "previous": 15.33, "current": 15.91, "printed_loss": 0.42},
                  *rows([("K4", "Bottom head", 16.0, 15.29, 14.88), ("K5", "Boot", 12.0, 11.21, 10.73)], 2)],
     "expected_flags": [{"type": "thickness_grew", "point_id": "K3", "field": "current"},
                        {"type": "loss_mismatch", "point_id": "K3", "field": "printed_loss"}]},
    {"id": "typed_04", "file": "typed/typed_04.csv", "conditions": ["gauge csv", "unknown columns"],
     "header": {"organisation": "Example Chemicals (invented sample)", "equipment_tag": "P-332", "equipment_type": "Process line",
                "material": "Stainless steel", "unit": "mm", "previous_date": "2022-02-21", "current_date": "2025-02-24",
                "required_thickness": 3.2},
     "readings": rows([("L1", "Elbow 1 outer", 7.11, 6.62, 6.41), ("L2", "Straight run", 7.11, 6.81, 6.70),
                       ("L3", "Elbow 2 outer", 7.11, 6.55, 6.27), ("L4", "Reducer", 7.11, 6.74, 6.58)], 2),
     "needs_mapping": True,
     "mapping": {"0": "point_id", "1": "location", "2": "nominal", "3": "previous", "4": "current", "5": "printed_loss",
                 "6": "not_used", "7": "unit", "8": "current_date", "9": "previous_date", "10": "equipment_tag",
                 "11": "required_thickness", "12": "equipment_type", "13": "material", "14": "organisation"},
     "expected_flags": []},
]


def number(value, places):
    return f"{value:.{places}f}"


def workbook(sheet):
    book = openpyxl.load_workbook(io.BytesIO(template()))
    page = book["Inspection"]
    for n, field in enumerate(FACTS, FACTS_FROM):
        value = sheet["header"][field]
        if field.endswith("_date"):
            value = datetime.fromisoformat(value)
            page.cell(n, 2).number_format = "yyyy-mm-dd"
        if field == "required_thickness":
            page.cell(n, 2).number_format = "0.0"
        page.cell(n, 2, value)
    for r, row in enumerate(sheet["readings"], TABLE_AT + 1):
        for c, field in enumerate(FIELDS, 1):
            cell = page.cell(r, c, row[field])
            if c >= 3:
                cell.number_format = "0.00"  # So that 12.0 is read as 12.00, as it is typed and shown.
    book.properties.creator = "Secure Workbench (invented sample)"
    book.properties.created = book.properties.modified = datetime(2026, 12, 22)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def gauge_csv(sheet, headings, fields, places):
    header, lines = sheet["header"], [",".join(headings)]
    for row in sheet["readings"]:
        values = []
        for field in fields:
            if field is None:
                values.append("A2")  # The probe, which the app does not use.
            elif field in FIELDS:
                values.append(row[field] if field in ("point_id", "location") else number(row[field], places))
            else:
                value = header["current_date" if field == "date" else field]
                values.append(str(value))
        lines.append(",".join(f'"{v}"' if "," in v else v for v in values))
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def main():
    folder = ROOT / "typed"
    folder.mkdir(exist_ok=True)
    one, two, three, four = SHEETS
    (folder / "typed_01.xlsx").write_bytes(workbook(one))
    (folder / "typed_02.csv").write_bytes(gauge_csv(
        two, ["Date", "Reading (in)", "Unit", "TML", "Location", "Previous", "Nominal", "Tag", "t min", "Previous date",
              "Equipment type", "Material", "Organisation", "Loss"],
        ["date", "current", "unit", "point_id", "location", "previous", "nominal", "equipment_tag", "required_thickness", "previous_date",
         "equipment_type", "material", "organisation", "printed_loss"], 3))
    (folder / "typed_03.xlsx").write_bytes(workbook(three))
    (folder / "typed_04.csv").write_bytes(gauge_csv(
        four, ["Point", "Location", "Nominal", "Previous", "Wall", "Loss", "Probe", "Unit", "Date", "Previous date", "Tag",
               "Required", "Equipment type", "Material", "Organisation"],
        ["point_id", "location", "nominal", "previous", "current", "printed_loss", None, "unit", "date", "previous_date",
         "equipment_tag", "required_thickness", "equipment_type", "material", "organisation"], 2))
    answers = {"set": "typed", "invented": True, "sheets": SHEETS}
    (ROOT / "typed_answers.json").write_text(json.dumps(answers, indent=1) + "\n", encoding="utf-8")
    print(f"Wrote 4 files to {folder} and typed_answers.json")


if __name__ == "__main__":
    main()
