import unittest
from datetime import date
from fractions import Fraction

from evals.second_formula import second_formula


class SecondFormulaTests(unittest.TestCase):
    def calculate(self, **changes):
        # Invented readings with two consecutive four-year intervals.
        inputs = dict(
            first=16, first_date="2016-01-01",
            previous=10, previous_date="2020-01-01",
            current=8, current_date="2024-01-01",
            required=5,
        )
        inputs.update(changes)
        return second_formula(**inputs)

    def test_published_worked_example_in_inches(self):
        result = second_formula(
            first=0.625, first_date="2010-01-01",
            previous=0.545, previous_date="2018-01-01",
            current=0.455, current_date="2024-01-01",
            required=0.365,
        )
        self.assertAlmostEqual(result["long_term"], 0.01214, places=5)
        self.assertAlmostEqual(result["short_term"], 0.0150, places=4)
        self.assertEqual(result["governing"], result["short_term"])
        self.assertAlmostEqual(result["remaining_years"], 6.0, places=1)

    def test_faster_long_term_rate_governs(self):
        result = self.calculate()
        self.assertEqual(result, {
            "long_term": 1.0, "short_term": 0.5,
            "governing": 1.0, "remaining_years": 3.0,
        })
        for value in result.values():
            self.assertIsInstance(value, float)

    def test_exact_elapsed_days_including_leap_day_without_rounding(self):
        result = self.calculate(
            first_date="2023-03-01", previous_date="2024-02-28",
            current_date="2024-03-01", previous=Fraction(17, 2),
        )
        self.assertAlmostEqual(result["long_term"], 8 * 365.25 / 366, places=13)
        self.assertAlmostEqual(result["short_term"], 0.5 * 365.25 / 2, places=13)
        self.assertAlmostEqual(result["remaining_years"], 12 / 365.25, places=14)

    def test_missing_compulsory_input_names_the_field(self):
        for field in ("previous", "previous_date", "current", "current_date", "required"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, rf"\b{field}\b"):
                self.calculate(**{field: None})

    def test_incomplete_first_reading_uses_short_term_only(self):
        for changes in (dict(first=None), dict(first_date=None), dict(first=None, first_date=None)):
            with self.subTest(changes=changes):
                self.assertEqual(self.calculate(**changes), {
                    "long_term": None, "short_term": 0.5,
                    "governing": 0.5, "remaining_years": 6.0,
                })

    def test_invalid_thickness(self):
        invalid = (0, -1, True, False, "8", 1j, float("nan"), float("inf"), float("-inf"))
        for field in ("first", "previous", "current", "required"):
            for value in invalid:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.calculate(**{field: value})

    def test_invalid_date_or_format(self):
        invalid = ("2021-02-29", "20230101", "2023-W01-1", "2023-1-1",
                   "2023-01-01T00:00:00", "", date(2023, 1, 1))
        for field in ("first_date", "previous_date", "current_date"):
            for value in invalid:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.calculate(**{field: value})

    def test_supplied_half_of_first_reading_is_still_validated(self):
        with self.assertRaises(ValueError):
            self.calculate(first=False, first_date=None)
        with self.assertRaises(ValueError):
            self.calculate(first=None, first_date="invalid")
        self.assertIsNone(self.calculate(first=None, first_date="2021-01-01")["long_term"])

    def test_dates_must_increase_strictly(self):
        for field, boundary in (("first_date", "2020-01-01"), ("previous_date", "2024-01-01")):
            for value in (boundary, "2025-01-01"):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.calculate(**{field: value})

    def test_growth_since_previous_reading_is_invalid(self):
        with self.assertRaises(ValueError):
            self.calculate(current=11)

    def test_first_below_current_disables_long_term(self):
        result = self.calculate(first=7)
        self.assertIsNone(result["long_term"])
        self.assertEqual(result["governing"], 0.5)
        self.assertEqual(result["remaining_years"], 6.0)

    def test_first_equal_to_current_gives_zero_long_term_rate(self):
        self.assertEqual(self.calculate(first=8)["long_term"], 0.0)

    def test_no_recent_loss_can_still_have_long_term_loss(self):
        result = self.calculate(previous=8)
        self.assertEqual(result["short_term"], 0.0)
        self.assertEqual(result["remaining_years"], 3.0)

    def test_zero_governing_rate_above_minimum_has_no_limit(self):
        for first in (8, None):
            with self.subTest(first=first):
                result = self.calculate(first=first, previous=8)
                self.assertEqual(result["governing"], 0.0)
                self.assertIsNone(result["remaining_years"])

    def test_at_or_below_minimum_takes_priority_over_zero_rate(self):
        for required in (8, 9):
            for previous in (8, 10):
                with self.subTest(required=required, previous=previous):
                    result = self.calculate(first=8, previous=previous, required=required)
                    self.assertEqual(result["remaining_years"], 0.0)
                    self.assertIsInstance(result["remaining_years"], float)
