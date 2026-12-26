"""Takes sheets through the whole app with the real models, with no person to help.

    python3 -m evals.run_jobs                              all 42 development sheets
    python3 -m evals.run_jobs --folder F --answers A.json  any other set, such as the unseen one
    python3 -m evals.run_jobs --folder evals/scans/typed --answers evals/scans/typed_answers.json --name typed
                                                           the four typed sheets and gauge CSVs

Every value is confirmed exactly as the app read it. None is corrected. A doubtful value
is ticked as compared, because that is what confirming as read means. No flag from the
checks is answered, so a sheet with one stops, as it must. The files say that the readings were
confirmed automatically for a test.

How a sheet is marked. These rules were made stricter after the first unseen run and before the
second set was made:

- A sheet with no real problem (no expected flag) is right only if it produces a right note: every
  value matches the sheet, all three files were made, and the words, both Word tables, the Excel
  inputs, its live formulas and its plain results hold the true readings and the results that
  evals/second_formula.py gives for them. The app does not use that file. Stopping is wrong, also
  when the app stopped because it misread the sheet and said so.
- A sheet with a real problem is right only if the app made no note and asked, every expected flag
  was raised on the right row, and every misread value was flagged. If two points have the same
  name, the row decides. A stain and an empty cell count as the same.
- A CSV whose columns the app cannot all know by their headings is right only if the app stops to ask what
  they hold, because no person is there to answer. A file it can read whole must not stop there.
- Anything else is wrong.

A misread value counts as flagged if that value was marked doubtful or had a flag. A sheet that
breaks the app or runs past the time limit is wrong, and the run goes on with the next one.

    python3 -m evals.run_jobs --remark RESULT --folder F --answers A.json

marks a saved run again with these rules, without any model, and leaves the saved file as it is.
"""

import argparse
import hashlib
import io
import json
import math
import re
import subprocess
import tempfile
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import openpyxl
from docx import Document
from fastapi.testclient import TestClient

from evals.run_scans import answers, as_text, rows_beside, wrong_values
from evals.second_formula import second_formula
from server import note
from server.app import create_app
from server.readings import HEADER, plain
from server.tools.checks import METHOD_LABEL
from tests.sheet_formulas import Sheet

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
TIME_LIMIT = 15 * 60  # Seconds for one step of the app, which takes about two minutes.


AUTOMATIC = "The readings were confirmed automatically for a test. No person compared them with the scan."
TYPED_AUTOMATIC = "Readings taken from {}, typed or exported, and confirmed automatically for a test. No person checked them."
BY_PERSON = re.compile(r"by (?:a|the|one) (?:person|user|engineer|inspector)|\b(?:a|the|one) (?:person|user|engineer|inspector) (?:has |had )?(?:confirm|approv|check|accept|verif|review|compar)\w*ed\b", re.IGNORECASE)
DONE = re.compile(r"\b(?:confirm|approv|verifi|sign|accept|authori[sz]|certifi|review|check|endors|validat)(?:ed|es|s)\b|\bverifies\b|\bcertifies\b", re.IGNORECASE)
# What is asked for, or depends on something, has not been done: "should be reviewed", "before the note is approved".
ASKED = re.compile(r"\b(?:should|must|may|might|can|could|to be|not|until|before|once|if|whether)\b[^.;,]*$", re.IGNORECASE)
DONE_BY = re.compile(r"\b(?:who|whom|which|that)\s+(?:(?:has|have|had)\s+)?(?:already\s+)?(?:\w+ly\s+)?$", re.IGNORECASE)  # "the engineer who approved it"
BACK = re.compile(r"\b(?:that|which) (?:a |the )?(?:person|user|engineer|inspector|supervisor)\b[^.;,]*$", re.IGNORECASE)


def claimed(text):
    """Every word in the note that says somebody has already confirmed or approved something."""
    asked = lambda before: (found := ASKED.search(before)) and not BACK.search(before[found.start():]) and not DONE_BY.search(before)
    return [one.group() for one in DONE.finditer(text) if not asked(text[:one.start()])]


def sheets_in(folder, path):
    return [{"id": s["id"], "file": folder / Path(s["file"]).name, "expected_flags": s["expected_flags"], "sheet": as_text(s),
             "needs_mapping": s.get("needs_mapping", False)}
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
    result["job_id"] = answer.json()["id"]
    view = wait(client, result["job_id"])
    read_view = view
    if view["phase"] == "map":  # A CSV whose columns are not all known. With no person here, nobody says what they hold.
        right = one.get("needs_mapping", False)
        return {**result, "outcome": "stopped to ask about columns", "correct": right, "misread": [], "flags": [], "seconds": {},
                "why": "" if right else "the app asked what the columns hold, although every heading is one it should know"}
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
    if one.get("needs_mapping"):
        result.update(correct=False, why="the app should have asked what the columns hold, and did not")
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


def wrong_in_files(sheet, words, files, source="", typed=False):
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
    wrong += differs("inputs in the Excel file", inputs, [[days("previous_date")], [days("current_date")], ["To be filled"], [header["required_thickness"]], [365.25]])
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

    # An automated run must not pass for a person's work, in any of the three files or in the words of the note.
    # The name of the scan is left out of the search, because it may hold any words.
    log = by_kind["txt"].decode("utf-8")
    pages = "\n".join(str(c.value) for page in book for r in page.iter_rows() for c in r if c.value is not None)
    for name, shown, needed in [("Word file", everything + "\n" + "\n".join(p.text for s in document.sections for p in [*s.header.paragraphs, *s.footer.paragraphs]),
                                 ["NO PERSON APPROVED IT"]), ("Excel file", pages, []), ("log", log, ["No person approved the note."])]:
        rest = shown  # Without the words of the note, which are checked below, and without the name of the scan.
        for text in filter(None, [*words.values(), source]):
            rest = rest.replace(text, "")
        if any(text not in shown for text in [TYPED_AUTOMATIC.format(source) if typed else AUTOMATIC, *needed]) or BY_PERSON.search(rest):
            wrong.append(f"who confirmed and approved it, in the {name}")
    wrong += [f"\"{claim}\" in the {part} of the note" for part, text in words.items() for claim in claimed(text)]

    # The log
    if METHOD_LABEL not in log or any(hashlib.sha256(by_kind[kind]).hexdigest() not in log for kind in ("docx", "xlsx")):
        wrong.append("the label or a fingerprint in the log")
    wrong += wrong_in_log(sheet, true, words, log)

    # The facts in the Excel file
    about = {r[0].value: r[1].value for r in book["About"].iter_rows(min_row=3, max_col=2) if r[0].value}
    facts = {**{name: header[field] for field, name in HEADER.items()}, "Nominal thickness applies from": None}
    wrong += [f"{name} in the Excel file" for name, value in facts.items() if name not in about or (about[name] or None) not in ([value] if value else [None, "", "To be filled", missing])]
    if calc["A1"].value != f"Corrosion rate and remaining life: {header['equipment_tag']}":
        wrong.append("the title in the Excel file")
    return wrong


def wrong_in_log(sheet, true, words, log):
    """Every fact, reading and result in the log that is not what it should be."""
    facts, _, readings = log.partition("\nCONFIRMED FACTS\n")[2].partition("\nCONFIRMED READINGS AND RESULTS")
    readings = readings.partition("\nLIMITS FOR FLAGS")[0]
    show = lambda value: "(empty)" if value is None else str(value)
    wanted = [*(f"  {name}: {show(sheet['header'][field])}" for field, name in HEADER.items()), "  Nominal thickness applies from: To be filled"]
    wrong = [] if facts.rstrip().splitlines() == wanted else ["the facts in the log"]
    if log.count("\nAPPROVED WORDS\n") != 1 or not log.partition("\nAPPROVED WORDS\n")[2].startswith(
            "\n".join(f"  {title}: {words[part]}" for part, title in note.SECTIONS.items()) + "\n  Every number in these words was traced"):
        wrong.append("the words in the log")
    number = r"(\(empty\)|None|-?[\d.]+(?:e-?\d+)?)"
    found = [list(one) for one in re.findall(rf"^  (.+): nominal {number}, previous {number}, current {number}, loss {number} (\w+)\n"
                                             rf"      short-term {number}, long-term {number}, used {number} (\w+)/yr, remaining life {number} years$", readings, re.MULTILINE)]
    unit = sheet["header"]["unit"]
    wanted = [[f"{r['point_id']}, {show(r['location'])}", show(r["nominal"]), r["previous"], r["current"], r["loss"], unit, r["short_term"], "None",
               r["governing"], unit, show(r["remaining_years"]).replace("(empty)", "None")] for r in true]
    return wrong + differs("readings and results in the log", found, wanted)


def checked_files(sheet, words, files, source="", typed=False):
    try:
        return wrong_in_files(sheet, words, files, source, typed)
    except Exception as problem:  # A file that cannot be opened or worked out is a wrong file.
        return [f"a file that cannot be checked ({type(problem).__name__}: {problem})"]


def flag_name(kind, row, field):
    """A stain and an empty cell are the same problem."""
    if kind == "unreadable" or (kind == "required_thickness_missing" and field == "required_thickness"):
        kind = "missing"
    return kind, row, field


def expected_rows(one, read):
    """Each expected flag as (type, place of its row in what was read, field). A row that was not read is "not read"."""
    true_rows = one["sheet"]["rows"]
    places = ["not read" if n is None else n for true, n in rows_beside(true_rows, read["rows"]) if true is not None]
    wanted = {}
    for flag in one["expected_flags"]:
        row, point = flag.get("row"), flag["point_id"]
        if row is None and point is None:
            place = None
        else:  # The row decides, and its name must fit. The name of a point may itself be missing from the sheet.
            named = [n for n, true in enumerate(true_rows) if (plain(true["point_id"]) == plain(point) if point else row == n + 1)]
            if row is None and len(named) != 1 or row is not None and row - 1 not in named:
                raise ValueError(f"The answer file must say which row {point} is in {one['id']}.")
            place = places[named[0] if row is None else row - 1]
        wanted[flag_name(flag["type"], place, flag["field"])] = f"{flag['type']} at {point or ('a point with no name' if row else 'the heading')}" + (f", row {row}" if row else "") + f", {flag['field']}"
    return wanted


def judge(one, read, misread, flags, made_note, wrong_files):
    """Whether a sheet is right by the rules above: (right, why not, the expected flags that were not raised)."""
    wanted = expected_rows(one, read)
    missing = [text for flag, text in wanted.items() if flag not in {flag_name(kind, row, field) for kind, row, field in flags}]
    if made_note:
        why = ("a note was made although the sheet has a problem" if wanted else "a value was misread" if misread
               else "wrong in the files: " + "; ".join(wrong_files) if wrong_files else "")
    elif not wanted:
        why = ("the sheet has no problem, but the app misread it and stopped" if misread
               else "the sheet has no problem and was read without a mistake, but the app stopped")
    else:
        why = ("an expected flag was not raised: " + "; ".join(missing) if missing
               else "a misread value was not flagged" if not all(w["flagged"] for w in misread) else "")
    return not why, why, missing


def mark(one, read_view, view, files):
    """Applies the rules above."""
    read = read_view["sheet"]
    if read is None:
        return {"outcome": "not read", "correct": False, "why": view["message"], "misread": [], "flags": []}
    marked = {(f["row"], f["field"]) for f in read_view["flags"]} | {(d["row"], d["field"]) for d in read_view["doubts"]}
    misread = wrong_values(one["sheet"], read)[0]
    for wrong in misread:
        wrong["flagged"] = (wrong["row"], wrong["field"]) in marked
    result = {"read": read, "misread": misread, "flags": [(f["type"], f["point_id"], f["field"], f["row"]) for f in read_view["flags"]],
              "doubtful": len(read_view["doubts"]), "doubts": read_view["doubts"]}
    if view["phase"] not in ("done", "confirm"):
        return {**result, "outcome": view["phase"], "correct": False, "why": view["message"]}
    made_note = view["phase"] == "done"
    # With nothing misread, the sheet as read holds the true values, with its own capitals and decimals.
    wrong = checked_files(read, view["words"], files, view["title"], view.get("source") == "typed") if made_note and not misread else []
    right, why, missing = judge(one, read, misread, [(f["type"], f["row"], f["field"]) for f in read_view["flags"]], made_note, wrong)
    return {**result, "missing_flags": missing, "outcome": f"finished ({one['sheet']['header']['equipment_tag']})" if made_note else "stopped to ask",
            "correct": right, "why": why}


def mark_again(report, sheets):
    """A saved run, marked by the rules above. Its files were checked when it was run, so a note that was wrong then stays wrong."""
    by_id, again = {one["id"]: one for one in sheets}, []
    for saved in report["sheets"]:
        made_note, read = saved["outcome"].startswith("finished"), saved.get("read")
        if read is None or not (made_note or saved["outcome"] == "stopped to ask"):
            again.append({**saved, "correct": False})
            continue
        flags = []
        for kind, point, field, *row in saved["flags"]:
            if not row:  # An early result holds the name of the point only.
                row = [None] if point is None else [n for n, one in enumerate(read["rows"]) if one["point_id"] == point]
                if len(row) != 1:
                    raise ValueError(f"The saved result does not say which row {point} is in {saved['id']}.")
            flags.append((kind, row[0], field))
        # The values are compared again too, and what was flagged comes from the saved flags and doubts.
        misread, old = wrong_values(by_id[saved["id"]]["sheet"], read)[0], {(w["row"], w["field"]): w["flagged"] for w in saved["misread"]}
        marked = {(row, field) for _, row, field in flags} | {(d["row"], d["field"]) for d in saved.get("doubts", [])}
        for wrong in misread:
            place = wrong["row"], wrong["field"]
            # An early result holds no doubts, so there only what it says about the same value counts.
            wrong["flagged"] = place in marked or ("doubts" not in saved and old.get(place, False))
        files = [saved["why"]] if made_note and not saved["correct"] and not saved["misread"] else []
        right, why, missing = judge(by_id[saved["id"]], read, misread, flags, made_note, files)
        again.append({**saved, "misread": misread, "correct": right, "why": why, "missing_flags": missing})
    return again


def summary(results):
    misread = [w for s in results for w in s["misread"]]
    whole = sum(not s["misread"] and s.get("read") is not None for s in results)
    return (f"{sum(s['correct'] for s in results)} of {len(results)} correct. Every value was read correctly on {whole} of {len(results)} sheets. "
            f"{len(misread)} values misread, {sum(not w['flagged'] for w in misread)} of them not flagged.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--only", help="one sheet")
    parser.add_argument("--name", default="jobs", help="start of the name of the result file")
    parser.add_argument("--keep", type=Path, help="keep the Word, Excel and log files here")
    parser.add_argument("--remark", type=Path, help="a saved result file to mark again")
    args = parser.parse_args()
    git = lambda *words: subprocess.run(["git", *words], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    commit, changed = git("rev-parse", "HEAD"), git("status", "--porcelain", "--untracked-files=no")
    sheets = sheets_in(args.folder, args.answers) if args.folder else answers()
    sheets = [s for s in sheets if args.only in (None, s["id"])]
    if args.remark:
        results = mark_again(json.loads(args.remark.read_text(encoding="utf-8")), sheets)
        out = args.remark.with_name(args.remark.stem + "-remarked.json")
        out.write_text(json.dumps({"first_result": args.remark.name, "marked_at_commit": commit, "uncommitted_changes": bool(changed), "rules": __doc__,
                                   "summary": summary(results), "sheets": [{k: s[k] for k in ("id", "outcome", "correct", "why")} for s in results]},
                                  indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        for one in results:
            print(f"{one['id']:16}{'right' if one['correct'] else 'WRONG':7}{one['outcome']:26}{one['why'] or ''}")
        print(summary(results))
        print("Saved", out)
        return
    out = RESULTS / datetime.now(timezone.utc).strftime(f"{args.name}-%Y%m%dT%H%M%SZ.json")
    report = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit, "uncommitted_changes": bool(changed),
              "rules": __doc__, "sheets": []}
    print(f"Commit {commit[:7]}{', with changes that are not committed' if changed else ''}")
    with tempfile.TemporaryDirectory() as folder:
        client = TestClient(create_app(Path(folder) / "jobs.db", automated=True, unsandboxed="an automated run of the eval script"),
                            base_url="http://127.0.0.1:8080")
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
    report["summary"] = summary(report["sheets"])
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(report["summary"])
    print("Saved", out)


if __name__ == "__main__":
    main()
