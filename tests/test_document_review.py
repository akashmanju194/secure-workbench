"""Ask documents, checked again with the held-out documents in evals/holdout_documents/.

The first run of the held-out set with the real models (evals/results/document-review-20261225T053331Z.json)
lost one question this way: the model wrote "Under revision 4, the shell side hydrotest pressure for E-310 is
18.5 bar(g)." The 4 is only in the file name, heat_exchanger_manual_rev4.pdf, so it cannot be quoted. The
check refused it, which is right, but the reason sent back gave only the rule, so the model wrote the same
sentence three times and no answer was shown. These tests keep the check as strict as before and make the
reason say what to change. They use the stand-in model server, so they show that the parts work, not how
well the real models do.
"""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from evals.holdout_documents import FOLDER, QUESTIONS, documents
from server import app as app_module
from server import ask
from server.app import create_app
from server.library import Library, numbers_in, quantities
from server.ollama import OllamaClient
from tests.fake_ollama import UNSANDBOXED, FakeOllama
from tests.test_documents import passages_in

ANSWER = "E-310 shell side: hydrotest at 18.5 bar(g)"


def answering(sentence, quote=ANSWER, document="heat_exchanger_manual_rev4.pdf"):
    """A stand-in model that cites the passage of this document that holds the quote."""
    def answer(body):
        for name, (doc, _, _, text) in passages_in(body).items():
            if doc.strip() == document and quote in text:
                return json.dumps({"found": True, "sentences": [{"text": sentence, "source": name, "quote": quote}]})
        return json.dumps({"found": False, "sentences": []})
    return answer


class HeldOutDocumentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.fake = FakeOllama()
        self.addCleanup(self.fake.close)
        untested = [{**m, "tested": False, "scores": None, "exact_version": None} for m in app_module.list_models()]
        patch = mock.patch.object(app_module, "list_models", lambda: untested)
        patch.start()
        self.addCleanup(patch.stop)
        self.app = create_app(Path(folder.name) / "jobs.db", OllamaClient(self.fake.url), unsandboxed=UNSANDBOXED)
        self.addCleanup(self.app.state.library.close)
        self.client = TestClient(self.app, base_url="http://127.0.0.1:8080")
        for name, data in documents().items():
            response = self.client.post(f"/api/documents?name={name}", content=data)
            self.assertEqual(200, response.status_code, response.text)

    def ask(self, question):
        job_id = self.client.post("/api/questions", json={"question": question}).json()["id"]
        deadline = time.time() + 10
        while time.time() < deadline:
            view = self.client.get(f"/api/questions/{job_id}").json()
            if not view["busy"]:
                return view
            time.sleep(0.02)
        self.fail("The question never finished")

    def test_a_number_only_in_the_file_name_is_refused_with_a_reason_that_says_what_to_change(self):
        replies = iter([answering("Under revision 4, the E-310 shell side hydrotest is at 18.5 bar(g)."),
                        answering("The E-310 shell side hydrotest is at 18.5 bar(g).")])
        self.fake.answer = lambda body: next(replies)(body)
        view = self.ask("Under revision 4, what is the shell side hydrotest pressure for E-310?")
        self.assertEqual(("answered", 2), (view["outcome"], view["attempts"]))
        sent_back = self.fake.asked("/api/chat")[1]["messages"][-1]["content"]
        self.assertIn("4, which is not in its quote", sent_back)
        self.assertIn("is in the file name of S2, heat_exchanger_manual_rev4.pdf", sent_back)
        self.assertIn("If the question names a different document or revision than this passage's", sent_back)
        self.assertIn("leave the document and revision out of the sentence", sent_back)
        source = view["sources"][0]
        self.assertEqual(("heat_exchanger_manual_rev4.pdf", 3, "4 Test pressures"), (source["name"], source["page"], source["section"]))

    def test_the_check_is_as_strict_as_before(self):
        # The same sentence is still refused every time, so no unproved number reaches the page.
        self.fake.answer = answering("Under revision 4, the E-310 shell side hydrotest is at 18.5 bar(g).")
        view = self.ask("Under revision 4, what is the shell side hydrotest pressure for E-310?")
        self.assertEqual(("unchecked", 3, []), (view["outcome"], view["attempts"], view["sentences"]))
        self.assertIn("is in the file name of", view["steps"][-1]["problems"][0])

    def test_a_wrong_value_gets_only_the_rule(self):
        # 17.5 is in revision 3's text, but not in the quote from revision 4, and not in any label.
        self.fake.answer = answering("The E-310 shell side hydrotest is at 17.5 bar(g).")
        view = self.ask("Under revision 4, what is the shell side hydrotest pressure for E-310?")
        self.assertEqual("unchecked", view["outcome"])
        problem = view["steps"][-1]["problems"][0]
        self.assertIn("17.5, which is not in its quote", problem)
        self.assertNotIn("file name", problem)

    def test_the_model_sees_which_revision_each_passage_is_from(self):
        self.fake.answer = answering("The E-310 shell side hydrotest is at 18.5 bar(g).")
        self.ask("What is the shell side hydrotest pressure for E-310?")
        shown = passages_in(self.fake.asked("/api/chat")[0])
        pages = {(doc.strip(), page) for doc, page, _, text in shown.values() if "shell side: hydrotest" in text}
        self.assertEqual({("heat_exchanger_manual_rev4.pdf", 3), ("heat_exchanger_manual_rev3.pdf", 3)}, pages)

    def test_an_answer_from_the_older_revision_points_to_the_older_file(self):
        self.fake.answer = answering("The E-310 shell side hydrotest is at 17.5 bar(g).", "E-310 shell side: hydrotest at 17.5 bar(g)",
                                     "heat_exchanger_manual_rev3.pdf")
        view = self.ask("What is the shell side hydrotest pressure for E-310?")
        self.assertEqual("answered", view["outcome"])
        self.assertEqual(("heat_exchanger_manual_rev3.pdf", 3), (view["sources"][0]["name"], view["sources"][0]["page"]))

    def test_a_number_in_another_revisions_section_gets_no_hint_and_the_rewritten_wrong_value_is_refused(self):
        # Revision 3's passage is in section "4 Test pressures". A model that cites it for a question about revision 4
        # must not be told to drop the revision, and the rewritten sentence, with revision 3's 17.5, must not pass.
        old = "E-310 shell side: hydrotest at 17.5 bar(g)"
        replies = iter([answering("Under revision 4, the E-310 shell side hydrotest pressure is 17.5 bar(g).", old,
                                  "heat_exchanger_manual_rev3.pdf"),
                        answering("The E-310 shell side hydrotest pressure is 17.5 bar(g).", old, "heat_exchanger_manual_rev3.pdf"),
                        lambda body: json.dumps({"found": False, "sentences": []})])
        self.fake.answer = lambda body: next(replies)(body)
        view = self.ask("Under revision 4, what is the shell side hydrotest pressure for E-310?")
        self.assertEqual(("not_found", 3, []), (view["outcome"], view["attempts"], view["sentences"]))
        first, second = [s["problems"] for s in view["steps"] if s["name"] == "answer"][:2]
        self.assertIn("4, which is not in its quote", first[0])
        self.assertNotIn("file name", first[0])
        self.assertNotIn("leave the document", first[0].lower())
        self.assertIn("heat_exchanger_manual_rev3.pdf, which is revision 3", second[0])
        self.assertIn("asks about revision 4", second[0])

    def test_the_page_shows_why_the_last_reply_was_refused(self):
        script = self.client.get("/static/documents.js").text
        self.assertIn("What the checks found in the last reply", script)
        self.assertIn("last.problems", script)
        self.assertNotIn("innerHTML", script)


class HeldOutSetTests(unittest.TestCase):
    def test_the_saved_documents_are_the_ones_the_writer_makes_and_say_they_are_invented(self):
        for name, data in documents().items():
            self.assertEqual(data, (FOLDER / name).read_bytes(), name)
            self.assertIn(b"INVENTED SAMPLE", data)

    def test_the_ten_questions_and_their_pages(self):
        from evals.run_documents import second_reader
        questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]
        self.assertEqual(10, len(questions))
        self.assertEqual(3, sum(q["answer"] is None for q in questions))
        files = documents()
        for q in questions:
            if q["answer"] is None:
                continue
            page = second_reader(files[q["document"]], q["page"])
            if page is None:
                self.skipTest("PyMuPDF is not installed, so the PDF pages cannot be read a second way here.")
            with self.subTest(q["id"]):
                self.assertTrue(any(a in page for a in q["answer"]), q["question"])


HOLDOUT_PASSAGES = [
    {"id": 1, "name": "heat_exchanger_manual_rev4.pdf", "page": 3, "pages": 4, "section": "3 Hydrotest", "start": 0,
     "text": "E-301: shell side hydrotest at 26 bar(g). E-310: shell side hydrotest at 18.5 bar(g). Inspect E-310 every 9 months."},
    {"id": 2, "name": "heat_exchanger_manual_rev3.pdf", "page": 3, "pages": 3, "section": "3 Hydrotest", "start": 0,
     "text": "E-310: shell side hydrotest at 17.5 bar(g). Inspect E-310 every 12 months."}]


class NumberCheckTests(unittest.TestCase):
    """Wrong values that the number check let through before, from an independent review's probes."""

    def refused(self, text, source, quote, question="", passages=HOLDOUT_PASSAGES):
        result = ask.check({"found": True, "sentences": [{"text": text, "source": source, "quote": quote}]}, passages, question)
        return result["problems"][0] if result["problems"] else None

    def test_a_quote_that_runs_from_one_item_into_the_next_is_refused(self):
        problem = self.refused("The E-310 shell side hydrotest is 26 bar(g).", "S1", "E-301: shell side hydrotest at 26 bar(g). E-310")
        self.assertIn("26 is given for E-301", problem)
        self.assertIn("26 is given for E-301", self.refused("The shell side hydrotest is 26 bar(g).", "S1",
                                                            "shell side hydrotest at 26 bar(g)", "What is the E-310 hydrotest?"))
        self.assertIsNone(self.refused("The E-310 shell side hydrotest is 18.5 bar(g).", "S1", "E-310: shell side hydrotest at 18.5 bar(g)"))

    def test_quote_boundaries_cannot_change_a_measurement(self):
        for original, quote in [
                ("Store at -18.5 °C or colder.", "18.5 °C or colder"),
                ("The vessel reads 15 bar total.", "5 bar total"),
                ("The pressure is 18.5 bar(g).", "The pressure is 18.5 bar"),
                ("The interval is 14.5 days.", "The interval is 14")]:
            with self.subTest(quote):
                self.assertIsNotNone(self.refused(quote, "S1", quote, passages=[
                    {"text": original, "id": 1, "start": 0, "name": "invented.txt"}]))

    def test_equal_numbers_cannot_borrow_the_other_items_unit(self):
        quote = "E-120: 9 months. E-130: 9 weeks."
        passage = [{"text": quote, "id": 1, "start": 0, "name": "invented.txt"}]
        for tag in ("E-120", "e-120"):
            question = f"How long for {tag}?"
            self.assertIsNotNone(self.refused("Wait 9 weeks.", "S1", quote, question, passage))
            self.assertIsNone(self.refused("Wait 9 months.", "S1", quote, question, passage))

    def test_qualifiers_do_not_hide_a_wrong_unit(self):
        quote = "Overhaul every 4,000 running cycles."
        source = [{"text": quote, "id": 1, "start": 0, "name": "invented.txt"}]
        self.assertIsNone(self.refused(quote, "S1", quote, passages=source))
        self.assertIsNotNone(self.refused("Overhaul every 4,000 running hours.", "S1", quote, passages=source))
        quote = "E-120: 9 running hours. E-130: 9 running cycles."
        source[0]["text"] = quote
        self.assertIsNotNone(self.refused("Overhaul every 9 running cycles.", "S1", quote, "When for E-120?", source))

    def test_register_citation_includes_its_heading_without_borrowing_other_numbers(self):
        question = "When was PSV-4401 last tested?"
        row = "Last test: 3 June 2026"
        source = "PSV-4401 (invented)\nSet pressure: 14.2 bar(g).\n" + row
        sentence = "PSV-4401 was last tested on 3 June 2026."
        passage = {"text": source, "id": 1, "start": 7, "name": "invented.txt"}
        result = ask.check({"found": True, "sentences": [{"text": sentence, "source": "S1", "quote": row}]},
                           [passage], question)
        self.assertEqual([], result["problems"])
        citation, = result["sentences"]
        self.assertEqual((source, 7, 7 + len(source)), (citation["quote"], citation["start"], citation["end"]))
        self.assertIsNotNone(self.refused(sentence + " Set at 14.2 bar(g).", "S1", row, question, [passage]))
        for prefix in ("PSV-4410", "PSV-4401\nPSV-4410", "PSV-4401\n", "PSV-4401 and PSV-4410"):
            passage["text"] = prefix + "\n" + row
            self.assertIsNotNone(self.refused(sentence, "S1", row, question, [passage]))

    def test_a_number_written_in_words_must_be_quoted(self):
        self.assertIn("has 6, which is not in its quote", self.refused("E-310 is inspected every six months.", "S1", "Inspect E-310 every 9 months"))
        self.assertIsNone(self.refused("E-310 is inspected every nine months.", "S1", "Inspect E-310 every 9 months"))
        self.assertEqual(["6", "24", "12", "0.5", "200"], numbers_in("six, twenty-four, a dozen, half, two hundred"))

    def test_a_number_with_another_unit_is_refused(self):
        self.assertIn("gives 9 in week, but its quote gives 9 with month",
                      self.refused("Inspect E-310 every 9 weeks.", "S1", "Inspect E-310 every 9 months"))
        self.assertIn("bar, but its quote gives 18.5 with bar(g)",
                      self.refused("The E-310 shell side hydrotest is 18.5 bar.", "S1", "E-310: shell side hydrotest at 18.5 bar(g)"))
        # One or two words may stand between a number and its unit in the passage.
        passage = [{"id": 3, "name": "c.pdf", "page": 1, "pages": 1, "section": None, "start": 0,
                    "text": "Change the oil every 4,000 running hours."}]
        self.assertIsNone(self.refused("Change the oil every 4,000 hours.", "S1", "Change the oil every 4,000 running hours", passages=passage))
        self.assertIsNotNone(self.refused("Change the oil every 4,000 days.", "S1", "Change the oil every 4,000 running hours", passages=passage))

    def test_a_dropped_or_added_minus_sign_is_refused(self):
        self.assertIn("-18.5", self.refused("The E-310 hydrotest is -18.5 bar(g).", "S1", "E-310: shell side hydrotest at 18.5 bar(g)"))
        cold = [{"id": 4, "name": "cold.pdf", "page": 1, "pages": 1, "section": None, "start": 0,
                 "text": "Store the samples at -18.5 \u00b0C or colder."}]
        self.assertIn("has 18.5", self.refused("Store the samples at 18.5 \u00b0C.", "S1", "Store the samples at -18.5 \u00b0C", passages=cold))
        self.assertEqual(["310", "-18.5", "20"], numbers_in("E-310 at -18.5, from 10-20"[:-6] + " 20"))

    def test_another_revision_is_refused_when_the_question_names_one(self):
        question = "Under revision 4, what is the shell side hydrotest pressure for E-310?"
        self.assertIn("which is revision 3", self.refused("The E-310 shell side hydrotest is 17.5 bar(g).", "S2",
                                                          "E-310: shell side hydrotest at 17.5 bar(g)", question))
        self.assertIsNone(self.refused("The E-310 shell side hydrotest is 17.5 bar(g).", "S2", "E-310: shell side hydrotest at 17.5 bar(g)",
                                       "What did revision 3 give for the E-310 shell side hydrotest?"))

    def test_another_item_of_the_kind_the_question_names_is_refused(self):
        problem = self.refused("The E-310 shell side hydrotest is 18.5 bar(g).", "S1", "E-310: shell side hydrotest at 18.5 bar(g)",
                               "What is the shell side hydrotest pressure for exchanger E-301?")
        self.assertIn("but the question asks about E-301", problem)
        self.assertIn('"found": false', problem)


class HeldOutPassageTests(unittest.TestCase):
    """The same checks on the held-out documents as the library cuts them, found by keyword search."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.library = Library(Path(cls.folder.name) / "library.db", Path(cls.folder.name) / "docs")
        for name, data in documents().items():
            cls.library.add(data, name)

    @classmethod
    def tearDownClass(cls):
        cls.library.close()
        cls.folder.cleanup()

    def check(self, question, text, document, quote):
        passages = self.library.search(question)
        source = next(f"S{n}" for n, p in enumerate(passages, 1) if p["name"] == document and quote in p["text"])
        return ask.check({"found": True, "sentences": [{"text": text, "source": source, "quote": quote}]}, passages, question)["problems"]

    def test_the_answers_the_real_models_gave_still_pass(self):
        # From evals/results/document-review-20261225T053331Z.json, where the register puts the tag on one line
        # and its values on the lines below.
        for question, text, document, quote in [
                ("What is the set pressure of relief valve PSV-4410?", "The set pressure for PSV-4410 is 12.4 bar(g).",
                 "relief_valve_register.txt", "PSV-4410 (protects separator V-44, invented)\nSet pressure: 12.4 bar(g)"),
                ("When was relief valve PSV-4401 last tested?", "Relief valve PSV-4401 was last tested on 3 June 2026.",
                 "relief_valve_register.txt", "PSV-4401 (protects drum V-40, invented)\nSet pressure: 14.2 bar(g).\nLast test: 3 June 2026"),
                ("How often must heat exchanger E-301 be cleaned?",
                 "Exchanger E-301 (feed preheater, invented): clean the tube bundle every 6 months.", "heat_exchanger_manual_rev4.pdf",
                 "Exchanger E-301 (feed preheater, invented): clean the tube bundle every 6 months"),
                ("What is the highest conductivity allowed for the boiler water?",
                 "The boiler water conductivity must never exceed 3,500 uS/cm.", "boiler_water_limits.md",
                 "The boiler water conductivity must never exceed 3,500 uS/cm")]:
            with self.subTest(question):
                self.assertEqual([], self.check(question, text, document, quote))

    def test_a_value_on_the_line_below_another_tag_is_refused(self):
        # PSV-4401 has no next test date. The one on page 1 belongs to PSV-4410.
        problems = self.check("When is relief valve PSV-4401 next due for testing?", "The next test is due on 3 June 2027.",
                              "relief_valve_register.txt", "Next test due: 3 June 2027")
        self.assertTrue(problems and "is given for PSV-4410" in problems[0], problems)

    def test_a_superseded_value_quoted_from_the_newer_revision_is_refused(self):
        problems = self.check("What cleaning interval does revision 4 of the heat exchanger manual give for E-310?",
                              "Clean the E-310 tube bundle every 12 months.", "heat_exchanger_manual_rev4.pdf",
                              "Revision 3 set 12 months for E-310")
        self.assertTrue(problems and "what revision 3 says" in problems[0], problems)

    def test_a_number_word_against_the_held_out_page_is_refused(self):
        problems = self.check("How often must the E-310 tube bundle be cleaned?", "Clean the E-310 tube bundle every six months.",
                              "heat_exchanger_manual_rev4.pdf", "Exchanger E-310 (overhead condenser, invented): clean the tube bundle every 9 months")
        self.assertTrue(problems and "has 6" in problems[0], problems)


class LabelTests(unittest.TestCase):
    def test_the_label_is_what_the_model_is_shown(self):
        passage = {"name": "a_rev4.pdf", "page": 3, "pages": 4, "section": "4 Test pressures", "text": "x"}
        self.assertEqual("Document: a_rev4.pdf | Page 3 of 4 | Section: 4 Test pressures", ask.label(passage))
        self.assertIn(f"<<<S1 | {ask.label(passage)}>>>", ask.prompt("q", [passage], [])[1]["content"])


if __name__ == "__main__":
    unittest.main()
