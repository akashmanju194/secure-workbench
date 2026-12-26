"""Revalidate a referenced job at export, including changes to its live citations."""

from copy import deepcopy
import unittest

from server.packs import make_quiz, numeric_parts
from tests import test_packs as fixtures
from tests.test_documents import citing


class SourceChecks(unittest.TestCase):
    setUp = fixtures.Packs.setUp
    preview = fixtures.Packs.preview
    approve = fixtures.Packs.approve
    wait = fixtures.Packs.wait

    def question(self):
        saved = self.c.post("/api/documents?name=lab.txt", content=b"Invented lab. The sample must rest for 15 minutes.")
        self.fake.answer = citing("rest for 15 minutes")
        job = self.c.post("/api/questions", json={"question": "How long must the sample rest?"}).json()["id"]
        self.assertEqual("answered", self.wait(f"/api/questions/{job}")["outcome"])
        return self.preview(notes="", source_id=job), saved.json()["document"]["id"]

    def test_change_units_without_changing_digits(self):
        for unit in ["litres", "°C", "mm", "in", "minutes", "hours", "%"]:
            self.assertNotEqual(numeric_parts("15 " + unit), numeric_parts("15 seconds"))
        draft, _ = self.question()
        altered = deepcopy(draft)
        for section in altered["sections"]:
            section["text"] = section["text"].replace("minutes", "seconds")
        self.approve(altered, 422)
        self.approve(draft)

    def test_deleted_job_or_document_prevents_silent_export(self):
        draft, doc = self.question()
        self.c.delete(f"/api/documents/{doc}").raise_for_status()
        self.approve(draft, 409)
        job = draft["source_id"]
        self.c.delete(f"/api/questions/{job}").raise_for_status()
        self.approve(draft, 409)
        self.assertEqual(409, self.c.get(f"/api/packs/{draft['id']}/file").status_code)

    def test_quiz_does_not_offer_equivalent_quantities_as_wrong_choices(self):
        cards = make_quiz(["Pump A holds 0.8 litres.", "Pump B holds 0.80 litres.", "Pump C holds 1.5 litres."])
        self.assertEqual(3, len(cards))
        for card in cards:
            self.assertEqual(2, len(card["choices"]))
            self.assertEqual({0.8, 1.5}, {float(choice.split()[0]) for choice in card["choices"]})

    def test_quiz_questions_retain_location_after_the_number(self):
        cards = make_quiz(["Temperature: 40 °C at the inlet.", "Temperature: 45 °C at the outlet."])
        self.assertEqual(2, len(cards))
        self.assertIn("inlet", cards[0]["prompt"])
        self.assertIn("outlet", cards[1]["prompt"])

    def test_placeholder_is_not_a_finding(self):
        draft = self.preview()
        for placeholder in ("to be filled", "To be filled.", " TO   BE FILLED… "):
            next(s for s in draft["sections"] if s["heading"] == "Findings")["text"] = placeholder
            self.approve(draft, 422)
