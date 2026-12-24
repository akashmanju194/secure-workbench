"""A typed Excel sheet or a thickness gauge's CSV, read by plain code. No model reads it.

Only who reads the file differs from a scan. What is read becomes the same sheet as a scan gives,
{"header": {...}, "rows": [...]}, and goes through the same checks, the same confirmation by a
person, the same calculation, the same draft and the same check of the draft.

Nothing here corrects a value or fills a gap. A file that cannot be read safely is refused with
the reason, and the reason names the cell. A row is never dropped without saying so.
"""

import csv
import io
import re
import warnings
import zipfile
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from server.readings import HEADER, MAX_TEXT, NUMBERS, OTHER_UNITS, ROW, UNITS, iso_date, measurement, tidy, unit_of
from server.scan import KINDS, BadScan

TEMPLATE_MARK = "Secure Workbench typed inspection sheet, version 1"
SHEET_NAME = "Inspection"
FACTS = list(HEADER)                      # Rows 3 to 10 of the template, in this order.
FACTS_FROM = 3
TABLE_AT = 13                             # The headings of the readings. The readings start on the next row.
COLUMNS = list(ROW)                       # Columns A to F of the readings, in this order.
COLUMN_TITLES = {**ROW, "printed_loss": "Loss"}
MAX_LINES = 1000                          # A file with more rows than this is refused, so that a huge one cannot slow the app.
MAX_COLUMNS = 40
MAX_UNPACKED = 50 * 1024 * 1024           # An .xlsx is a zip file. Refused if it would unpack to more than this.
MAX_PARTS = 500
OLD_EXCEL = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# What a column of a gauge's CSV may be called. Only an exact match counts, after capitals, spaces,
# punctuation and a unit in brackets are put aside. Anything else is asked of a person.
FIELDS = {
    "point_id": "Point", "location": "Location", "nominal": "Nominal", "previous": "Previous reading",
    "current": "Current reading", "printed_loss": "Loss", "unit": "Unit", "current_date": "Date of the reading",
    "previous_date": "Previous inspection date", "equipment_tag": "Equipment tag", "required_thickness": "Required minimum thickness",
    "equipment_type": "Equipment type", "material": "Material", "organisation": "Organisation",
}
NAMES = {
    "point_id": ["point", "point id", "pointid", "point no", "point number", "point name", "pt", "pt id", "tp", "test point",
                 "tml", "tml id", "tml no", "cml", "cml id", "cml no"],
    "location": ["location", "position", "description", "location description"],
    "nominal": ["nominal", "nominal thickness", "nom", "original thickness"],
    "previous": ["previous", "previous reading", "previous thickness", "prev", "prev reading", "last reading", "earlier reading"],
    "current": ["reading", "thickness", "current", "current reading", "current thickness", "measured", "measured thickness",
                "thk", "value", "ut reading"],
    "printed_loss": ["loss", "thickness loss", "metal loss", "wall loss"],
    "unit": ["unit", "units", "uom", "unit of measure"],
    "current_date": ["date", "reading date", "measured on", "measurement date", "date measured", "inspection date", "current date"],
    "previous_date": ["previous date", "previous inspection date", "last inspection date"],
    "equipment_tag": ["tag", "equipment tag", "equipment id", "equipment no", "asset", "asset tag", "asset id"],
    "required_thickness": ["required", "required thickness", "required minimum", "required minimum thickness", "minimum required",
                           "t min", "tmin", "t required", "minimum thickness", "retirement thickness"],
    "equipment_type": ["equipment type", "equipment", "type"],
    "material": ["material", "material of construction", "moc"],
    "organisation": ["organisation", "organization", "company", "site", "plant"],
}
BY_NAME = {name: field for field, names in NAMES.items() for name in names}
NOT_USED = "not_used"
READER = {"xlsx": "plain code (openpyxl)", "csv": "plain code (the csv module)"}
ONE_PER_FILE = ("unit", "previous_date", "equipment_tag", "required_thickness", "equipment_type", "material", "organisation")
READINGS = tuple(NUMBERS)


class BadSheet(BadScan):
    """This file cannot be used. The message is fit to show to a person, and names the cell when there is one."""


def is_typed(data: bytes) -> bool:
    """Whether this upload goes to plain code and not to the scan readers. What is in the file decides:
    a PNG, a JPG or a PDF is a scan. Anything else is read here, or refused here with the reason."""
    return not data.startswith(tuple(KINDS))


def read(data: bytes, name: str, mapping: Optional[Dict[int, str]] = None) -> Dict[str, Any]:
    """The file as {"kind", "sheet", "notes", "columns", "certain", "texts"}. Raises BadSheet.

    For a CSV whose columns are not all known for certain, sheet is None and columns says what
    was found, until a person gives a mapping: {column number: field or "not_used"}.
    """
    if not data:
        raise BadSheet("The file is empty.")
    if data.startswith(OLD_EXCEL):
        raise BadSheet("This is an old Excel file (.xls) or a workbook locked with a password. Save it as .xlsx without a password.")
    if data.startswith(b"PK\x03\x04"):
        if not name.lower().endswith(".xlsx"):
            raise BadSheet("This file is not a PNG, JPG, PDF, Excel (.xlsx) or CSV file.")
        return read_workbook(data)
    if name.lower().endswith(".csv"):
        return read_csv(data, mapping)
    raise BadSheet("This file is not a PNG, JPG, PDF, Excel (.xlsx) or CSV file." if not name.lower().endswith((".xlsx", ".xlsm", ".xls"))
                   else "This file is named as an Excel file, but it is not one. Save it again as .xlsx.")


# Values, cell by cell

def number_text(value: Any, where: str) -> Optional[str]:
    """A reading as plain text, such as "10.4", or None for an empty cell. Anything that is not one number is refused."""
    if value is None:
        return None
    if isinstance(value, bool) or isinstance(value, (datetime, date, time)):
        raise BadSheet(f"{where} is not a number: {display(value)}. Type the reading itself.")
    if isinstance(value, (int, float)):
        try:
            number = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
        except InvalidOperation:
            raise BadSheet(f"{where} is not a number that can be used: {value!r}.") from None
        if not number.is_finite():
            raise BadSheet(f"{where} is not a number that can be used: {value!r}.")
        return format(number, "f")
    text = tidy(value)
    if text is None and str(value).strip():
        raise BadSheet(f"{where} holds {str(value).strip()[:40]!r}, which is not a number. Leave the cell empty if there is no reading.")
    if text is None:
        return None
    if measurement(text)[0] is None:
        raise BadSheet(f"{where} is not a number: {display(text)}. Type the reading as a plain number, such as 10.4, "
                       "with a point for the decimals, or leave the cell empty.")
    return text


def as_shown(text: Optional[str], value: Any, look: str, where: str) -> Optional[str]:
    """A number from a cell with as many decimals as Excel shows, so that 12.0 stays 12.0. A cell that shows
    fewer decimals than it holds is refused, because the app would read a number that nobody sees. So is a
    number format other than General or plain decimals, such as "P"000 or 0%, which shows something else."""
    if text is None or not isinstance(value, (int, float)) or isinstance(value, bool) or (look or "General") == "General":
        return text
    found = re.fullmatch(r"(?:#,##)?0(?:\.(0+))?", look)
    if not found:
        raise BadSheet(f"{where} holds {text} with the number format {look!r}, so Excel may show something other than what it holds. "
                       "Set the cell's format to General or Number, or type the value as text.")
    places, held = len(found[1] or ""), max(0, -Decimal(text).as_tuple().exponent)
    if held > places:
        raise BadSheet(f"{where} shows {places} decimal{'' if places == 1 else 's'} but holds {text}. Show every decimal, or type the value as it should be read.")
    return format(Decimal(text).quantize(Decimal(1).scaleb(-places)), "f")


def text_of(value: Any, where: str, field: str, look: str = "General") -> Optional[str]:
    """A fact or a name as text. A date in a date cell becomes YYYY-MM-DD, if the cell shows its day, month and year."""
    if value is None:
        return None
    if isinstance(value, (datetime, date)) and not ({"d", "y"} <= set((look or "").lower()) and "m" in (look or "").lower()):
        raise BadSheet(f"{where} holds a date shown as {look!r}, which does not show its day, month and year. Format it as yyyy-mm-dd.")
    if isinstance(value, datetime):
        if value.time() != time(0, 0):
            raise BadSheet(f"{where} holds a date with a time of day, {value.isoformat(sep=' ')}. Type the date only.")
        value = value.date()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        raise BadSheet(f"{where} holds TRUE or FALSE, which is not a value for {FIELDS.get(field, field).lower()}.")
    if isinstance(value, (int, float)):
        value = as_shown(number_text(value, where), value, look, where)
    text = tidy(value)
    if text is not None and len(text) > MAX_TEXT * 4:
        raise BadSheet(f"{where} holds more than {MAX_TEXT * 4} characters.")
    return text


def display(value: Any) -> str:
    text = tidy(str(value)) or ""
    return repr(text if len(text) <= 40 else text[:40] + "…")


def no_mixed_units(rows: List[Dict[str, Optional[str]]], unit: Optional[str], where) -> None:
    """Refused if one column holds readings in two units, or in a unit other than the sheet's. Nothing is converted."""
    for field in READINGS:
        first: Dict[str, int] = {}
        for n, row in enumerate(rows):
            own = (measurement(row[field])[1] if row[field] else None) or unit
            if own:
                first.setdefault(own, n)
        if len(first) > 1:
            odd = next(u for u in first if u != (unit or min(first, key=first.get)))
            raise BadSheet(f"The {COLUMN_TITLES[field].lower()} column mixes units: {' and '.join(sorted(first))}. "
                           f"{where(first[odd], field)} is in {odd}. One column must use one unit, the unit of the sheet. Nothing was converted.")


def same_value(field: str, value: Optional[str]) -> Any:
    """What makes two values of a fact the same: 6 and 6.0, or 2025-03-10 and 10 March 2025."""
    if value is None:
        return None
    if field in ("current_date", "previous_date"):
        return iso_date(value) or value
    if field == "required_thickness":
        number, unit = measurement(value)
        return (Decimal(number), unit) if number is not None else value
    if field == "unit":
        return unit_of(value) or value
    return " ".join(value.split()).casefold()


# The template

def template() -> bytes:
    """The blank .xlsx to type an inspection into."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    book = openpyxl.Workbook()
    page = book.active
    page.title = SHEET_NAME
    bold, fill = Font(bold=True), PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    page["A1"] = TEMPLATE_MARK
    page["A1"].font = Font(bold=True, size=13)
    page["A2"] = ("Type the facts in column B and one reading per row below the headings. Numbers only in the reading cells, "
                  "in the unit of the sheet, with a point for decimals. No formulas and no merged cells. Leave a cell empty if "
                  "the value is not known. Dates as YYYY-MM-DD.")
    page["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    page.row_dimensions[2].height = 48
    for n, field in enumerate(FACTS, FACTS_FROM):
        page.cell(n, 1, HEADER[field]).font = bold
    units = DataValidation(type="list", formula1='"mm,in"', allow_blank=True)
    page.add_data_validation(units)
    units.add(f"B{FACTS_FROM + FACTS.index('unit')}")
    page.cell(TABLE_AT - 1, 1, "Readings").font = bold
    for column, field in enumerate(COLUMNS, 1):
        cell = page.cell(TABLE_AT, column, COLUMN_TITLES[field])
        cell.font, cell.fill = bold, fill
    for column, width in zip("ABCDEF", [30, 26, 12, 12, 12, 12]):
        page.column_dimensions[column].width = width
    page.freeze_panes = f"A{TABLE_AT + 1}"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def cell_name(row: int, column: int) -> str:
    from openpyxl.utils import get_column_letter
    return f"{get_column_letter(column)}{row}"


def read_workbook(data: bytes) -> Dict[str, Any]:
    """The Inspection sheet of the template. Anything else in the workbook is refused, never left out without a word."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            parts = package.infolist()
            names = {part.filename for part in parts}
    except zipfile.BadZipFile:
        raise BadSheet("The Excel file is damaged and cannot be opened.") from None
    if "xl/workbook.xml" not in names:
        raise BadSheet("This file is not an Excel workbook. Upload an .xlsx file, a CSV, or a scan.")
    if len(parts) > MAX_PARTS or sum(part.file_size for part in parts) > MAX_UNPACKED:
        raise BadSheet("The Excel file unpacks to more than the app reads safely. Copy the readings into the blank template.")
    if any(name.lower().endswith("vbaproject.bin") for name in names):
        raise BadSheet("This workbook holds macros. Copy the readings into the blank template and upload that.")
    if any(name.startswith("xl/externalLinks/") for name in names):
        raise BadSheet("This workbook links to other files. Copy the readings into the blank template and upload that.")
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        for part in parts:
            if part.filename.lower().endswith((".xml", ".rels", ".vml")):
                head = package.read(part)
                if b"<!DOCTYPE" in head.upper() or b"<!ENTITY" in head.upper():
                    raise BadSheet("The Excel file holds XML that declares its own entities, which the app does not read. "
                                   "Copy the readings into the blank template and upload that.")
    import openpyxl
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            book = openpyxl.load_workbook(io.BytesIO(data), data_only=False, keep_vba=False, keep_links=False, rich_text=False)
    except Exception:
        raise BadSheet("The Excel file is damaged and cannot be opened.") from None
    wrong = "This workbook is not the Secure Workbench template"
    if SHEET_NAME not in book.sheetnames:
        raise BadSheet(f"{wrong}: it has no sheet named {SHEET_NAME}. Download the blank template and type the readings into it.")
    for other in book.worksheets:
        if other.title != SHEET_NAME and any(c.value is not None for line in other.iter_rows() for c in line):
            raise BadSheet(f"The workbook has another sheet, {other.title!r}, with values in it. Only the {SHEET_NAME} sheet is read, "
                           "so remove the other sheet or move what matters into the template.")
    page = book[SHEET_NAME]
    if page.sheet_state != "visible":
        raise BadSheet(f"The {SHEET_NAME} sheet is hidden. Show it first.")
    if tidy(page["A1"].value) != TEMPLATE_MARK:
        raise BadSheet(f"{wrong}: cell A1 should say \"{TEMPLATE_MARK}\". Download the blank template and type the readings into it.")
    if page.max_row > TABLE_AT + MAX_LINES or page.max_column > MAX_COLUMNS:
        raise BadSheet(f"The sheet is larger than the app reads: more than {MAX_LINES} rows or {MAX_COLUMNS} columns are used.")
    expected = {(n, 1): HEADER[field] for n, field in enumerate(FACTS, FACTS_FROM)}
    expected.update({(TABLE_AT, column): COLUMN_TITLES[field] for column, field in enumerate(COLUMNS, 1)})
    moved = [f"{cell_name(*place)} should say \"{label}\"" for place, label in expected.items()
             if (tidy(page.cell(*place).value) or "").casefold() != label.casefold()]
    if moved:
        raise BadSheet(f"{wrong}, or its labels were changed: " + "; ".join(moved[:4]) + ("; and more" if len(moved) > 4 else "")
                       + ". Download the blank template and type the readings into it.")
    if page.merged_cells.ranges:
        raise BadSheet("The sheet has merged cells: " + ", ".join(str(r) for r in list(page.merged_cells.ranges)[:5])
                       + ". Unmerge them, so that each value has a cell of its own.")
    for line in page.iter_rows():
        for cell in line:
            if cell.data_type == "f" or (isinstance(cell.value, str) and cell.value.startswith("=")):
                raise BadSheet(f"Cell {cell.coordinate} holds a formula. Type the value itself: the app does not work out formulas "
                               "in a typed sheet, so that what you see is what is read.")
            if cell.data_type == "e":
                raise BadSheet(f"Cell {cell.coordinate} holds an error, {cell.value}. Type the value itself.")
            if cell.value is None:
                continue
            row, column = cell.row, cell.column
            allowed = (row in (1, 2) and column == 1) or (FACTS_FROM <= row < FACTS_FROM + len(FACTS) and column <= 2) \
                or (row == TABLE_AT - 1 and column == 1) or (row >= TABLE_AT and column <= len(COLUMNS))
            if not allowed:
                raise BadSheet(f"Cell {cell.coordinate} holds {display(cell.value)}, outside the places the template reads. "
                               "Move it into the table or the facts, or delete it, so that nothing on the sheet is left unread.")
    for number, size in page.row_dimensions.items():
        if size.hidden and number <= page.max_row:
            raise BadSheet(f"Row {number} is hidden. Show every row first, so that you can see everything that is read.")
    for letter, size in page.column_dimensions.items():
        if size.hidden:
            raise BadSheet(f"Column {letter} is hidden. Show every column first, so that you can see everything that is read.")

    header = {field: text_of(page.cell(n, 2).value, f"Cell B{n} ({HEADER[field]})", field, page.cell(n, 2).number_format)
              for n, field in enumerate(FACTS, FACTS_FROM)}
    required = FACTS_FROM + FACTS.index("required_thickness")
    if isinstance(page.cell(required, 2).value, (int, float, bool)):
        where = f"Cell B{required} ({HEADER['required_thickness']})"
        header["required_thickness"] = as_shown(number_text(page.cell(required, 2).value, where), page.cell(required, 2).value,
                                                page.cell(required, 2).number_format, where)
    rows, notes, places, empty = [], [], [], []
    for n in range(TABLE_AT + 1, page.max_row + 1):
        values = [page.cell(n, column).value for column in range(1, len(COLUMNS) + 1)]
        if all(v is None or not str(v).strip() for v in values):  # Only a truly empty row. "N/A" in every cell is still a row.
            empty.append(n)
            continue
        row = {}
        for column, (field, value) in enumerate(zip(COLUMNS, values), 1):
            where = f"Cell {cell_name(n, column)} ({COLUMN_TITLES[field]}, row {n})"
            look = page.cell(n, column).number_format
            row[field] = as_shown(number_text(value, where), value, look, where) if field in READINGS else text_of(value, where, field, look)
        rows.append(row)
        places.append(n)
    between = [n for n in empty if places and n < places[-1]]
    if between:
        notes.append(f"{'Row' if len(between) == 1 else 'Rows'} {', '.join(map(str, between))} of the sheet "
                     f"{'is' if len(between) == 1 else 'are'} empty, so {'it gives' if len(between) == 1 else 'they give'} no reading.")
    if not rows and not any(header.values()):
        raise BadSheet("The sheet is empty: no facts and no readings are typed in it.")
    if not rows:
        raise BadSheet("The sheet has no readings below the headings.")
    unit = unit_of(header["unit"])
    no_mixed_units(rows, unit, lambda r, field: f"Cell {cell_name(places[r], COLUMNS.index(field) + 1)}")
    return {"kind": "xlsx", "sheet": {"header": header, "rows": rows}, "notes": notes, "columns": None, "certain": True,
            "texts": [v for place in [header, *rows] for v in place.values() if v]}


# CSV

def decode(data: bytes) -> str:
    for start, code in [(b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")]:
        if data.startswith(start):
            break
    else:
        code = "utf-8"
    try:
        text = data.decode(code)
    except UnicodeDecodeError:
        raise BadSheet("The CSV file is not saved as UTF-8 text, so its letters cannot be read for certain. "
                       "Save it again as CSV UTF-8.") from None
    if "\x00" in text:
        raise BadSheet("The CSV file holds characters that are not text. It may not be a CSV file.")
    return text


def lines_of(text: str) -> Tuple[List[List[str]], List[int], int]:
    """The cells of each line, the line number of each, and how many lines there are. The separator must be the same on every line."""
    found = []
    for separator in [",", ";", "\t"]:
        try:
            cells = list(csv.reader(io.StringIO(text, newline=""), delimiter=separator, strict=True))
        except csv.Error:
            continue
        numbered = [(n, line) for n, line in enumerate(cells, 1) if any(c.strip() for c in line)]  # Only truly empty lines go.
        if not numbered or len(numbered[0][1]) < 2:
            continue
        width = len(numbered[0][1])
        if all(len(line) == width for _, line in numbered):
            found.append((separator, numbered))
    if not found:
        raise BadSheet("The lines of the CSV file do not all have the same number of columns, or it has only one column, "
                       "so its readings cannot be told apart for certain. The first line must be the headings.")
    if len(found) > 1:
        raise BadSheet("The CSV file could be split into columns in more than one way. Save it again with commas between the columns.")
    numbered = found[0][1]
    return [line for _, line in numbered], [n for n, _ in numbered], len(text.splitlines())


def heading_name(text: str) -> Tuple[str, Optional[str]]:
    """A heading put plainly, and the unit written in it: "Thickness (mm)" is ("thickness", "mm")."""
    text = (tidy(text) or "").casefold()
    unit = None
    found = re.search(r"[(\[]\s*([^()\[\]]+?)\s*[)\]]\s*$", text)
    # Only a unit in brackets is put aside. "Date (calibration)" keeps its words, so it is not taken for the date.
    if found and (UNITS.get(found[1].strip(" .")) or found[1].strip(" .") in OTHER_UNITS):
        unit = UNITS.get(found[1].strip(" ."), found[1].strip(" ."))
        text = text[:found.start()]
    text = re.sub(r"[^0-9a-z]+", " ", text).strip()
    return text, unit


def read_csv(data: bytes, mapping: Optional[Dict[int, str]] = None) -> Dict[str, Any]:
    text = decode(data)
    lines, numbers, count = lines_of(text)
    if len(lines) - 1 > MAX_LINES:
        raise BadSheet(f"The CSV file has more than {MAX_LINES} lines of readings.")
    if len(lines[0]) > MAX_COLUMNS:
        raise BadSheet(f"The CSV file has more than {MAX_COLUMNS} columns.")
    headings, body = lines[0], lines[1:]
    if any(measurement(tidy(h))[0] is not None for h in headings):
        raise BadSheet("The first line of the CSV file holds a number, so it looks like readings and not headings. "
                       "Add a line of headings at the top, such as Point,Reading,Unit,Date.")
    if not body:
        raise BadSheet("The CSV file has headings but no readings.")
    skipped = [n for n in range(numbers[0] + 1, numbers[-1]) if n not in numbers]
    columns = []
    for n, heading in enumerate(headings):
        name, unit = heading_name(heading)
        columns.append({"column": n, "heading": tidy(heading) or "", "unit": unit, "match": BY_NAME.get(name),
                        "examples": [tidy(line[n]) or "" for line in body[:4]]})
    matched = [c["match"] for c in columns if c["match"]]
    certain = (all(c["match"] for c in columns) and len(matched) == len(set(matched))
               and {"point_id", "current"} <= set(matched))
    if mapping is None:
        if not certain:
            return {"kind": "csv", "sheet": None, "notes": [], "columns": columns, "certain": False, "texts": []}
        mapping = {c["column"]: c["match"] for c in columns}
    check_mapping(mapping, len(columns))
    used = {field: n for n, field in mapping.items() if field != NOT_USED}

    def where(r: int, field: str) -> str:
        return f"Line {numbers[r + 1]}, column {used[field] + 1} ({headings[used[field]] or 'no heading'})"

    rows, values = [], {field: [] for field in used}
    for r, line in enumerate(body):
        row = dict.fromkeys(ROW)
        for field, n in used.items():
            place = where(r, field)
            if field in READINGS:
                row_value = number_text(line[n], place)
            else:
                row_value = text_of(line[n], place, field)
            if field in ROW:
                row[field] = row_value
            values[field].append(row_value)
        rows.append(row)
    header, notes = dict.fromkeys(HEADER), []
    if skipped:
        notes.append(f"{'Line' if len(skipped) == 1 else 'Lines'} {', '.join(map(str, skipped))} of the file "
                     f"{'is' if len(skipped) == 1 else 'are'} empty, so {'it gives' if len(skipped) == 1 else 'they give'} no reading.")
    # The required minimum counts too: a minimum in inches beside readings in mm must never pass as mm.
    heading_units = {columns[n]["unit"] for field, n in used.items() if field in (*READINGS, "required_thickness") and columns[n]["unit"]}
    for field in [f for f in used if f not in ROW]:
        seen = values[field]
        kinds = [same_value(field, v) for v in seen]
        found = list(dict.fromkeys(kinds))
        if None in found and len(found) > 1:
            r = kinds.index(None)
            raise BadSheet(f"{where(r, field)} is empty, but other lines have a value there. Fill in every line, or none.")
        if field == "unit" and len(found) > 1:
            r = next(r for r, v in enumerate(kinds) if v != found[0])
            raise BadSheet(f"The unit column mixes units: {' and '.join(sorted(map(str, found)))}. {where(r, field)} is one of them. "
                           "One file must use one unit. Nothing was converted.")
        if field == "current_date" and len(found) > 1:
            dates = list(dict.fromkeys(seen))
            notes.append(f"The readings were taken on {len(found)} different dates: {', '.join(map(str, dates[:6]))}. "
                         "The current inspection date is left empty. Type the date that the calculation should use.")
            continue
        if len(found) > 1:
            r = next(r for r, v in enumerate(kinds) if v != found[0])
            raise BadSheet(f"The {FIELDS[field].lower()} column holds more than one value, such as {display(seen[0])} and "
                           f"{display(seen[r])} on {where(r, field).lower()}. One file must be one piece of equipment and one inspection.")
        header[field] = seen[0]
    if heading_units:
        written = unit_of(header["unit"]) if header["unit"] else None
        if len(heading_units) > 1 or (written and written not in heading_units):
            raise BadSheet("The headings and the unit column give different units: "
                           f"{' and '.join(sorted(heading_units | ({written} if written else set())))}. One file must use one unit.")
        if not header["unit"]:
            header["unit"] = next(iter(heading_units))
            notes.append(f"The unit, {header['unit']}, is taken from the headings of the columns.")
    no_mixed_units(rows, unit_of(header["unit"]), where)
    return {"kind": "csv", "sheet": {"header": header, "rows": rows}, "notes": notes, "columns": columns, "certain": certain,
            "mapping": {str(n): field for n, field in mapping.items()},
            "texts": [v for place in [header, *rows] for v in place.values() if v]}


def check_mapping(mapping: Dict[int, str], count: int) -> None:
    """Every column has an answer, each field is used once, and the point and the current reading are there."""
    problems = []
    if sorted(mapping) != list(range(count)):
        problems.append("Say what every column holds, or that it is not used.")
    unknown = [f for f in mapping.values() if f not in FIELDS and f != NOT_USED]
    if unknown:
        problems.append(f"{unknown[0]!r} is not something the app can read.")
    chosen = [f for f in mapping.values() if f in FIELDS]
    twice = sorted({FIELDS[f] for f in chosen if chosen.count(f) > 1})
    if twice:
        problems.append(f"{', '.join(twice)}: chosen for more than one column. Choose each for one column only.")
    for field in ("point_id", "current"):
        if field not in chosen:
            problems.append(f"No column is chosen as {FIELDS[field].lower()}.")
    if problems:
        raise BadSheet(" ".join(problems))
