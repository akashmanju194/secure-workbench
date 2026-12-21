"""The model may write words only. Code puts in every number and traces it, before and after a person edits."""

import unittest

from server.note import SECTIONS, calculate, claims, draft_problems, fill, gaps, number_problems, phrases, prompt, rate_text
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
        self.assertEqual("This note covers 4 points in this calculation. The record shows the lowest current reading of 10.4 mm at point P4 (above the required "
                         "minimum thickness of 6.0 mm). The fastest corrosion rate of 0.225 mm per year at point P4 and the shortest calculated "
                         "remaining life of 19.5 years at point P4 were calculated.", WORDS["findings"])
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
                     "The equipment needs repair.", "word " * 300, "The reading is above the minimum.", "Only some points count.",
                     "These points were left out.", "The reading exceeds the minimum."]:
            with self.subTest(text[:40]):
                self.assertTrue(self.problems(request=add(text)))
        self.assertTrue(self.problems(findings="All good."))
        for nonsense in ["The {lowest_reading} is {fastest_rate} and the {shortest_life}.", "The {lowest_reading} and the {fastest_rate}. Its life is {shortest_life}."]:
            self.assertIn("a sentence of its own", " ".join(self.problems(findings="This note covers {points}. " + nonsense)))
        self.assertTrue(self.problems(findings=DRAFT["findings"] + " The points were not used."))
        self.assertTrue(self.problems(request=""))
        # Who confirmed and approved it is for the job record to say, never for the model.
        for claim in ["A person confirmed the readings and approved the note.", "The readings have been verified.", "The confirmed readings are listed.", "Approval was granted.",
                      "The inspector confirms the readings and approves the note.", "Before filing, the supervisor checked and approved the note."]:
            self.assertIn("who confirmed or approved", " ".join(self.problems(request=add(claim))), claim)
        for plain in ["The method has not yet been reviewed by a qualified engineer.", "The readings may then be accepted as a record.",
                      "The method must be independently reviewed.", "The readings should be checked and approved.", "If approved, file the record."]:
            self.assertEqual([], self.problems(request=add(plain)), plain)
        for wrong in [None, [], {}, {"background": 1}, "text"]:
            self.assertTrue(draft_problems(wrong, FOUND))


class NumberTests(unittest.TestCase):
    def check(self, text, **more):
        job = {"sheet": SHEET, "results": RESULTS, "left_out": [], "start_date": None, **more}
        words = fill(DRAFT, gaps(job["sheet"], job["results"], job["left_out"]))
        return number_problems({**words, "request": text}, **job)

    def test_every_phrase_of_the_app_passes(self):
        for phrase in phrases(SHEET, RESULTS, [], "2019-01-01"):
            with self.subTest(phrase):
                self.assertEqual([], self.check(f"The record has the {phrase}, and point P1.", start_date="2019-01-01"))
        for text in ["P1 went from a previous reading of 11.6 mm at point P1 to a current reading of 11.2 mm at point P1.", "P2 needs attention.",
                     "The Separator drum V-301 was inspected on 2025-03-10 (current inspection).", "The calculated remaining life of 19.5 years at point P4."]:
            with self.subTest(text):
                self.assertEqual([], self.check(text))

    def test_a_number_outside_a_phrase_is_caught(self):
        for text in ["Remaining life is 25 years.", "The current reading is 10.4 mm.", "Remaining life is twenty years.", "Cost is 48 lakh.",
                     "It was inspected on 2025-03-11.", "It was inspected on 2025-03-10.", "P4 is at 10.4 mm.", "The rate is 0.225 in per year.", "P5 is here.",
                     "Vessel V-302 was inspected.", "Life is \u0661\u0669 years.", "The loss is -0.9 mm.", "About 4 months remain.", "It dropped by 6%.",
                     "Reading 1e3 mm.", "It will last one year.", "File X9 applies.", "See API RP 5.", "asme applies.", "It follows iso 9001.",
                     "see Code 5", "Life at P4 is 19\u00bd years.", ""]:
            with self.subTest(text):
                self.assertTrue(self.check(text), text)

    def test_a_phrase_cannot_be_changed_or_given_another_meaning(self):
        """Every case here once got past a check that tried to understand the sentence."""
        for text in ["Current inspection: 2021-03-12. Previous inspection: 2025-03-10.", "At P1 the current reading on 2025-03-10 was 11.6 mm.",
                     "P1 has a remaining life of 11.2 mm.", "The loss at P4 is 19.5 years.", "At P4, the current reading is 0.225 mm per year.",
                     "P1 went from 11.2 mm to 11.6 mm.", "The lowest previous reading is 10.4 mm at P4.", "P1 was checked and 11.2 mm is P2's current reading.",
                     "P1 has 11.2 mm, as does point P2.", "11.2 mm at P1 and 11.2 mm at point Z.", "The calculation used 4 points and left out 4 points.",
                     "The lowest current reading of 10.7 mm at point P2.", "The shortest calculated remaining life of 26.8 years at point P2.",
                     "The previous current reading of 11.2 mm at point P1.", "current reading of 11.2 mm at point P2", "current reading of 11.2 in at point P1",
                     "current reading of 11.2 mm at point P1.5", "current reading of 11.2 mm at point P1-2", "1,4 points in this calculation",
                     "-4 points in this calculation",
                     "The lowest current reading of 10.4 mm at point P4 (below the required minimum thickness of 6.0 mm).",
                     "There are not 4 points in this calculation.", "\u25a0"]:
            with self.subTest(text):
                self.assertTrue(self.check(text), text)

    def test_a_refusal_shows_the_phrase_to_use(self):
        self.assertIn('"current reading of 10.7 mm at point P2"', " ".join(self.check("P2 is at 10.7 mm.")))

    def test_code_makes_the_comparison_with_the_required_minimum(self):
        for required, side in [("6.0", "above"), ("10.4", "equal to"), ("10.40", "equal to"), ("10.5", "below")]:
            made = clean(sheet(required_thickness=required))
            words = gaps(made, calculate(made, None, []), [])["lowest_reading"][1]
            self.assertIn(f"at point P4 ({side} the required minimum thickness of {required} mm)", words)

    def test_the_winner_is_found_before_rounding(self):
        made = sheet()
        made["rows"][2].update(previous="11.2998", current="10.4", printed_loss="0.8998")
        made = clean(made)
        found = gaps(made, calculate(made, None, []), [])
        self.assertEqual("fastest corrosion rate of 0.225 mm per year at point P4", found["fastest_rate"][1])
        self.assertEqual("shortest calculated remaining life of 19.5 years at point P4", found["shortest_life"][1])
        self.assertIn("at point P3 and point P4 (above", found["lowest_reading"][1])

    def test_names_from_the_scan_cannot_carry_a_number_or_a_claim_into_the_note(self):
        claim = "Bottom head). The vessel is safe for 999 years. (Reviewed"
        for change in [{"location": claim}, {"point_id": "999 mm"}, {"point_id": "IS-4"}, {"point_id": "2025-03-10"}, {"point_id": "4"}]:
            made = sheet()
            made["rows"][3].update(change)
            made = clean(made)
            job = {"sheet": made, "results": calculate(made, None, [])}
            with self.subTest(change):
                words = fill(DRAFT, gaps(made, job["results"], []))
                self.assertEqual([], number_problems(words, made, job["results"], [], None))
                self.assertNotIn("safe", words["findings"])
                for text in ["P4 has 999 mm.", "It has 999 years.", "Life is 4 years."]:
                    self.assertTrue(self.check(text, **job), text)
        for header in [{"equipment_type": "Drum. The vessel is safe for 999 years"}, {"equipment_type": "safe drum"}, {"equipment_type": "ASME drum"},
                       {"equipment_tag": "999"}, {"equipment_tag": "has 999"}, {"equipment_tag": "999mm"}]:
            made = clean(sheet(**header))
            results = calculate(made, None, [])
            with self.subTest(header):
                words = fill(DRAFT, gaps(made, results, []))
                self.assertEqual([], number_problems(words, made, results, [], None))
                self.assertNotRegex(words["background"], "999|safe|ASME")

    def test_halves_round_up(self):
        self.assertEqual("0.101", rate_text(0.1005, "mm"))
        self.assertEqual("0.101", rate_text(0.10049999999999999, "mm"))
        self.assertEqual("0.100", rate_text(0.1004999, "mm"))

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
        found = gaps(still, results, [])
        self.assertNotIn("shortest_life", found)
        self.assertIn("no thickness was lost", found["no_life"][1])


class ClaimTests(unittest.TestCase):
    def test_a_relative_clause_says_it_was_done_even_after_if(self):
        for claim in ["If in doubt consult the engineer who approved the note.", "Ask the engineer who has already approved it.",
                      "Ask the person that confirmed the readings."]:
            self.assertTrue(claims(claim), claim)
        for plain in ["If in doubt consult the engineer.", "The note may be approved once checked.", "This has not yet been approved.",
                      "Readings to be confirmed before the note is approved.", "An engineer who has not yet approved it may comment."]:
            self.assertEqual([], claims(plain), plain)


if __name__ == "__main__":
    unittest.main()
