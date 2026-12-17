"""Takes sheets through the whole app with the real models, with no person to help.

    python3 -m evals.run_jobs                              the development and handwritten sheets
    python3 -m evals.run_jobs --folder F --answers A.json  any other set, such as the unseen one

Every value is confirmed exactly as the app read it. None is corrected. A doubtful value
is ticked as compared, because that is what confirming as read means. No flag from the
checks is answered, so a sheet with one stops, as it must.

How a sheet is marked. These rules were written before the unseen sheets were opened:

- finished correctly: the sheet has no expected flag, every value matches the sheet, all three
  files were made, and the words, both Word tables, the Excel inputs, its live formulas and its
  plain results hold the true readings and the results that evals/second_formula.py gives for
  them. The app does not use that file.
- stopped correctly: the app made no note and asked, every misread value was flagged, and either
  every expected flag was raised (a stain and an empty cell count as the same, and so do capital
  and small letters in a point name) or the sheet has none but a value was misread.
- anything else is wrong. That includes a note with a misread value, even a doubtful one, a stop
  with a misread value that was not flagged, and a stop on a sheet that was read without a
  mistake and has no expected flag.

A misread value counts as flagged if that value was marked doubtful or had a flag. A sheet that
breaks the app or runs past the time limit is wrong, and the run goes on with the next one. If
two points have the same name, an expected flag on either of them counts.
"""

import argparse
import hashlib
import io
import json
import math
import subprocess
import tempfile
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import openpyxl
from docx import Document
from fastapi.testclient import TestClient

from evals.run_scans import answers, as_text, wrong_values
from evals.second_formula import second_formula
from server import note
from server.app import create_app
from server.readings import plain
from server.tools.checks import METHOD_LABEL
from tests.sheet_formulas import Sheet

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
TIME_LIMIT = 15 * 60  # Seconds for one step of the app, which takes about two minutes.


def sheets_in(folder, path):
    return [{"id": s["id"], "file": folder / Path(s["file"]).name, "expected_flags": s["expected_flags"], "sheet": as_text(s)}
            for s in json.loads(path.read_text(encoding="utf-8"), parse_float=str)["sheets"]]


def wait(client, job):
    began, asked = time.monotonic(), False
    while True:
        view = client.get(f"/api/inspections/{job}").json()
        if not view.get("busy"):
            if asked:
                raise TimeoutError(f"The app was stopped after {TIME_LIMIT} seconds.")
            return view
        if time.monotonic() - began > TIME_LIMIT and not asked:
            client.post(f"/api/inspections/{job}/stop")
            asked = True
        if time.monotonic() - began > TIME_LIMIT + 60:
            raise TimeoutError(f"The app was still busy a minute after it was told to stop at {TIME_LIMIT} seconds.")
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
    return [{**row, "loss": str(Decimal(row["previous"]) - Decimal(row["current"])),
             **second_formula(first=None, first_date=None, previous=number(row["previous"]), previous_date=header["previous_date"],
                              current=number(row["current"]), current_date=header["current_date"],
                              required=number(header["required_thickness"]))} for row in sheet["rows"]]


def agrees(shown, wanted):
    """Whether a cell holds what it should. Numbers are compared by value, so that 15.10 equals 15.1."""
    try:
        return math.isclose(float(shown), float(wanted), rel_tol=1e-9, abs_tol=1e-9)
    except (TypeError, ValueError):
        return shown == wanted


def differs(name, shown, wanted):
    """Every cell of a table that is not what it should be."""
    if len(shown) != len(wanted) or any(len(a) != len(b) for a, b in zip(shown, wanted)):
        return [f"the size of the {name}"]
    return [f"{b!r} in the {name}, which shows {a!r}" for one, other in zip(shown, wanted) for a, b in zip(one, other) if not agrees(a, b)]


def wrong_in_files(sheet, words, files):
    """What in the finished files does not match the sheet and the second formula. The sheet must hold the true values."""
    by_kind = {name.rsplit(".")[-1]: data for name, data in files.items()}
    if set(by_kind) != {"docx", "xlsx", "txt"}:
        return ["a file is missing"]
    header, unit, true, wrong = sheet["header"], sheet["header"]["unit"], true_results(sheet), []
    missing, no_limit = "Not on the sheet", "No loss, so no limit"

    # The words: every number in an allowed phrase, and the phrases that matter are there.
    wrong += note.number_problems(words, sheet, true, [], None)
    found = note.gaps(sheet, true, [])
    for part, names in note.NEEDED.items():
        wrong += [f"the words \"{found[name][1]}\" in the note" for name in names if name in found and found[name][1].lower() not in words[part].lower()]

    # Word
    document = Document(io.BytesIO(by_kind["docx"]))
    tables = [[[c.text for c in r.cells] for r in t.rows] for t in document.tables]
    tables = [t for t in tables if t[0][0] == "Point"]
    lines = [p.text for p in document.paragraphs]
    readings = [["Point", "Location", *(f"{name} ({unit})" for name in ("Nominal", "Previous", "Current", "Loss"))]]
    readings += [[r["point_id"], r["location"] or missing, r["nominal"] or missing, r["previous"], r["current"], r["loss"]] for r in true]
    results = [["Point", f"Short-term rate ({unit}/yr)", f"Long-term rate ({unit}/yr)", "Rate used", "Remaining life (years)"]]
    results += [[r["point_id"], note.rate_text(r["short_term"], unit), "Not available", "Short-term", note.life_text(r["remaining_years"]) or no_limit] for r in true]
    if len(tables) != 2:
        wrong.append("the number of tables in the Word file")
    else:
        wrong += differs("readings in the Word file", tables[0], readings) + differs("results in the Word file", tables[1], results)
    wrong += [f"the {name} in the Word file" for name, text in words.items() if text not in lines]
    everything = "\n".join(lines + [c for t in document.tables for r in t.rows for c in [c.text for c in r.cells]])
    for part in [METHOD_LABEL, f"Required minimum: {header['required_thickness']} {unit}."]:
        if part not in everything:
            wrong.append(f"\"{part}\" in the Word file")

    # Excel: the inputs, the live formulas and the plain results
    book = openpyxl.load_workbook(io.BytesIO(by_kind["xlsx"]))
    calc, app = book["Calculation"], book["App results"]
    live, last = Sheet(calc), calc.max_row
    inputs = [[live.value(f"C{n}")] for n in range(3, 8)]
    days = lambda field: date.fromisoformat(header[field]).toordinal()
    wrong += differs("inputs in the Excel file", inputs, [[days("previous_date")], [days("current_date")], ["Not known"], [header["required_thickness"]], [365.25]])
    heading = ["Point", "Location", *(f"{name} ({unit})" for name in ("Nominal", "Previous", "Current", "Loss")),
               *(f"{name} rate ({unit}/yr)" for name in ("Short-term", "Long-term")), f"Rate used ({unit}/yr)", "Remaining life (years)"]
    life = lambda r: no_limit if r["remaining_years"] is None else r["remaining_years"]
    wrong += differs("calculation in the Excel file", [[live.value(f"{c}{n}") for c in "ABCDEFGHIJ"] for n in range(9, last + 1)], [heading] + [
        [r["point_id"], r["location"] or missing, r["nominal"] or missing, r["previous"], r["current"], r["loss"], r["short_term"], "Not available",
         r["governing"], life(r)] for r in true])
    if any(calc[f"{c}{n}"].data_type != "f" for c in "FGHIJ" for n in range(10, last + 1)):
        wrong.append("a live formula in the Excel file")
    wrong += differs("app results in the Excel file", [[c.value for c in r[:6]] for r in app.iter_rows(min_row=5)], [
        [r["point_id"], r["location"] or missing, r["short_term"], "Not available", r["governing"], life(r)] for r in true])
    if any(METHOD_LABEL not in [c.value for r in page.iter_rows() for c in r] for page in book):
        wrong.append("the label about the method in the Excel file")

    # The log
    log = by_kind["txt"].decode("utf-8")
    if METHOD_LABEL not in log or any(hashlib.sha256(by_kind[kind]).hexdigest() not in log for kind in ("docx", "xlsx")):
        wrong.append("the label or a fingerprint in the log")
    return wrong


def checked_files(sheet, words, files):
    try:
        return wrong_in_files(sheet, words, files)
    except Exception as problem:  # A file that cannot be opened or worked out is a wrong file.
        return [f"a file that cannot be checked ({type(problem).__name__}: {problem})"]


def flag_name(kind, point, field):
    """A stain and an empty cell are the same problem, and so are P1 and p1."""
    if kind == "unreadable" or (kind == "required_thickness_missing" and field == "required_thickness"):
        kind = "missing"
    return kind, plain(point), field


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
    wanted = {flag_name(f["type"], f["point_id"], f["field"]) for f in one["expected_flags"]}
    raised = {flag_name(*flag) for flag in flags}
    result = {"read": read, "misread": misread, "flags": flags, "doubtful": len(read_view["doubts"]), "missing_flags": sorted(map(str, wanted - raised))}
    if view["phase"] == "done":
        # With nothing misread, the sheet as read holds the true values, with its own capitals and decimals.
        wrong = [] if wanted or misread else checked_files(read, view["words"], files)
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
    out = RESULTS / datetime.now(timezone.utc).strftime(f"{args.name}-%Y%m%dT%H%M%SZ.json")
    report = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit, "uncommitted_changes": bool(changed),
              "rules": __doc__, "sheets": []}
    print(f"Commit {commit[:7]}{', with changes that are not committed' if changed else ''}")
    with tempfile.TemporaryDirectory() as folder:
        client = TestClient(create_app(Path(folder) / "jobs.db"), base_url="http://127.0.0.1:8080")
        for one in sheets:
            try:
                result = run_one(client, one, args.keep)
            except Exception as problem:
                result = {"id": one["id"], "outcome": "broke down", "correct": False, "why": f"{type(problem).__name__}: {problem}",
                          "misread": [], "flags": [], "seconds": {}}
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
