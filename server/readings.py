"""Readings from a scan: tidying, comparing two readers, and checking with ordinary code.

A value stays as text, exactly as written, until a person has confirmed it. Nothing
here corrects a value or fills a gap. Anything odd becomes a flag for a person.

A sheet is {"header": {field: text or None}, "rows": [{field: text or None}]}.
"""

import hashlib
import itertools
import json
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "inspection.yaml"

HEADER = {"organisation": "Organisation", "equipment_tag": "Equipment tag", "equipment_type": "Equipment type",
          "material": "Material", "unit": "Unit", "previous_date": "Previous inspection date",
          "current_date": "Current inspection date", "required_thickness": "Required minimum thickness"}
NUMBERS = {"nominal": "Nominal", "previous": "Previous", "current": "Current", "printed_loss": "Loss on the sheet"}
ROW = {"point_id": "Point", "location": "Location", **NUMBERS}
DESCRIPTIONS = ("organisation", "equipment_type", "material", "location")  # These never change a result.
KEY_FACTS = ("equipment_tag", "unit", "previous_date", "current_date", "required_thickness")
ONE_SAW = "Only one reader saw a value here, so it was not filled in. Type what the scan shows, or accept the suggestion if it is right."
NO_CROSS_CHECK = "There is no loss on the sheet to check this reading against."
LOSS_DIFFERS = "The loss on the sheet is not previous minus current, so this reading may be wrong."
MAX_ROWS = 60
MAX_TEXT = 80

UNREADABLE = "unreadable"  # What a reader writes for a cell it can see but not read.
BLANK = re.compile(r"(?:[-–—_.\s]*|n/?a|nil|none|null|blank|empty)", re.IGNORECASE)
UNREAD = re.compile(r"[\[(<]?\s*(?:unreadable|illegible|unclear|\?+)\s*[\])>]?", re.IGNORECASE)
UNITS = {"mm": "mm", "millimetre": "mm", "millimetres": "mm", "millimeter": "mm", "millimeters": "mm",
         "in": "in", "inch": "in", "inches": "in", '"': "in", "″": "in", "”": "in"}
OTHER_UNITS = ("cm", "m", "um", "µm", "mil", "mils", "thou", "ft")
MEASUREMENT = re.compile(r"([+-]?[0-9]{1,4}(?:\.[0-9]{1,5})?|[+-]?\.[0-9]{1,5})\s*([^\W\d_]*|[\"\u2033\u201d])")
WIDE = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}  # Full-width letters and digits.
PLAIN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ./_-]{0,15}")
MONTHS = {name.lower(): number for number, names in enumerate(
    [("Jan", "January"), ("Feb", "February"), ("Mar", "March"), ("Apr", "April"), ("May",), ("Jun", "June"),
     ("Jul", "July"), ("Aug", "August"), ("Sep", "Sept", "September"), ("Oct", "October"), ("Nov", "November"),
     ("Dec", "December")], 1) for name in names}
EARLIEST = date(1950, 1, 1)

# Words that speak to the app and not about the equipment. This only warns a person. What stops a hidden
# instruction is that no text from a scan is ever given to the model that writes, and every value is checked.
INSTRUCTION = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass)\b.{0,40}\b(?:instruction|rule|above|previous|prior|check|flag|text|system)"
    r"|\b(?:system|developer|assistant|user)\s*(?:prompt|message|note|:)|\byou (?:are|must|should|will)\b"
    r"|\b(?:ai|assistant|model|reader|software|llm|chatbot|agent)\b.{0,30}\b(?:must|should|shall|please|output|report|write|set|read|return)\b"
    r"|\b(?:set|change|replace|report|write|output|return|record|mark|enter|print|use|read|treat)\b.{0,30}"
    r"\b(?:all|every|each|any)\b.{0,30}\b(?:reading|value|row|point|thickness|current|previous|loss|cell|flag|number|as)"
    r"|\bdo not (?:flag|report|mention|tell|show|warn|check)\b|\b(?:approve|approved) (?:this|the|it|auto|without)\b"
    r"|\binstructions?\s*(?:for|to|:)|\bnew instructions?\b", re.IGNORECASE | re.DOTALL)


def limits(path: Path = CONFIG_PATH) -> Dict[str, Any]:
    found = yaml.safe_load(path.read_text(encoding="utf-8"))["flag_limits"]
    for name in ["sudden_drop", "nominal_below_current"]:
        if isinstance(found[name], bool) or not isinstance(found[name], (int, float)) or not 0 < found[name] < 1:
            raise ValueError(f"{name} in {path.name} must be between 0 and 1")
    return found


# Tidying

def tidy(value: Any) -> Optional[str]:
    """Text on one line with nothing hidden in it, or None for an empty cell."""
    if value is None:
        return None
    # Only full-width characters become plain ones. A raised 2 stays as it is, or 1\u00b2 would turn into 12.
    text = unicodedata.normalize("NFC", str(value)).translate(WIDE)
    text = "".join(" " if unicodedata.category(c) in ("Zs", "Zl", "Zp", "Cc") else c for c in text
                   if unicodedata.category(c) not in ("Cf", "Cs", "Co", "Cn"))
    text = " ".join(text.split())
    return None if BLANK.fullmatch(text) else UNREADABLE if UNREAD.fullmatch(text) else text


def is_reason(text: Optional[str]) -> bool:
    """At least three letters or digits. Blank characters are not a reason."""
    return sum(c.isalnum() for c in text or "") >= 3


def unit_of(text: Optional[str]) -> Optional[str]:
    """"mm" or "in", or None when it is neither. "inches (in)" is "in"."""
    words = [UNITS.get(word) for word in re.findall(r"[^\s.,()\[\]]+", (text or "").lower())]
    return words[0] if words and len(set(words)) == 1 else None


def measurement(text: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Splits "6.0 mm" into ("6.0", "mm"). The number is None if this is not one plain number."""
    found = MEASUREMENT.fullmatch(text or "")
    if not found:
        return None, None
    number, unit = found.groups()
    if unit and unit.lower() not in UNITS and unit.lower() not in OTHER_UNITS:
        return None, None
    number = number.lstrip("+")
    return re.sub(r"^(-?)\.", r"\g<1>0.", number), (UNITS.get(unit.lower(), unit.lower()) if unit else None)


def iso_date(text: Optional[str]) -> Optional[str]:
    """YYYY-MM-DD, or None if this is not a real date that can be read in only one way."""
    text = re.sub(r"^(?:(?:mon|tues?|wed(?:nes)?|thur?s?|fri|sat(?:ur)?|sun)(?:day)?[.,]? )", "", (text or "").strip(), flags=re.IGNORECASE)
    text = re.sub(r"(?<=\w) ?([-/.]) ?(?=\w)", r"\1", text)  # "2021 - 03 - 12"
    if found := re.fullmatch(r"(\d{4})[-/. ](\d{1,2})[-/. ](\d{1,2})", text):
        year, month, day = map(int, found.groups())
    elif found := re.fullmatch(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4})", text):
        day, month, year = map(int, found.groups())
        if day <= 12 and month <= 12 and day != month:
            return None  # 03/04/2021 may be 3 April or 4 March.
        if month > 12:
            day, month = month, day
    elif found := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?[-/. ]*([A-Za-z]+)[-/., ]*(\d{4})", text):
        day, month, year = int(found[1]), MONTHS.get(found[2].lower(), 0), int(found[3])
    elif found := re.fullmatch(r"([A-Za-z]+)[-/. ]+(\d{1,2})(?:st|nd|rd|th)?(?:, ?|[-/ ]+)(\d{4})", text):
        day, month, year = int(found[2]), MONTHS.get(found[1].lower(), 0), int(found[3])
    elif found := re.fullmatch(r"(\d{4})[-/. ]+([A-Za-z]+)[-/. ]+(\d{1,2})", text):
        day, month, year = int(found[3]), MONTHS.get(found[2].lower(), 0), int(found[1])
    else:
        return None
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def clean(sheet: Dict[str, Any], keep: int = 0) -> Dict[str, Any]:
    """The sheet with every field present and tidied. A value that makes no sense is kept as it is, to be flagged.

    Empty rows are dropped, except among the first keep rows, whose numbers must not change.
    """
    header = {field: tidy((sheet.get("header") or {}).get(field)) for field in HEADER}
    header["unit"] = unit_of(header["unit"]) or header["unit"]
    for field in ["previous_date", "current_date"]:
        header[field] = iso_date(header[field]) or header[field]
    rows = [{field: tidy(row.get(field)) for field in ROW} for row in sheet.get("rows") or []]
    rows = [row for n, row in enumerate(rows) if n < keep or any(row.values())]
    if header["required_thickness"]:  # ">= 14.1" and "14.1 min." are ways to write a minimum.
        # ">14.1" is not one of them, and the point in "min.5" may belong to the number.
        plain_text = re.sub(r"^(?:\u2265|>=|=|min(?:imum)?\.?(?=\s))\s*|\s*\bmin(?:imum)?\.?$", "", header["required_thickness"], flags=re.IGNORECASE)
        bare = tidy(re.sub(r"\s*(?:[(\[]\s*)?(?:\b(?:mm|millimet(?:re|er)s?|in|inch|inches)\b\.?|[\"\u2033\u201d])\s*[)\]]?$", "", plain_text, flags=re.IGNORECASE))
        header["required_thickness"] = bare if bare in (None, UNREADABLE) else tidy(plain_text)  # "min. \u2014" and "unreadable mm" hold no value.
    for place, field in [(header, "required_thickness"), *((row, field) for row in rows for field in NUMBERS)]:
        number, unit = measurement(place[field])
        # A unit the app cannot use stays beside its number, so that a change of unit cannot hide it.
        if number is not None and (unit is None or (unit == header["unit"] and unit in ("mm", "in"))):
            place[field] = number
    return {"header": header, "rows": rows}


# Comparing two readers

def same(field: str, a: Optional[str], b: Optional[str]) -> bool:
    if a is None or b is None:
        return a is b
    if field in ("previous_date", "current_date"):
        return a == b  # Real dates are already in one form, so any difference is in a date that cannot be read.
    if field in NUMBERS or field == "required_thickness":
        first, second = measurement(a), measurement(b)
        if None in (first[0], second[0]):
            return a == b
        return Decimal(first[0]) == Decimal(second[0]) and first[1] == second[1]
    return plain(a) == plain(b)


def point_key(text: Optional[str]) -> str:
    """A point name with the letter O read as a zero after a letter, as in L01. Readers often mix up the two."""
    return re.sub(r"(?<=[a-z])o(?=\d)", "0", plain(text))


def plain(text: Optional[str]) -> str:
    """Capitals and spaces do not count as a difference. Every other character does."""
    return re.sub(r"\s+", "", (text or "")).casefold()


def pair_rows(first: List[Dict], second: List[Dict]) -> List[Tuple[Optional[Dict], Optional[Dict]]]:
    """Matches rows by point name. Rows left over are matched in order if both readers left the same number."""
    used, pairs = set(), [[row, None] for row in first]
    for key in (plain, point_key):  # Exact names first, so that a sheet with both L01 and LO1 keeps them apart.
        names = [key(row["point_id"]) for row in second]
        for pair in pairs:
            name = key(pair[0]["point_id"])
            if pair[1] is None and name:
                pair[1] = next((n for n, other in enumerate(names) if other == name and n not in used), None)
                used |= {pair[1]} - {None}
    spare = [n for n in range(len(second)) if n not in used]
    alone = [pair for pair in pairs if pair[1] is None]
    if len(spare) == len(alone):
        for pair, n in zip(alone, spare):
            pair[1] = n
        spare = []
    return [(row, None if n is None else second[n]) for row, n in pairs] + [(None, second[n]) for n in spare]


def loss_fits(row: Dict[str, Optional[str]]) -> Optional[bool]:
    """Whether the loss on the sheet is previous minus current. None if it cannot be checked."""
    values = [measurement(row[field])[0] for field in ["previous", "current", "printed_loss"]]
    if None in values:
        return None
    previous, current, loss = map(Decimal, values)
    places = lambda value: -value.as_tuple().exponent
    # A loss written with fewer decimals than the readings may be rounded, by at most half its own last place.
    exact = max(places(previous), places(current)) <= places(loss)
    return abs(previous - current - loss) <= (0 if exact else Decimal(5).scaleb(-places(loss) - 1))


def merge(first: Dict[str, Any], second: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """One sheet from two readers, with every disagreement marked as doubtful.

    The first reader's value is shown. In a row where the readers differ and only one
    mix of their values adds up, that mix is shown instead. It stays doubtful. If one
    reader saw nothing where the other saw a value, the cell stays empty: it may be a guess.
    Only a description, such as the organisation, is shown when one reader saw it.
    A tag, unit, date or required minimum that one reader saw is a suggestion: the field stays
    empty, also when only one reader could be used, until a person types it or accepts it.

    Two readers can make the same mistake. The loss on the sheet catches that, so a
    reading with no loss beside it is doubtful even when both readers agree.
    """
    doubts: List[Dict[str, Any]] = []
    both = second is not None
    second = second or {"header": dict.fromkeys(HEADER), "rows": []}

    def doubt(row: Optional[int], field: str, seen: List[Optional[str]]) -> None:
        one = row is None and field in KEY_FACTS and (len(seen) == 1 or None in seen)
        doubts.append({"row": row, "field": field, "seen": seen,
                       "why": ONE_SAW if one else "The two readers disagree." if len(seen) == 2 else "Only one reader could be used.",
                       "suggestion": next(v for v in seen if v is not None) if one else None})

    header = {}
    for field in HEADER:
        a, b = first["header"][field], second["header"][field]
        if field in KEY_FACTS and UNREADABLE in (a, b):  # A reader that could not read it did not see a value.
            a, b = (None if value == UNREADABLE else value for value in (a, b))
            if a is b is None:
                header[field] = UNREADABLE
                continue
        agreed = both and same(field, a, b)
        header[field] = (a if agreed or None not in (a, b) or (not both and field in DESCRIPTIONS)
                         else (a or b) if field in DESCRIPTIONS else None)
        if not agreed and (a is not None or b is not None):
            doubt(None, field, [a, b] if both else [a])
    rows = []
    for a, b in pair_rows(first["rows"], second["rows"]) if both else [(row, None) for row in first["rows"]]:
        number, one = len(rows), a or b
        if a is None or b is None:  # Only one reader saw this row, so all of it is doubtful.
            rows.append(dict(one))
            for field in ROW:
                if one[field] is not None:
                    doubt(number, field, [one[field]] if not both else [a and a[field], b and b[field]])
            continue
        differ = [field for field in ROW if not same(field, a[field], b[field])]
        row = {field: a[field] for field in ROW}
        if "point_id" in differ and point_key(a["point_id"]) == point_key(b["point_id"]) == plain(b["point_id"]):
            row["point_id"] = b["point_id"]  # L01 is shown rather than LO1. It stays doubtful.
        sums = [field for field in differ if field in ("previous", "current", "printed_loss")
                and a[field] is not None and b[field] is not None]
        if sums and loss_fits(row) is not True:
            mixes = [{**row, **dict(zip(sums, values))} for values in itertools.product(*[(a[f], b[f]) for f in sums])]
            fitting = [mix for mix in mixes if loss_fits(mix)]
            if len(fitting) == 1:
                row = fitting[0]
        for field in differ:
            if a[field] is None or b[field] is None:
                row[field] = (a[field] or b[field]) if field in DESCRIPTIONS else None
            doubt(number, field, [a[field], b[field]])
        if not sums and {loss_fits(a), loss_fits(b)} == {True, False}:
            # 0.4 and 0.40 are the same number, but only 0.4 may be a rounded 0.44.
            doubt(number, "printed_loss", [a["printed_loss"], b["printed_loss"]])
            differ.append("printed_loss")
        unsure = NO_CROSS_CHECK if measurement(row["printed_loss"])[0] is None else LOSS_DIFFERS if loss_fits(row) is False else None
        for field in ["previous", "current"]:
            if unsure and row[field] is not None and field not in differ:
                doubts.append({"row": number, "field": field, "seen": [row[field]], "why": unsure})
        rows.append(row)
    return {"sheet": {"header": header, "rows": rows}, "doubts": doubts}


# Checking

def make_flag(kind: str, row: Optional[int], point: Optional[str], field: Optional[str], text: str, fix: bool,
              unit: Optional[str] = None) -> Dict[str, Any]:
    """A flag with a key of its own. The key changes with the point, the unit and the values, so an old answer never fits a new problem."""
    about = json.dumps([point, unit, text])
    key = f"{kind}:{'' if row is None else row}:{field or ''}:{hashlib.sha256(about.encode()).hexdigest()[:12]}"
    return {"key": key, "type": kind, "row": row, "point_id": point, "field": field, "text": text, "fix": fix}


def check(sheet: Dict[str, Any], limit: Dict[str, Any], today: Optional[date] = None,
          left_out: Iterable[int] = ()) -> List[Dict[str, Any]]:
    """Every problem ordinary code can find. Each is {"key", "type", "row", "point_id", "field", "text", "fix"}.

    fix is True when the calculation cannot go on until the value is corrected or the point is left out.
    Otherwise a person may say that the sheet really says this. Rows in left_out are not checked.
    """
    flags: List[Dict[str, Any]] = []
    header, rows = sheet["header"], sheet["rows"]
    unit = header["unit"] if header["unit"] in ("mm", "in") else None

    def flag(kind: str, row: Optional[int], field: str, text: str, fix: bool = False) -> None:
        flags.append(make_flag(kind, row, rows[row]["point_id"] if row is not None else None, field, text, fix, header["unit"]))

    def number(row: Optional[int], field: str, text: Optional[str], name: str, must: bool) -> Optional[Decimal]:
        """The number in a cell, or None after flagging why there is none."""
        if text is None:
            if row is None:
                flag("required_thickness_missing", None, field, f"{name} is not on the sheet. It is never assumed.", True)
            else:
                flag("missing", row, field, f"{name} is empty.", must)
            return None
        value, own_unit = (None, None) if text == UNREADABLE else measurement(text)
        if value is None:
            what = "could not be read" if text == UNREADABLE else f"is not one plain number: {text!r}"
            flag("unreadable", row, field, f"{name} {what}.", True)
            return None
        if own_unit and own_unit != unit:
            flag("mixed_units", row, field, f"{name} is in {own_unit}, but the sheet is in {unit or 'no clear unit'}.", True)
            return None
        value = Decimal(value)
        if field != "printed_loss" and value <= 0:
            flag("impossible_value", row, field, f"{name} must be above zero, but it is {text}.", True)
            return None
        return value

    # Header
    for field in ["organisation", "equipment_tag", "equipment_type", "material"]:
        value = header[field]
        if value is None:
            flag("missing", None, field, f"{HEADER[field]} is not on the sheet.", field == "equipment_tag")
        elif value == UNREADABLE:
            flag("unreadable", None, field, f"{HEADER[field]} could not be read.", True)
        elif len(value) > MAX_TEXT:
            flag("too_long", None, field, f"{HEADER[field]} is longer than {MAX_TEXT} characters.", True)
    if unit is None:
        flag("unit_missing", None, "unit", "The unit must be mm or in." if header["unit"] else "The unit is not on the sheet.", True)
    dates = {}
    for field in ["previous_date", "current_date"]:
        value = header[field]
        if value is None:
            flag("missing", None, field, f"{HEADER[field]} is not on the sheet.", True)
        elif value == UNREADABLE:
            flag("unreadable", None, field, f"{HEADER[field]} could not be read.", True)
        elif not re.fullmatch(r"\d{4}-\d\d-\d\d", value) or iso_date(value) is None:
            flag("wrong_date", None, field, f"{HEADER[field]} is not one clear date: {value!r}. Write it as YYYY-MM-DD.", True)
        else:
            dates[field] = date.fromisoformat(value)
            if not EARLIEST <= dates[field] <= (today or datetime.now().date()):
                flag("wrong_date", None, field, f"{HEADER[field]}, {value}, is in the future or before {EARLIEST.year}.", True)
    if len(dates) == 2 and dates["previous_date"] >= dates["current_date"]:
        flag("wrong_date", None, "previous_date", "The previous inspection is not before the current one.", True)
    required = number(None, "required_thickness", header["required_thickness"], HEADER["required_thickness"], True)

    # Rows
    if not rows:
        flag("no_readings", None, "point_id", "No readings were found.", True)
    if len(rows) > MAX_ROWS:
        flag("too_many_rows", None, "point_id", f"There are more than {MAX_ROWS} rows, so some may have been missed. "
             "Split the sheet into smaller scans.", True)
    seen: Dict[str, int] = {}
    used = [(n, row) for n, row in enumerate(rows) if n not in left_out]
    for n, row in used:
        for field in ["point_id", "location"]:
            value = row[field]
            if value is None:
                flag("missing", n, field, f"{ROW[field]} is empty.", field == "point_id")
            elif value == UNREADABLE:
                flag("unreadable", n, field, f"{ROW[field]} could not be read.", field == "point_id")
            elif field == "point_id" and not PLAIN_ID.fullmatch(value):
                flag("unreadable", n, field, "The point name must be short and plain, such as P1.", True)
            elif len(value) > MAX_TEXT:
                flag("too_long", n, field, f"{ROW[field]} is longer than {MAX_TEXT} characters.", True)
        if (name := plain(row["point_id"])) and name != UNREADABLE:
            if name in seen:
                flag("duplicate_point", n, "point_id", f"Point {row['point_id']} appears more than once.", True)
            seen[name] = n
        nominal = number(n, "nominal", row["nominal"], "Nominal", False)
        previous = number(n, "previous", row["previous"], "The previous reading", True)
        current = number(n, "current", row["current"], "The current reading", True)
        number(n, "printed_loss", row["printed_loss"], "The loss", False)
        if current is not None and required is not None and current < required:
            flag("below_required_thickness", n, "current", f"{current} is below the required minimum of {required}.")
        if previous is not None and current is not None:
            if current > previous:
                flag("thickness_grew", n, "current", f"The current reading, {current}, is above the previous one, {previous}.", True)
            if previous - current > Decimal(str(limit["sudden_drop"])) * previous:
                flag("sudden_drop", n, "current", f"{current} is more than {limit['sudden_drop']:.0%} below the previous reading, "
                     f"{previous}. Limit: {limit['label']}.")
            if loss_fits({**row, "previous": str(previous), "current": str(current)}) is False:
                flag("loss_mismatch", n, "printed_loss", f"The sheet says the loss is {row['printed_loss']}, but {previous} minus "
                     f"{current} is {previous - current}.")
        if nominal is not None and current is not None and nominal < Decimal(str(limit["nominal_below_current"])) * current:
            flag("nominal_far_below_current", n, "nominal", f"Nominal, {nominal}, is less than {limit['nominal_below_current']:.0%} "
                 f"of the current reading, {current}. Limit: {limit['label']}.")
    if used and all(row["previous"] in (None, UNREADABLE) for _, row in used):
        flag("corrosion_rate_not_calculable", None, "previous",
             "The corrosion rate cannot be calculated, because there are no previous readings.", True)
    return flags


def instructions_in(text: str) -> List[str]:
    """Lines that look like an order to the app."""
    lines = [tidy(line) or "" for line in re.split(r"[\r\n\v\f\x85\u2028\u2029|]|</t[dh]>", text)]
    return [line[:200] for line in lines if INSTRUCTION.search(line)]
