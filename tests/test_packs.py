"""Pack integration tests using invented materials and a stand-in server for the source jobs."""

from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from docx import Document
from fastapi.testclient import TestClient
from pptx import Presentation

from server.app import create_app
from server.ollama import OllamaClient
from server.pack_files import AUTO, EDIT
from server.packs import discover
from server.tools.checks import METHOD_LABEL
from tests.fake_ollama import FakeOllama, UNSANDBOXED
from tests.inspection_samples import Readers
from tests.test_documents import citing
from tests.test_typed import workbook

NOTES = "Invented notes on test pumps.\nThe tank holds 30 litres.\nA sample takes 8 minutes.\nThe lab has 2 pumps."


def read_word(data):
    return "\n".join(p.text for p in Document(BytesIO(data)).paragraphs)


def read_slides(data):
    return ["\n".join(s.text for s in slide.shapes if s.has_text_frame)
            for slide in Presentation(BytesIO(data)).slides]


class Packs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.fake = FakeOllama()
        self.addCleanup(self.fake.close)
        self.app = create_app(self.folder / "jobs.db", OllamaClient(self.fake.url), automated=True, unsandboxed=UNSANDBOXED)
        self.addCleanup(self.app.state.record.close)
        self.c = TestClient(self.app, base_url="http://127.0.0.1:8080")
        self.addCleanup(self.c.close)

    def listing(self):
        return self.c.get("/api/packs").json()

    def preview(self, pack="college-report", notes=NOTES, status=200, **fields):
        response = self.c.post("/api/packs/preview", json={"pack": pack, "notes": notes, **fields})
        self.assertEqual(status, response.status_code, response.text)
        return response.json()

    def approve(self, draft, status=200, **changes):
        data = {k: draft[k] for k in ("title", "author", "college", "course", "sections")}
        response = self.c.post(f"/api/packs/{draft['id']}/approve", json={**data, "approved": True, **changes})
        self.assertEqual(status, response.status_code, response.text)
        return response.json()

    def wait(self, url):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            view = self.c.get(url).json()
            if not view["busy"]:
                return view
            time.sleep(.02)
        self.fail("Source job did not finish in ten seconds.")

    def test_every_manifest_has_a_working_example_and_an_export_check(self):
        packs = discover()
        self.assertLessEqual({"brief-slides", "college-report", "study-pack"}, set(packs))
        self.assertEqual(set(packs), {p["id"] for p in self.listing()["packs"]})
        for slug, pack in packs.items():
            with self.subTest(slug):
                draft = self.preview(slug, pack["example"])
                empty = deepcopy(draft)
                next(s for s in empty["sections"] if s["heading"] == pack["check"])["text"] = " "
                self.approve(empty, 422)
                saved = self.approve(draft)
                data = self.c.get(saved["download"])
                self.assertEqual(200, data.status_code)
                if pack["format"] == "docx":
                    self.assertIn(AUTO, read_word(data.content))
                else:
                    self.assertTrue(all(AUTO in slide for slide in read_slides(data.content)))

    def test_a_new_pack_is_discovered_without_editing_the_engine(self):
        pack = self.folder / "lab-recap" / "pack.json"
        pack.parent.mkdir()
        pack.write_text(json.dumps({"name": "Lab recap", "detail": "List the observations.", "format": "docx",
                                    "template": [["Observations", "findings"]], "check": "Observations", "example": NOTES}))
        self.assertEqual(["lab-recap"], list(discover(self.folder)))
        extra = discover(self.folder)
        with patch("server.packs.discover", return_value=extra):
            app = create_app(self.folder / "extra" / "db", automated=True, unsandboxed=UNSANDBOXED)
        self.addCleanup(app.state.record.close)
        with TestClient(app, base_url="http://127.0.0.1:8080") as client:
            self.c = client
            saved = self.approve(self.preview("lab-recap"))
            output = read_word(client.get(saved["download"]).content)
            self.assertIn("Observations", output)
            self.assertIn("30 litres", output)
        pack.write_text(json.dumps({**extra["lab-recap"], "template": [["Run", "execute"]]}))
        with self.assertRaises(ValueError):
            discover(self.folder)

    def test_report_needs_approval_and_keeps_edits_and_sources(self):
        draft = self.preview(college="Invented College", course="Fluid mechanics", author="Sample student",
                             title="Pump report")
        url = f"/api/packs/{draft['id']}"
        self.assertEqual(draft, self.c.get(url).json())
        self.assertIsNone(self.listing()["jobs"][0]["download"])
        self.assertEqual(409, self.c.get(url + "/file").status_code)
        self.assertFalse((self.folder / "packs").exists())
        self.approve(draft, 422, approved=False)
        self.approve(draft, 422, approved="yes")
        self.approve(draft, 422, sections=draft["sections"][1:])
        draft["sections"][-1]["text"] = "Repeat the sampling exercise."
        saved = self.approve(draft)
        self.assertEqual(saved, self.listing()["jobs"][0])
        self.approve(draft, 409)
        output = read_word(self.c.get(saved["download"]).content)
        for expected in ("Sample student", "Invented College", "Fluid mechanics", "Pump report", "To be filled",
                         "Repeat the sampling exercise.", EDIT, "Notes supplied for this export."):
            self.assertIn(expected, output)
        self.assertEqual([], self.fake.asked("/api/chat"))

    def test_quiz_choices_are_drawn_from_source_and_key_agrees(self):
        draft = self.preview("study-pack")
        key = draft["sections"][-1]["text"]
        self.assertGreaterEqual(len(draft["quiz"]), 3)
        for i, card in enumerate(draft["quiz"], 1):
            self.assertIn("____", card["question"])
            self.assertEqual(card["solution"], card["choices"][card["answer"]])
            self.assertTrue(all(w in NOTES for w in card["choices"]))
            self.assertIn(f"{i}. {'ABCD'[card['answer']]} — {card['solution']}", key)
        doc = read_word(self.c.get(self.approve(draft)["download"]).content)
        for expected in ("Summary", "Question bank", "Practice quiz", "Answer key", key):
            self.assertIn(expected, doc)
        card, = self.preview("study-pack", "One invented reading took 12 minutes.")["quiz"]
        self.assertEqual(("12", []), (card["solution"], card["choices"]))

    def test_labelled_course_notes_are_not_left_as_an_unstructured_dump(self):
        draft = self.preview(notes="Objective: Compare A with B.\nMethod: Read each twice.\nFindings: A was larger.\nConclusion: Repeat with an invented sample.")
        fields = {s["heading"]: s["text"] for s in draft["sections"]}
        self.assertEqual("Compare A with B.", fields["Objective"])
        self.assertEqual("Read each twice.", fields["Method"])
        self.assertEqual("A was larger.", fields["Findings"])
        self.assertEqual("Repeat with an invented sample.", fields["Conclusion"])
        self.assertIn("A was larger.", fields["Abstract"])

    def test_a_deck_too_long_for_a_short_brief_can_be_edited_before_export(self):
        draft = self.preview("brief-slides")
        draft["sections"][0]["text"] = "A long invented note.\n" * 130
        self.assertIn("too long", self.approve(draft, 422)["detail"])
        draft["sections"][0]["text"] = "A shorter invented note."
        deck = read_slides(self.c.get(self.approve(draft)["download"]).content)
        self.assertIn(EDIT, deck[1])

    def test_malformed_and_missing_input(self):
        for notes in ("", "  \t ", "abc\x00def", "a" * 12001):
            self.preview(notes=notes, status=422)
        self.preview("study-pack", "isolated", status=422)
        self.preview("../report", status=422)
        self.preview(source_id="bad", status=422)
        self.preview(notes="", source_id="bad", status=404)

    def test_export_integrity_and_deletion(self):
        draft = self.preview()
        saved = self.approve(draft)
        path, = list((self.folder / "packs").glob("*.docx"))
        path.write_bytes(b"changed")
        self.assertEqual(409, self.c.get(saved["download"]).status_code)
        self.assertEqual(200, self.c.delete(f"/api/packs/{draft['id']}").status_code)
        self.assertFalse(path.exists())
        self.assertEqual(404, self.c.get(saved["download"]).status_code)
        self.assertEqual([], self.listing()["jobs"])

    def test_question_source_requires_a_supported_answer_and_preserves_pages(self):
        self.assertEqual(200, self.c.post("/api/documents?name=lesson.txt",
                                         content=b"Invented lab manual.\fThe sample must rest for 15 minutes.").status_code)
        for answer, outcome in [("nowhere", "not_found"), ("rest for 15 minutes", "answered")]:
            self.fake.answer = citing(answer)
            job = self.c.post("/api/questions", json={"question": "How long must the sample rest?"}).json()["id"]
            self.assertEqual(outcome, self.wait(f"/api/questions/{job}")["outcome"])
            if outcome == "not_found":
                self.preview(notes="", source_id=job, status=422)
        source, = self.listing()["sources"]
        self.assertEqual(("question", job), (source["kind"], source["id"]))
        draft = self.preview(notes="", source_id=job)
        altered = deepcopy(draft)
        altered["sections"][0]["text"] = "Rest for 10 minutes."
        self.approve(altered, 422)
        data = read_word(self.c.get(self.approve(draft)["download"]).content)
        self.assertIn("rest for 15 minutes", data)
        self.assertIn("[1] lesson.txt, page 2", data)
        self.assertIn(job, data)
        self.assertEqual(404, self.c.delete(f"/api/packs/{job}").status_code)
        self.assertEqual(200, self.c.get(f"/api/questions/{job}").status_code)

    def test_slide_deck_from_a_finished_inspection(self):
        self.fake.answer = Readers()
        job = self.c.post("/api/inspections?name=invented.xlsx", content=workbook()).json()["id"]
        url = f"/api/inspections/{job}"
        view = self.wait(url)
        self.assertEqual([], self.listing()["sources"])
        self.preview("brief-slides", "", source_id=job, status=422)
        self.c.post(url + "/readings", json={"sheet": view["sheet"], "version": view["version"]}).raise_for_status()
        view = self.wait(url)
        self.assertEqual("approve", view["phase"])
        self.c.post(url + "/decision", json={"decision": "approve", "version": view["version"],
                                             "words": view["words"]}).raise_for_status()
        source, = self.listing()["sources"]
        self.assertEqual(("inspection", job), (source["kind"], source["id"]))
        draft = self.preview("brief-slides", "", source_id=job)
        self.assertIn("automated test", draft["notice"])
        deck = read_slides(self.c.get(self.approve(draft)["download"]).content)
        self.assertGreaterEqual(len(deck), 5)
        self.assertTrue(all(METHOD_LABEL in slide for slide in deck))
        words = " ".join(" ".join(deck).split())
        for expected in ("V-301", "invented.xlsx", "P4", "19.5 years", "10.4 mm", METHOD_LABEL, AUTO):
            self.assertIn(expected, words)
        self.assertNotIn("{shortest_life}", words)

    def test_failed_export_can_be_retried_and_never_enables_download(self):
        draft = self.preview()
        with patch("server.packs.render", side_effect=OSError("disk full")):
            self.approve(draft, 500)
        self.assertIsNone(self.listing()["jobs"][0]["download"])
        self.assertEqual(200, self.c.get(self.approve(draft)["download"]).status_code)
