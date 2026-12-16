"""The words of the approval note: what the model may write, and the checks on it.

The model never sees a number or any text from the scan. It writes sentences with
named gaps, such as {shortest_life}, and code fills them from the confirmed readings
and the calculation. Code then checks every number in the finished words, and checks
again after a person edits them.
"""

import json
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Tuple

from server.corrosion import corrosion
from server.ollama import OllamaError
from server.readings import tidy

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
    # Twelve figures are kept first, so that 0.1005 held as 0.10049999999999999 still rounds up.
    return str(Decimal(f"{value:.12g}").quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def rate_text(value: Optional[float], unit: str) -> Optional[str]:
    return None if value is None else rounded(value, RATE_PLACES[unit])


def life_text(value: Optional[float]) -> Optional[str]:
    return None if value is None else rounded(value, 1)


# Facts

def equipment_name(header: Dict[str, Any]) -> str:
    return f"{header['equipment_type'] or 'equipment'} {header['equipment_tag']}"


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
        "equipment": ("pump A", equipment_name(header)),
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

FAILED_NUMBERS = "The words did not pass the number check after code filled the gaps. Write shorter, plainer sentences."

# Claims the model has no grounds for.
VERDICTS = re.compile(r"\b(safe|safely|unsafe|safety|fit for|fitness|accept(?:able|ably)|within (?:the )?(?:\w+ )?limits?|complian(?:t|ce)|comply|"
                      r"complies|satisfactory|good condition|sound|no (?:concern|risk|danger)|repair|replace(?:ment)?|"
                      r"above the required|exceeds? the required|adequate|guarantee\w*|certif\w+)\b", re.IGNORECASE)
STANDARDS = re.compile(r"\b(?:ISO|IEC|BIS|PESO|DIN|AMPP)\b(?=[\s:/-]*(?:\d|RP|code|standard))|\b(?-i:EN|BS|IS)\b(?=[\s:-]*\d)|"
                       r"\b(?:API|ASME|ASTM|ANSI|NACE|OSHA|IBR)\b|\b(?:standards?|codes?|clauses?|regulations?)\b", re.IGNORECASE)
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
        text = tidy(draft[name]) or ""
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
    words = {name: " ".join(GAP.sub(lambda gap: found[gap[1]][1], tidy(draft[name]) or "").split())
             for name in SECTIONS}
    return {name: re.sub(r"(?:^|(?<=[.!?] ))[a-z]", lambda first: first.group().upper(), text) for name, text in words.items()}


def parse(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


# Checking finished words

# Each number is read together with the words around it: its unit, the point it belongs to, and
# what the words call it. A number that could mean two things is refused, with the reason.

NUMBER = re.compile(r"(?<![\w.])[-+]?(?:[0-9][0-9,]*\.?[0-9]*|\.[0-9]+)")
DATE = re.compile(r"\b(\d{4}-\d\d-\d\d)\b(?: \((?:previous|current) inspection\))?")
MEASURES = [("rate", re.compile(r"\s*-?(?P<unit>mm|in|inch(?:es)?|millimet(?:re|er)s?)\s*(?:/|per\b|a\b|each\b)\s*(?:yr|year|annum|y)\b", re.I)),
            ("thickness", re.compile(r"\s*-?(?P<unit>mm|millimet(?:re|er)s?|in(?=[\s.,;)]|$)|inch(?:es)?)(?![a-z])(?!\s*(?:/|per\b))", re.I)),
            ("years", re.compile(r"\s*-?(?:years?|yrs?)\b", re.I))]
COUNT = re.compile(r"\s+(?:(?!(?:at|for|of|in|on|and|or|to|mm|ft|cm)\b)[a-z]+\s+){0,2}(?:points?|readings?|locations?)\b(?!\s*■)", re.I)
# What the words before a number call it, and the results that may then stand there.
CALLED = [(re.compile(r"\b(?:required|minimum)\b", re.I), {"required"}), (re.compile(r"\bnominal\b", re.I), {"nominal"}),
          (re.compile(r"\bprevious\b", re.I), {"previous"}), (re.compile(r"\bcurrent\b", re.I), {"current"}),
          (re.compile(r"\b(?:loss|lost)\b", re.I), {"loss"}), (re.compile(r"\bshort[- ]term\b", re.I), {"short_term"}),
          (re.compile(r"\blong[- ]term\b", re.I), {"long_term"}), (re.compile(r"\b(?:lowest|thinnest|smallest)\b", re.I), {"lowest"}),
          (re.compile(r"\b(?:fastest|highest)\b", re.I), {"fastest"}), (re.compile(r"\bshortest\b", re.I), {"shortest"})]
FITS = {"thickness": {"required", "nominal", "previous", "current", "loss", "lowest"}, "rate": {"short_term", "long_term", "fastest"},
        "years": {"shortest"}}
# In the text being checked, a point name becomes ■, a date ◆ and any other known name □.
POINT = "■+(?: \\(□+\\))?"
POINTS = POINT + r"(?:(?:\s*,\s*(?:and\s+)?|\s+(?:and|or)\s+)(?:points?\s+)?" + POINT + ")*"
AFTER = re.compile(r"[\s,(]*(?:(?:is|was|were|are|found|measured|recorded|read|calculated)\s+)*(?:at|for|on|of)\s+(?:the\s+)?(?:points?\s+)?(" + POINTS + ")", re.I)


def known_numbers(sheet, results, start_date) -> List[Tuple[Optional[str], str, str, Decimal]]:
    """Every measure the note may hold, as (point or None for the whole sheet, kind, what it is called, value)."""
    unit = sheet["header"]["unit"]
    found = [(None, "thickness", "required", Decimal(sheet["header"]["required_thickness"]))]
    for r in results:
        point = r["point_id"]
        found += [(point, "thickness", key, Decimal(r[key])) for key in ("nominal", "previous", "current", "loss") if r[key] is not None]
        found += [(point, "rate", key, Decimal(rate_text(r[key], unit))) for key in ("short_term", "long_term") if r[key] is not None]
        if r["remaining_years"] is not None:
            found.append((point, "years", "life", Decimal(life_text(r["remaining_years"]))))
    lowest = min(Decimal(r["current"]) for r in results)
    fastest = max(Decimal(rate_text(r["governing"], unit)) for r in results)
    lives = [value for _, kind, _, value in found if kind == "years"]
    found += [(p, kind, "lowest", v) for p, kind, name, v in found if name == "current" and v == lowest]
    found += [(p, kind, "fastest", v) for p, kind, name, v in found if kind == "rate" and v == fastest]
    found += [(p, kind, "shortest", v) for p, kind, name, v in found if kind == "years" and v == min(lives)]
    return found


def hide_names(text: str, sheet) -> Tuple[str, Dict[int, str]]:
    """The text with each known name covered, at the same length, and the place of each point name."""
    header, points = sheet["header"], {}
    whole = lambda name: r"(?<![\w.-])" + re.escape(name) + r"(?![\w-]|\.\d)"
    measured = r"(?!" + "|".join(pattern.pattern.replace("?P<unit>", "?:") for _, pattern in MEASURES) + ")"

    def cover(pattern: str, mark: str = "□", point: Optional[str] = None, flags=re.I) -> None:
        nonlocal text

        def hide(found):
            start, end = found.span("name")
            if point is not None:
                points[start] = point
            return found.group()[:start - found.start()] + mark * (end - start) + found.group()[end - found.start():]
        text = re.sub(pattern, hide, text, flags=flags)

    # A location may hold anything, even "999". It counts as a name only in brackets straight after its own point.
    for row in sheet["rows"]:
        if row["point_id"] and row["location"]:
            cover(whole(row["point_id"]) + r" \((?P<name>" + re.escape(row["location"]) + r")\)")
    cover("(?P<name>" + DATE.pattern + ")", "◆")
    cover(r"(?<![\w.-])(?P<name>" + re.escape(equipment_name(header)) + r")(?![\w-]|\.\d)" + measured)
    # A point name wins over any other name. Without both a letter and a digit it counts only after the word point.
    for name in sorted({row["point_id"] for row in sheet["rows"] if row["point_id"]}, key=len, reverse=True):
        plain = re.search(r"[a-z]", name, re.I) and re.search(r"\d", name)
        cover((r"(?<![\w.-])" if plain else r"(?<=\bpoint )") + "(?P<name>" + re.escape(name) + r")(?![\w-]|\.\d)" + ("" if plain else measured),
              "■", name)
    for name in sorted(filter(None, [header[f] for f in ("equipment_tag", "equipment_type", "organisation", "material")]), key=len, reverse=True):
        if re.search(r"\d", name) and re.search(r"[a-z]", name, re.I) and not any(p.match(name, n.end()) for n in NUMBER.finditer(name) for _, p in MEASURES):
            cover(r"(?<![\w.-])(?P<name>" + re.escape(name) + r")(?![\w-]|\.\d)" + measured)
    return text, points


def number_problems(words: Dict[str, str], sheet, results, left_out, start_date) -> List[str]:
    """Every number in the finished words that does not come from a confirmed reading or the calculation."""
    known, counts = known_numbers(sheet, results, start_date), {len(results), len(left_out), len(results) + len(left_out)} - {0}
    dates = {sheet["header"]["previous_date"], sheet["header"]["current_date"], start_date}
    problems = []
    for name, title in SECTIONS.items():
        text = (tidy(words.get(name)) or "").replace("−", "-")
        if not text:
            problems.append(f"{title}: it is empty.")
            continue
        if len(text) > 2 * MAX_SECTION:
            problems.append(f"{title}: it is too long.")
        if claim := STANDARDS.search(text):
            problems.append(f"{title}: \"{claim.group()}\" refers to a standard or code. None is loaded, so none may be cited.")
        if odd := next((c for c in text if c.isnumeric() and c not in "0123456789"), None):
            problems.append(f"{title}: {odd!r} is a number that cannot be checked. Write it in plain digits.")
            continue
        if marks := re.search("[■□◆]", text):
            problems.append(f"{title}: the sign {marks.group()} cannot be used.")
            continue
        problems += [f"{title}: the date {found} is not one of the confirmed dates." for found in DATE.findall(text) if found not in dates]
        hidden, points = hide_names(text, sheet)
        start = 0
        for end in [m.start() for m in re.finditer(r"(?<=[.!?;])\s+", hidden)] + [len(hidden)]:
            here = {place - start: point for place, point in points.items() if start <= place < end}
            problems += [f"{title}: {problem}" for problem in sentence_problems(hidden[start:end], here, sheet["header"]["unit"], known, counts)]
            start = end
    return list(dict.fromkeys(problems))


def sentence_problems(text: str, points: Dict[int, str], unit: str, known, counts) -> List[str]:
    """Why the numbers in one sentence, with its names covered, cannot be traced."""
    problems, last = [], 0
    groups = [(m.start(), {point for place, point in points.items() if m.start() <= place < m.end()}) for m in re.finditer(POINTS, text)]
    for found in NUMBER.finditer(text):
        shown = found.group().rstrip(".,")
        end = found.start() + len(shown)
        value, before = Decimal(shown.replace(",", "")), re.split("◆+", text[last:found.start()])[-1]
        last = end
        kind, measure = next(((k, m) for k, pattern in MEASURES if (m := pattern.match(text, end))), (None, None))
        if kind is None:
            if not (COUNT.match(text, end) and value in counts):
                problems.append(f"{shown} cannot be traced. Give each number its unit, {unit}, {unit} per year or years, as the app does.")
            continue
        said = f"{shown} {' '.join(measure.group().split())}"
        last = measure.end()
        if kind != "years" and ("mm" if measure["unit"].lower().startswith("m") else "in") != unit:
            problems.append(f"{said} is not in the unit of the sheet, {unit}.")
            continue
        names = [n for pattern, meant in CALLED if pattern.search(before) for n in meant & FITS[kind]]
        if not names and (after := re.match(r"\s*\(?(required|nominal|previous|current|loss)\b", text[measure.end():], re.I)) and kind == "thickness":
            names = [after[1].lower()]
        if "lowest" in names:
            names = ["lowest"]  # As in "lowest current reading".
        if "fastest" in names:
            names = ["fastest"]
        if "required" in names:
            if any(v == value and n == "required" for _, _, n, v in known):
                continue
            names.remove("required")
            if not names:
                problems.append(f"{said} is not the confirmed required minimum.")
                continue
        fits = lambda p, k, n, v: k == kind and v == value and n != "required" and (not names or n in names)
        follows = AFTER.match(text, measure.end())
        earlier, later = [g for g in groups if g[0] < found.start()], [g for g in groups if g[0] > found.start()]
        if follows:
            about = {point for place, point in points.items() if follows.start(1) <= place < follows.end(1)}
        else:
            about = earlier[-1][1] if earlier else later[0][1] if later else set()
        if not about:
            problems.append(f"{said}: say in the same sentence which point this belongs to."
                            if any(fits(*one) for one in known) else f"{said} does not match a confirmed reading or a calculated result.")
        for point in sorted(about):
            if not any(p == point and fits(p, k, n, v) for p, k, n, v in known):
                what = f" as its {names[0].replace('_', '-')} value" if len(names) == 1 else ""
                problems.append(f"{said} does not match a confirmed reading or a calculated result for {point}{what}.")
    rest = NUMBER.sub(" ", text)
    if odd := re.search(r"\S*\d\S*", rest):
        problems.append(f"{odd.group()!r} has a number in it that cannot be traced.")
    for word in NUMBER_WORDS.findall(rest):
        problems.append(f"write the number \"{word}\" in digits, so that it can be checked, or remove it.")
    return problems


def write(client, model: str, found, problems: List[str], started=lambda stream: None) -> Dict[str, Any]:
    """One draft from the model, not yet checked."""
    stream = client.chat(model, [{"role": "user", "content": prompt(found, problems)}], options=OPTIONS, format=FORM)
    started(stream)
    text = "".join(part.get("text", "") for part in stream)
    if stream.stopped:
        raise OllamaError("You stopped the draft.")
    return {"text": text, "stats": stream.stats}
