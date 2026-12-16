"""The model may write words only. Code puts in every number and traces it, before and after a person edits."""

import unittest

from server.note import SECTIONS, calculate, draft_problems, fill, gaps, number_problems, prompt, rate_text
from server.readings import clean
from tests.inspection_samples import DRAFT, sheet

SHEET = clean(sheet())
RESULTS = calculate(SHEET, None, [])
FOUND = gaps(SHEET, RESULTS, [])
WORDS = fill(DRAFT, FOUND)


class DraftTests(unittest.TestCase):
    def problems(self, **parts):
        return draft_problems({**DRAFT, **parts}, FOUND)

    def test_good_draft_passes_and_is_filled_with_confirmed_facts(self):
        self.assertEqual([], self.problems())
        self.assertEqual("The calculation used 4 points. The lowest current reading of 10.4 mm at point P4 (Bottom head) is compared with the "
                         "required minimum thickness of 6.0 mm. The fastest corrosion rate of 0.225 mm per year at point P4 (Bottom head) and "
                         "the shortest calculated remaining life of 19.5 years at point P4 (Bottom head) were calculated.", WORDS["findings"])
        self.assertEqual([], number_problems(WORDS, SHEET, RESULTS, [], None))

    def test_the_model_is_never_given_a_value_or_text_from_the_scan(self):
        asked = prompt(FOUND, ["Findings: it has a number in it."])
        self.assertNotRegex(asked, r"\d")
        for text in ["V-301", "Separator", "Example Works", "Bottom head", "Carbon"]:
            self.assertNotIn(text, asked)

    def test_bad_drafts_are_refused(self):
        add = lambda text: DRAFT["request"] + " " + text
        for text in ["It lost 0.9 mm.", "It is due in two years.", "It is ①.", "The vessel is safe.", "It is fit for service.",
                     "This follows the API code.", "See the standard.", "{made_up} applies.", "It costs half as much.", "**Bold**",
                     "The equipment needs repair.", "word " * 300]:
            with self.subTest(text[:40]):
                self.assertTrue(self.problems(request=add(text)))
        self.assertTrue(self.problems(findings="All good."))
        self.assertTrue(self.problems(request=""))
        for wrong in [None, [], {}, {"background": 1}, "text"]:
            self.assertTrue(draft_problems(wrong, FOUND))


class NumberTests(unittest.TestCase):
    def check(self, text, **more):
        job = {"sheet": SHEET, "results": RESULTS, "left_out": [], "start_date": None, **more}
        words = fill(DRAFT, gaps(job["sheet"], job["results"], job["left_out"]))
        return number_problems({**words, "request": text}, **job)

    def test_confirmed_and_calculated_numbers_pass(self):
        for text in ["Point P2 went from 11.4 mm to 10.7 mm, a loss of 0.7 mm.", "The rate at P4 is 0.225 mm per year, or 19.5 years.",
                     "V-301 was inspected on 2025-03-10.", "All 4 points were used.", "The minimum is 6.0 mm and P1 is at 11.20 mm."]:
            with self.subTest(text):
                self.assertEqual([], self.check(text))

    def test_anything_else_is_caught(self):
        for text in ["Remaining life is 25 years.", "The current reading is 10.5 mm.", "Remaining life is twenty years.", "Cost is 48 lakh.",
                     "It was inspected on 2025-03-11.", "Point P2 is at 10.4 mm.", "Remaining life is 10.4 years.", "The rate is 0.225 mm.",
                     "The rate is 0.225 in per year.", "P5 is at 10.4 mm.", "Vessel V-302 was inspected.", "Life is ١٩ years.",
                     "Life is 19.5.1 years.", "The loss is -0.9 mm.", "About 4 months remain.", "It dropped by 6%.", "Reading 1e3 mm.",
                     "It will last one year.", "Life is 1⁠ 9.5 years or 99 years.", "File X9 applies.", "See API RP 5.", ""]:
            with self.subTest(text):
                self.assertTrue(self.check(text), text)

    def test_a_number_must_belong_to_its_own_point_and_be_called_what_it_is(self):
        for text in ["P1 is at 11.2 mm and P2 is at 10.7 mm.", "Both dates are fine.",
                     "The lowest current reading is 10.4 mm at point P4.", "P4 has a current reading of 10.4 mm and a previous reading of 11.3 mm.",
                     "P4, at 10.4 mm, is above the required minimum of 6.0 mm.", "The required minimum for the Separator drum V-301 is 6.0 mm.",
                     "The short-term rate is 0.225 mm per year at point P4.", "P1 (Top head) went from 11.6 mm to 11.2 mm."]:
            with self.subTest(text):
                self.assertEqual([], self.check(text))
        for text in ["P1 is at 10.7 mm and P2 is at 11.2 mm.", "P4 is at 10.4 ft.", "P4 is at 10.4.", "Required thickness is 11.2 mm.", "P1 and P4 are at 10.4 mm.",
                     "The lowest current reading is 10.7 mm at point P2.", "The current reading at P4 is 11.3 mm.", "P4 is at 6.0 mm.",
                     "The lowest reading is 10.4 mm.", "The reading is 4 at point P4.", "The fastest rate is 0.175 mm per year at point P2.",
                     "The long-term rate is 0.225 mm per year at point P4.", "P4 is at 10.4 cm.", "P4 is at 1\u00b2 mm.", "Life at P4 is 19\u00bd years.",
                     "The current reading is above the required minimum at 10.7 mm at point P4.", "asme applies.", "It follows iso 9001.", "see Code 5"]:
            with self.subTest(text):
                self.assertTrue(self.check(text), text)

    def test_a_name_from_the_sheet_cannot_hide_a_number(self):
        for place in ["999", "999 years", "has 999", "Course 2", "Head. Part 3", "10.4 mm"]:
            made = sheet()
            made["rows"][3]["location"] = place
            made = clean(made)
            job = {"sheet": made, "results": calculate(made, None, [])}
            with self.subTest(place):
                words = fill(DRAFT, gaps(made, job["results"], []))
                self.assertEqual([], number_problems(words, made, job["results"], [], None))
                for text in ["P4 has 999 years.", "P4 has 999 mm.", "P2 is at 10.4 mm.", "Course 2 has 3 years."]:
                    self.assertTrue(self.check(text, **job), text)
        for tag in ["999", "has 999"]:
            made = clean(sheet(equipment_tag=tag))
            job = {"sheet": made, "results": calculate(made, None, [])}
            self.assertEqual([], number_problems(fill(DRAFT, gaps(made, job["results"], [])), made, job["results"], [], None))
            self.assertTrue(self.check("P4 has 999 years.", **job))

    def test_halves_round_up(self):
        self.assertEqual("0.101", rate_text(0.1005, "mm"))
        self.assertEqual("0.101", rate_text(0.10049999999999999, "mm"))
        self.assertEqual("0.100", rate_text(0.1004999, "mm"))

    def test_points_named_with_a_bare_number(self):
        made = sheet()
        for n, row in enumerate(made["rows"], 1):
            row["point_id"] = str(n)
        made = clean(made)
        results = calculate(made, None, [])
        job = {"sheet": made, "results": results}
        self.assertEqual([], self.check("Point 4 is at 10.4 mm.", **job))
        self.assertTrue(self.check("Point 4 is at 10.7 mm.", **job))
        self.assertTrue(self.check("Life is 2 years.", **job))

    def test_every_section_must_be_there(self):
        self.assertEqual(len(SECTIONS), len(number_problems({}, SHEET, RESULTS, [], None)))


class CalculationTests(unittest.TestCase):
    def test_long_term_rate_only_with_a_start_date(self):
        self.assertTrue(all(r["long_term"] is None for r in RESULTS))
        with_date = calculate(SHEET, "2019-01-01", [1])
        self.assertEqual(["P1", "P3", "P4"], [r["point_id"] for r in with_date])
        self.assertTrue(all(r["long_term"] > 0 for r in with_date))
        self.assertTrue(all(r["governing"] == max(r["long_term"], r["short_term"]) for r in with_date))

    def test_no_loss_gives_no_life_and_no_gap_for_it(self):
        still = clean(sheet([["P1", "Shell", "12.0", "11.5", "11.5", "0.0"]]))
        results = calculate(still, None, [])
        self.assertIsNone(results[0]["remaining_years"])
        self.assertNotIn("shortest_life", gaps(still, results, []))


if __name__ == "__main__":
    unittest.main()
