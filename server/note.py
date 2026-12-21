"""The words of the approval note: what the model may write, and the checks on it.

The model never sees a number or any text from the scan. It writes sentences with
named gaps, such as {shortest_life}, and code fills each with a whole phrase from the
confirmed readings and the calculation: "remaining life of 19.5 years at point P4".

A number may stand in the finished words only inside such a phrase, so it always comes
with its kind, its unit and its point. The same check runs after a person edits. It does
not prove that the words around a phrase are right.
"""

import json
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Tuple

from server.corrosion import corrosion
from server.ollama import OllamaError
from server.readings import measurement, tidy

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
    """The equipment for use in a sentence. Text from the scan that could pass for a claim or a number is left out."""
    kind, tag = header["equipment_type"] or "", header["equipment_tag"] or ""
    if not re.fullmatch(r"[A-Za-z]+(?:[ &/-]{1,3}[A-Za-z]+){0,3}", kind) or any(p.search(kind) for p in (VERDICTS, STANDARDS, NUMBER_WORDS)):
        kind = "equipment"
    plain = re.fullmatch(r"(?=.*[A-Za-z])(?=.*[0-9])[A-Za-z0-9][A-Za-z0-9./_-]{0,19}", tag) and measurement(tag)[0] is None
    return f"{kind} {tag if plain else 'on this sheet'}"


def at_points(results: List[Dict[str, Any]]) -> str:
    """Where a value was found. Points with the same value are all named, up to three."""
    return "at " + (" and ".join(f"point {r['point_id']}" for r in results) if len(results) <= 3 else f"{len(results)} points")


def gaps(sheet: Dict[str, Any], results: List[Dict[str, Any]], left_out: List[int]) -> Dict[str, Tuple[str, str]]:
    """Every gap the model may use: its name, how the words in it will look, and the words that code puts in.

    Each phrase says what its number is, and code makes the comparison with the required minimum.
    """
    header, unit = sheet["header"], sheet["header"]["unit"]
    # Two points with the same loss may differ in the last digit a computer keeps. That is still a tie.
    best = lambda pick, value, among: [r for r in among if math.isclose(value(r), pick(map(value, among)), rel_tol=1e-9, abs_tol=1e-12)]
    lowest = best(min, lambda r: Decimal(r["current"]), results)
    fastest = best(max, lambda r: r["governing"], results)
    reading, required = Decimal(lowest[0]["current"]), Decimal(header["required_thickness"])
    side = "above" if reading > required else "below" if reading < required else "equal to"
    found = {
        "equipment": ("pump A", equipment_name(header)),
        "previous_date": ("DATE (previous inspection)", f"{header['previous_date']} (previous inspection)"),
        "current_date": ("DATE (current inspection)", f"{header['current_date']} (current inspection)"),
        "points": ("N points in this calculation", f"{len(results)} point{'s' * (len(results) != 1)} in this calculation"),
        "lowest_reading": ("lowest current reading of VALUE at point P (COMPARED WITH the required minimum thickness of VALUE)",
                           f"lowest current reading of {lowest[0]['current']} {unit} {at_points(lowest)} "
                           f"({side} the required minimum thickness of {header['required_thickness']} {unit})"),
        "fastest_rate": ("fastest corrosion rate of VALUE at point P",
                         f"fastest corrosion rate of {rate_text(fastest[0]['governing'], unit)} {unit} per year {at_points(fastest)}"),
    }
    limited = [r for r in results if r["remaining_years"] is not None]
    if limited:
        shortest = best(min, lambda r: r["remaining_years"], limited)
        found["shortest_life"] = ("shortest calculated remaining life of VALUE at point P",
                                  f"shortest calculated remaining life of {life_text(shortest[0]['remaining_years'])} years {at_points(shortest)}")
    else:
        found["no_life"] = (words := "no remaining life, because no thickness was lost at any point used", words)
    if left_out:
        names = " and ".join(f"point {name}" if (name := sheet["rows"][n]["point_id"]) else "a point with no name" for n in left_out)
        found["left_out"] = ("points left out of the calculation (point P and point Q)", f"point{'s' * (len(left_out) != 1)} left out of the calculation ({names})")
    return found


def phrases(sheet, results, left_out, start_date) -> List[str]:
    """Every phrase in which a number may stand in the note."""
    unit = sheet["header"]["unit"]
    found = [words for _, words in gaps(sheet, results, left_out).values() if any(map(str.isnumeric, words))]
    found.append(f"required minimum thickness of {sheet['header']['required_thickness']} {unit}")
    if start_date:
        found.append(f"{start_date} (start of the nominal thickness)")
    for r in results:
        at = at_points([r])
        found += [f"{name} of {r[key]} {unit} {at}" for key, name in [("nominal", "nominal thickness"), ("previous", "previous reading"),
                                                                      ("current", "current reading"), ("loss", "loss")] if r[key] is not None]
        found += [f"{BASIS[key]} corrosion rate of {rate_text(r[key], unit)} {unit} per year {at}" for key in BASIS if r[key] is not None]
        if r["remaining_years"] is not None:
            found.append(f"remaining life of {life_text(r['remaining_years'])} years {at}")
    return list(dict.fromkeys(found))


NEEDED = {"background": ["equipment", "previous_date", "current_date"],
          "findings": ["points", "lowest_reading", "fastest_rate", "shortest_life", "no_life", "left_out"],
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

What each part says, in short plain sentences:
- background: that the equipment was inspected on the current date, and that the readings are compared with those of the previous date.
- findings: a sentence of its own for each gap, such as: "This note covers {{points}}. The record shows the {{lowest_reading}}. The calculation gives the {{fastest_rate}}. It also gives {'the {shortest_life}' if 'shortest_life' in found else '{no_life}'}.{' The record also lists the {left_out}.' if 'left_out' in found else ''}"
- request: that approval is sought to accept the readings and the calculation for this equipment as a record, and that a qualified engineer should review the calculation method before anyone relies on it.

Rules:
- Write no digits and no numbers in words.
- The gaps already say what each value is, with its unit, its point and any comparison. Do not repeat that before or after a gap, and make no comparison of your own.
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
# Comparisons and exclusions are for code to make. In the request the model may still say "not".
COMPARISONS = re.compile(r"\b(above|below|under|beneath|less|more|greater|higher|lower|exceed\w*|only|except\w*|exclud\w*|omit\w*|ignor\w*|"
                         r"left out|leav\w+ out|equal\w*)\b", re.IGNORECASE)
# That somebody confirmed or approved something is for the job record to say. "May be approved" and "has not yet been reviewed" claim nothing.
DONE = re.compile(r"\b(?:confirms|approves|verifies|certifies|signs|endorses|accepts|validates|authori[sz]es|(?:we|i) (?:confirm|approve|verify|certify|accept)|confirmed|approved|verified|signed|accepted|authori[sz]ed|validated|certified|endorsed|reviewed|checked|agreed|"
                  r"approval (?:has|had|was|is) (?:already )?(?:been )?(?:given|granted|obtained|received))\b", re.IGNORECASE)
OPEN = re.compile(r"\b(?:be|not(?: yet)?(?: been)?)\s+(?:\w+ly\s+)?(?:\w+ed\s*(?:,|and|or)\s+(?:\w+ly\s+)?)*$|\b(?:until|before|once|whether|if)\b[^.;,]*$", re.IGNORECASE)


# "the engineer who approved the note" says it was done, even after "If in doubt".
DONE_BY = re.compile(r"\b(?:who|whom|which|that)\s+(?:(?:has|have|had)\s+)?(?:already\s+)?(?:\w+ly\s+)?$", re.IGNORECASE)


def claims(text: str) -> List[str]:
    """Every place where the words say that somebody has confirmed or approved something."""
    return [done.group() for done in DONE.finditer(text) if DONE_BY.search(text[:done.start()]) or not OPEN.search(text[:done.start()])]


DENIALS = re.compile(r"\b(not|no|never|none|without|unless|cannot|neither|nor)\b|n['\u2019]t\b", re.IGNORECASE)
STANDARDS = re.compile(r"\b(?:ISO|IEC|BIS|PESO|DIN|AMPP)\b(?=[\s:/-]*(?:\d|RP|code|standard))|\b(?-i:EN|BS|IS)\b(?=[\s:-]*\d)|"
                       r"\b(?:API|ASME|ASTM|ANSI|NACE|OSHA|IBR)\b|\b(?:standards?|codes?|clauses?|regulations?)\b", re.IGNORECASE)
NUMBER_WORDS = re.compile(
    r"\b(zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|(?:thir|four|fif|six|seven|eigh|nine)teen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|lakhs?|crores?|millions?|billions?|dozens?|"
    r"half|halves|quarters?|double|twice|triple|decades?|one(?=[\s-]+(?:and|point|year|month|week|day|mm|millimet|inch|in\b|per|percent)))\b",
    re.IGNORECASE)
# "The {lowest_reading} is the {fastest_rate}" has no number wrong and is still nonsense.
LINKED = re.compile(r"\b(is|are|was|were|equals?|means?|at|of|with|as)\s+(?:(?:the|a|an|its)\s+)?\{(lowest_reading|fastest_rate|shortest_life)\}", re.I)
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
        if made := COMPARISONS.search(words) or (name != "request" and DENIALS.search(words)):
            problems.append(f"{title}: remove \"{made.group()}\". The gaps make every comparison.")
        if said := claims(words):
            problems.append(f"{title}: remove \"{said[0]}\". The app records who confirmed or approved what.")
        if linked := LINKED.search(text):
            problems.append(f"{title}: do not write \"{linked[1]}\" before {{{linked[2]}}}. Give that gap a sentence of its own.")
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

MARK = "\u25a0"  # Stands where a phrase was, so that the words around it can be checked.
# These words say which number it is, so straight before a phrase that does not have them they change its meaning.
CLAIMED = re.compile(r"\b(lowest|highest|smallest|largest|greatest|thinnest|thickest|fastest|slowest|shortest|longest|least|most|minimum|maximum|"
                     r"required|nominal|previous|current|short-term|long-term|total|average|not|no|never)\s+(?:(?:calculated|corrosion|measured)\s+)*" + MARK, re.IGNORECASE)


def cover(text: str, sheet, allowed: List[str]) -> str:
    """The words with every phrase and every known name taken out."""
    names = {equipment_name(sheet["header"])}
    for row in sheet["rows"]:
        if name := row["point_id"]:
            names.add(f"point {name}")
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9._/-]*[0-9][A-Za-z0-9._/-]*", name):
                names.add(name)  # P4 is plainly a name. A bare 4 is not.
    for group, mark in [(allowed, f" {MARK} "), (names, " , ")]:
        longest = sorted(group, key=len, reverse=True)
        text = re.sub(r"(?<![\w.+-])(?:" + "|".join(map(re.escape, longest)) + r")(?![\w-]|\.\d)", mark, text, flags=re.I)
    return text


def number_problems(words: Dict[str, str], sheet, results, left_out, start_date) -> List[str]:
    """Every number in the finished words that does not stand in one of the app's own phrases."""
    allowed, problems = phrases(sheet, results, left_out, start_date), []
    for name, title in SECTIONS.items():
        text = (tidy(words.get(name)) or "").replace("\u2212", "-")
        if not text or MARK in text:
            problems.append(f"{title}: it is empty." if not text else f"{title}: the sign {MARK} cannot be used.")
            continue
        if len(text) > 2 * MAX_SECTION:
            problems.append(f"{title}: it is too long.")
        rest = cover(text, sheet, allowed)
        if claim := STANDARDS.search(rest):
            problems.append(f"{title}: \"{claim.group()}\" refers to a standard or code. None is loaded, so none may be cited.")
        for odd in [word.strip(".,;:()") for word in rest.split() if any(map(str.isnumeric, word))]:
            near = [p for p in allowed if odd in re.split(r"[\s()]+", p)][:3]
            problems.append(f"{title}: {odd} cannot be traced here. A number may stand only in one of the app's own phrases" + (
                ", such as " + " or ".join(f'"{p}"' for p in near) + "." if near else ", and none of them has this number."))
        problems += [f"{title}: \"{word}\" is a number in words. Use one of the app's own phrases, or remove it." for word in NUMBER_WORDS.findall(rest)]
        problems += [f"{title}: \"{word}\" stands before a phrase of the app that does not say so. Remove it." for word in CLAIMED.findall(rest)]
    return list(dict.fromkeys(problems))


def write(client, model: str, found, problems: List[str], started=lambda stream: None) -> Dict[str, Any]:
    """One draft from the model, not yet checked."""
    stream = client.chat(model, [{"role": "user", "content": prompt(found, problems)}], options=OPTIONS, format=FORM)
    started(stream)
    text = "".join(part.get("text", "") for part in stream)
    if stream.stopped:
        raise OllamaError("You stopped the draft.")
    return {"text": text, "stats": stream.stats}
