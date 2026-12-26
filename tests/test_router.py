"""The model is chosen by need and by score, and the reason is true."""

import json
import unittest
from pathlib import Path

from evals.run_scans import answers, wrong_values
from server.router import NoModel, choose, list_models

ROOT = Path(__file__).resolve().parent.parent
A = {"role": "a", "name": "A", "id": "a:1", "can": ["chat", "code"], "scores": None}
B = {"role": "b", "name": "B", "id": "b:1", "can": ["chat"], "scores": None}
S = {"role": "s", "name": "S", "id": "s:1", "can": ["read_scans"], "scores": None}
MODELS = [A, B, S]
ALL = {"a:1": {"digest": "da"}, "b:1": {"digest": "db"}, "s:1": {"digest": "ds"}}


def scored(model, passed):
    return {**model, "scores": {"passed": passed, "total": 24}}


class RouterTests(unittest.TestCase):
    def test_need_decides(self):
        self.assertEqual("S", choose("read_scans", MODELS, ALL)["model"]["name"])
        self.assertEqual("A", choose("code", MODELS, ALL)["model"]["name"])

    def test_best_score_wins_and_is_shown(self):
        choice = choose("chat", [scored(A, 18), scored(B, 20)], ALL)
        self.assertEqual("B", choice["model"]["name"])
        self.assertIn("20 of 24", choice["reason"])
        self.assertEqual("db", choice["digest"])

    def test_tie_and_untested_keep_the_list_order(self):
        self.assertEqual("A", choose("chat", [scored(A, 20), scored(B, 20)], ALL)["model"]["name"])
        choice = choose("chat", MODELS, ALL)
        self.assertEqual("A", choice["model"]["name"])
        self.assertIn("It is not tested yet", choice["reason"])
        self.assertEqual("B", choose("chat", [A, scored(B, 1)], ALL)["model"]["name"])

    def test_missing_model_is_named(self):
        only_b = {"b:1": ALL["b:1"]}
        choice = choose("chat", [scored(A, 20), scored(B, 18)], only_b)
        self.assertEqual("B", choice["model"]["name"])
        self.assertIn("A is not installed (20 of 24 on our tests)", choice["reason"])
        # A tested model that is missing must not be described as untested, and the reverse.
        reason = choose("chat", [scored(A, 0), B], only_b)["reason"]
        self.assertIn("It is not tested yet", reason)
        self.assertIn("A is not installed (0 of 24 on our tests)", reason)
        with self.assertRaisesRegex(NoModel, r"A \(a:1\) or B \(b:1\) is not installed"):
            choose("chat", MODELS, {})

    def test_a_person_can_choose(self):
        choice = choose("chat", [scored(A, 20), scored(B, 18)], ALL, wanted="b")
        self.assertEqual(("B", "You chose this model."), (choice["model"]["name"], choice["reason"]))
        for wanted in ["s", "unknown", ""]:
            with self.subTest(wanted), self.assertRaises(NoModel):
                choose("chat", MODELS, ALL, wanted=wanted)
        # A model chosen by hand is never swapped for another one.
        with self.assertRaisesRegex(NoModel, "B"):
            choose("chat", MODELS, {"a:1": ALL["a:1"]}, wanted="b")

    def test_untested_copy_is_flagged(self):
        pinned = {**A, "exact_version": "da"}
        self.assertNotIn("Warning", choose("chat", [pinned], ALL)["reason"])
        self.assertIn("Warning", choose("chat", [pinned], {"a:1": {"digest": "other"}})["reason"])
        # An untested model must not be described as both untested and tested.
        reason = choose("chat", [{**pinned, "scores": None}], {"a:1": {"digest": "other"}})["reason"]
        self.assertIn("Warning", reason)
        self.assertNotIn("we tested", reason)

    def test_summary_uses_its_own_scores_and_an_installed_fallback(self):
        models = list_models()
        ready = {m["id"]: {"digest": m["exact_version"]} for m in models}
        for m in models:
            if "summary" in m["can"]:
                run = json.loads((ROOT / "evals/results" / m["scores"]["run"]).read_text())
                self.assertEqual(run["groups"]["summary"], [m["summary_score"][k] for k in ("passed", "total")])
        pick = choose("summary", models, ready)
        self.assertEqual("qwen3.5:4b", pick["model"]["id"])
        self.assertIn("1 of 2 summary tests", pick["reason"])
        del ready["qwen3.5:4b"]
        pick = choose("summary", models, ready)
        self.assertIn("fallback", pick["reason"])
        self.assertIn("Qwen3.5-4B", pick["reason"])
        self.assertIn(pick["model"]["id"], ready)
        with self.assertRaises(NoModel):
            choose("summary", models, {})

    def test_real_model_list_covers_every_need(self):
        models = list_models()
        for need in ["chat", "write", "code", "summary", "read_scans", "read_forms", "search"]:
            self.assertTrue([m for m in models if need in m["can"]], need)
        for model in models:
            self.assertTrue(model["licence"], model["name"])
            self.assertEqual(model["tested"], bool(model["scores"]), model["name"])
            if model["scores"]:
                # A score must come from a saved, complete run of this exact version.
                run = json.loads((ROOT / "evals/results" / model["scores"]["run"]).read_text())
                if "readers" in run:  # A run over scans. The score is worked out again from what was read.
                    saved = run["readers"]["text"]
                    self.assertEqual((model["id"], model["exact_version"]), (saved["model"], saved["digest"]))
                    scores = [wrong_values(one["sheet"], saved["sheets"][one["id"]]["sheet"]) for one in answers() if one["id"] in saved["sheets"]]
                    self.assertEqual((model["scores"]["passed"], model["scores"]["total"]),
                                     (sum(total - len(wrong) for wrong, total in scores), sum(total for _, total in scores)))
                    continue
                if "questions" in run:  # A run of Ask documents. The search model's score is worked out again from its ranks.
                    answerable = [q for q in run["questions"] if q["expected"] is not None]
                    for question in run["questions"]:
                        self.assertEqual((model["id"], model["exact_version"], True),
                                         (question["search"]["model_id"], question["search"]["digest"], question["search"]["meaning"]))
                    self.assertEqual((model["scores"]["passed"], model["scores"]["total"]),
                                     (sum(q["expected_meaning_rank"] == 1 for q in answerable), len(answerable)))
                    continue
                self.assertEqual((model["id"], model["exact_version"], True), (run["model"], run["digest"], run["complete"]))
                self.assertEqual([model["scores"]["passed"], model["scores"]["total"]], run["total"])
        self.assertEqual(["scan_reader"], [m["role"] for m in models if "read_scans" in m["can"]])


if __name__ == "__main__":
    unittest.main()
