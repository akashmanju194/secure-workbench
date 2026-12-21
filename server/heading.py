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
from decimal import Decimal
from functools import lru_cache
from html import unescape
from html.parser import HTMLParser
from itertools import takewhile
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from server.readings import MONTHS, iso_date, same, tidy, unit_of

TWO = "mm/in"             # Two units in one place, so neither counts.
OTHER = "other"          # A label the app knows but does not need, such as the date of the next inspection.
EQUIPMENT = "equipment"  # "Equipment" or "Asset" alone. What stands beside it shows whether it is the tag or the type.

_set = lambda words: frozenset(words.split())
PREVIOUS = _set("previous prev prior last earlier former past preceding before old baseline previously")
CURRENT = _set("current curr cur present latest this now today todays recent actual act currently")
VISIT = _set("inspection insp inspections inspected survey surveyed visit reading readings examination examined exam check checked measurement "
             "measured test tested gauging gauged scan ut ultrasonic ndt nde date dates dated on done day made performed taken thickness most "
             "campaign round session assessment recorded read")
SMALL = _set("the of for at a an and is are")
LIMIT = _set("min minimum tmin treq required reqd req retirement retiring allowable permissible permitted limit limiting trequired acceptable allowed least lowest threshold needed mawt renewal discard rejection")
WALL = _set("thickness thk thick wall t value metal shell structural pressure design calculated mm in inch inches")
THING = _set("equipment equip eqpt eqp eq asset item vessel line pipe piping tank unit circuit exchanger drum machine plant component boiler column tower reactor")
GENERIC = _set("equipment equip eqpt eqp eq asset item vessel component")
MADE = THING - GENERIC | {"vessel"}  # Words that also end the name of a kind of equipment.
NUMBER = _set("no nos number num nr id ident code ref reference identification identifier identity designation label mark name")
KIND = _set("type service kind class category description duty function desc")
MATERIAL = _set("material materials matl mat moc metal metallurgy")
# Words that make a phrase a sentence or a title, not the name of a piece of plant.
PLAIN_WORDS = {"a", "an", "the", "this", "that", "these", "each", "every", "all", "any", "in", "on", "at", "of", "for", "and", "or", "to", "by", "with",
               "from", "per", "is", "are", "was", "list", "register", "schedule", "see", "no", "not"}
# What a piece of plant is called. "Equipment Wash column" names the type even without a colon.
PLANT_ITEM = _set("vessel vessels drum drums tank tanks column columns tower towers exchanger exchangers cooler coolers heater heaters reactor reactors "
                  "separator separators receiver receivers header headers line lines pipe pipes piping pipework boiler boilers condenser condensers "
                  "filter filters scrubber scrubbers absorber absorbers accumulator accumulators bullet sphere spheres stack stacks kettle "
                  "reboiler reboilers economiser economizer evaporator evaporators pot pots bottle bottles spool spools loop manifold")
MADE_OF = ({"made", "of"}, {"made", "from"}, {"built", "of"}, {"built", "from"}, {"fabricated", "from"}, {"constructed", "of"})
MEASURE = _set("unit units uom dimension dimensions measure measurement measurements thickness thicknesses reading readings values figures all "
               "measuring length numbers measured used given stated shown expressed recorded taken sheet table this on wall system data results")
COMPANY = _set("organisation organization company owner client operator customer firm")
PLACE = _set("plant works site facility")
# With any of these in it, a label is about something else.
UNWANTED = _set("next due planned proposed report issue issued issuing calibration calibrated print printed drawing dwg serial file job order "
                "page rev revision max maximum installation installed commissioned commissioning built manufacture manufactured design "
                "scheduled future submission submitted observed temp pressure procedure probe couplant instrument gauge inspector prepared approved reviewed signature remarks notes weather temperature")

LOSS = _set("loss lost wastage thinning thinned reduction difference diff change delta wear drop decrease gone consumed removed")
NOMINAL = _set("nominal nom design original orig initial ordered theoretical specified spec tnom asbuilt")
POINT = _set("point pt pts spot tml cml station stn gridpoint tp mark marker node checkpoint")
WHERE = _set("location loc position pos area place zone section region component part where description side site face elevation course element feature segment surface detail")
AROUND = _set("thickness thk thick wall reading readings value values t the of at on inspection survey visit date ut measured measurement metal "
              "corrosion since in by from total test measuring gauging name")

VOCABULARY = (PREVIOUS | CURRENT | VISIT | SMALL | LIMIT | WALL | THING | NUMBER | KIND | MATERIAL | MEASURE | COMPANY | PLACE | UNWANTED
              | LOSS | NOMINAL | POINT | WHERE | AROUND | _set("tag construction new specified lower newest fabricated constructed"))

DATE = re.compile(r"(?:(?:mon|tues?|wed(?:nes)?|thur?s?|fri|sat(?:ur)?|sun)(?:day)?[.,]?\s+)?("
                  r"\d{4}\s?[-/.]\s?\d{1,2}\s?[-/.]\s?\d{1,2}|\d{4} \d{1,2} \d{1,2}|\d{1,2}\s?[-/.]\s?\d{1,2}\s?[-/.]\s?(?:\d{4}|\d{2})"
                  r"|\d{1,2}(?:st|nd|rd|th)?[-/. ]*(?:MONTH)[a-z]*[-/., ]*(?:\d{4}|\d{2})|(?:MONTH)[a-z]*[-/. ]+\d{1,2}(?:st|nd|rd|th)?,?[-/ ]*\d{4}"
                  r"|\d{4}[-/. ]+(?:MONTH)[a-z]*[-/. ]+\d{1,2})(?![\w/-]|\.\d)".replace("MONTH", "|".join(sorted({m[:3] for m in MONTHS}))), re.IGNORECASE)
UNIT = re.compile(r"(?:millimet(?:re|er)s?|mm|inch(?:es)?|in)\b\.?(?:\s*\((?:mm|in|inch(?:es)?|millimet(?:re|er)s?)\.?\))?|[\"″”]", re.IGNORECASE)
LIMIT_VALUE = re.compile(r"(?:=|>=|\u2265)?\s*((?:\d{1,4}(?:\.\d{1,5})?|\.\d{1,5})(?:\s*[(\[]?(?:mm|inch(?:es)?|in|cm|mils?)\b\.?[)\]]?|\s*[\"\u2033\u201d])?)(?![\w./%-])", re.IGNORECASE)
CODE = re.compile(r"(?=[A-Za-z0-9./_-]*\d)(?=[0-9./_-]*[A-Za-z])[A-Za-z0-9](?:[A-Za-z0-9./_-]*[A-Za-z0-9])?|[A-Za-z]{1,4} \d{1,6}[A-Za-z]?(?![\w.])")
FORMAT = re.compile(r"[(\[]?\b(?:YYYY|DD|MMM?|YY)(?:[-/. ](?:YYYY|DD|MMM?|YY)){2}\b[)\]]?", re.IGNORECASE)  # "(YYYY-MM-DD)" beside a label
NAMED = re.compile(r"\b(works|ltd|limited|company|inc|corp|corporation|plant|refinery|industries)\b", re.IGNORECASE)
SAMPLE = re.compile(r"[\s|,-]+invented sample\b[^)]*$", re.IGNORECASE)


@lru_cache(maxsize=4096)
def split_word(word: str) -> Tuple[str, ...]:
    """"previousreading" as ("previous", "reading"), when a reader left out the spaces. Other words stay whole."""
    if word in VOCABULARY or len(word) < 4:
        return (word,)
    ends: Dict[int, Tuple[str, ...]] = {0: ()}
    for end in range(1, len(word) + 1):
        for start in sorted(ends):
            part = word[start:end]
            if part in VOCABULARY and (len(part) > 2 or part in ("no", "id", "pt", "ut") or (part == "on" and end == len(word)) or (part == "of" and start) or (part == "in" and end == len(word)) or (part == "t" and start == 0)):
                ends[end] = ends[start] + (part,)
                break
    return ends.get(len(word), (word,))


def words_of(text: str) -> List[str]:
    plain = unicodedata.normalize("NFKC", text).lower().replace("'", "").replace("’", "").replace("#", " no ")
    plain = re.sub("[\u03b4\u2206]", " delta ", plain)
    return [part for word in re.findall(r"[a-z]+", plain) for part in split_word(word)]


@lru_cache(maxsize=8192)
def field_of(label: str) -> Optional[str]:
    """What a label asks for, or None if it is not a label this app knows."""
    if len(label) > 60 or re.search(r"\d", label):
        return None
    order = [word for word in words_of(label) if word not in SMALL]
    words = set(order)
    if not words:
        return None
    if set(words_of(label)) in MADE_OF:
        return "material"
    last = order[-1]  # "Material type" is a label. "Type Material" is two, and in "Material Pipe" the second word is the value.
    known = PREVIOUS | CURRENT | VISIT | LIMIT | WALL | THING | NUMBER | KIND | MATERIAL | MEASURE | COMPANY | PLACE | {"tag"}
    if words & UNWANTED and not words & LIMIT:
        return OTHER if words <= known | UNWANTED | {"by"} else None
    if words & {"least", "lowest"} and not words & {"allowable", "allowed", "permissible", "permitted", "acceptable", "required"}:
        return None  # This may be the lowest reading.
    if words == {"lower", "limit"} or words & {"least", "lowest"} and words & {"allowable", "allowed", "permissible", "permitted", "acceptable"} and words <= LIMIT | WALL - {"pressure"}:
        return "required_thickness"
    if words & LIMIT and words <= LIMIT | WALL | {"specified"} and (words & {"min", "minimum", "tmin", "mawt", "renewal", "discard", "rejection", "treq", "trequired", "required", "reqd", "req", "retirement", "limit", "threshold", "needed"}
                                                    or words & {"thickness", "thk", "wall"}) and ("pressure" not in words or words & {"thickness", "thk"}):
        return "required_thickness"
    if words <= PREVIOUS | CURRENT | VISIT:
        when = bool(words & PREVIOUS), bool(words & CURRENT)
        if any(when):
            return None if all(when) else "previous_date" if when[0] else "current_date"
    if words <= VISIT and (words & {"date", "dated", "inspected", "surveyed", "examined"} or "on" in words and words & {"measured", "tested", "checked", "gauged", "performed", "done", "taken"}) \
            or words & {"new", "newest"} and words & VISIT and words <= VISIT | {"new", "newest"}:
        return "current_date"
    if words in ({"identification"}, {"identifier"}, {"object", "no"}):
        return "equipment_tag"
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
    if words & {"owner", "operator"} and words <= COMPANY | PLACE | GENERIC | {"name"}:
        return "organisation"
    if words <= COMPANY | PLACE | {"name"} and (len(words - {"name"}) == 1 or len(words - {"name"}) > 1 and "/" in label):
        return "organisation"
    return None


@lru_cache(maxsize=8192)
def column_of(heading: str) -> Optional[str]:
    """Which column of the readings a heading names. Dates and units in it do not matter."""
    words = words_of(without_unit(DATE.sub(" ", heading))[0])
    joined, rest = "".join(words), set(words) - AROUND
    if joined in ("no", "sno", "srno", "slno", "number", "item", "id", "ref", "reference", "label", "spotno", "tag", "code", "gaugepoint", "locid", "locno"):
        return "point_id"
    if joined in ("new", "asbuilt", "asnew", "newwall", "newthickness", "newthk", "whennew"):
        return "nominal"
    if joined in ("measured", "reading", "found", "actual", "measuredthickness", "newreading", "remaining", "remainingwall", "remainingthickness", "remainingthk", "asfound"):
        return "current"
    if joined in ("metalloss", "corrosion"):
        return "printed_loss"
    if not rest:
        return None
    if rest & PREVIOUS and rest & CURRENT and rest <= PREVIOUS | CURRENT | LOSS | {"minus", "less"} and (rest & LOSS or rest & {"minus", "less"} or re.search(r"\w\W*\s?[-–−]\s?\w", heading)):
        return "printed_loss"
    if rest & LOSS and rest <= LOSS | PREVIOUS | {"walls"}:
        return "printed_loss" if not rest & PREVIOUS or "since" in words else None
    if rest <= NOMINAL | {"built", "as"} and rest & NOMINAL:
        return "nominal"
    if rest <= PREVIOUS | {"time", "then"}:
        return "previous"
    if rest <= CURRENT | {"time", "found"}:
        return "current"
    if rest & WHERE and rest <= WHERE | POINT | {"equipment", "vessel", "tank", "line", "pipe"}:
        return "location"
    if rest <= POINT | {"no", "id", "number", "ref", "reference", "location", "position", "grid", "check"}:
        return "point_id"
    return None


def without_unit(heading: str) -> Tuple[str, str]:
    """"Current (in)" as ("Current", "in"). The unit is "" if the heading names none, and TWO if it names both."""
    heading = heading.rstrip(" :=")
    if found := re.search(r"[(\[]\s*(?:mm\s*/\s*in(?:ch)?|in(?:ch)?\s*/\s*mm)\s*[)\]]", heading, re.IGNORECASE):
        return f"{heading[:found.start()]} {heading[found.end():]}", TWO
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


def columns_in(heading: List[str], below: Optional[List[List[str]]] = None) -> Optional[List[Optional[str]]]:
    """The field of each column, or None if this is not the heading of the readings. below is the rows under it, where known."""
    fields = [column_of(cell) for cell in heading]
    if fields.count("point_id") > 1:  # A running number beside the name of the point.
        counts = [f == "point_id" and "".join(words_of(cell)) in ("no", "sno", "srno", "slno", "number", "item") for f, cell in zip(fields, heading)]
        if counts.count(True) == fields.count("point_id") - 1:
            fields = [None if count else f for f, count in zip(fields, counts)]
    if "point_id" not in fields and fields.count("location") == 2:  # "Position" beside "Zone".
        place = [n for n, cell in enumerate(heading) if fields[n] == "location" and set(words_of(cell)) <= {"position", "pos", "loc", "location"}]
        if len(place) == 1:
            fields[place[0]] = "point_id"
    if "current" not in fields:  # "Old" and "New", with or without the nominal thickness beside them.
        new = [n for n, cell in enumerate(heading) if fields[n] == "nominal" and words_of(cell)[:1] == ["new"]]
        if len(new) == 1 and "previous" in fields:
            fields[new[0]] = "current"
    # Two columns named by nothing but a date, as in "2021-03-12" or "2021 reading": the later one is the current reading.
    if "previous" not in fields:
        dated = sorted((day, n) for n, cell in enumerate(heading) if (day := when(cell)))
        # Any other column with a date may be a visit too, so then nothing shows which two these are.
        other = any(re.search(r"(?:19|20)\d{2}|\d[-/.]\d{1,2}[-/.]\d", cell) and fields[n] in (None, "current") and n not in [at for _, at in dated]
                    for n, cell in enumerate(heading))
        if len(dated) == 2 and not other and dated[0][0] < dated[1][0] and not dated[1][0].startswith(dated[0][0]):  # March 2024 is not before 2024.
            fields[dated[0][1]], fields[dated[1][1]] = "previous", "current"
    known = [f for f in fields if f]
    facts = [field_of(cell) for cell in heading if not column_of(cell)]
    if sum(f in ("unit", "equipment_type", "material", "organisation", "required_thickness") for f in facts) > 1 and not readings_follow(fields, below):
        return None  # A row of labels of the facts, unless rows of readings stand below it.
    return fields if "current" in known and len(known) >= 3 and len(set(known)) == len(known) else None


def readings_follow(fields: List[Optional[str]], below: Optional[List[List[str]]]) -> bool:
    """Whether two or more rows below a heading have a reading with decimals under both its previous and its current column."""
    if not below or "previous" not in fields or "current" not in fields:
        return False
    at = [fields.index("previous"), fields.index("current")]
    number = lambda row, n: n < len(row) and re.fullmatch(r"\s*\d{1,4}\.\d{1,5}\s*(?:mm|in|\")?\s*", row[n] or "")
    return sum(all(number(row, n) for n in at) for row in below) >= 2


def when(heading: str) -> Optional[str]:
    """The date of a column that is named by one date, month or year and nothing else that tells which reading it is."""
    if found := DATE.search(heading):
        day, rest = iso_date(found[1]), heading[:found.start()] + " " + heading[found.end():]
    elif found := re.search(r"(?<![\d/.-])(?:((?:19|20)\d{2})[-/.](\d{1,2})|(\d{1,2})[-/.]((?:19|20)\d{2}))(?![\d/-]|\.\d)", heading):
        year, month = found[1] or found[4], int(found[2] or found[3])
        day, rest = f"{year}-{month:02}" if 1 <= month <= 12 else None, heading[:found.start()] + " " + heading[found.end():]
    elif found := re.search(r"\b([A-Za-z]{3,9})?[ .'-]*((?:19|20)\d{2})\b", heading):
        month = MONTHS.get((found[1] or "").lower(), 0)
        day, rest = f"{found[2]}-{month:02}" if month else found[2], heading[:found.start(1 if month else 2)] + " " + heading[found.end():]
    else:
        return None
    return day if not set(words_of(without_unit(rest)[0])) - AROUND and not re.search(r"\d", rest) else None


def is_subheading(row: List["Cell"]) -> bool:
    """A row that holds only dates and units, below the names of the columns."""
    left = lambda text: re.sub(r"[\s()\[\],]", "", DATE.sub(" ", text, count=1))
    full = [left(cell.text) for cell in row if cell.lines]
    return bool(full) and all(not text or unit_of(text) for text in full)


class Pieces(HTMLParser):
    """HTML as a list of lines and tables. Nothing in it is run, and no tag is kept."""

    def __init__(self):
        super().__init__()
        self.found: List[Any] = []
        self.table: Optional[List[List[Cell]]] = None
        self.text: List[str] = [""]
        self.cell: Optional[Tuple[int, int]] = None
        self.marked = False  # Something in this cell is raised, lowered or crossed out.
        self.mark: Optional[Tuple[str, str, int]] = None  # The open mark: its tag, the text before it, and where it began.
        self.spoiled: set = set()  # The parts of self.text where a mark touches a number.

    def flush(self) -> Tuple[str, ...]:
        lines = tuple(line for n, text in enumerate(self.text)
                      for part in (["unreadable"] if n in self.spoiled else text.splitlines()) if (line := tidy_line(part)))
        self.text, self.spoiled, self.mark = [""], set(), None
        return lines

    def close_cell(self) -> None:
        if self.cell:
            lines = self.flush()
            # After a broken tag, or in a number with a raised or crossed-out digit, what the cell says is not sure.
            if any(re.search(r"<[/A-Za-z]", line) for line in lines) or "unreadable" in lines and len(lines) > 1 or \
                    self.marked and re.match(r"\W*\d", " ".join(lines)):
                lines = ("unreadable",)
            self.table[-1].append(Cell(lines, *self.cell))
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
            self.text, self.marked = [""], False
            spans = [dict(attrs).get(name) or "1" for name in ("colspan", "rowspan")]
            self.cell = tuple(min(int(n), 60) if n.isascii() and n.isdigit() and len(n) < 4 and int(n) else 1 for n in spans)
        elif tag in ("br", "p", "div", "li", "h1", "h2", "h3"):
            self.text.append("")
        elif tag in ("sup", "sub", "del", "s", "strike"):
            self.marked = True
            if self.mark is None:
                self.mark = (tag, self.text[-1], len(self.text[-1]))

    def handle_endtag(self, tag):
        if self.mark and tag == self.mark[0]:
            name, before, start = self.mark
            inside = self.text[-1][start:] if self.text[-1].startswith(before) else self.text[-1]
            # "6.0<sup>1</sup>" or "Minimum: <del>6.0</del> 7.0": the digits of the number are not sure, wherever it stands in the line.
            if re.search(r"\d", inside) and (name in ("del", "s", "strike") or re.search(r"[\d.,]\s*$", before) or re.match(r"\s*[.,]?\d", inside) and "." in inside):
                self.spoiled.add(len(self.text) - 1)
            self.mark = None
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
    line = FORMAT.sub(" ", line)
    line = re.sub(r"[._…]{3,}|_{2,}|\t|\s{3,}|\s\|\s", "\t", line.strip())
    # Two gaps side by side stay, because between them is an empty cell.
    return "\t".join(tidy(unescape(part)) or "" for part in line.split("\t")).strip(" |*\t")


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
                cells = [cell.strip() for cell in line[1:-1 if line.endswith("|") and len(line) > 1 else None].split("|")]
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

def take(field: str, text: Optional[str], label: str = "") -> Optional[Dict[str, str]]:
    """The fact in the text after a label, if the text is what the label asks for: {field: value}."""
    text = re.sub(r"^(?:[\s,;|:=!]|[-\u2013\u2014](?!\s*[\d.]))+|[\s,;|:=!\u2013\u2014-]+$", "", (text or "").replace("\t", " "))
    if not text or "<" in text or field == OTHER:
        return None
    if field == "unit":
        text = re.sub(r"^[(\[]([^()\[\]]*)[)\]]$", r"\1", text)
        found = UNIT.match(text)
        return found and unit_of(found[0]) and ends(text[found.end():]) and {field: unit_of(found[0])} or None
    named = re.match(r"\s*\((mm|in|inch|inches)\.?\)\s*[:=]?\s*", text, re.IGNORECASE)  # "Required min. (mm) 6.0" names the unit first.
    text = text[named.end():] if named else text
    if field in ("previous_date", "current_date"):
        found = DATE.match(text)
        rest = text[found.end():] if found else ""
        if not found or DATE.search(rest) or re.match(r"\s*(?:[/&+]|(?:to|or|and)\b)", rest):  # Two dates are not one.
            return None
        return {field: re.sub(r"\s*([-/])\s*", r"\1", found[1])}
    if field == "required_thickness":
        found = LIMIT_VALUE.match(text)
        if found and re.search(r"(?<![A-Za-z\d])\d", text[found.end():]):
            return None  # Two values, such as one for the shell and one for the head: "6 mm (Shell) 8 mm (Head)".
        if not found or not ends(re.sub(r"^\s*min(?:imum)?\b\.?", "", text[found.end():], flags=re.IGNORECASE)):
            return None
        number, own = re.match(r"[\d.]+", found[1])[0], unit_text(found[1])
        units = {unit_of(unit) or unit.lower() for unit in (own, named[1] if named else "", without_unit(label)[1]) if unit}
        return {field: " ".join([number, *units])} if len(units) < 2 and TWO not in units else None
    if field in ("equipment_tag", EQUIPMENT):
        first = CODE.match(text)
        if re.search(r"\d\.\d+(?!\S*[A-Za-z])", text[first.end() if first else 0:]):
            return None  # A line of readings.
        if first and not DATE.match(text):
            rest = text[first.end():]
            if re.match(r"\s*(?:[/,;&+]|and\b|or\b|to\b)\s*(?:" + CODE.pattern + r")[.,;:)]*(?!\S)", rest, re.IGNORECASE):
                return None  # Two tags: "V-301 OR V-302", "V-301, V-302."
            kind = (re.match(r"\s*,\s*(.{3,})$", rest) or re.match(r"(?:\s[-\u2013/]\s|\s*\()\s*([^\d()]{3,})\)?\s*$", rest))
            if kind and field_of(kind[1]) is None and not CODE.match(kind[1].strip()):
                return {"equipment_tag": first[0], "equipment_type": kind[1].strip()}
            if re.fullmatch(r"(?:\s*[-/]?\s*[A-Z]{1,2}){1,2}", rest):  # P-101 A/B
                return {"equipment_tag": text}
            return {"equipment_tag": first[0]}
        if field == "equipment_tag":
            return {field: text} if re.fullmatch(r"[A-Z0-9][A-Z0-9 ./_-]{0,15}", text) and re.search("[A-Z]", text) \
                and field_of(text) is None and column_of(text) is None else None
        last = re.fullmatch(r"([^\d]{3,}?)[\s,(-]+(" + CODE.pattern + r")\)?", text)
        if last:
            return {"equipment_type": last[1].strip(), "equipment_tag": last[2]}
        field = "equipment_type"
    if len(re.findall(r"[^\W\d_]", text)) < 2 or DATE.match(text) or field_of(text) or column_of(text):
        return None
    return {field: text}


def ends(rest: str) -> bool:
    """Whether a value is over: nothing follows it, or a new word or remark that is clearly not part of it."""
    if re.match(r"\s*(?:MPa|kPa|Pa|N|K|C|F|PSI|Bar)\b", rest):
        return False
    return not rest.strip() or re.match(r"\s*[;|.,]?\s*\((?![^)]*\d)|\s*[;|]?\s+[A-Z]|\s*[;|.]\s*$", rest) is not None


def unit_text(value: str) -> str:
    """The unit written after a number, or ""."""
    return re.sub(r"^[\d.]+|[\s()\[\].]", "", value)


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
        if labels and labels[-1].field == "unit" and labels[-1].end == n and UNIT.fullmatch(words[n]):
            n += 1  # The unit itself, which could also begin the next label: "Unit mm Required min 6.0".
            continue
        longest = None
        for end in range(min(len(words), n + 7), n, -1):
            if any(w.endswith(":") for w in words[n:end - 1]) or any(s in starts for s in range(n + 1, end)):
                continue
            if field := field_of(" ".join(words[n:end])):
                longest = Label(n, end, field, words[end - 1].endswith(":"))
                break
        # In "Thickness unit in" the last "in" is the unit, not the end of a label like "Measured in: mm".
        if longest and longest.field == "unit" and longest.end - longest.start > 1 and words[longest.end - 1].lower() == "in" and \
                field_of(" ".join(words[longest.start:longest.end - 1])) == "unit" and \
                (longest.end == len(words) or not UNIT.fullmatch(words[longest.end].rstrip(":")) and begins_label(words, longest.end, starts)):
            longest = Label(longest.start, longest.end - 1, "unit", words[longest.end - 2].endswith(":"))
        # In "Type: Return piping Material: steel" the label is "Material", not "piping Material".
        while longest and longest.field != "organisation" and n not in starts and longest.start < longest.end - 1 and words_of(words[longest.start]) and \
                words_of(words[longest.start])[0] in MADE and field_of(" ".join(words[longest.start + 1:longest.end])) == longest.field:
            longest = longest._replace(start=longest.start + 1)
        if longest and longest.field in ("previous_date", "current_date", "required_thickness", "equipment_tag"):
            # In "Next scheduled inspection" or "Observed minimum" the words before the label change what it asks for.
            begin = max([s for s in starts if s <= longest.start] + [labels[-1].end if labels else 0])
            before = [w for w in words[begin:longest.start] if re.search(r"[A-Za-z]{2}", w)]
            after_label = bool(labels) and begin == labels[-1].end
            joined = after_label and begin == longest.start and labels[-1].field == OTHER and not labels[-1].colon  # "Design pressure (min)"
            named = [k for k, w in enumerate(before) if NAMED.search(w)]  # "Example Works Inspection date: ..." begins with a name.
            before = before[named[-1] + 1:] if named and not after_label else before
            at_start = bool(before) and not after_label and (longest.field == "required_thickness" or longest.colon and longest.field != "equipment_tag")
            close = set(words_of(" ".join(before[-2:])))
            if joined or at_start or set(words_of(" ".join(before))) & UNWANTED or longest.field == "required_thickness" and close & (VISIT | LOSS | {"alert", "alarm", "warning"}):
                longest = longest._replace(field=OTHER)
        if longest and (longest.colon or stands_alone(words, starts, longest, labels)):
            labels.append(longest)
            n = longest.end
            continue
        if words[n].endswith(":") and re.search(r"[A-Za-z]", words[n]):
            labels.append(Label(n, n + 1, OTHER, True))  # The label is not known, but the value before it ends here.
        n += 1
    return words, labels


def begins_label(words: List[str], n: int, starts: set) -> bool:
    """Whether a known label begins at words[n], in "Units in Tag V-1", but not in "Units in stock"."""
    for end in range(min(len(words), n + 7), n, -1):
        if not any(s in starts for s in range(n + 1, end)) and field_of(" ".join(words[n:end]).rstrip(":")) not in (None, OTHER):
            return True
    return False


def only_labels(words: List[str]) -> List[Label]:
    """The labels of a line that holds nothing but two or more of them, such as "Tag no. Type Unit". Each may come once."""
    best: List[Label] = []
    steps = 0

    def split(n: int, labels: List[Label]) -> None:
        nonlocal best, steps
        steps += 1
        if steps > 3000 or sum(one.field == OTHER for one in labels) > 3:  # A line like this holds no heading worth the time.
            return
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
    if strict:  # Another date further on may belong to the next label, so here only the first one counts.
        return bool(DATE.match(after) if label.field.endswith("_date") else CODE.match(after) and not DATE.match(after) or take(label.field, after) if label.field == "equipment_tag" else take(label.field, after))
    if label.field == EQUIPMENT:
        if label.start not in starts:
            return False
        # "Equipment Wash column" as a cell of its own, or before a cell that begins with another label.
        end = min([s for s in starts if s > label.end] + [len(words)])
        rest = words[label.end:end]
        named = 0 < len(rest) <= 4 and all(re.fullmatch(r"[A-Za-z][a-z-]*", w) and w.lower() not in PLAIN_WORDS for w in rest) and \
            rest[-1].lower() in PLANT_ITEM and not field_of(" ".join(rest)) and (end == len(words) or begins_label(words, end, starts))
        return named or "equipment_tag" in (take(EQUIPMENT, after) or {})
    several = label.end - label.start > 1 or words_of(words[label.start])[0] in MATERIAL - {"metal", "mat"}
    return bool(after) and (several or (label.start in starts and label.field != OTHER)) and bool(label.start in starts or before)


# Putting them together

class Facts:
    def __init__(self):
        self.seen: Dict[str, List[Tuple[bool, str]]] = {}

    def add(self, found: Optional[Dict[str, str]], sure: bool = True) -> None:
        for field, value in (found or {}).items():
            self.seen.setdefault(field, []).append((sure, value))

    def settled(self) -> Tuple[Dict[str, str], List[str]]:
        """One value for each fact, and the facts with values that differ. Those cancel each other."""
        facts, conflicts = {}, []
        for field, values in self.seen.items():
            values = [v for sure, v in values if sure] or [v for _, v in values]
            if all(alike(field, a, b) for a in values for b in values):
                facts[field] = max(values, key=lambda v: unit_text(v) != "") if field == "required_thickness" else values[0]  # The one that names its unit.
            else:
                conflicts.append(field)
        return facts, conflicts


def alike(field: str, a: str, b: str) -> bool:
    if field in ("previous_date", "current_date"):
        return (iso_date(a) or a) == (iso_date(b) or b)
    if field == "required_thickness":  # "6.0" and "6.0 mm" may be the same value. "6.0 mm" and "6.0 cm" are not.
        number = lambda text: Decimal(re.match(r"[\d.]+", text)[0])
        return number(a) == number(b) and len({unit_text(text) for text in (a, b)} - {""}) < 2
    return same(field, a, b)


def is_sure(field: str, label: str) -> bool:
    """A plain "Date" or "Plant" gives way to a clearer label elsewhere on the sheet."""
    words = set(words_of(label))
    if field == "current_date":
        return bool(words - {"date", "dated", "on", "of"})
    if field == "organisation":
        return bool(words & COMPANY)
    return True


def clear_limit(label: str) -> bool:
    """"Minimum" alone, below the readings, may be the lowest reading. "Required minimum" may not."""
    return bool(set(words_of(label)) & (LIMIT - {"min", "minimum", "limit"}))


def facts_in(*texts: str) -> Dict[str, str]:
    """Every heading fact in one reader's answers about a sheet. A fact that is not clearly there is left out."""
    return facts_and_conflicts(*texts)[0]


def facts_and_conflicts(*texts: str) -> Tuple[Dict[str, str], List[str]]:
    """The same, and the names of the facts for which the sheet gives two values."""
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
    for n in range(len(lines) - 1):  # "Units in" with "mm" on the line below it: the label ends in "in".
        if re.search(r"\bin$", lines[n], re.IGNORECASE) and (UNIT.fullmatch(lines[n + 1].strip()) or re.fullmatch(r"[(\[](?:mm|in|inch|inches)\.?[)\]]:?", lines[n + 1].strip(), re.IGNORECASE)) and field_of(lines[n]) == "unit":
            lines = [*lines[:n], lines[n] + ":", *lines[n + 1:]]
    for n in range(len(lines) - 1, 0, -1):  # "Minimum required" with "(mm)" on the line below it.
        if re.fullmatch(r"[(\[](?:in )?(?:mm|in|inch|inches)\.?[)\]]:?", lines[n], re.IGNORECASE) and only_label(lines[n - 1]):
            lines = [*lines[:n - 1], f"{lines[n - 1].rstrip(' :')} {lines[n]}", *lines[n + 1:]]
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
                add(label.field, name, take(label.field, value, name), n)
            elif len(labels) == 1 and label.start == 0:
                alone.append((label.field, name))
        if len(labels) > 1 and labels[0].start == 0 and labels[-1].end == len(words) and all(a.end == b.start for a, b in zip(labels, labels[1:])) \
                and n + 1 < len(lines) and n not in columns:
            for label, one in zip(labels, shared_out([label.field for label in labels], lines[n + 1], [" ".join(words[label.start:label.end]) for label in labels])):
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
        found = [take(field, value, name) for (field, name), value in zip(waiting, values)]
        if len(values) == len(waiting) and all(f or field == OTHER for f, (field, _) in zip(found, waiting)):
            for (field, name), one in zip(waiting, found):
                add(field, name, one, at)
        elif values:
            # Some value is empty on the sheet. The first one is used only if a single label can want it and stands right above it.
            fits = [k for k, (field, _) in enumerate(waiting) if take(field, values[0])]
            if fits == [len(waiting) - 1]:
                add(*waiting[-1], take(waiting[-1][0], values[0], waiting[-1][1]), at if len(waiting) == 1 else n - 1)
    if "organisation" not in facts.seen:
        for line in lines:
            name = SAMPLE.sub("", line.split("\t")[0])
            if ":" not in name and NAMED.search(name) and not labels_in(line)[1]:
                facts.add(take("organisation", name.strip()) if not re.search(r"[<>]|&\w+;", name) else None, False)  # Never HTML, whole or broken.
                break
    return below or bool(columns)


def shared_out(fields: List[str], line: str, names: List[str]) -> List[Optional[Dict[str, str]]]:
    """The values in a line below a line of labels, one for each label in the same order, or all None.

    Dates, numbers, units and tags show where they end. One description may stand between them.
    Two descriptions side by side cannot be told apart, so neither is taken.
    """
    nothing: List[Optional[Dict[str, str]]] = [None] * len(fields)
    parts = line.split("\t")
    if len(parts) == len(fields):
        found = [take(field, part, name) for field, part, name in zip(fields, parts, names)]
        return found if all(found) else nothing
    found, words = list(nothing), line.replace("\t", " ").split()
    open_text = ("equipment_type", "material", "organisation", EQUIPMENT, OTHER)

    def whole(k: int, text: str) -> Optional[Dict[str, str]]:
        one = take(fields[k], text)
        one = one if one and re.sub(r"\W", "", "".join(one.values())) == re.sub(r"\W", "", text) else None
        return one and take(fields[k], text, names[k])

    left, right = 0, len(fields)
    for order, step in [(range(len(fields)), 1), (range(len(fields) - 1, -1, -1), -1)]:
        for k in order:
            if fields[k] in open_text or not left <= k < right:
                break
            sizes = range(1, min(5, len(words)) + 1)
            size = next((s for s in sizes if (fields[k] != "unit" or s == 1) and whole(k, " ".join(words[:s] if step == 1 else words[-s:]))), 0)
            if not size:
                return nothing
            found[k] = whole(k, " ".join(words[:size] if step == 1 else words[-size:]))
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


def has_dates_below(heading: List[str], below: List[Cell]) -> bool:
    """Whether the row below has a date where a reading would stand. Then these are labels of the facts: "Tag", "Last survey", "This survey"."""
    return len(below) == len(heading) and not is_subheading(below) and any(
        column_of(name) in ("previous", "current") and DATE.fullmatch(cell.text) for name, cell in zip(heading, below))


def is_heading(rows: List[List[Cell]], r: int) -> bool:
    row = rows[r]
    named = [column_of(cell.text) for cell in row]
    if r + 1 < len(rows) and has_dates_below([cell.text for cell in row], rows[r + 1]):
        return False
    if columns_in([cell.text for cell in row], [[cell.text for cell in more] for more in rows[r + 1:]]):
        return True
    if sum(field_of(cell.text) in ("unit", "equipment_type", "material", "organisation", "required_thickness") for cell in row if not column_of(cell.text)) > 1:
        return False
    return len(set(named) - {None}) >= 3 and bool({"nominal", "printed_loss", "point_id"} & set(named)) and bool({"current", "previous"} & set(named))


def from_table(facts: Facts, rows: List[List[Cell]], below: bool) -> bool:
    inside = False  # Among the readings.
    for r, row in enumerate(rows):
        if is_heading(rows, r):
            inside = True
            columns = columns_in([cell.text for cell in row], [[cell.text for cell in more] for more in rows[r + 1:]]) or [column_of(cell.text) for cell in row]
            below_it = list(takewhile(lambda cells: len(cells) == len(row) and is_subheading(cells), rows[r + 1:]))
            for cells in (row, *below_it):
                for column, cell in zip(columns, cells):
                    field = {"previous": "previous_date", "current": "current_date"}.get(column)
                    if field and len(list(DATE.finditer(cell.text))) == 1:
                        facts.add({field: DATE.search(cell.text)[1]})
            continue
        full = [cell for cell in row if cell.lines]
        if not full:
            continue
        if inside:
            # A fact below the readings but in the same table: a clear label and one value, or one sentence.
            field = field_of(full[0].text)
            if len(full) == 2 and field and (field != "required_thickness" or clear_limit(full[0].text)):
                facts.add(take(field, full[1].text, full[0].text), is_sure(field, full[0].text))
            elif len(full) == 1:
                from_lines(facts, list(full[0].lines), True)
            continue
        # A row of labels has its values below. Otherwise labels and values take turns.
        named = [None if holds_both(cell) else field_of(cell.text) for cell in row]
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
            found = first and take(named[c], first.text, cell.text)
            # An empty cell where the value belongs means that the sheet gives none.
            if not found and (first is None or first.lines) and named[c] not in ("equipment_type", "material", "organisation", EQUIPMENT, OTHER):
                found = second and take(named[c], second.text, cell.text)
            facts.add(found or None, is_sure(named[c], cell.text))
    return below or inside


def holds_both(cell: Cell) -> bool:
    """Whether a cell has a label on its first line and the value below it: "Measured in" above "in" is not one longer label."""
    field = field_of(cell.lines[0]) if len(cell.lines) > 1 else None
    return bool(field) and take(field, " ".join(cell.lines[1:]), cell.lines[0]) is not None


def cell_under(rows: List[List[Cell]], r: int, c: int) -> Optional[Cell]:
    if r + 1 >= len(rows) or is_heading(rows, r + 1):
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
