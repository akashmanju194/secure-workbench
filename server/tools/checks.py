"""Checks shared by the Office file generators."""

import math
import re
import unicodedata
from typing import Any, Dict, List

TO_BE_FILLED = "To be filled"
BLANKS = "\u2800\u3164\u115f\u1160\uffa0"  # Characters that count as letters or symbols but show nothing.
LENGTH_UNITS = ("mm", "in")
METHOD_LABEL = "Calculation method not yet reviewed by a qualified engineer"


def is_missing(value: Any) -> bool:
    """None, NaN and text with nothing to see in it are missing. Zero is a real value."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return True
    # Letters, numbers, punctuation and symbols can be seen. Spaces, marks and control characters cannot.
    return isinstance(value, str) and not any(unicodedata.category(c)[0] in "LNPS" and c not in BLANKS for c in value)


def text(value: Any) -> str:
    """Returns the value as text, or "To be filled" when it is missing."""
    if is_missing(value):
        return TO_BE_FILLED
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError(f"Expected text or a number, got {type(value).__name__}: {value!r}")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"Expected a finite number, got {value!r}")
    return str(value).strip()


def positive_number(value: Any, name: str) -> float:
    """Returns a measurement, or stops. It never guesses, converts or defaults."""
    if is_missing(value):
        raise ValueError(f"{name} is missing")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number, got {value!r}")
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be above zero, got {value!r}")
    if not 1e-9 <= value < 1e15:
        raise ValueError(f"{name} is too small or too large for a spreadsheet to hold exactly, got {value!r}")
    return float(value)


def length_unit(value: Any, name: str) -> str:
    """Returns "mm" or "in" exactly as supplied, or stops."""
    if is_missing(value):
        raise ValueError(f"{name} is missing")
    if value not in LENGTH_UNITS:
        raise ValueError(f"{name} must be mm or in, got {value!r}")
    return value


UNIT_WORDS = {"mm": r"mm|millimet(?:re|er)s?", "in": r"in|inch|inches|\"|\u2033"}


# Units that are never right for a thickness, and the two that are. "m" and "in" can also be a letter and a word,
# so they count only in brackets, at the end, or (for "in") before "per year".
OTHER_UNITS = (r"(?<![a-z])(cm|mils?|thou|mpy|um|\u03bcm|microns?|ft|foot|feet|nm)(?![a-z])"
               r"|centimet|micromet|[(\[] ?m ?[)\]/]|(?<![a-z])m ?/|(?<![a-z])m$|(?<![a-z])met(re|er)s?(?![a-z])")
NAMED_UNITS = {"mm": r"(?<![a-z])mm(?![a-z])|millimet",
               "in": r"\"|[(\[] ?in(?![a-z])|(?<![a-z])inch|(?<![a-z])in\.?$|(?<![a-z])in ?(/|per)? ?y"}
PER_YEAR = r"(/|(?<![a-z])per|(?<![a-z])(mm|in)) ?(yr|year|y)(?![a-z])"


def check_thickness_unit(name: str, value: Any, unit: str) -> None:
    """Stops if a fact about thickness is not a plain number in the job's unit.

    Other facts are left alone: a pipe size in inches is normal on a metric job.
    """
    label = unicodedata.normalize("NFKC", name.replace("\u2033", '"').replace("\u201d", '"'))
    label = re.sub(r"[\s_-]+", " ", label).lower().strip()
    value = text(value)
    problem = ValueError(f"{name}: {value!r} must be in the job's unit, {unit}")
    about_thickness = re.search(r"thk|thick|corrosion|\bt[ .]?min\b", label)
    if re.fullmatch(r"(length )?units?", label) or (about_thickness and re.search(r"\bunits?$", label)):
        if value != unit:
            raise problem
        return
    if not about_thickness:
        return
    if re.search(OTHER_UNITS, label) or any(re.search(p, label) for other, p in NAMED_UNITS.items() if other != unit):
        raise problem
    # A thickness is a length and a corrosion rate is a length per year. One is never accepted as the other.
    yearly = bool(re.search(PER_YEAR, label))
    rate = bool(re.search(r"\brate\b", label)) or (yearly and "corrosion" in label)
    if rate != yearly and (yearly or re.search(NAMED_UNITS[unit], label)):
        raise problem
    # A value with a number in it must be that number, at zero or above, and at most the job's unit.
    ending = r"\s*(/|per)\s*(yr|year|y)" if rate else ""
    if any(c.isnumeric() for c in value) and not re.fullmatch(
            rf"\d*\.?\d+\s*(({UNIT_WORDS[unit]}){ending})?", value.lower()):
        raise problem


def columns(rows: List[Dict[str, Any]]) -> List[str]:
    """Every column used by any row, in the order first seen."""
    return list(dict.fromkeys(key for row in rows for key in row))
