"""The calculation gives a published example's answers, and two separately written versions agree."""

import random
import unittest
from datetime import date, timedelta

from evals.second_formula import second_formula
from server.corrosion import CannotCalculate, corrosion

EXAMPLE = {"first": 0.625, "first_date": "2010-01-01", "previous": 0.545, "previous_date": "2018-01-01",
           "current": 0.455, "current_date": "2024-01-01", "required": 0.365}


def random_inputs(rng):
    """One invented job. About half the jobs are ordinary; the rest have something odd about them."""
    places = rng.choice([1, 2, 3])
    previous = round(rng.uniform(0.2, 40), places) or 0.1
    start = date(1990, 1, 1) + timedelta(days=rng.randint(0, 9000))
    middle = start + timedelta(days=rng.randint(1, 5000))
    end = middle + timedelta(days=rng.randint(1, 5000))
    job = {"first": round(previous + rng.uniform(0, 3), places), "first_date": start.isoformat(), "previous": previous,
           "previous_date": middle.isoformat(), "current": round(previous * rng.uniform(0.3, 1), places) or 0.1,
           "current_date": end.isoformat(), "required": round(previous * rng.uniform(0.2, 0.9), places) or 0.1}
    odd = rng.randint(0, 19)
    if odd == 0:
        job["first"] = None
    elif odd == 1:
        job["first_date"] = None
    elif odd == 2:
        job["current"] = previous
    elif odd == 3:
        job["current"] = job["first"] = previous
    elif odd == 4:
        job["current"] = round(previous + 0.5, places)
    elif odd == 5:
        job["first"] = round(job["current"] / 2, places) or 0.1
    elif odd == 6:
        job["previous_date"], job["current_date"] = job["current_date"], job["previous_date"]
    elif odd == 7:
        job["first_date"] = job["previous_date"]
    elif odd == 8:
        job["required"] = job["current"]
    elif odd == 9:
        job[rng.choice(["previous", "current", "required", "previous_date", "current_date"])] = None
    return job


def outcome(formula, job):
    try:
        return formula(**job)
    except ValueError:
        return "refused"


class CorrosionTests(unittest.TestCase):
    def test_published_example(self):
        result = corrosion(**EXAMPLE)
        self.assertEqual("0.01214", f"{result['long_term']:.5f}")
        self.assertEqual("0.0150", f"{result['short_term']:.4f}")
        self.assertEqual(result["short_term"], result["governing"])
        self.assertEqual("6.0", f"{result['remaining_years']:.1f}")

    def test_two_versions_agree_on_1000_random_inputs(self):
        rng = random.Random(20261216)
        refused = compared = 0
        for number in range(1000):
            job = random_inputs(rng)
            ours, theirs = outcome(corrosion, job), outcome(second_formula, job)
            with self.subTest(number=number, job=job):
                if "refused" in (ours, theirs):
                    self.assertEqual(ours, theirs)
                    refused += 1
                    continue
                compared += 1
                self.assertEqual(set(ours), set(theirs))
                for name, value in ours.items():
                    if value is None or theirs[name] is None:
                        self.assertEqual(value, theirs[name], name)
                    else:
                        self.assertAlmostEqual(value, theirs[name], delta=1e-9 * max(1, abs(value)), msg=name)
        # The comparison means nothing if most jobs were refused, or if none was.
        self.assertGreater(compared, 700)
        self.assertGreater(refused, 50)

    def test_stops_when_a_fact_is_missing(self):
        for name in ["previous", "current", "required", "previous_date", "current_date"]:
            with self.subTest(name), self.assertRaisesRegex(CannotCalculate, "missing"):
                corrosion(**{**EXAMPLE, name: None})

    def test_stops_on_impossible_facts(self):
        for change in [{"current": 0.6}, {"current": 0}, {"previous": -1}, {"required": float("nan")}, {"current": "0.455"},
                       {"current": True}, {"previous_date": "2024-01-01"}, {"current_date": "2017-01-01"},
                       {"current_date": "2024-02-30"}, {"current_date": "20240101"}, {"first_date": "2018-01-01"}]:
            with self.subTest(change), self.assertRaises(CannotCalculate):
                corrosion(**{**EXAMPLE, **change})

    def test_long_term_rate_needs_a_first_reading_and_its_date(self):
        for change in [{"first": None}, {"first_date": None}, {"first": 0.4}]:
            with self.subTest(change):
                result = corrosion(**{**EXAMPLE, **change})
                self.assertIsNone(result["long_term"])
                self.assertEqual(result["short_term"], result["governing"])

    def test_faster_rate_governs_whichever_it_is(self):
        result = corrosion(**{**EXAMPLE, "first": 0.9})
        self.assertEqual(result["long_term"], result["governing"])
        self.assertGreater(result["long_term"], result["short_term"])

    def test_no_loss_and_no_life_left(self):
        still = corrosion(**{**EXAMPLE, "first": None, "current": 0.545})
        self.assertEqual((0, None), (still["governing"], still["remaining_years"]))
        for required in [0.455, 0.5]:
            self.assertEqual(0, corrosion(**{**EXAMPLE, "required": required})["remaining_years"])


if __name__ == "__main__":
    unittest.main()
