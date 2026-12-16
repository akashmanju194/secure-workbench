"""The words of the approval note: what the model may write, and the checks on it.

The model never sees a number or any text from the scan. It writes sentences with
named gaps, such as {shortest_life}, and code fills them from the confirmed readings
and the calculation. Code then checks every number in the finished words, and checks
again after a person edits them.
"""

import json
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Tuple

from server.corrosion import corrosion
from server.ollama import OllamaError

SECTIONS = {"background": "Background", "findings": "Findings", "request": "Approval sought"}
MAX_SECTION = 900
RATE_PLACES = {"mm": 3, "in": 5}
BASIS = {"short_term": "short-term", "long_term": "long-term"}


# Calculation for the whole sheet

def calculate(sheet: Dict[str, Any], start_date: Optional[str], left_out: List[int]) -> List[Dict[str, Any]]:
    """One result for each point that was not left out. Raises CannotCalculate if a fact is missing."""
    header, results = sheet["header"], []
    number = lambda text: None if text is None else float(text)
    for n, row in enumerate(sheet["rows"]):
        if n in left_out:
            continue
        rates = corrosion(first=number(row["nominal"]) if start_date else None, first_date=start_date,
                          previous=number(row["previous"]), previous_date=header["previous_date"],
                          current=number(row["current"]), current_date=header["current_date"],
                          required=number(header["required_thickness"]))
        results.append({"row": n, "point_id": row["point_id"], "location": row["location"], "nominal": row["nominal"],
                        "previous": row["previous"], "current": row["current"],
                        "loss": str(Decimal(row["previous"]) - Decimal(row["current"])), **rates,
                        "basis": "long_term" if rates["long_term"] is not None and rates["long_term"] > rates["short_term"]
                        else "short_term"})
    return results


def rounded(value: float, places: int) -> str:
    return str(Decimal(repr(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def rate_text(value: Optional[float], unit: str) -> Optional[str]:
    return None if value is None else rounded(value, RATE_PLACES[unit])


def life_text(value: Optional[float]) -> Optional[str]:
    return None if value is None else rounded(value, 1)


# Facts

def gaps(sheet: Dict[str, Any], results: List[Dict[str, Any]], left_out: List[int]) -> Dict[str, Tuple[str, str]]:
    """Every gap the model may use: its name, how the words in it will look, and the words that code puts in.

    Each gap says what its number is, so the model cannot give a number the wrong meaning.
    """
    header, unit = sheet["header"], sheet["header"]["unit"]

    def at(result):
        return f"at point {result['point_id']}" + (f" ({result['location']})" if result["location"] else "")

    lowest = min(results, key=lambda r: Decimal(r["current"]))
    fastest = max(results, key=lambda r: r["governing"])
    found = {
        "equipment": ("pump A", " ".join(filter(None, [header["equipment_type"], header["equipment_tag"]]))),
        "previous_date": ("DATE (previous inspection)", f"{header['previous_date']} (previous inspection)"),
        "current_date": ("DATE (current inspection)", f"{header['current_date']} (current inspection)"),
        "points": ("N points", f"{len(results)} point" + "s" * (len(results) != 1)),
        "required_thickness": ("required minimum thickness of VALUE", f"required minimum thickness of {header['required_thickness']} {unit}"),
        "lowest_reading": ("lowest current reading of VALUE at point P", f"lowest current reading of {lowest['current']} {unit} {at(lowest)}"),
        "fastest_rate": ("fastest corrosion rate of VALUE at point P",
                         f"fastest corrosion rate of {rate_text(fastest['governing'], unit)} {unit} per year {at(fastest)}"),
    }
    limited = [r for r in results if r["remaining_years"] is not None]
    if limited:
        shortest = min(limited, key=lambda r: r["remaining_years"])
        found["shortest_life"] = ("shortest calculated remaining life of VALUE at point P",
                                  f"shortest calculated remaining life of {life_text(shortest['remaining_years'])} years {at(shortest)}")
    if left_out:
        found["left_out"] = ("point P and point Q", " and ".join(f"point {name}" if (name := sheet["rows"][n]["point_id"]) else "a point with no name"
                                                                   for n in left_out))
    return found


NEEDED = {"background": ["equipment", "previous_date", "current_date"],
          "findings": ["points", "lowest_reading", "required_thickness", "fastest_rate", "shortest_life", "left_out"],
          "request": ["equipment"]}


# Drafting

def prompt(found: Dict[str, Tuple[str, str]], problems: List[str]) -> str:
    listed = "\n".join(f"{{{name}}} = {meaning}" for name, (meaning, _) in found.items())
    needed = "\n".join(f"- {section}: " + " ".join(f"{{{g}}}" for g in NEEDED[section] if g in found) for section in SECTIONS)
    text = f"""Write three short parts of a formal note that asks for approval of a wall thickness inspection record.

You are not given the values. Write a gap name in curly brackets, and the app puts the words in. Each gap becomes words like these:
{listed}

Each part must use these gaps, each one once:
{needed}

What each part says, in one to three plain sentences:
- background: that the equipment was inspected on the current date, and that the readings are compared with those of the previous date.
- findings: how many points the calculation used; the lowest reading compared with the required minimum; {'the fastest rate and the shortest life' if 'shortest_life' in found else 'the fastest rate, and that no remaining life could be calculated because no thickness was lost'}{'; which points a person left out of the calculation' if 'left_out' in found else ''}. Put the word "the" or "a" before a gap where the sentence needs it.
- request: that approval is sought to accept the readings and the calculation for this equipment as a record, and that a qualified engineer should review the calculation method before anyone relies on it.

Rules:
- Write no digits and no numbers in words.
- The gaps already say what each value is, with its unit and its point. Do not repeat that before or after a gap.
- Do not say that anything is safe, fit, acceptable or within limits. Do not recommend repair or replacement.
- Do not name any standard, code, cost, person, company or file number.
- Add no facts of your own."""
    if problems:
        text += "\n\nYour last draft was refused for these reasons. Correct them:\n" + "\n".join(f"- {p}" for p in problems)
    return text


FORM = {"type": "object", "properties": {name: {"type": "string"} for name in SECTIONS}, "required": list(SECTIONS)}
OPTIONS = {"num_ctx": 4096, "num_predict": 700, "temperature": 0.2, "seed": 42}

# Claims the model has no grounds for.
VERDICTS = re.compile(r"\b(safe|safely|unsafe|safety|fit for|fitness|accept(?:able|ably)|within (?:the )?(?:\w+ )?limits?|complian(?:t|ce)|comply|"
                      r"complies|satisfactory|good condition|sound|no (?:concern|risk|danger)|repair|replace(?:ment)?|"
                      r"above the required|exceeds? the required|adequate|guarantee\w*|certif\w+)\b", re.IGNORECASE)
STANDARDS = re.compile(r"\b(?:API|ASME|ASTM|ANSI|ISO|IEC|BIS|NACE|AMPP|OSHA|PESO|DIN|EN|BS|IS)\b(?=[\s:-]*(?:\d|RP|code|standard))|"
                       r"\b(?:API|ASME|ASTM|ANSI|NACE|OSHA|IBR)\b|\b(?:standards?|codes?|clauses?|regulations?)\b")
NUMBER_WORDS = re.compile(
    r"\b(zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|(?:thir|four|fif|six|seven|eigh|nine)teen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|lakhs?|crores?|millions?|billions?|dozens?|"
    r"half|halves|quarters?|double|twice|triple|decades?|one(?=[\s-]+(?:and|point|year|month|week|day|mm|millimet|inch|in\b|per|percent)))\b",
    re.IGNORECASE)
GAP = re.compile(r"\{([^{}]*)\}")


def draft_problems(draft: Any, found: Dict[str, Tuple[str, str]]) -> List[str]:
    """Why a draft from the model cannot be used. Empty if it can."""
    if not isinstance(draft, dict) or any(not isinstance(draft.get(name), str) or not draft[name].strip() for name in SECTIONS):
        return ["All three parts must be there."]
    problems = []
    for name, title in SECTIONS.items():
        text = unicodedata.normalize("NFKC", draft[name])
        used = GAP.findall(text)
        words = GAP.sub(" ", text)
        if unknown := sorted(set(used) - set(found)):
            problems.append(f"{title}: there is no gap called {', '.join(unknown)}.")
        if missing := [g for g in NEEDED[name] if g in found and g not in used]:
            problems.append(f"{title}: these gaps are missing: {', '.join(missing)}.")
        if repeated := sorted({g for g in used if used.count(g) > 1}):
            problems.append(f"{title}: use these gaps only once: {', '.join(repeated)}.")
        if any(c.isnumeric() for c in words) or NUMBER_WORDS.search(words):
            problems.append(f"{title}: it has a number in it. Numbers may only come from gaps.")
        if claim := VERDICTS.search(words) or STANDARDS.search(words):
            problems.append(f"{title}: remove \"{claim.group()}\". Nothing supports that claim.")
        if re.search(r"[{}<>|#*_`]", words):
            problems.append(f"{title}: use plain sentences only.")
        if len(text) > MAX_SECTION:
            problems.append(f"{title}: it is too long.")
    return problems


def fill(draft: Dict[str, str], found: Dict[str, Tuple[str, str]]) -> Dict[str, str]:
    words = {name: " ".join(GAP.sub(lambda gap: found[gap[1]][1], unicodedata.normalize("NFKC", draft[name])).split())
             for name in SECTIONS}
    return {name: re.sub(r"(?:^|(?<=[.!?] ))[a-z]", lambda first: first.group().upper(), text) for name, text in words.items()}


def parse(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


# Checking finished words

NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d[\d,]*\.?\d*|\.\d+)")
DATE = re.compile(r"\b\d{4}-\d\d-\d\d\b")
KINDS = [("rate", re.compile(r"\s*-?(?:mm|in|inch(?:es)?|millimet\w+)\s*(?:/|per|a|each)\s*(?:yr|year|annum|y)\b", re.I)),
         ("thickness", re.compile(r"\s*-?(?:mm|millimet\w+|in(?=[\s.,;)]|$)|inch(?:es)?)(?![a-z])", re.I)),
         ("years", re.compile(r"\s*-?(?:years?|yrs?)\b", re.I)),
         ("count", re.compile(r"\s*(?:[a-z]+\s+){0,2}(?:points?|readings?|locations?)\b", re.I)),
         ("other", re.compile(r"\s*(?:%|percent|per cent|months?|weeks?|days?|cm|mils?|bar|MPa|psi|°)", re.I))]


def allowed_numbers(sheet, results, left_out, start_date) -> List[Tuple[Optional[str], str, Decimal]]:
    """Every number the note may hold, as (point or None for the whole sheet, kind, value)."""
    unit, found = sheet["header"]["unit"], []
    found.append((None, "thickness", Decimal(sheet["header"]["required_thickness"])))
    found += [(None, "count", Decimal(n)) for n in {len(results), len(left_out), len(results) + len(left_out)} if n]
    for r in results:
        found += [(r["point_id"], "thickness", Decimal(r[key])) for key in ("nominal", "previous", "current", "loss") if r[key] is not None]
        found += [(r["point_id"], "rate", Decimal(rate_text(r[key], unit))) for key in ("short_term", "long_term", "governing")
                  if r[key] is not None]
        if r["remaining_years"] is not None:
            found.append((r["point_id"], "years", Decimal(life_text(r["remaining_years"]))))
    return found


def names_in(sheet) -> List[str]:
    """Names from the sheet that may hold digits, such as V-301 or Nozzle N2. Longest first."""
    header = sheet["header"]
    names = [header[f] for f in ("equipment_tag", "equipment_type", "organisation", "material")]
    names += [row["location"] for row in sheet["rows"]]
    return sorted({n for n in names if n and any(c.isdigit() for c in n)}, key=len, reverse=True)


def number_problems(words: Dict[str, str], sheet, results, left_out, start_date) -> List[str]:
    """Every number in the finished words that does not come from a confirmed reading or the calculation."""
    allowed = allowed_numbers(sheet, results, left_out, start_date)
    dates = {sheet["header"]["previous_date"], sheet["header"]["current_date"], start_date}
    points = sorted({row["point_id"] for row in sheet["rows"] if row["point_id"]}, key=len, reverse=True)
    whole = lambda name: re.compile(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-]|\.\d)", re.IGNORECASE)
    problems = []
    for name, title in SECTIONS.items():
        text = unicodedata.normalize("NFKC", words.get(name) or "").replace("−", "-").replace("⁄", "/")
        if not text.strip():
            problems.append(f"{title}: it is empty.")
            continue
        if len(text) > 2 * MAX_SECTION:
            problems.append(f"{title}: it is too long.")
        if claim := STANDARDS.search(text):
            problems.append(f"{title}: \"{claim.group()}\" refers to a standard or code. None is loaded, so none may be cited.")
        for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text):
            for found in DATE.findall(sentence):
                if found not in dates:
                    problems.append(f"{title}: the date {found} is not one of the confirmed dates.")
            rest = DATE.sub(" ", sentence)
            # A bare number as a name, such as point 12, is a name only after the word point.
            here = set()
            for point in points:
                pattern = whole(point) if not re.fullmatch(r"[\d.]+", point) else re.compile(r"(?<=\bpoint )" + re.escape(point) + r"(?![\w.]*\d)", re.I)
                if pattern.search(rest):
                    here.add(point)
                    rest = pattern.sub(" □ ", rest)
            for known in names_in(sheet):
                rest = whole(known).sub(" □ ", rest)
            for found in NUMBER.finditer(rest):
                shown = found.group().rstrip(".,")
                value = Decimal(shown.replace(",", ""))
                after = rest[found.start() + len(shown):]
                kind = next((k for k, pattern in KINDS if pattern.match(after)), None)
                unit = "mm" if re.match(r"\s*-?(?:mm|millimet)", after, re.I) else "in"
                wrong_unit = kind in ("rate", "thickness") and unit != sheet["header"]["unit"]
                if wrong_unit or not any(value == v and kind in (None, k) and (not here or p is None or p in here) for p, k, v in allowed):
                    said = " " + after.split()[0].strip(".,;)") if kind and after.split() else ""
                    problems.append(f"{title}: {shown}{said} does not match a confirmed reading or a calculated result"
                                    + (f" for {', '.join(sorted(here))}" if here else "") + ".")
            rest = NUMBER.sub(" ", rest)
            if odd := re.search(r"\S*\d\S*", rest):
                problems.append(f"{title}: {odd.group()!r} has a number in it that cannot be traced.")
            for word in NUMBER_WORDS.findall(rest):
                problems.append(f"{title}: write the number \"{word}\" in digits, so that it can be checked, or remove it.")
    return list(dict.fromkeys(problems))


def write(client, model: str, found, problems: List[str], started=lambda stream: None) -> Dict[str, Any]:
    """One draft from the model, not yet checked."""
    stream = client.chat(model, [{"role": "user", "content": prompt(found, problems)}], options=OPTIONS, format=FORM)
    started(stream)
    text = "".join(part.get("text", "") for part in stream)
    if stream.stopped:
        raise OllamaError("You stopped the draft.")
    return {"text": text, "stats": stream.stats}
