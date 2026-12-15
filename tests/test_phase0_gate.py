"""Phase 0 gate: no outside requests when the app opens, no scripted answers.

Each pattern below was found in the demo-v0 code. This file is the only place
where they are allowed to appear.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCT_DIRS = ["server", "static", "config", "data", "scripts"]
PRODUCT_FILES = ["README.md", "run.sh"]
TEXT_TYPES = {".py", ".js", ".html", ".css", ".yaml", ".yml", ".md", ".txt", ".sh", ".json", ".csv"}

SCRIPTED = [
    r"11-E-102B", r"11-P-101", r"MOV-101", r"NRV-101", r"HCU-MOC", r"11-HC-204",
    r"Hydrocracker", r"Bottom Sump", r"mini-turnaround",
    r"btnScenario", r"run_agentic_workflow", r"1\.05 years",
]
INVENTED = [
    r"A\. ?K\. Sharma", r"V\. ?S\. Raman", r"Mukherjee", r"R\. ?C\. Verma", r"M\. ?K\. Sen",
    r"IOCL", r"IRPC", r"Indian Refining", r"48\.5", r"OISD", r"7\.1\.2\(c\)",
    r"Retire in Next Shutdown", r"SAFE / COMPLIANT",
]
FALSE_CLAIMS = [
    r"simulation_mode", r"simulation fallback", r"100% ?(verified|on-prem|air|self|local)",
    r"mathematically", r"production-ready", r"cryptographic", r"air-?gap", r"zero[- ](wan[- ])?egress",
    r"0 bytes", r"sovereign", r"leak_risk", r"military|defen[cs]e",
]


def product_files():
    files = [ROOT / name for name in PRODUCT_FILES]
    for folder in PRODUCT_DIRS:
        files += [p for p in (ROOT / folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    return [p for p in files if p.exists()]


def find(patterns):
    hits = []
    for path in product_files():
        if path.suffix not in TEXT_TYPES:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for pattern in patterns:
                if re.search(pattern, line, re.IGNORECASE):
                    hits.append(f"{path.relative_to(ROOT)}:{number}: {pattern}")
    return hits


class Phase0Gate(unittest.TestCase):
    def test_files_are_actually_searched(self):
        names = {str(p.relative_to(ROOT)) for p in product_files()}
        self.assertLessEqual({"server/app.py", "static/index.html", "README.md"}, names)

    def test_no_scripted_answers(self):
        self.assertEqual([], find(SCRIPTED))

    def test_no_invented_facts(self):
        self.assertEqual([], find(INVENTED))

    def test_no_false_claims(self):
        self.assertEqual([], find(FALSE_CLAIMS))

    def test_page_names_no_outside_address(self):
        outside = []
        for path in (ROOT / "static").rglob("*"):
            if path.suffix in TEXT_TYPES:
                text = path.read_text(encoding="utf-8")
                outside += [f"{path.name}: {m}" for m in re.findall(r"""(?:https?:|wss?:|["'(])//[^\s"'<>)]+""", text)]
        self.assertEqual([], outside)

    def test_old_files_are_gone(self):
        gone = [
            "server/agent.py", "data/sop_knowledge_base", "data/sample_scans",
            "PROMETHEUS_Synopsis.docx", "PROMETHEUS_Synopsis.md", "generate_synopsis_doc.py",
        ]
        self.assertEqual([], [name for name in gone if (ROOT / name).exists()])


if __name__ == "__main__":
    unittest.main()
