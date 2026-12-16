"""Corrosion rates and remaining life at a single inspection point."""

from datetime import date
from math import isfinite
from numbers import Real


def _reading_date(name, value):
    message = f"{name} must be a valid YYYY-MM-DD date"
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError(message) from error
    if parsed.isoformat() != value:
        raise ValueError(message)
    return parsed


def second_formula(*, first, first_date, previous, previous_date, current, current_date, required):
    """Return annual thickness loss rates and years until minimum thickness."""
    for name, value in (
        ("previous", previous),
        ("current", current),
        ("required", required),
        ("first", first),
    ):
        if name == "first" and value is None:
            continue
        if (
            isinstance(value, bool)
            or not isinstance(value, Real)
            or not isfinite(value)
            or value <= 0
        ):
            raise ValueError(f"{name} must be a finite positive real number")

    previous_date = _reading_date("previous_date", previous_date)
    current_date = _reading_date("current_date", current_date)
    if first_date is not None:
        first_date = _reading_date("first_date", first_date)
    if previous_date >= current_date:
        raise ValueError("previous_date must precede current_date")
    if current > previous:
        raise ValueError("current thickness cannot exceed previous thickness")

    def annual_loss(reading, start):
        years = (current_date - start).days / 365.25
        return (reading - current) / years

    short_term = annual_loss(previous, previous_date)
    long_term = None
    if first is not None and first_date is not None:
        if first_date >= previous_date:
            raise ValueError("first_date must precede previous_date")
        if first >= current:
            long_term = annual_loss(first, first_date)

    governing = short_term if long_term is None else max(short_term, long_term)
    if current <= required:
        remaining_years = 0.0
    elif governing == 0:
        remaining_years = None
    else:
        remaining_years = (current - required) / governing

    return {
        "long_term": long_term,
        "short_term": short_term,
        "governing": governing,
        "remaining_years": remaining_years,
    }
