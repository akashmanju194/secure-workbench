"""Finds the facts in the heading of a sheet, in the text and tables that GLM-OCR wrote down.

A fact is a label and a value. The value may follow the label ("Tag: V-301" or "Tag V-301"),
stand below it, stand in the same cell of a table, or in the next cell to the right or below.

A label is recognised by its words, all of which must be known. A value is taken only if it
looks like what the label asks for: a date for a date, one number for the required minimum,
mm or in for the unit. So a label, a reading or a piece of HTML never becomes a value. If two
places on the sheet give different values, none is taken. Nothing here guesses.
"""

import re
import unicodedata
from html.parser import HTMLParser
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from server.readings import MONTHS, iso_date, same, tidy, unit_of

OTHER = "other"          # A label the app knows but does not need, such as the date of the next inspection.
EQUIPMENT = "equipment"  # "Equipment" or "Asset" alone. What stands beside it shows whether it is the tag or the type.

_set = lambda words: frozenset(words.split())
PREVIOUS = _set("previous prev prior last earlier former past preceding before old baseline")
CURRENT = _set("current curr cur present latest this now today todays recent actual act")
VISIT = _set("inspection inspections inspected survey surveyed visit reading readings examination examined exam check checked measurement "
             "measured test tested gauging gauged scan ut ultrasonic ndt nde date dates dated on done day made performed taken thickness most "
             "campaign round session assessment recorded read")
SMALL = _set("the of for at a an and is are")
LIMIT = _set("min minimum tmin treq required reqd req retirement retiring allowable permissible permitted limit limiting trequired acceptable allowed least lowest threshold needed")
WALL = _set("thickness thk thick wall t value metal shell structural pressure design calculated mm in inch inches")
THING = _set("equipment equip eqpt eqp eq asset item vessel line pipe piping tank unit circuit exchanger drum machine plant component boiler column tower reactor")
GENERIC = _set("equipment equip eqpt eqp eq asset item vessel component")
MADE = THING - GENERIC | {"vessel"}  # Words that also end the name of a kind of equipment.
NUMBER = _set("no nos number num nr id ident code ref reference identification identifier identity designation label mark name")
KIND = _set("type service kind class category description duty function desc")
MATERIAL = _set("material materials matl mat moc metal metallurgy")
MEASURE = _set("unit units uom dimension dimensions measure measurement measurements thickness thicknesses reading readings values figures all "
               "measuring length numbers measured used given stated shown expressed recorded taken sheet table this on wall system data results")
COMPANY = _set("organisation organization company owner client operator customer firm")
PLACE = _set("plant works site facility")
# With any of these in it, a label is about something else.
UNWANTED = _set("next due planned proposed report issue issued issuing calibration calibrated print printed drawing dwg serial file job order "
                "page rev revision max maximum installation installed commissioned commissioning built manufacture manufactured design "
                "procedure probe couplant instrument gauge inspector prepared approved reviewed signature remarks notes weather temperature")

LOSS = _set("loss lost wastage thinning thinned reduction difference diff change delta wear drop decrease gone consumed removed")
NOMINAL = _set("nominal nom design original orig initial ordered theoretical specified spec tnom asbuilt")
POINT = _set("point pt pts spot tml cml station stn gridpoint tp mark marker node checkpoint")
WHERE = _set("location loc position pos area place zone section region component part where description side site face elevation")
AROUND = _set("thickness thk thick wall reading readings value values t the of at on inspection survey visit date ut measured measurement metal "
              "corrosion since in by from total test measuring gauging name")

DATE = re.compile(r"(?:(?:mon|tues?|wed(?:nes)?|thur?s?|fri|sat(?:ur)?|sun)(?:day)?[.,]?\s+)?("
                  r"\d{4}\s?[-/.]\s?\d{1,2}\s?[-/.]\s?\d{1,2}|\d{1,2}\s?[-/.]\s?\d{1,2}\s?[-/.]\s?(?:\d{4}|\d{2})"
                  r"|\d{1,2}(?:st|nd|rd|th)?[-/. ]*(?:MONTH)[a-z]*[-/., ]+(?:\d{4}|\d{2})|(?:MONTH)[a-z]*[-/. ]+\d{1,2}(?:st|nd|rd|th)?,?[-/ ]*\d{4}"
                  r"|\d{4}[-/. ]+(?:MONTH)[a-z]*[-/. ]+\d{1,2})(?![\w/-]|\.\d)".replace("MONTH", "|".join(sorted({m[:3] for m in MONTHS}))), re.IGNORECASE)
UNIT = re.compile(r"(?:millimet(?:re|er)s?|mm|inch(?:es)?|in)\b\.?(?:\s*\((?:mm|in|inch(?:es)?|millimet(?:re|er)s?)\.?\))?|[\"″”]", re.IGNORECASE)
LIMIT_VALUE = re.compile(r"(?:[=:]|>=|≥)?\s*((?:\d{1,4}(?:\.\d{1,5})?|\.\d{1,5})(?:\s*(?:mm|inch(?:es)?|in|cm|mils?)\b\.?|\s*[\"″”])?)(?![\w./%-])", re.IGNORECASE)
CODE = re.compile(r"(?=[A-Za-z0-9./_-]*\d)(?=[0-9./_-]*[A-Za-z])[A-Za-z0-9](?:[A-Za-z0-9./_-]*[A-Za-z0-9])?|[A-Za-z]{1,4} \d{1,6}[A-Za-z]?(?![\w.])")
NAMED = re.compile(r"\b(works|ltd|limited|company|inc|corp|corporation|plant|refinery|industries)\b", re.IGNORECASE)
SAMPLE = re.compile(r"[\s|,-]+invented sample\b[^)]*$", re.IGNORECASE)


def words_of(text: str) -> List[str]:
    plain = unicodedata.normalize("NFKC", text).lower().replace("'", "").replace("’", "").replace("#", " no ")
    return re.findall(r"[a-z]+", plain)


def field_of(label: str) -> Optional[str]:
    """What a label asks for, or None if it is not a label this app knows."""
    if len(label) > 60 or re.search(r"\d", label):
        return None
    order = [word for word in words_of(label) if word not in SMALL]
    words = set(order)
    if not words:
        return None
    last = order[-1]  # "Material type" is a label. "Type Material" is two, and in "Material Pipe" the second word is the value.
    known = PREVIOUS | CURRENT | VISIT | LIMIT | WALL | THING | NUMBER | KIND | MATERIAL | MEASURE | COMPANY | PLACE
    if words & UNWANTED and not words & LIMIT:
        return OTHER if words <= known | UNWANTED | {"by"} else None
    if words & {"least", "lowest"} and not words & {"allowable", "allowed", "permissible", "permitted", "acceptable", "required"}:
        return None  # This may be the lowest reading.
    if words & LIMIT and words <= LIMIT | WALL and (words & {"min", "minimum", "tmin", "treq", "trequired", "required", "reqd", "req", "retirement", "limit", "threshold", "needed"}
                                                    or words & {"thickness", "thk", "wall"}) and ("pressure" not in words or words & {"thickness", "thk"}):
        return "required_thickness"
    if words <= PREVIOUS | CURRENT | VISIT:
        when = bool(words & PREVIOUS), bool(words & CURRENT)
        if any(when):
            return None if all(when) else "previous_date" if when[0] else "current_date"
    if words <= VISIT and words & {"date", "dated", "inspected", "surveyed", "examined"}:
        return "current_date"
    if words & KIND and words & VISIT:
        return OTHER if words <= KIND | VISIT else None
    if "tag" in words and words <= THING | NUMBER | {"tag"} and (last == "tag" or last in NUMBER):
        return "equipment_tag"
    if words & THING and words & (NUMBER - {"name"}) and words <= THING | NUMBER and last in NUMBER:
        return "equipment_tag"
    if words <= GENERIC | {"name", "details"} and words & GENERIC or (
            words & THING and "under" in words and words <= THING | VISIT | {"under"}):
        return EQUIPMENT
    if words & KIND and words <= KIND | GENERIC | {"plant", "machine"} and (last in KIND or " of " in label.lower()):
        return "equipment_type"
    if words & MATERIAL and order[0] not in KIND and last in MATERIAL | {"construction", "grade", "specification", "spec", "type"} and words <= MATERIAL | {"construction", "grade", "specification", "spec", "base", "type", "shell", "wall", "body"} | THING \
            or words == {"steel", "grade"}:
        return "material"
    if (words & {"unit", "units", "uom", "dimension", "dimensions"} or re.search(r"\bin\W*$", label, re.IGNORECASE) and words != {"in"}) and words <= MEASURE | {"in"}:
        return "unit"
    if words <= COMPANY | PLACE | {"name"} and (len(words - {"name"}) == 1 or len(words - {"name"}) > 1 and "/" in label):
        return "organisation"
    return None


def column_of(heading: str) -> Optional[str]:
    """Which column of the readings a heading names. Dates and units in it do not matter."""
    words = words_of(without_unit(DATE.sub(" ", heading))[0])
    joined, rest = "".join(words), set(words) - AROUND
    if joined in ("no", "sno", "srno", "slno", "number", "item", "id", "ref", "reference", "label", "spotno", "no."):
        return "point_id"
    if joined in ("new", "asbuilt", "asnew"):
        return "nominal"
    if joined in ("measured", "reading", "found", "actual", "measuredthickness", "newreading"):
        return "current"
    if joined in ("metalloss", "corrosion"):
        return "printed_loss"
    if not rest:
        return None
    if rest & PREVIOUS and rest & CURRENT and rest <= PREVIOUS | CURRENT | LOSS | {"minus", "less"} and (rest & LOSS or rest & {"minus", "less"}):
        return "printed_loss"
    if rest & LOSS and rest <= LOSS | PREVIOUS | {"walls"}:
        return "printed_loss" if not rest & PREVIOUS or "since" in words else None
    if rest <= NOMINAL | {"built", "as"} and rest & NOMINAL:
        return "nominal"
    if rest <= PREVIOUS | {"time", "then"}:
        return "previous"
    if rest <= CURRENT | {"time", "found"}:
        return "current"
    if rest & WHERE and rest <= WHERE | POINT | {"equipment", "vessel"}:
        return "location"
    if rest <= POINT | {"no", "id", "number", "ref", "reference", "location", "position", "grid", "check"}:
        return "point_id"
    return None


def without_unit(heading: str) -> Tuple[str, str]:
    """"Current (in)" as ("Current", "in"). The unit is "" if the heading names none."""
    found = re.search(r"[(\[]\s*(?:all\s+|in\s+)?([A-Za-zµ]{1,12}|[\"″”])\.?\s*[)\]]|(?:,|\bin)?\s+(mm|cm|in|inch|inches|mils?)\.?\s*$|([\"″”])\s*$", heading, re.IGNORECASE)
    unit = (found[1] or found[2] or found[3]).strip() if found else ""
    if not found or (unit_of(unit) is None and unit.lower() not in ("cm", "mil", "mils", "thou", "ft", "m", "um", "µm")):
        return heading, ""
    return f"{heading[:found.start()]} {heading[found.end():]}", unit


# The text as lines and tables

class Cell(NamedTuple):
    lines: Tuple[str, ...]
    across: int = 1
    down: int = 1

    @property
    def text(self) -> str:
        return " ".join(self.lines)


class Pieces(HTMLParser):
    """HTML as a list of lines and tables. Nothing in it is run, and no tag is kept."""

    def __init__(self):
        super().__init__()
        self.found: List[Any] = []
        self.table: Optional[List[List[Cell]]] = None
        self.text: List[str] = [""]
        self.cell: Optional[Tuple[int, int]] = None

    def flush(self) -> Tuple[str, ...]:
        lines = tuple(line for text in self.text for part in text.splitlines() if (line := tidy_line(part)))
        self.text = [""]
        return lines

    def close_cell(self) -> None:
        if self.cell:
            self.table[-1].append(Cell(self.flush(), *self.cell))
            self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table" and self.table is None:
            self.found.extend(self.flush())
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.close_cell()
            self.table.append([])
        elif tag in ("td", "th") and self.table is not None:
            self.close_cell()
            if not self.table:
                self.table.append([])
            self.text = [""]
            spans = [dict(attrs).get(name) or "1" for name in ("colspan", "rowspan")]
            self.cell = tuple(min(int(n), 60) if n.isascii() and n.isdigit() and int(n) else 1 for n in spans)
        elif tag in ("br", "p", "div", "li", "h1", "h2", "h3"):
            self.text.append("")

    def handle_endtag(self, tag):
        if tag in ("td", "th", "tr") and self.table is not None:
            self.close_cell()
        elif tag == "table" and self.table is not None:
            self.close_table()
        elif tag in ("p", "div", "li", "h1", "h2", "h3"):
            self.text.append("")

    def close_table(self):
        self.close_cell()
        self.found.append([row for row in self.table if row])
        self.table, self.text = None, [""]

    def handle_data(self, data):
        self.text[-1] += data


def tidy_line(line: str) -> str:
    """One line without the marks of Markdown or a form's dotted lines. A wide gap between two parts is kept as a tab."""
    line = re.sub(r"\*\*|^\s*#+\s|\$|\\(?:text|mathrm)\b", " ", line)
    line = re.sub(r"[._…]{3,}|_{2,}|\t|\s{3,}|\s\|\s", "\t", line.strip())
    return "\t".join(filter(None, (tidy(part) for part in line.split("\t")))).strip(" |*")


def pieces_of(text: str) -> List[Any]:
    """Every line as text and every table as rows of cells, in order."""
    found: List[Any] = []
    parts = re.split(r"(<table\b.*?(?:</table>|\Z))", text, flags=re.IGNORECASE | re.DOTALL)
    for part in parts:
        if re.match(r"<table\b", part, re.IGNORECASE):
            reader = Pieces()
            reader.feed(part)
            reader.close()
            if reader.table is not None:
                reader.close_table()
            found += reader.found
            continue
        pipes: List[List[Cell]] = []
        for line in re.sub(r"</?(?:p|div|br|center|li|ul|h\d)\b[^<>]*>", "\n", part, flags=re.IGNORECASE).splitlines():
            line = re.sub(r"</?[a-z][^<>]*>", " ", line, flags=re.IGNORECASE).strip()
            if line.startswith("|"):
                cells = [cell.strip() for cell in line.strip("|").split("|")] if line.endswith("|") else [cell.strip() for cell in line[1:].split("|")]
                if not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                    pipes.append([Cell((tidy_line(cell),) if tidy_line(cell) else ()) for cell in cells])
                continue
            if pipes:
                found.append(pipes)
                pipes = []
            if line := tidy_line(line):
                found.append(line)
        if pipes:
            found.append(pipes)
    return found


# Values

def take(field: str, text: Optional[str]) -> Optional[Dict[str, str]]:
    """The fact in the text after a label, if the text is what the label asks for: {field: value}."""
    text = re.sub(r"^\s*\((?:mm|in|inch|inches)\.?\)", "", (text or "").replace("\t", " ")).strip(" ,;|:=!-\u2013\u2014")
    if not text or "<" in text or field == OTHER:
        return None
    if field in ("previous_date", "current_date"):
        found = DATE.match(text)
        return found and {field: re.sub(r"\s*([-/])\s*", r"\1", found[1])}
    if field == "unit":
        found = UNIT.match(text)
        return found and ends(text[found.end():]) and {field: unit_of(re.sub(r"\(.*", "", found[0])) or found[0]} or None
    if field == "required_thickness":
        found = LIMIT_VALUE.match(text)
        return found and ends(text[found.end():]) and {field: found[1]} or None
    if field in ("equipment_tag", EQUIPMENT):
        first = CODE.match(text)
        if first and not DATE.match(text):
            rest = text[first.end():]
            kind = (re.match(r"\s*,\s*(.{3,})$", rest) or re.match(r"(?:\s[-\u2013/]\s|\s*\()\s*([^\d()]{3,})\)?\s*$", rest))
            if kind and field_of(kind[1]) is None:
                return {"equipment_tag": first[0], "equipment_type": kind[1].strip()}
            if re.fullmatch(r"(?:\s*[-/]?\s*[A-Z]{1,2}){1,2}", rest):  # P-101 A/B
                return {"equipment_tag": text}
            return {"equipment_tag": first[0]}
        if field == "equipment_tag":
            return {field: text} if re.fullmatch(r"[A-Z0-9][A-Z0-9 ./_-]{0,15}", text) and field_of(text) is None else None
        last = re.fullmatch(r"([^\d]{3,}?)[\s,(-]+(" + CODE.pattern + r")\)?", text)
        if last:
            return {"equipment_type": last[1].strip(), "equipment_tag": last[2]}
        field = "equipment_type"
    if len(re.findall(r"[^\W\d_]", text)) < 2 or DATE.match(text) or field_of(text) or column_of(text):
        return None
    return {field: text}


def ends(rest: str) -> bool:
    """Whether a value is over: nothing follows it, or something that is clearly not part of it."""
    return not rest.strip() or re.match(r"\s*[,;|()]|\s+[A-Z]", rest) is not None


class Label(NamedTuple):
    start: int
    end: int
    field: str
    colon: bool


def labels_in(line: str) -> Tuple[List[str], List[Label]]:
    """The words of a line, and the labels among them."""
    line = re.sub(r"(?<=[A-Za-z.)\]])\s*([:=!])\s*", r": ", line)
    parts = line.split("\t")
    words, starts = [], set()
    for part in parts:
        starts.add(len(words))
        words += part.split()
    if row := only_labels(words):
        return words, row
    labels: List[Label] = []
    n = 0
    while n < len(words):
        longest = None
        for end in range(min(len(words), n + 7), n, -1):
            if any(w.endswith(":") for w in words[n:end - 1]) or any(s in starts for s in range(n + 1, end)):
                continue
            if field := field_of(" ".join(words[n:end])):
                longest = Label(n, end, field, words[end - 1].endswith(":"))
                break
        # In "Type: Return piping Material: steel" the label is "Material", not "piping Material".
        while longest and n not in starts and longest.start < longest.end - 1 and words_of(words[longest.start]) and \
                words_of(words[longest.start])[0] in MADE and field_of(" ".join(words[longest.start + 1:longest.end])) == longest.field:
            longest = longest._replace(start=longest.start + 1)
        before = words_of(words[n - 1]) if n and n not in starts and not words[n - 1].endswith(":") else []
        if longest and set(before) & UNWANTED and longest.field != OTHER:
            longest = longest._replace(field=OTHER)  # "Next inspection" and "Max. limit" ask for something else.
        if longest and (longest.colon or stands_alone(words, starts, longest, labels)):
            labels.append(longest)
            n = longest.end
            continue
        if words[n].endswith(":") and re.search(r"[A-Za-z]", words[n]):
            labels.append(Label(n, n + 1, OTHER, True))  # The label is not known, but the value before it ends here.
        n += 1
    return words, labels


def only_labels(words: List[str]) -> List[Label]:
    """The labels of a line that holds nothing but two or more of them, such as "Tag no. Type Unit". Each may come once."""
    best: List[Label] = []

    def split(n: int, labels: List[Label]) -> None:
        nonlocal best
        if n == len(words):
            if len(labels) > 1 and (not best or len(labels) < len(best)):
                best = labels
            return
        for end in range(n + 1, min(len(words), n + 6) + 1):
            field = field_of(" ".join(words[n:end]))
            if field and (field == OTHER or field not in [one.field for one in labels]):
                split(end, labels + [Label(n, end, field, words[end - 1].endswith(":"))])

    if len(words) <= 24 and not field_of(" ".join(words)):
        split(0, [])
    return best


def stands_alone(words, starts, label: Label, before: List[Label]) -> bool:
    """Whether words without a colon are a label, and not a part of some other text."""
    after = " ".join(words[label.end:])
    if label.start in starts and (label.end == len(words) or label.end in starts):
        return True
    strict = label.field not in ("equipment_type", "material", "organisation", EQUIPMENT, OTHER)
    if strict:
        return bool(take(label.field, after))
    if label.field == EQUIPMENT:
        return label.start in starts and "equipment_tag" in (take(EQUIPMENT, after) or {})
    several = label.end - label.start > 1 or words_of(words[label.start])[0] in MATERIAL - {"metal", "mat"}
    return bool(after) and (several or (label.start in starts and label.field != OTHER)) and bool(label.start in starts or before)


# Putting them together

class Facts:
    def __init__(self):
        self.seen: Dict[str, List[Tuple[bool, str]]] = {}

    def add(self, found: Optional[Dict[str, str]], sure: bool = True) -> None:
        for field, value in (found or {}).items():
            self.seen.setdefault(field, []).append((sure, value))

    def settled(self) -> Dict[str, str]:
        """One value for each fact. Values that differ cancel each other, except in a description."""
        facts = {}
        for field, values in self.seen.items():
            values = [v for sure, v in values if sure] or [v for _, v in values]
            if field in ("organisation", "equipment_type", "material") or all(alike(field, values[0], v) for v in values):
                facts[field] = values[0]
        return facts


def alike(field: str, a: str, b: str) -> bool:
    if field in ("previous_date", "current_date"):
        return (iso_date(a) or a) == (iso_date(b) or b)
    if field == "required_thickness":  # "6.0" and "6.0 mm" are the same value.
        number = lambda text: re.match(r"[\d.]+", text)[0]
        units = {unit_of(text[len(number(text)):]) for text in (a, b)} - {None}
        return float(number(a)) == float(number(b)) and len(units) < 2
    return same(field, a, b)


def is_sure(field: str, label: str) -> bool:
    """A plain "Date" or "Plant" gives way to a clearer label elsewhere on the sheet."""
    words = set(words_of(label))
    if field == "current_date":
        return bool(words & CURRENT)
    if field == "organisation":
        return bool(words & COMPANY)
    return True


def clear_limit(label: str) -> bool:
    """"Minimum" alone, below the readings, may be the lowest reading. "Required minimum" may not."""
    return bool(set(words_of(label)) & (LIMIT - {"min", "minimum", "limit"}))


def facts_in(*texts: str) -> Dict[str, str]:
    """Every heading fact in one reader's answers about a sheet. A fact that is not clearly there is left out."""
    facts = Facts()
    for text in texts:
        below, lines = False, []
        for piece in pieces_of(text) + [[]]:
            if isinstance(piece, str):
                lines.append(piece)
                continue
            below = from_lines(facts, lines, below)
            lines = []
            below = from_table(facts, piece, below)
    return facts.settled()


def heading_lines(lines: List[str]) -> set:
    """The lines that hold the headings of the readings: one line with them all, or one line for each."""
    found = set()
    for n, line in enumerate(lines):
        words = line.replace("\t", " ").split()
        named, k = set(), 0
        while k < len(words):
            size = next((s for s in (1, 2, 3) if k + s <= len(words) and column_of(" ".join(words[k:k + s]))), 0)
            if size:
                named.add(column_of(" ".join(words[k:k + size])))
            k += size or 1
        if len(named) >= 4 and named & {"nominal", "printed_loss"}:
            found.add(n)
    run: List[int] = []
    for n in range(len(lines) + 1):
        if n < len(lines) and (column_of(lines[n]) or DATE.fullmatch(lines[n]) or field_of(lines[n]) or unit_of(lines[n])):
            run.append(n)
            continue
        # The names of the columns may follow the last facts directly, so the run begins at its first column.
        named = [column_of(lines[k]) for k in run]
        first = next((k for k in range(len(run)) if named[k] and len({c for c in named[k:k + 4] if c}) >= 3), None)
        if first is not None and {"nominal", "printed_loss"} & set(named[first:]) and len(set(named[first:]) - {None}) >= 4:
            found |= set(run[first:])
        run = []
    return found


def from_lines(facts: Facts, lines: List[str], below: bool) -> bool:
    columns = heading_lines(lines)
    waiting: List[Tuple[str, str]] = []  # Labels whose value has not come yet: (field, the label itself).
    n = 0

    def add(field, label, found, at):
        if found and not (field == "required_thickness" and (at in columns or (below and not clear_limit(label)))):
            if at not in columns or field in ("previous_date", "current_date"):
                facts.add(found, is_sure(field, label))

    while n < len(lines):
        words, labels = labels_in(lines[n])
        if not labels:
            n += 1
            below = below or n - 1 in columns
            continue
        alone = []
        for k, label in enumerate(labels):
            name = " ".join(words[label.start:label.end])
            value = " ".join(words[label.end:labels[k + 1].start if k + 1 < len(labels) else len(words)])
            if value.strip(" |,;:"):
                add(label.field, name, take(label.field, value), n)
            elif len(labels) == 1 and label.start == 0:
                alone.append((label.field, name))
        if len(labels) > 1 and labels[0].start == 0 and labels[-1].end == len(words) and all(a.end == b.start for a, b in zip(labels, labels[1:])) \
                and n + 1 < len(lines) and n not in columns:
            for label, one in zip(labels, shared_out([label.field for label in labels], lines[n + 1])):
                add(label.field, " ".join(words[label.start:label.end]), one, n)
        below = below or n in columns
        n += 1
        if not alone:
            continue
        # One label on a line of its own. More may follow before their values do.
        waiting, at = alone, n - 1
        while n < len(lines) and (more := only_label(lines[n])):
            waiting.append(more)
            n += 1
        values, k = [], n
        while k < len(lines) and len(values) < len(waiting) and not labels_in(lines[k])[1] and k not in columns:
            values.append(lines[k])
            k += 1
        found = [take(field, value) for (field, _), value in zip(waiting, values)]
        if len(values) == len(waiting) and all(f or field == OTHER for f, (field, _) in zip(found, waiting)):
            for (field, name), one in zip(waiting, found):
                add(field, name, one, at)
        elif values:
            # Some value is empty on the sheet. The first one is used only if a single label can want it and stands right above it.
            fits = [k for k, (field, _) in enumerate(waiting) if take(field, values[0])]
            if fits == [len(waiting) - 1]:
                add(*waiting[-1], take(waiting[-1][0], values[0]), at if len(waiting) == 1 else n - 1)
    if "organisation" not in facts.seen:
        for line in lines:
            name = SAMPLE.sub("", line.split("\t")[0])
            if ":" not in name and NAMED.search(name) and not labels_in(line)[1]:
                facts.add({"organisation": name.strip()}, False)
                break
    return below or bool(columns)


def shared_out(fields: List[str], line: str) -> List[Optional[Dict[str, str]]]:
    """The values in a line below a line of labels, one for each label in the same order, or all None.

    Dates, numbers, units and tags show where they end. One description may stand between them.
    Two descriptions side by side cannot be told apart, so neither is taken.
    """
    nothing: List[Optional[Dict[str, str]]] = [None] * len(fields)
    parts = line.split("\t")
    if len(parts) == len(fields):
        found = [take(field, part) for field, part in zip(fields, parts)]
        return found if all(found) else nothing
    found, words = list(nothing), line.replace("\t", " ").split()
    open_text = ("equipment_type", "material", "organisation", EQUIPMENT, OTHER)

    def whole(field: str, text: str) -> Optional[Dict[str, str]]:
        one = take(field, text)
        return one if one and re.sub(r"\W", "", "".join(one.values())) == re.sub(r"\W", "", text) else None

    left, right = 0, len(fields)
    for order, step in [(range(len(fields)), 1), (range(len(fields) - 1, -1, -1), -1)]:
        for k in order:
            if fields[k] in open_text or not left <= k < right:
                break
            sizes = range(1, min(5, len(words)) + 1)
            size = next((s for s in sizes if (fields[k] != "unit" or s == 1) and whole(fields[k], " ".join(words[:s] if step == 1 else words[-s:]))), 0)
            if not size:
                return nothing
            found[k] = whole(fields[k], " ".join(words[:size] if step == 1 else words[-size:]))
            words = words[size:] if step == 1 else words[:-size]
            left, right = (k + 1, right) if step == 1 else (left, k)
    if bool(words) != (left < right):
        return nothing
    if right - left == 1:
        found[left] = take(fields[left], " ".join(words))
    return found


def only_label(line: str) -> Optional[Tuple[str, str]]:
    words, labels = labels_in(line)
    if len(labels) == 1 and labels[0].start == 0 and labels[0].end == len(words):
        return labels[0].field, line
    return None


def is_heading(row: List[Cell]) -> bool:
    named = [column_of(cell.text) for cell in row]
    return len(set(named) - {None}) >= 3 and bool({"nominal", "printed_loss", "point_id"} & set(named)) and bool({"current", "previous"} & set(named))


def from_table(facts: Facts, rows: List[List[Cell]], below: bool) -> bool:
    inside = False  # Among the readings.
    for r, row in enumerate(rows):
        if is_heading(row):
            inside = True
            for cell in row:
                field = {"previous": "previous_date", "current": "current_date"}.get(column_of(cell.text))
                if field and (found := DATE.search(cell.text)):
                    facts.add({field: found[1]})
            continue
        full = [cell for cell in row if cell.lines]
        if not full:
            continue
        if inside:
            # A fact below the readings but in the same table: a clear label and one value, or one sentence.
            field = field_of(full[0].text)
            if len(full) == 2 and field and (field != "required_thickness" or clear_limit(full[0].text)):
                facts.add(take(field, full[1].text), is_sure(field, full[0].text))
            elif len(full) == 1:
                from_lines(facts, list(full[0].lines), True)
            continue
        # A row of labels has its values below. Otherwise labels and values take turns.
        named = [field_of(cell.text) for cell in row]
        turns = len(row) % 2 == 0 and not any(named[1::2]) and any(named[::2])
        for c, cell in enumerate(row):
            if not cell.lines:
                continue
            if not named[c]:
                from_lines(facts, list(cell.lines), below)
                continue
            if below and named[c] == "required_thickness" and not clear_limit(cell.text):
                continue
            right = row[c + 1] if c + 1 < len(row) else None
            under = cell_under(rows, r, c)
            first, second = (right, under) if turns else (under, right)
            found = first and take(named[c], first.text)
            # An empty cell where the value belongs means that the sheet gives none.
            if not found and (first is None or first.lines) and named[c] not in ("equipment_type", "material", "organisation", EQUIPMENT, OTHER):
                found = second and take(named[c], second.text)
            facts.add(found or None, is_sure(named[c], cell.text))
    return below or inside


def cell_under(rows: List[List[Cell]], r: int, c: int) -> Optional[Cell]:
    if r + 1 >= len(rows) or is_heading(rows[r + 1]):
        return None
    under = rows[r + 1]
    if len(under) == len(rows[r]):
        return under[c]
    left = sum(cell.across for cell in rows[r][:c])
    at = 0
    for cell in under:
        if at == left and cell.across == rows[r][c].across:
            return cell
        at += cell.across
    return None
