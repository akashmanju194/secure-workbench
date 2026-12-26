"""Revalidate a referenced job at export, including changes to its live citations."""

from copy import deepcopy
import unittest

from server.packs import numeric_parts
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

    def test_placeholder_is_not_a_finding(self):
        draft = self.preview()
        for placeholder in ("to be filled", "To be filled.", " TO   BE FILLED… "):
            next(s for s in draft["sections"] if s["heading"] == "Findings")["text"] = placeholder
            self.approve(draft, 422)
