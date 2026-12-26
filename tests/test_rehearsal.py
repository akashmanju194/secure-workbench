"""A rehearsal must refuse a normal or mismatched server before creating a job."""

import subprocess
import tempfile
import unittest
from pathlib import Path

import httpx

from evals import rehearse
from evals.rehearse import ready


class RehearsalPreconditions(unittest.TestCase):
    def check(self, automated, launch, sandboxed=True):
        def reply(request):
            self.assertEqual("GET", request.method)
            if request.url.path == "/api/status":
                return httpx.Response(200, json={"automated": automated, "test_revision": launch})
            self.assertEqual("/api/sandbox", request.url.path)
            return httpx.Response(200, json={"parts": [{"on": True}, {"on": True}, {"on": sandboxed}]})
        with httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(reply)) as client:
            ready(client, "example")

    def test_only_matching_automated_sandboxed_server(self):
        self.check(True, "example")
        for setup in [(False, "example"), (True, None), (True, "example-dirty"), (True, "earlier"),
                      (True, "example", False)]:
            with self.subTest(setup), self.assertRaises(RuntimeError):
                self.check(*setup)


class OfflineProofStep(unittest.TestCase):
    """The rehearsal runs ./scripts/prove_offline once and moves its report out of the checkout."""

    def fake(self, code, verdict):
        def run(command, **_):
            self.assertEqual(str(rehearse.ROOT / "scripts" / "prove_offline"), command[0])
            name = "offline-proof-29991231T000000Z-test"
            for suffix in (".json", ".txt"):
                (rehearse.ROOT / "evals" / "results" / (name + suffix)).write_text("invented test report\n")
            out = (f"Result: {verdict}. 101 passed, 0 failed, 0 not proved, 1 allowed by a known limit.\n"
                   f"Saved: evals/results/{name}.json and evals/results/{name}.txt\n")
            return subprocess.CompletedProcess(command, code, out, "")
        return run

    def test_a_passing_proof_is_kept_outside_the_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            evidence = rehearse.prove_offline(Path(tmp), run=self.fake(0, "PASS"))
            self.assertEqual((0, "PASS"), (evidence["exit"], evidence["verdict"]))
            self.assertEqual(2, len(evidence["reports"]))
            self.assertTrue(all((Path(tmp) / name).is_file() for name in evidence["reports"]))
            self.assertFalse(list((rehearse.ROOT / "evals" / "results").glob("offline-proof-29991231T000000Z-test*")))

    def test_exit_code_alone_is_not_a_passing_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            evidence = rehearse.prove_offline(Path(tmp), run=self.fake(0, "NOT PROVED"))
            self.assertIn("error", evidence)

    def test_a_failing_proof_is_recorded_with_its_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            evidence = rehearse.prove_offline(Path(tmp), run=self.fake(1, "FAIL"))
            self.assertEqual((1, "FAIL"), (evidence["exit"], evidence["verdict"]))
            self.assertIn("Result: FAIL", evidence["error"])

