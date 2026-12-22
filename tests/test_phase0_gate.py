"""Phase 0 gate: no outside requests when the app opens, no scripted answers.

Each pattern below was found in the demo-v0 code. This file is the only place
where they are allowed to appear.
"""

import io
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
BINARY_TYPES = {".png", ".jpg"}

SCRIPTED = [
    r"11-E-102B", r"11-P-101", r"MOV-101", r"NRV-101", r"HCU-MOC", r"11-HC-204",
    r"Hydrocracker", r"Bottom Sump", r"mini-turnaround",
    r"btnScenario", r"run_agentic_workflow", r"1\.05 years",
]
INVENTED = [
    r"A\. ?K\. Sharma", r"V\. ?S\. Raman", r"Mukherjee", r"R\. ?C\. Verma", r"M\. ?K\. Sen",
    r"IOCL", r"IRPC", r"Indian Refining", r"(?<![\d.])48\.5(?!\d)", r"OISD", r"7\.1\.2\(c\)",
    r"Retire in Next Shutdown", r"SAFE ?/ ?COMPLIANT", r"CRITICAL ?/ ?RETIRE", r"Continue Service",
    r"API[ _-]?570", r"B31\.3", r"thermal relief", r"RESTRICTED //", r"SECURITY GRADE",
]
FALSE_CLAIMS = [
    r"simulation_mode", r"simulation fallback", r"100% ?(verified|on-prem|air|self|local)",
    r"mathematically", r"production-ready", r"cryptographic", r"air-?gap", r"zero[- ](wan[- ])?egress",
    r"0 bytes", r"sovereign", r"leak_risk", r"military|defen[cs]e",
]


# A web address, or one that starts with // and so borrows the page's own scheme.
OUTSIDE = re.compile(r"""(?:https?:|wss?:|["'(=]\s*)//[^\s"'<>)]+""", re.IGNORECASE)


def product_files():
    """Every text file Git tracks or would add, except this one."""
    listing = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\0")
    paths = [ROOT / name for name in listing if name]
    return [p for p in paths if p.is_file() and p.suffix not in BINARY_TYPES and p != Path(__file__).resolve()]


def text_of(path):
    """The text of a file. An Excel file is searched by the values in its cells, one cell to a line."""
    if path.suffix == ".xlsx":
        import openpyxl
        book = openpyxl.load_workbook(path)
        return "\n".join(str(c.value) for page in book for line in page.iter_rows() for c in line if c.value is not None)
    return path.read_text(encoding="utf-8")


def find(patterns, skip=()):
    hits = []
    for path in product_files():
        if str(path.relative_to(ROOT)) in skip:
            continue
        for number, line in enumerate(text_of(path).splitlines(), 1):
            for pattern in patterns:
                if re.search(pattern, line, re.IGNORECASE):
                    hits.append(f"{path.relative_to(ROOT)}:{number}: {pattern}")
    return hits


class Phase0Gate(unittest.TestCase):
    def test_files_are_actually_searched(self):
        names = {str(p.relative_to(ROOT)) for p in product_files()}
        self.assertLessEqual({"server/app.py", "static/index.html", "static/icon.svg", "README.md", "AGENTS.md",
                              "evals/scans/dev_answers.json", "research/refinery_task_map.csv"}, names)

    def test_no_scripted_answers(self):
        self.assertEqual([], find(SCRIPTED))

    def test_no_invented_facts(self):
        self.assertEqual([], find(INVENTED))

    def test_no_false_claims(self):
        # The task map quotes public job descriptions, which are not claims about this product.
        self.assertEqual([], find(FALSE_CLAIMS, skip={"research/refinery_task_map.csv"}))

    def test_page_names_no_outside_address(self):
        outside = []
        for path in (ROOT / "static").rglob("*"):
            if path.is_file() and path.suffix not in BINARY_TYPES:
                # The SVG namespace is a label. Browsers never fetch it.
                text = path.read_text(encoding="utf-8").replace('xmlns="http://www.w3.org/2000/svg"', "")
                outside += [f"{path.name}: {m}" for m in OUTSIDE.findall(text)]
        self.assertEqual([], outside)

    def test_outside_addresses_are_recognised(self):
        for text in ['fetch("HTTPS://example.invalid/a")', "<img src=//example.invalid/a>", 'src="//example.invalid/a"',
                     "url(//example.invalid/a)", "ws://example.invalid"]:
            self.assertTrue(OUTSIDE.search(text), text)
        self.assertIsNone(OUTSIDE.search("x = 1; // a comment"))

    def test_model_server_starts_local_and_keeps_no_copies(self):
        # Since Phase 3 the launcher starts the model server inside the sandbox, with these settings.
        from server import launch
        with mock.patch.object(launch, "listeners", side_effect=[[], [4321]]), \
                mock.patch.object(launch, "ollama_binary", return_value=Path("/bin/sh")), \
                mock.patch.object(launch.confinement, "is_sandboxed", return_value=True), \
                mock.patch.object(launch, "write_profile"), mock.patch.object(launch.subprocess, "Popen") as popen:
            popen.return_value.poll.return_value = None
            launch.start_ollama(11434, log=io.BytesIO())
        env = popen.call_args.kwargs["env"]
        for name, value in [("OLLAMA_HOST", "127.0.0.1:11434"), ("OLLAMA_NO_CLOUD", "1"), ("OLLAMA_KV_CACHE_DISK_SIZE", "0"),
                            ("OLLAMA_MAX_LOADED_MODELS", "1")]:
            self.assertEqual(value, env[name])
        self.assertEqual("/usr/bin/sandbox-exec", popen.call_args.args[0][0])

    def test_old_files_are_gone(self):
        gone = [
            "server/agent.py", "data/sop_knowledge_base", "data/sample_scans",
            "PROMETHEUS_Synopsis.docx", "PROMETHEUS_Synopsis.md", "generate_synopsis_doc.py",
        ]
        self.assertEqual([], [name for name in gone if (ROOT / name).exists()])


if __name__ == "__main__":
    unittest.main()
