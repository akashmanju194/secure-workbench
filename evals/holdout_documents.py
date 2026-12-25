"""A second, independent set of invented documents and questions for Ask documents, kept apart from development.

    python3 -m evals.holdout_documents --write                 writes the documents into evals/holdout_documents/
    python3 -m evals.holdout_documents --url http://127.0.0.1:11435

The documents and the ten questions were written and committed before the first run, without changing the
app for them, so the first score is a held-out score. Every later run is saved too, with its own file, and
never replaces the first.

The documents are invented and say so on every page. On purpose they hold:

- two revisions of the same manual, both imported. Revision 3 is older and gives other values; revision 4
  says it supersedes revision 3;
- equipment tags that differ by one swapped digit (E-310 and E-301, PSV-4410 and PSV-4401);
- values that are close to the right one on the same page (9 and 6 months, 18.5 and 26 bar(g), 3,000 and
  3,500 uS/cm, 12.4 and 11.8 bar(g));
- three questions with no answer: one about a value given only for the other tag, one about a date the
  register gives only for the other valve, and one about an approver recorded as "to be filled".

The run imports the four files into an empty library in a new temporary folder and marks every answer in the
same way as evals/run_documents.py, whose code it uses. Results go to evals/results/document-review-*.json.
"""

import argparse
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict

from evals import run_documents
from evals.make_documents import pdf, text_file

FOLDER = Path(__file__).resolve().parent / "holdout_documents"
QUESTIONS = FOLDER / "questions.json"
RESULTS = Path(__file__).resolve().parent / "results"

REVISION_4 = [
    ["Heat exchanger manual, revision 4 (invented)", "",
     "1 Scope",
     "This manual covers the shell and tube heat exchangers E-310 and E-301 at the invented North Yard unit.",
     "Revision 4, issued on 9 November 2026. It supersedes revision 3 and adds exchanger E-301.",
     "Approved by: to be filled", "",
     "2 Isolation",
     "Isolate both the shell side and the tube side, drain them and vent them before a cover is opened."],
    ["3 Cleaning intervals",
     "Exchanger E-310 (overhead condenser, invented): clean the tube bundle every 9 months.",
     "Exchanger E-301 (feed preheater, invented): clean the tube bundle every 6 months.",
     "Clean sooner if the approach temperature rises by more than 5 C.", "",
     "3.1 Changes from revision 3",
     "Revision 3 set 12 months for E-310. Fouling records showed this was too long."],
    ["4 Test pressures",
     "E-310 shell side: hydrotest at 18.5 bar(g).",
     "E-310 tube side: hydrotest at 26 bar(g).",
     "Hold each test pressure for 30 minutes with no visible leak.", "",
     "4.1 Tube plugging",
     "Plug a tube when its wall loss exceeds 40 % of the original thickness.",
     "No more than 8 % of the tubes in a bundle may be plugged. Beyond that the bundle is replaced."],
    ["5 Gaskets and bolts",
     "Fit a new spiral wound gasket every time a channel cover is opened.",
     "Channel cover bolts: tighten to 95 Nm in a cross pattern, in three passes.", "",
     "6 Records",
     "Record each cleaning and each test in the exchanger log, with the date and the readings."],
]

REVISION_3 = [
    ["Heat exchanger manual, revision 3 (invented)", "",
     "1 Scope",
     "This manual covers the shell and tube heat exchanger E-310 at the invented North Yard unit.",
     "Revision 3, issued on 4 February 2025."],
    ["3 Cleaning intervals",
     "Exchanger E-310 (overhead condenser, invented): clean the tube bundle every 12 months."],
    ["4 Test pressures",
     "E-310 shell side: hydrotest at 17.5 bar(g).",
     "E-310 tube side: hydrotest at 26 bar(g)."],
]

VALVES = [
    ["Relief valve register (invented)", "",
     "PSV-4410 (protects separator V-44, invented)",
     "Set pressure: 12.4 bar(g).",
     "Earlier setting: 11.8 bar(g), changed in March 2025 after the separator was rerated.",
     "Last test: 14 January 2026.",
     "Next test due: 3 June 2027."],
    ["PSV-4401 (protects drum V-40, invented)",
     "Set pressure: 14.2 bar(g).",
     "Last test: 3 June 2026.",
     "Bench test done in the workshop. The valve lifted within 2 % of its set pressure."],
]

BOILER = [
    ["# Boiler water limits (invented)", "",
     "## 1 Scope",
     "These limits apply to the invented package boiler B-12. Sample the boiler water once per shift.", "",
     "## 2 Conductivity",
     "Start the blowdown when the conductivity reaches 3,000 uS/cm.",
     "The boiler water conductivity must never exceed 3,500 uS/cm. Above it, reduce the firing rate."],
    ["## 3 Chemistry",
     "Keep the boiler water pH between 10.5 and 11.5.",
     "Keep the phosphate between 20 and 40 mg/l."],
]


def documents() -> Dict[str, bytes]:
    return {"heat_exchanger_manual_rev4.pdf": pdf(REVISION_4, "Heat exchanger manual rev 4 (invented)"),
            "heat_exchanger_manual_rev3.pdf": pdf(REVISION_3, "Heat exchanger manual rev 3 (invented)"),
            "relief_valve_register.txt": text_file(VALVES),
            "boiler_water_limits.md": text_file(BOILER)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://127.0.0.1:11435")
    parser.add_argument("--write", action="store_true", help="only write the documents into evals/holdout_documents/")
    args = parser.parse_args()
    if args.write:
        FOLDER.mkdir(exist_ok=True)
        for name, data in documents().items():
            (FOLDER / name).write_bytes(data)
            print(f"Wrote {FOLDER / name}")
        return 0
    # The development run's code, with these documents and questions in place of its own.
    run_documents.documents, run_documents.QUESTIONS = documents, QUESTIONS
    with tempfile.TemporaryDirectory(prefix="document-review-") as folder:
        report = run_documents.run(args.url, Path(folder))
    report["set"] = "holdout: evals/holdout_documents/"
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"document-review-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    s = report["summary"]
    print(f"\n{s['right']} of {s['total']} right: {s['answered_right']} of {s['answerable']} answered right, "
          f"{s['missing_reported']} of {s['unanswerable']} reported as missing. {s['references_ok']} of {s['references']} "
          f"references open the right page and check. Wrong answers given: {s['invented_answers']}.\n"
          f"Right page first of {s['answerable']}: combined {s['expected_page_first']['combined']}, keyword alone "
          f"{s['expected_page_first']['keyword']}, meaning alone {s['expected_page_first']['meaning']}.\nSaved {out}")
    return 0 if s["right"] == s["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
