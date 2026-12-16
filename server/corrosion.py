"""Corrosion rates and remaining life, from readings a person has confirmed.

The method follows one published worked example. It has not been reviewed by a
qualified engineer, and every file made from it says so. The same calculation is
written a second time in evals/second_formula.py, and the tests compare the two.
"""

import math
from datetime import date
from typing import Any, Dict, Optional

DAYS_IN_YEAR = 365.25


class CannotCalculate(ValueError):
    """A fact is missing or impossible. The message is fit to show to a person."""


def thickness(value: Any, name: str) -> float:
    if value is None:
        raise CannotCalculate(f"The {name} is missing.")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise CannotCalculate(f"The {name} must be a number above zero, got {value!r}.")
    return float(value)


def day(value: Any, name: str) -> date:
    if value is None:
        raise CannotCalculate(f"The {name} is missing.")
    try:
        if len(value) != 10:
            raise ValueError
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise CannotCalculate(f"The {name} must be a real date written as YYYY-MM-DD, got {value!r}.") from None


def years_between(start: date, end: date) -> float:
    return (end - start).days / DAYS_IN_YEAR


def corrosion(*, first: Optional[float] = None, first_date: Optional[str] = None, previous: float,
              previous_date: str, current: float, current_date: str, required: float) -> Dict[str, Optional[float]]:
    """Rates in thickness a year and remaining life in years, not rounded.

    long_term is None when the first reading or its date is not known, or when the
    first reading is below the current one. remaining_years is None when nothing was
    lost, because no limit can then be worked out. Anything else missing stops it.
    """
    previous = thickness(previous, "previous reading")
    current = thickness(current, "current reading")
    required = thickness(required, "required thickness")
    earlier, latest = day(previous_date, "previous date"), day(current_date, "current date")
    if earlier >= latest:
        raise CannotCalculate("The previous date must be before the current date.")
    if current > previous:
        raise CannotCalculate("The current reading is above the previous one. Metal does not grow back.")
    first = None if first is None else thickness(first, "first reading")
    start = None if first_date is None else day(first_date, "first date")

    short_term = (previous - current) / years_between(earlier, latest)
    long_term = None
    if first is not None and start is not None:
        if start >= earlier:
            raise CannotCalculate("The first date must be before the previous date.")
        if first >= current:
            long_term = (first - current) / years_between(start, latest)

    governing = short_term if long_term is None else max(short_term, long_term)
    if current <= required:
        remaining = 0.0
    elif governing == 0:
        remaining = None
    else:
        remaining = (current - required) / governing
    return {"long_term": long_term, "short_term": short_term, "governing": governing, "remaining_years": remaining}
