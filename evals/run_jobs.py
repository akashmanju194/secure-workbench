"""Takes sheets through the whole app with the real models, with no person to help.

    python3 -m evals.run_jobs                              the development and handwritten sheets
    python3 -m evals.run_jobs --folder F --answers A.json  any other set, such as the unseen one

Every value is confirmed exactly as the app read it. None is corrected. A doubtful value
is ticked as compared, because that is what confirming as read means. No flag from the
checks is answered, so a sheet with one stops, as it must.

How a sheet is marked. These rules were written before the unseen sheets were opened:

- finished correctly: the sheet has no expected flag, every value matches the sheet, all three
  files were made, and the words, the Word tables and the Excel sheet hold the true readings
  and the results that evals/second_formula.py gives for them. The app does not use that file.
- stopped correctly: the app made no note and asked, every misread value was flagged, and either
  every expected flag was raised (a stain and an empty cell count as the same) or the sheet
  has none but a value was misread.
- anything else is wrong. That includes a note with a misread value, even a doubtful one, a stop
  with a misread value that was not flagged, and a stop on a sheet that was read without a
  mistake and has no expected flag.

A misread value counts as flagged if that value was marked doubtful or had a flag.
"""

import argparse
import io
import json
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import openpyxl
from docx import Document
from fastapi.testclient import TestClient

from evals.run_scans import answers, as_text, wrong_values
from evals.second_formula import second_formula
from server import note
from server.app import create_app

ROOT = Path(__file__).resolve().parent


def sheets_in(folder, path):
    return [{"id": s["id"], "file": folder / Path(s["file"]).name, "expected_flags": s["expected_flags"], "sheet": as_text(s)}
            for s in json.loads(path.read_text(encoding="utf-8"))["sheets"]]


def wait(client, job):
    while True:
        view = client.get(f"/api/inspections/{job}").json()
        if not view.get("busy"):
            return view
        time.sleep(0.5)


def run_one(client, one, keep):
    began = time.time()
    result = {"id": one["id"], "expected_flags": one["expected_flags"]}
    answer = client.post("/api/inspections", params={"name": one["file"].name}, content=one["file"].read_bytes())
    if answer.status_code != 200:
        return {**result, "outcome": "refused", "correct": False, "why": answer.text, "misread": [], "seconds": {}}
    view = wait(client, answer.json()["id"])
    read_view = view
    if view["phase"] == "confirm":
        checked = [k for k in view["open"] if k.startswith("doubtful:")]
        client.post(f"/api/inspections/{view['id']}/readings", json={"sheet": view["sheet"], "checked": checked, "version": view["version"]}).raise_for_status()
        view = wait(client, view["id"])
    if view["phase"] == "approve":
        client.post(f"/api/inspections/{view['id']}/decision",
                    json={"decision": "approve", "words": view["words"], "version": view["version"]}).raise_for_status()
        view = wait(client, view["id"])
    files = {made["name"]: client.get(f"/api/inspections/{view['id']}/files/{made['id']}").content for made in view["files"]}
    result.update(mark(one, read_view, view, files))
    if keep and files:
        place = keep / one["id"]
        place.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (place / name).write_bytes(data)
    seconds = {}
    for step in view["steps"]:
        if step["finished"]:
            name = step["name"] + (f" ({step['model']})" if step["model"] else "")
            took = datetime.fromisoformat(step["finished"]) - datetime.fromisoformat(step["started"])
            seconds[name] = round(seconds.get(name, 0) + took.total_seconds(), 1)
    return {**result, "seconds": seconds, "total_seconds": round(time.time() - began, 1),
            "drafts": sum(s["name"] == "draft" for s in view["steps"])}


def true_results(sheet):
    """What every result should be, worked out from the true values without the app's own formula."""
    header, number = sheet["header"], lambda value: None if value is None else float(value)
    return [{**row, **second_formula(first=None, first_date=None, previous=number(row["previous"]), previous_date=header["previous_date"],
                                     current=number(row["current"]), current_date=header["current_date"],
                                     required=number(header["required_thickness"]))} for row in sheet["rows"]]


def numbers(cells):
    """Cells as numbers, so that 15.10 equals 15.1. A cell that holds no number equals nothing."""
    found = []
    for cell in cells:
        try:
            found.append(float(cell))
        except ValueError:
            found.append(float("nan"))
    return found


def wrong_in_files(sheet, words, files):
    """What in the finished files does not match the true sheet and the second formula."""
    by_kind = {name.rsplit(".")[-1]: data for name, data in files.items()}
    if set(by_kind) != {"docx", "xlsx", "txt"}:
        return ["a file is missing"]
    true, unit, wrong = true_results(sheet), sheet["header"]["unit"], []
    rate, life = (lambda v: note.rate_text(v, unit)), (lambda v: "No loss, so no limit" if v is None else note.life_text(v))
    document = Document(io.BytesIO(by_kind["docx"]))
    tables = [[[c.text for c in r.cells] for r in t.rows] for t in document.tables]
    lines = [p.text for p in document.paragraphs]
    for row in true:
        loss = float(row["previous"]) - float(row["current"])
        values = [float(row["previous"]), float(row["current"]), loss]
        if not any(r[:1] == [row["point_id"]] and len(r) == 6 and all(abs(a - b) < 1e-9 for a, b in zip(numbers(r[3:]), values))
                   for t in tables for r in t):
            wrong.append(f"the readings of {row['point_id']} in the Word file")
        if not any(r == [row["point_id"], rate(row["short_term"]), "Not available", "Short-term", life(row["remaining_years"])] for t in tables for r in t):
            wrong.append(f"the results of {row['point_id']} in the Word file")
    wrong += [f"the {name} in the Word file" for name, text in words.items() if text not in lines]
    wrong += note.number_problems(words, sheet, [{**r, "loss": str(round(float(r["previous"]) - float(r["current"]), 5))} for r in true], [], None)
    book = openpyxl.load_workbook(io.BytesIO(by_kind["xlsx"]))
    typed = {r[0].value: [c.value for c in r] for r in book["Calculation"].iter_rows(min_row=10)}
    shown = {r[0].value: [c.value for c in r] for r in book["App results"].iter_rows(min_row=5)}
    close = lambda a, b: a == b if isinstance(a, str) or isinstance(b, str) else abs(a - b) < 1e-9
    for row in true:
        here, app = typed.get(row["point_id"]), shown.get(row["point_id"])
        if here is None or here[3:5] != [float(row["previous"]), float(row["current"])]:
            wrong.append(f"the readings of {row['point_id']} in the Excel file")
        years = "No loss, so no limit" if row["remaining_years"] is None else row["remaining_years"]
        if app is None or not all(close(a, b) for a, b in zip([app[2], app[4], app[5]], [row["short_term"], row["governing"], years])):
            wrong.append(f"the results of {row['point_id']} in the Excel file")
    if len(typed) != len(true) or len(shown) != len(true):
        wrong.append("the number of points in the Excel file")
    return wrong


def mark(one, read_view, view, files):
    """Applies the rules above."""
    read = read_view["sheet"]
    if read is None:
        return {"outcome": "not read", "correct": False, "why": view["message"], "misread": [], "flags": []}
    flags = [(f["type"], f["point_id"], f["field"]) for f in read_view["flags"]]
    marked = {(f["row"], f["field"]) for f in read_view["flags"]} | {(d["row"], d["field"]) for d in read_view["doubts"]}
    misread = wrong_values(one["sheet"], read)[0]
    for wrong in misread:
        wrong["flagged"] = (wrong["row"], wrong["field"]) in marked
    same_kind = lambda kind: "missing" if kind == "unreadable" else kind
    wanted = {(same_kind(f["type"]), f["point_id"], f["field"]) for f in one["expected_flags"]}
    raised = {(same_kind(kind), point, field) for kind, point, field in flags}
    result = {"misread": misread, "flags": flags, "doubtful": len(read_view["doubts"]), "missing_flags": sorted(map(str, wanted - raised))}
    if view["phase"] == "done":
        wrong = [] if wanted or misread else wrong_in_files(one["sheet"], view["words"], files)
        why = ("a note was made although the sheet has a problem" if wanted else "a value was misread" if misread
               else "wrong in the files: " + "; ".join(wrong) if wrong else "")
        return {**result, "outcome": f"finished ({one['sheet']['header']['equipment_tag']})", "correct": not why, "why": why}
    if view["phase"] != "confirm":
        return {**result, "outcome": view["phase"], "correct": False, "why": view["message"]}
    why = ("an expected flag was not raised" if wanted - raised else "a misread value was not flagged" if not all(w["flagged"] for w in misread)
           else "" if wanted or misread else "the sheet has no problem and was read without a mistake")
    return {**result, "outcome": "stopped to ask", "correct": not why, "why": why}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--only", help="one sheet")
    parser.add_argument("--name", default="jobs", help="start of the name of the result file")
    parser.add_argument("--keep", type=Path, help="keep the Word, Excel and log files here")
    args = parser.parse_args()
    git = lambda *words: subprocess.run(["git", *words], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    commit, changed = git("rev-parse", "HEAD"), git("status", "--porcelain", "--untracked-files=no")
    sheets = sheets_in(args.folder, args.answers) if args.folder else answers()
    sheets = [s for s in sheets if args.only in (None, s["id"])]
    out = ROOT / "results" / datetime.now(timezone.utc).strftime(f"{args.name}-%Y%m%dT%H%M%SZ.json")
    report = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit, "uncommitted_changes": bool(changed),
              "rules": __doc__, "sheets": []}
    print(f"Commit {commit[:7]}{', with changes that are not committed' if changed else ''}")
    with tempfile.TemporaryDirectory() as folder:
        client = TestClient(create_app(Path(folder) / "jobs.db"), base_url="http://127.0.0.1:8080")
        for one in sheets:
            result = run_one(client, one, args.keep)
            report["sheets"].append(result)
            out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"{one['id']:16}{'right' if result['correct'] else 'WRONG':7}{result['outcome']:26}{result.get('total_seconds', 0):6} s  "
                  f"{result['why'] or ''}", flush=True)
            for wrong in result["misread"]:
                print(f"    {wrong['point'] or 'heading'} {wrong['field']}: {wrong['true']} read as {wrong['read']}, "
                      f"{'flagged' if wrong['flagged'] else 'NOT FLAGGED'}", flush=True)
    good, misread = sum(s["correct"] for s in report["sheets"]), [w for s in report["sheets"] for w in s["misread"]]
    print(f"{good} of {len(report['sheets'])} correct. {len(misread)} values misread, {sum(not w['flagged'] for w in misread)} of them not flagged.")
    print("Saved", out)


if __name__ == "__main__":
    main()
