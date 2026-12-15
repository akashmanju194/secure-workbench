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


def check_thickness_unit(name: str, value: Any, unit: str) -> None:
    """Stops if a fact about thickness is not a plain number in the job's unit.

    Other facts are left alone: a pipe size in inches is normal on a metric job.
    """
    label = name.replace("_", " ").lower().strip()
    value = text(value)
    problem = ValueError(f"{name}: {value!r} must be in the job's unit, {unit}")
    if re.fullmatch(r"((length|thickness) )?units?", label):
        if value != unit:
            raise problem
        return
    if not re.search(r"thk|thick|corrosion|\bt ?min\b", label):
        return
    # A unit in the name. "in" is also a word, so it counts only in brackets, at the end, or before "per year".
    if re.search(r"\b(cm|mils?|thou|um|\u00b5m)\b", label):
        raise problem
    named = {"mm": r"\bmm\b|millimet", "in": r"[(\[]in\b|\binch|\bin$|\bin ?(/|per)? ?y"}
    if any(re.search(pattern, label) for other, pattern in named.items() if other != unit):
        raise problem
    # A value with a number in it must be that number, at zero or above, and at most the job's unit.
    if any(c.isnumeric() for c in value) and not re.fullmatch(
            rf"\d*\.?\d+\s*(({UNIT_WORDS[unit]})(\s*(/|per)\s*(yr|year|y))?)?", value.lower()):
        raise problem


def columns(rows: List[Dict[str, Any]]) -> List[str]:
    """Every column used by any row, in the order first seen."""
    return list(dict.fromkeys(key for row in rows for key in row))
