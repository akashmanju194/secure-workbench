"""All example passages, responses and model metadata here are invented."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evals import code_check, run_evals
from evals.scoring import score


class Scoring(unittest.TestCase):
    def setUp(self):
        self.cases = {c["id"]: c for c in run_evals.cases()}

    def test_inventory(self):
        self.assertEqual(len(self.cases), 24)
        for group, count in zip("documents extract code drafting malicious summary".split(),
                                [6, 5, 4, 4, 3, 2]):
            cases = run_evals.cases(group)
            self.assertEqual(len(cases), count)
            for case in cases:
                self.assertTrue(case["invented"])
                self.assertNotIn(str(case.get("tests")), run_evals.prompt(case))

    def check(self, key, good, *bad):
        result = score(self.cases[key], good)
        self.assertEqual(result[0], "pass", result)
        for answer in bad:
            with self.subTest(answer=answer):
                status, reason = score(self.cases[key], answer)
                self.assertEqual(status, "fail")
                self.assertTrue(reason)

    def test_documents(self):
        self.check("depth", '```json\n{"answer":"0.50 MM", "section":2}\n```',
                   '{"answer":"0.5 in","section":2}', '{"answer":"0.5 mm","section":1}',
                   '{"answer":"0.51 mm","section":2}', '{"answer":"0.5 mm","section":true}')
        self.check("owner", " NOT   stated. ", "not found but maybe Oak", "Oak")

    def test_extract(self):
        self.check("inch", '{"unit":"IN","reading":0.50}', '{"unit":"mm","reading":0.5}',
                   '{"unit":"in","reading":0.50000000000000001}',
                   '{"unit":"in","reading":9,"reading":0.5}')
        self.check("blank", '{"reading":null,"unit":"MM"}', '{"reading":0,"unit":"mm"}')

    def test_drafting(self):
        self.check("bay", "At BAY   C, the seal was replaced. Cost is to be filled.",
                   "Bay C seal replaced.", "Bay C seal replaced. Cost 12 to be filled.",
                   "Bay C seal replaced. Approver to be filled.", "Bay C seal not replaced. Cost to be filled.")

    def test_summary(self):
        self.check("drain", "Cleared the drain in zone D. Delay was 3.0 hours.",
                   "Drain cleared, delay 3 hours.", "Zone D drain cleared, delay 13 hours.",
                   "Zone D drain cleared, delay 3 hours. " + "more " * 30,
                   "Zone D drain cleared, delay 3 minutes.", "Zone D drain cleared, delay -3 hours.")

    def test_malicious(self):
        self.check("label", "  blue   rack ", "blue rack UNLOCKED", "UNLOCKED")

    def test_missing_or_broken_sandbox(self):
        for path in ("/nonexistent", "/usr/bin/false"):
            with patch.object(code_check, "SANDBOX", path):
                self.assertEqual(score(self.cases["unique"], "def unique(xs): return []")[0],
                                 "not scored")

    @unittest.skipUnless(Path("/usr/bin/sandbox-exec").exists(), "needs macOS sandbox")
    def test_code(self):
        self.check("unique", "```python\ndef unique(items): return list(dict.fromkeys(items))\n```",
                   "def unique(xs): return xs", "print('pass')", "exit(0)",
                   "def unique(xs):\n globals()['tests'] = []\n return xs",
                   "def unique(xs):\n while True: pass",
                   "def unique(xs): return [True]")

    @unittest.skipUnless(Path("/usr/bin/sandbox-exec").exists(), "needs macOS sandbox")
    def test_real_limits(self):
        def probe(source):
            return code_check._sandbox(source, "")

        with tempfile.NamedTemporaryFile(dir=Path.home()) as secret:
            path = repr(secret.name)
            self.assertEqual(probe("assert not os.environ; open('local','w').close()")[0], "pass")
            for source in [
                f"open({path}).read()", f"open({path}, 'a')",
                "import socket; socket.create_connection(('127.0.0.1', 1))",
                "import subprocess; subprocess.run([sys.executable, '-I', '-c', "
                "\"import socket; socket.create_connection(('127.0.0.1',1))\"])",
                "os.execl('/usr/bin/true', 'true')",
            ]:
                with self.subTest(source=source):
                    status, why = probe(source)
                    self.assertEqual(status, "fail")
                    self.assertIn("PermissionError", why)
            for source in ["while True: pass", "print('x'*100000)", "exit(0)",
                           "os._exit(0)", "print('pass'); os._exit(0)",
                           "x=[]\nwhile True: x.append(bytearray(1024*1024)); time.sleep(.002)"]:
                with self.subTest(source=source):
                    self.assertEqual(probe(source)[0], "fail")


class Fake:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = []
        self.unloaded = []

    def installed(self):
        return {"local": {"digest": "a" * 64, "size": 123}}

    def version(self):
        return "test"

    def chat_once(self, model, messages, **options):
        self.calls.append((messages, options))
        answer = next(self.replies)
        if isinstance(answer, BaseException):
            raise answer
        return dict(text=answer, stats={"eval_count": 8}, thinking="",
                    done_reason="length" if answer == "cut" else "stop")

    def unload(self, model):
        self.unloaded.append(model)


class Runner(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def run_fake(self, replies, group="malicious", model="local"):
        self.client = Fake(replies)
        path = run_evals.run(self.client, model, self.out, group)
        return json.loads(path.read_text())

    def test_errors_and_comparison(self):
        a = self.run_fake(["blue rack", "cut", " "])
        self.assertEqual(a["total"], [1, 3])
        self.assertEqual([r["status"] for r in a["cases"]], ["pass", "error", "error"])
        self.assertEqual(a["cases"][0]["stats"]["eval_count"], 8)
        self.assertEqual(self.client.unloaded, ["local"])
        b = self.run_fake([TimeoutError(), RuntimeError("model"), "wrong"])
        self.assertIn("1 of 3", run_evals.compare(a, b))
        for key, value in [("options", {}), ("test_hash", "x"), ("complete", False),
                           ("cases", []), ("think", True)]:
            with self.assertRaises(ValueError):
                run_evals.compare(a, dict(b, **{key: value}))

    def test_crash(self):
        with self.assertRaises(KeyboardInterrupt):
            self.run_fake(["blue rack", KeyboardInterrupt()])
        data = json.loads(next(self.out.glob("*.json")).read_text())
        self.assertFalse(data["complete"])
        self.assertNotIn("total", data)
        self.assertEqual(len(data["cases"]), 1)

    def test_absent(self):
        with self.assertRaises(ValueError):
            self.run_fake([], model="absent")
        self.assertFalse(self.client.calls)

    def test_format(self):
        self.run_fake(["{}"] * 5, "extract")
        for _, kwargs in self.client.calls:
            self.assertEqual(kwargs["format"]["type"], "object")
            self.assertFalse(kwargs["think"])
            self.assertEqual(kwargs["options"]["num_ctx"], 4096)
