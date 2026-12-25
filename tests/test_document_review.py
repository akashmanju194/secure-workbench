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
        self.assertIn("is in the document name, section or page of", sent_back)
        self.assertIn("Leave the document, revision, section and page out of the sentence", sent_back)
        source = view["sources"][0]
        self.assertEqual(("heat_exchanger_manual_rev4.pdf", 3, "4 Test pressures"), (source["name"], source["page"], source["section"]))

    def test_the_check_is_as_strict_as_before(self):
        # The same sentence is still refused every time, so no unproved number reaches the page.
        self.fake.answer = answering("Under revision 4, the E-310 shell side hydrotest is at 18.5 bar(g).")
        view = self.ask("Under revision 4, what is the shell side hydrotest pressure for E-310?")
        self.assertEqual(("unchecked", 3, []), (view["outcome"], view["attempts"], view["sentences"]))
        self.assertIn("document name, section or page", view["steps"][-1]["problems"][0])

    def test_a_wrong_value_gets_only_the_rule(self):
        # 17.5 is in revision 3's text, but not in the quote from revision 4, and not in any label.
        self.fake.answer = answering("The E-310 shell side hydrotest is at 17.5 bar(g).")
        view = self.ask("Under revision 4, what is the shell side hydrotest pressure for E-310?")
        self.assertEqual("unchecked", view["outcome"])
        problem = view["steps"][-1]["problems"][0]
        self.assertIn("17.5, which is not in its quote", problem)
        self.assertNotIn("document name", problem)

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


class LabelTests(unittest.TestCase):
    def test_the_label_is_what_the_model_is_shown(self):
        passage = {"name": "a_rev4.pdf", "page": 3, "pages": 4, "section": "4 Test pressures", "text": "x"}
        self.assertEqual("Document: a_rev4.pdf | Page 3 of 4 | Section: 4 Test pressures", ask.label(passage))
        self.assertIn(f"<<<S1 | {ask.label(passage)}>>>", ask.prompt("q", [passage], [])[1]["content"])


if __name__ == "__main__":
    unittest.main()
