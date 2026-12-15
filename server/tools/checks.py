"""Checks shared by the Office file generators."""

import math
from typing import Any, Dict, List

TO_BE_FILLED = "To be filled"
LENGTH_UNITS = ("mm", "in")
METHOD_LABEL = "Calculation method not yet reviewed by a qualified engineer"


def is_missing(value: Any) -> bool:
    """None, NaN and blank text are missing. Zero is a real value."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return True
    return isinstance(value, str) and not value.strip()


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
    return float(value)


def length_unit(value: Any, name: str) -> str:
    """Returns "mm" or "in" exactly as supplied, or stops."""
    if is_missing(value):
        raise ValueError(f"{name} is missing")
    if value not in LENGTH_UNITS:
        raise ValueError(f"{name} must be mm or in, got {value!r}")
    return value


def columns(rows: List[Dict[str, Any]]) -> List[str]:
    """Every column used by any row, in the order first seen."""
    return list(dict.fromkeys(key for row in rows for key in row))
