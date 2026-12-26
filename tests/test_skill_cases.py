"""Every skill pack passes its own cases, and a new skill folder is added with no change to the engine.

Each folder in skills/ holds a pack.json and a cases.json. One runner, below, takes every case of every skill
through the real app: discovery, preview, approval and export, then reads the Word or PowerPoint file back.
A case gives invented notes, the headings the draft must have, words the file must and must not contain, and,
for a quiz, how many cards and multiple-choice cards it must have. The runner also checks every quiz card the
same way for every skill: exactly one choice, the answer, rebuilds a sentence of the notes.
"""

import json
import shutil
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient
from pptx import Presentation

from server.app import create_app
from server.packs import ROOT as SKILLS, discover, quiz_line
from tests.fake_ollama import UNSANDBOXED


def exported_text(fmt, data):
    if fmt == "docx":
        return "\n".join(p.text for p in Document(BytesIO(data)).paragraphs)
    return "\n".join(shape.text for slide in Presentation(BytesIO(data)).slides for shape in slide.shapes
                     if shape.has_text_frame)


def cases_of(folder):
    path = folder / "cases.json"
    if not path.is_file():
        raise AssertionError(f"{folder.name} has no cases.json. Every skill needs its own cases.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("invented") is not True or not data.get("cases"):
        raise AssertionError(f"{folder.name}/cases.json must say it is invented and hold at least one case.")
    return data["cases"]


class SkillRunner:
    """Runs every case of every skill in a skills folder through an app made with that folder."""

    def run_folder(self, test, skills):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp) / "jobs.db", automated=True, unsandboxed=UNSANDBOXED, skills=skills)
            try:
                with TestClient(app, base_url="http://127.0.0.1:8080") as client:
                    listed = {p["id"] for p in client.get("/api/packs").json()["packs"]}
                    test.assertEqual(set(discover(skills)), listed)
                    for slug in sorted(listed):
                        for case in cases_of(skills / slug):
                            with test.subTest(skill=slug, case=case["name"]):
                                self.run_case(test, client, slug, case)
                    return listed
            finally:
                app.state.record.close()
                app.state.library.close()

    def run_case(self, test, client, slug, case):
        response = client.post("/api/packs/preview", json={"pack": slug, "notes": case["notes"]})
        test.assertEqual(200, response.status_code, response.text)
        draft = response.json()
        test.assertEqual(case["headings"], [s["heading"] for s in draft["sections"]])
        for heading, text in case.get("sections", {}).items():
            test.assertEqual(text, next(s["text"] for s in draft["sections"] if s["heading"] == heading))
        self.check_quiz(test, case, draft["quiz"])
        body = {k: draft[k] for k in ("title", "author", "college", "course", "sections")}
        saved = client.post(f"/api/packs/{draft['id']}/approve", json={**body, "approved": True})
        test.assertEqual(200, saved.status_code, saved.text)
        data = client.get(saved.json()["download"])
        test.assertEqual(200, data.status_code)
        text = " ".join(exported_text(draft["format"], data.content).split())
        for words in case.get("contains", []):
            test.assertIn(words, text)
        for words in case.get("absent", []):
            test.assertNotIn(words, text)

    def check_quiz(self, test, case, cards):
        rules = case.get("quiz")
        if not rules:
            test.assertEqual([], cards)
            return
        sentences = {" ".join(quiz_line(line).casefold().split()).strip(" .") for line in case["notes"].splitlines()}
        test.assertGreaterEqual(len(cards), rules["min_cards"])
        test.assertGreaterEqual(sum(bool(c["choices"]) for c in cards), rules.get("min_choice_cards", 0))
        for card in cards:
            test.assertIn(card["solution"], case["notes"])
            test.assertTrue(card["prompt"].endswith("?"), card["prompt"])
            rebuilt = [c for c in card["choices"]
                       if " ".join(card["question"].replace("____", c).casefold().split()).strip(" .") in sentences]
            test.assertEqual([card["solution"]] if card["choices"] else [], rebuilt, card)
            if card["choices"]:
                test.assertEqual(card["solution"], card["choices"][card["answer"]])
                test.assertTrue(all(c in case["notes"] for c in card["choices"]))
        written = {c["solution"] for c in cards if not c["choices"]}
        test.assertLessEqual(set(rules.get("written_answers", [])), written)


class SkillCaseTests(unittest.TestCase):
    def test_every_skill_passes_its_own_cases(self):
        listed = SkillRunner().run_folder(self, SKILLS)
        self.assertLessEqual({"brief-slides", "college-report", "study-pack"}, listed)

    def test_a_new_skill_folder_is_found_and_passes_its_cases_with_no_change_to_the_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            skills = Path(tmp) / "skills"
            shutil.copytree(SKILLS, skills, ignore=shutil.ignore_patterns("README.md"))
            folder = skills / "lab-recap"
            folder.mkdir()
            (folder / "pack.json").write_text(json.dumps({
                "name": "Lab recap", "detail": "List the observations, then the questions they raise.", "format": "docx",
                "template": [["Observations", "findings"], ["To discuss", "discussion"]], "check": "Observations",
                "example": "Invented lab recap.\nThe tank holds 30 litres."}))
            (folder / "cases.json").write_text(json.dumps({"invented": True, "cases": [{
                "name": "two observations", "notes": "Invented lab recap.\nThe tank holds 30 litres.\nA sample takes 8 minutes.",
                "headings": ["Observations", "To discuss"],
                "contains": ["The tank holds 30 litres.", "A sample takes 8 minutes.", "Which statements need confirmation?"],
                "absent": ["Practice quiz"]}]}))
            listed = SkillRunner().run_folder(self, skills)
            self.assertIn("lab-recap", listed)
            # The app's own skills folder is not changed by this.
            self.assertNotIn("lab-recap", discover(SKILLS))

    def test_a_skill_without_cases_fails_the_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "no-cases"
            folder.mkdir()
            with self.assertRaises(AssertionError):
                cases_of(folder)


if __name__ == "__main__":
    unittest.main()
