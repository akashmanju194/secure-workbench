"""The job record keeps what happened, and cannot be changed afterwards."""

import hashlib
import stat
import tempfile
import unittest
from pathlib import Path

from server.jobs import INTERRUPTED, InUse, JobRecord, NotFound

MODEL = {"name": "A", "id": "a:1", "digest": "da", "reason": "Test.", "runtime_version": "Ollama 0"}


class JobTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.record = self.open()

    def open(self):
        record = JobRecord(self.folder / "new" / "jobs.db")
        self.addCleanup(record.close)
        return record

    def test_everything_is_kept_after_a_restart(self):
        job = self.record.add_job("inspection", "Test job")
        report = self.folder / "report.txt"
        report.write_text("invented")
        step = self.record.start_step(job, "read", input="in", model=MODEL, details={"options": {"seed": 1}})
        self.record.add_file(step, "input", report)
        self.record.end_step(step, "done", result="out", details={"stats": {"eval_count": 3}})
        self.record.close()

        saved = self.open().job(job)
        self.assertEqual(("inspection", "Test job"), (saved["kind"], saved["title"]))
        kept = saved["steps"][0]
        self.assertEqual(("read", "done", "in", "out", None), tuple(kept[k] for k in ["name", "state", "input", "result", "error"]))
        self.assertEqual(MODEL, {"name": kept["model_name"], "id": kept["model_id"], "digest": kept["model_digest"],
                                 "reason": kept["model_reason"], "runtime_version": kept["runtime_version"]})
        self.assertEqual({"options": {"seed": 1}, "stats": {"eval_count": 3}}, kept["details"])
        self.assertLessEqual(kept["started"], kept["finished"])
        self.assertEqual([("input", "report.txt", 8, hashlib.sha256(b"invented").hexdigest())],
                         [(f["direction"], f["name"], f["size"], f["sha256"]) for f in kept["files"]])

    def test_step_cut_off_by_a_crash_is_marked_failed(self):
        job = self.record.add_job("chat", "Test")
        self.record.start_step(job, "reply")
        self.record.close()
        step = self.open().job(job)["steps"][0]
        self.assertEqual(("failed", INTERRUPTED), (step["state"], step["error"]))

    def test_second_copy_of_the_app_is_refused_and_harms_nothing(self):
        job = self.record.add_job("chat", "Test")
        self.record.start_step(job, "reply")
        with self.assertRaisesRegex(InUse, "already running"):
            self.open()
        self.assertEqual("running", self.record.job(job)["steps"][0]["state"])

    def test_finished_step_cannot_change(self):
        step = self.record.start_step(self.record.add_job("chat", "Test"), "reply")
        with self.assertRaises(ValueError):
            self.record.end_step(step, "running")
        self.record.end_step(step, "failed", error="Broke.")
        with self.assertRaises(NotFound):
            self.record.end_step(step, "done", result="Fine.")
        with self.assertRaises(NotFound):
            self.record.add_file(step, "output", Path(__file__))

    def test_delete_removes_the_text_from_the_disk(self):
        secret = "a-secret-sentence"
        job, other = self.record.add_job("chat", secret), self.record.add_job("chat", "Kept")
        self.record.end_step(self.record.start_step(job, "reply", input=secret), "done", result=secret)
        self.record.delete_job(job)
        self.assertEqual([other], [j["id"] for j in self.record.list_jobs("chat")])
        for path in (self.folder / "new").iterdir():
            self.assertNotIn(secret.encode(), path.read_bytes(), path.name)
        for action in [self.record.job, self.record.delete_job, lambda gone: self.record.start_step(gone, "reply")]:
            with self.assertRaises(NotFound):
                action(job)

    def test_newest_job_is_first_and_kinds_are_separate(self):
        first, second = self.record.add_job("chat", "1"), self.record.add_job("chat", "2")
        self.record.add_job("inspection", "3")
        self.assertEqual([second, first], [j["id"] for j in self.record.list_jobs("chat")])

    def test_only_this_user_can_read_the_file(self):
        mode = (self.folder / "new" / "jobs.db").stat().st_mode
        self.assertEqual(0o600, stat.S_IMODE(mode))


if __name__ == "__main__":
    unittest.main()
