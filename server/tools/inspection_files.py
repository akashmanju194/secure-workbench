"""The files an approved inspection makes: a Word note, an Excel sheet and an evidence log.

Nothing here works anything out by itself. The readings are the confirmed ones, the
results come from server/corrosion.py, and the words are the ones a person approved.
"""

import hashlib
import json
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from server.corrosion import DAYS_IN_YEAR
from server.note import BASIS, RATE_PLACES, SECTIONS, life_text, rate_text
from server.readings import HEADER, ROW
from server.typed import FIELDS
from server.tools.checks import METHOD_LABEL, TO_BE_FILLED, text
from server.tools.docx_generator import DocxApprovalNoteGenerator
from server.tools.excel_generator import put_text

NOT_ON_SHEET = "Not on the sheet"
NO_LIMIT = "No loss, so no limit"
NO_STANDARD = "No standards are loaded in this app, so none are cited."
CONFIRMED = {False: "The readings were confirmed by a person.",
             True: "The readings were confirmed automatically for a test. No person compared them with the scan."}


def readings_source(view) -> str:
    """Where the readings came from and who confirmed them. A typed sheet or CSV was read by plain code, never by a model."""
    if view.get("source") != "typed":
        return CONFIRMED[view["confirmed_by_test"]]
    if view["confirmed_by_test"]:
        return f"Readings taken from {view.get('file_name') or view['title']}, typed or exported, and confirmed automatically for a test. No person checked them."
    return f"Readings taken from {view.get('file_name') or view['title']}, typed or exported, checked and confirmed by a person."


def by_whom(automatic: bool) -> str:
    """Who confirmed the readings, or approved the note. An automated test must never pass for a person, nor a person for a test."""
    return "automatically for a test" if automatic else "by a person"


def make_files(folder: Path, job: Dict[str, Any], view: Dict[str, Any], words: Dict[str, str],
               extras: Dict[str, str], step_id: int) -> List[Path]:
    approved = datetime.now().astimezone()
    made = [make_note(folder, view, words, extras, approved), make_workbook(folder / f"calculation_{step_id}.xlsx", view, approved)]
    return made + [make_log(folder / f"evidence_log_{step_id}.txt", job, view, words, extras, approved, made)]


def left_out_text(view) -> str:
    rows = view["sheet"]["rows"]
    return "; ".join(f"{rows[int(n)]['point_id'] or 'a point with no name'}: {reason}" for n, reason in view["left_out"].items())


def flag_answers(view) -> List[str]:
    """Each flag that a person answered, with the reason given."""
    lines = []
    for flag in view["flags"]:
        answer = view["accepted"].get(flag["key"])
        if answer is not None:
            place = f"{flag['point_id']}: " if flag["point_id"] else ""
            lines.append(f"{place}{flag['text']} Answer: {answer or 'confirmed that the sheet says this'}")
    return lines


# Word

def make_note(folder, view, words, extras, approved) -> Path:
    header, unit = view["sheet"]["header"], view["sheet"]["header"]["unit"]
    readings = [{"Point": r["point_id"], "Location": r["location"] or NOT_ON_SHEET,
                 f"Nominal ({unit})": r["nominal"] or NOT_ON_SHEET, f"Previous ({unit})": r["previous"],
                 f"Current ({unit})": r["current"], f"Loss ({unit})": r["loss"]} for r in view["results"]]
    results = [{"Point": r["point_id"], f"Short-term rate ({unit}/yr)": rate_text(r["short_term"], unit),
                f"Long-term rate ({unit}/yr)": rate_text(r["long_term"], unit) or "Not available",
                "Rate used": BASIS[r["basis"]].capitalize(),
                "Remaining life (years)": life_text(r["remaining_years"]) or NO_LIMIT} for r in view["results"]]
    long_term = (f"The long-term rate compares the nominal thickness, taken to apply from {view['start_date']}, with the current reading."
                 if view["start_date"] else "No long-term rate could be calculated, because the date of the first thickness is not known.")
    method = (f"Corrosion rate = thickness lost / years between the readings. Remaining life = (current reading - required minimum) / "
              f"the faster rate. Required minimum: {header['required_thickness']} {unit}. A year is {DAYS_IN_YEAR} days. "
              f"{long_term} Rates are shown to {RATE_PLACES[unit]} decimals and life to 1, but are not rounded before use.")
    if view["left_out"]:
        method += f" Points left out {by_whom(view['confirmed_by_test'])}: {left_out_text(view)}."
    if answers := flag_answers(view):
        method += f" Flags answered {by_whom(view['confirmed_by_test'])}: " + " ".join(answers)
    upload = view["upload"]
    result = DocxApprovalNoteGenerator(str(folder)).generate_note(
        subject=f"Thickness inspection of {' '.join(filter(None, [header['equipment_type'], header['equipment_tag']]))}",
        organisation=header["organisation"], department=extras["department"], ref_no=extras["ref_no"],
        background=words["background"], findings_text=words["findings"], findings_table_data=readings,
        calculations_text=method, calculation_table_data=results,
        references=(f"{readings_source(view)} SHA-256 of the file: {upload['sha256']}. " if view.get("source") == "typed" else
                    f"Source of the readings: {view['title']}, SHA-256 {upload['sha256']}. {CONFIRMED[view['confirmed_by_test']]} ") + f"{NO_STANDARD} "
                   f"The department, file number, cost and names, where given, were filled in {by_whom(view['approved_by_test'])} and not checked by the app.",
        financial_implication=extras["cost"], recommendation=words["request"],
        approvers=[{"role": role, "name": extras[name]} for name, role in
                   [("prepared_by", "Prepared by"), ("reviewed_by", "Reviewed by"), ("approved_by", "Approved by")]],
        banner=(f"MADE AUTOMATICALLY FOR A TEST ON {approved:%Y-%m-%d %H:%M} - NO PERSON APPROVED IT" if view["approved_by_test"]
                else f"APPROVED IN SECURE WORKBENCH ON {approved:%Y-%m-%d %H:%M} - NOT SIGNED"))
    return Path(result["file_path"])


# Excel

def make_workbook(path: Path, view, approved) -> Path:
    header, results = view["sheet"]["header"], view["results"]
    unit, places = header["unit"], RATE_PLACES[header["unit"]]
    bold, title = Font(name="Calibri", size=10, bold=True), Font(name="Calibri", size=14, bold=True)
    red, white = Font(name="Calibri", size=10, bold=True, color="9B2C2C"), Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    fill, side = PatternFill(start_color="1A365D", end_color="1A365D", fill_type="solid"), Side(style="thin", color="CBD5E0")
    border, middle = Border(left=side, right=side, top=side, bottom=side), Alignment(horizontal="center", vertical="center", wrap_text=True)
    book = openpyxl.Workbook()

    def headings(sheet, row, names):
        for column, name in enumerate(names, 1):
            cell = put_text(sheet.cell(row, column), name)
            cell.font, cell.fill, cell.alignment, cell.border = white, fill, middle, border
            sheet.column_dimensions[get_column_letter(column)].width = 16 if column != 2 else 26

    calc = book.active
    calc.title = "Calculation"
    put_text(calc["A1"], f"Corrosion rate and remaining life: {header['equipment_tag']}").font = title
    put_text(calc["A2"], METHOD_LABEL).font = red
    for row, (name, value) in enumerate([
            ("Previous inspection", date.fromisoformat(header["previous_date"])),
            ("Current inspection", date.fromisoformat(header["current_date"])),
            ("Nominal thickness applies from", date.fromisoformat(view["start_date"]) if view["start_date"] else None),
            (f"Required minimum ({unit})", float(header["required_thickness"])), ("Days in a year", DAYS_IN_YEAR)], 3):
        put_text(calc.cell(row, 1), name).font = bold
        if value is None:
            put_text(calc.cell(row, 3), TO_BE_FILLED)
        else:
            calc.cell(row, 3, value).alignment = Alignment(horizontal="right")
        if isinstance(value, date):
            calc.cell(row, 3).number_format = "yyyy-mm-dd"
    headings(calc, 9, ["Point", "Location", f"Nominal ({unit})", f"Previous ({unit})", f"Current ({unit})", f"Loss ({unit})",
                       f"Short-term rate ({unit}/yr)", f"Long-term rate ({unit}/yr)", f"Rate used ({unit}/yr)", "Remaining life (years)"])
    for r, result in enumerate(results, 10):
        put_text(calc.cell(r, 1), result["point_id"])
        put_text(calc.cell(r, 2), result["location"] or NOT_ON_SHEET)
        for column, name in enumerate(["nominal", "previous", "current"], 3):
            if result[name] is None:
                put_text(calc.cell(r, column), NOT_ON_SHEET)
            else:
                cell = calc.cell(r, column, float(result[name]))
                cell.number_format = "0." + "0" * max(1, len(result[name].partition(".")[2]))
        # If someone clears a cell or types an impossible value, the sheet says so and gives no result.
        good = (f"AND(COUNT($C$3:$C$4,$C$6:$C$7,D{r}:E{r})=6,$C$4>$C$3,$C$6>0,$C$7>0,D{r}>=E{r},E{r}>0,"
                f"OR(C{r}=\"{NOT_ON_SHEET}\",AND(ISNUMBER(C{r}),C{r}>0)),OR($C$5=\"{TO_BE_FILLED}\",AND(ISNUMBER($C$5),$C$5>0,$C$5<$C$3)))")
        long_term = f"IF(AND(ISNUMBER($C$5),ISNUMBER(C{r})),IF(C{r}>=E{r},(C{r}-E{r})/(($C$4-$C$5)/$C$7),\"Not available\"),\"Not available\")"
        for column, formula, look in [
                (6, f"D{r}-E{r}", "0." + "0" * max(1, len(result["loss"].partition(".")[2]))),
                (7, f"(D{r}-E{r})/(($C$4-$C$3)/$C$7)", "0." + "0" * places), (8, long_term, "0." + "0" * places),
                (9, f"MAX(G{r}:H{r})", "0." + "0" * places),
                (10, f"IF(E{r}<=$C$6,0,IF(I{r}=0,\"{NO_LIMIT}\",(E{r}-$C$6)/I{r}))", "0.0")]:
            calc.cell(r, column, f"=IF({good},{formula},\"Check inputs\")").number_format = look
        for column in range(1, 11):
            calc.cell(r, column).border = border
    calc.freeze_panes = "A10"

    app = book.create_sheet("App results")
    put_text(app["A1"], "The same results as worked out by the app. These are plain values, for comparison with the formulas.").font = bold
    put_text(app["A2"], METHOD_LABEL).font = red
    headings(app, 4, ["Point", "Location", f"Short-term rate ({unit}/yr)", f"Long-term rate ({unit}/yr)", f"Rate used ({unit}/yr)",
                      "Remaining life (years)"])
    for r, result in enumerate(results, 5):
        put_text(app.cell(r, 1), result["point_id"])
        put_text(app.cell(r, 2), result["location"] or NOT_ON_SHEET)
        for column, name, empty in [(3, "short_term", ""), (4, "long_term", "Not available"), (5, "governing", ""), (6, "remaining_years", NO_LIMIT)]:
            if result[name] is None:
                put_text(app.cell(r, column), empty)
            else:
                app.cell(r, column, result[name]).number_format = "0.0" if column == 6 else "0." + "0" * places
        for column in range(1, 7):
            app.cell(r, column).border = border

    about = book.create_sheet("About")
    put_text(about["A1"], METHOD_LABEL).font = red
    facts = [*((name, header[field]) for field, name in HEADER.items()), ("Nominal thickness applies from", view["start_date"]),
             (f"Points left out {by_whom(view['confirmed_by_test'])}", left_out_text(view) or "None"), (f"Flags answered {by_whom(view['confirmed_by_test'])}", "\n".join(flag_answers(view)) or "None"),
             ("Source file", view["title"]), ("Source SHA-256", view["upload"]["sha256"]),
             ("Confirmation", readings_source(view)),
             ("Made automatically for a test" if view["approved_by_test"] else "Approved in the app", f"{approved:%Y-%m-%d %H:%M}"), ("Standards", NO_STANDARD)]
    for r, (name, value) in enumerate(facts, 3):
        put_text(about.cell(r, 1), name).font = bold
        put_text(about.cell(r, 2), value).alignment = Alignment(wrap_text=True, vertical="top")
    about.column_dimensions["A"].width, about.column_dimensions["B"].width = 34, 80
    book.save(path)
    return path


# Evidence log

def make_log(path: Path, job, view, words, extras, approved, made: List[Path]) -> Path:
    """Everything that led to the note, in plain text."""
    show = lambda value: "(empty)" if value in (None, "") else str(value)
    lines = ["EVIDENCE LOG", "", f"Job: {job['title']} ({job['id']})", 
             f"{'Approved automatically for a test' if view['approved_by_test'] else 'Approved in the app'}: {approved.isoformat(timespec='seconds')}",
             readings_source(view) + (" No person approved the note." if view["approved_by_test"] else ""), METHOD_LABEL + ".", NO_STANDARD, "Network traffic was not measured by this app.", ""]
    upload = view["upload"]
    lines += ["SOURCE", f"  File kept unchanged: {upload['name']}, {upload['size']} bytes", f"  SHA-256: {upload['sha256']}"]
    if view.get("source") == "typed":
        lines += [f"  Uploaded as: {view.get('file_name') or view['title']}, a typed sheet or a gauge's export. No model read it."]
    lines += ["", "STEPS (times are in UTC)"]
    for step in job["steps"]:
        took = ""
        if step["finished"]:
            took = f", {(datetime.fromisoformat(step['finished']) - datetime.fromisoformat(step['started'])).total_seconds():.1f} s"
        state = "in progress, this log is part of it" if step["state"] == "running" else step["state"]
        lines.append(f"  {step['started']}  {step['name']}: {state}{took}")
        if step["model_name"]:
            lines.append(f"      Model: {step['model_name']} ({step['model_id']}), version {step['model_digest']}, {step['runtime_version']}")
        if step["error"]:
            lines.append(f"      {step['error']}")
        details = step["details"]
        who = by_whom(bool(details.get("automated")))
        if step["name"] == "read" and details.get("reader") and step["state"] == "done":
            lines.append(f"      Read by {details['reader']}. No model read this file.")
            if details.get("columns") and details.get("certain"):
                lines.append("      Columns known by their headings: " + "; ".join(
                    f"{c['heading'] or 'no heading'} -> {FIELDS.get(c['match'], c['match'])}" for c in details["columns"]))
            elif details.get("columns"):
                lines.append("      Not every column could be matched for certain, so a person was asked. Headings found: "
                             + "; ".join(c["heading"] or "no heading" for c in details["columns"]))
        if step["name"] == "map":
            lines += [f"      Column chosen {who}: column {c['column'] + 1}, {c['heading'] or 'no heading'} -> "
                      f"{FIELDS.get(c['field'], 'not used')}" for c in json.loads(step["input"])]
        if step["name"] == "check" and step["state"] == "done" and view.get("source") == "typed":
            lines += [f"      Note: {one}" for one in details.get("notes", [])]  # As shown on the screen, after any choice of columns.
        if step["name"] == "check" and step["state"] == "done":
            lines += [f"      Flag: {(f['point_id'] + ': ') if f['point_id'] else ''}{f['text']}" for f in details["flags"]]
            for doubt in details["doubts"]:
                place = "heading" if doubt["row"] is None else f"row {doubt['row'] + 1}"
                names = {**HEADER, **ROW}
                lines.append(f"      Doubtful, {place}, {names[doubt['field']]}: {doubt['why']} Seen: " + " and ".join(show(v) for v in doubt["seen"]))
        if step["name"] == "confirm":
            answer = json.loads(step["input"])
            for change in answer["changes"]:
                if change.get("deleted"):
                    held = ", ".join(f"{ROW[field].lower()} {show(value)}" for field, value in change["old"].items() if field in ROW)
                    lines.append(f"      Row deleted {who}: row {change['row'] + 1}, which held {held}")
                    continue
                name = {**HEADER, **ROW, "start_date": "Nominal thickness applies from"}[change["field"]]
                lines.append(f"      Changed {who}: {change['point'] or 'heading'}, {name}: {show(change['old'])} -> {show(change['new'])}"
                             + (f" (the suggestion of {change['suggested_by']}, the only reader that saw a value)" if change.get("suggested_by") else ""))
            lines += [f"      Left out {who}: row {int(n) + 1}. Reason: {show(reason)}" for n, reason in answer["left_out"].items()]
            raised = {f["key"]: f"{(f['point_id'] + ': ') if f['point_id'] else ''}{f['text']}" for f in details.get("flags", [])}
            lines += [f"      Answered {who}: {raised.get(flag, flag)} Answer: {show(reason)}" for flag, reason in answer["accepted"].items()]
            if answer["checked"]:
                lines.append(("      Doubtful values passed automatically for a test, as they were read: " if details.get("automated")
                              else "      Compared with the file by a person: " if view.get("source") == "typed"
                              else "      Compared with the scan by a person: ") + ", ".join(answer["checked"]))
        if step["name"] in ("check draft", "edit"):
            lines += [f"      Problem: {p}" for p in details.get("problems", [])]
            if step["name"] == "edit" and details.get("changed"):
                lines.append(f"      The words were changed {who}.")
    header = view["sheet"]["header"]
    lines += ["", "CONFIRMED FACTS", *(f"  {name}: {show(header[field])}" for field, name in HEADER.items()),
              f"  Nominal thickness applies from: {view['start_date'] or TO_BE_FILLED}", "", "CONFIRMED READINGS AND RESULTS (not rounded)"]
    for r in view["results"]:
        lines.append(f"  {r['point_id']}, {show(r['location'])}: nominal {show(r['nominal'])}, previous {r['previous']}, current {r['current']}, "
                     f"loss {r['loss']} {header['unit']}")
        lines.append(f"      short-term {r['short_term']!r}, long-term {r['long_term']!r}, used {r['governing']!r} {header['unit']}/yr, "
                     f"remaining life {r['remaining_years']!r} years")
    if view["left_out"]:
        lines.append(f"  Left out: {left_out_text(view)}")
    limit = view["limits"]
    lines += ["", "LIMITS FOR FLAGS, AS USED FOR THIS JOB",
              f"  {limit['label']}: sudden drop {limit['sudden_drop']:.0%}, nominal below {limit['nominal_below_current']:.0%} of current"
              if limit else "  Not recorded. This job was read by an earlier version of the app.",
              "", "APPROVED WORDS", *(f"  {title}: {words[name]}" for name, title in SECTIONS.items()),
              "  Every number in these words was traced by code to a confirmed reading or a calculated result.", "", f"FILLED IN {by_whom(view['approved_by_test']).upper()}",
              *(f"  {name.replace('_', ' ')}: {text(value)}" for name, value in extras.items()), "", "FILES MADE"]
    lines += [f"  {p.name}: SHA-256 {hashlib.sha256(p.read_bytes()).hexdigest()}" for p in made]
    # One entry stays on one line, whatever is in it, so that no text can pass for another entry.
    lines = ["".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp", "Cf") else c for c in line) for line in lines]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
