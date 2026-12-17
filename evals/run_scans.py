"""Scores how well the scans are read. Run from the repository root:

    python3 -m evals.run_scans                  read the 32 development sheets and save what was read
    python3 -m evals.run_scans --score FILE     score a saved run again, without any model

Each value on a sheet counts once: 8 facts in the heading and 6 for each point. An
empty cell counts as right when the reader also says it is empty, or unreadable.
"""

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from server import reader
from server.ollama import OllamaClient
from server.readings import HEADER, ROW, UNREADABLE, check, clean, limits, merge, pair_rows, same
from server.router import choose, list_models
from server.scan import picture_of

ROOT = Path(__file__).resolve().parent
SETS = {"dev": "scans/dev_answers.json", "handwritten": "scans/handwritten_answers.json",
        "holdout_1": "scans/holdout_1_answers.json", "layouts": "scans/layout_answers.json"}


def as_text(sheet):
    """A sheet from an answer file in the form the readers use: every value as text.

    Load the file with parse_float=str, so that 0.00001 does not become 1e-05.
    """
    text = lambda values, fields: {f: None if values[f] is None else str(values[f]) for f in fields}
    return clean({"header": text(sheet["header"], HEADER), "rows": [text(r, ROW) for r in sheet["readings"]]})


def answers():
    """Every development sheet as {"id", "file", "sheet", "expected_flags"}."""
    sheets = []
    for name in SETS.values():
        for sheet in json.loads((ROOT / name).read_text(encoding="utf-8"), parse_float=str)["sheets"]:
            sheets.append({"id": sheet["id"], "file": ROOT / "scans" / sheet["file"], "expected_flags": sheet["expected_flags"],
                           "sheet": as_text(sheet)})
    return sheets


def wrong_values(truth, read):
    """Every value that differs from the sheet, as {"point", "row", "field", "true", "read"}, and how many were compared.

    row is the place in read["rows"], or None for the heading. A row the reader missed has the row "missing".
    """
    wrong, total = [], 0

    def compare(point, row, field, true, value):
        nonlocal total
        total += 1
        empty = true is None and value in (None, UNREADABLE)
        if not empty and not same(field, true, value):
            wrong.append({"point": point, "row": row, "field": field, "true": true, "read": value})

    for field in HEADER:
        compare(None, None, field, truth["header"][field], read["header"][field])
    for true, row in pair_rows(truth["rows"], read["rows"]):
        place = next((n for n, one in enumerate(read["rows"]) if one is row), "missing")
        for field in ROW:
            compare((true or row)["point_id"], place, field, true and true[field], row and row[field])
    return wrong, total


def read_all(client, sheets, out):
    models = {"text": choose("read_scans", list_models(), client.installed())["model"],
              "form": choose("chat", list_models(), client.installed(), "main")["model"]}
    report = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ollama": client.version(),
              "options": reader.OPTIONS, "prompt": reader.PROMPT, "readers": {}}
    for kind, read in [("text", reader.read_text), ("form", reader.read_form)]:
        model = models[kind]
        client.unload_others(model["id"])
        results = {}
        for sheet in sheets:
            started = time.time()
            try:
                found = read(client, model["id"], picture_of(sheet["file"].read_bytes())["png"])
                results[sheet["id"]] = {"raw": found["raw"], "sheet": found["sheet"], "other_text": found["other_text"]}
            except (reader.CannotRead, reader.OllamaError) as problem:
                results[sheet["id"]] = {"error": str(problem)}
            results[sheet["id"]]["seconds"] = round(time.time() - started, 1)
            print(kind, sheet["id"], results[sheet["id"]]["seconds"], "s", results[sheet["id"]].get("error", ""), flush=True)
        report["readers"][kind] = {"model": model["id"], "digest": client.installed()[model["id"]]["digest"], "sheets": results}
        out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    client.unload(models["form"]["id"])
    return report


def score(report, sheets):
    """Prints the score of each reader and of both together, and every wrong value that was not flagged."""
    totals = {}
    print(f"{'Sheet':16}{'GLM-OCR':>12}{'Gemma':>12}{'Both':>12}   doubtful  wrong and not flagged")
    for sheet in sheets:
        nothing = {"header": dict.fromkeys(HEADER), "rows": []}
        reads = {kind: report["readers"][kind]["sheets"][sheet["id"]].get("sheet") for kind in ("text", "form")}
        line, scores = f"{sheet['id']:16}", {}
        for kind, read in reads.items():
            scores[kind] = wrong_values(sheet["sheet"], read or nothing)
        both = merge(reads["form"], reads["text"]) if all(reads.values()) else merge(reads["form"] or reads["text"] or nothing, None)
        scores["both"] = wrong_values(sheet["sheet"], both["sheet"])
        flagged = {(f["row"], f["field"]) for f in both["doubts"] + check(both["sheet"], limits())}
        missed = [w for w in scores["both"][0] if (w["row"], w["field"]) not in flagged]
        for kind, (wrong, total) in scores.items():
            right, count = totals.get(kind, (0, 0))
            totals[kind] = (right + total - len(wrong), count + total)
            line += f"{total - len(wrong)} of {total}".rjust(12)
        print(f"{line}   {len(both['doubts']):8}  " + "; ".join(f"{w['point']} {w['field']} {w['true']}→{w['read']}" for w in missed))
        for kind in ("text", "form"):
            for w in scores[kind][0]:
                print(f"    {'GLM-OCR' if kind == 'text' else 'Gemma'}: {w['point'] or 'heading'} {w['field']}: {w['true']} read as {w['read']}")
    print(f"{'All':16}" + "".join(f"{right} of {count}".rjust(12) for right, count in totals.values()))
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--score", type=Path)
    args = parser.parse_args()
    if args.score:
        report = json.loads(args.score.read_text(encoding="utf-8"))
    else:
        out = ROOT / "results" / datetime.now(timezone.utc).strftime("scans-%Y%m%dT%H%M%SZ.json")
        report = read_all(OllamaClient(), answers(), out)
        print("Saved", out)
    score(report, [sheet for sheet in answers() if sheet["id"] in report["readers"]["text"]["sheets"]])


if __name__ == "__main__":
    main()
