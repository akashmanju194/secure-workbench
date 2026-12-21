"""Scores how well the scans are read. Run from the repository root:

    python3 -m evals.run_scans                  read the 42 development sheets and save what was read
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
from server.readings import HEADER, ROW, UNREADABLE, check, clean, limits, merge, pair_rows, plain, same
from server.router import choose, list_models
from server.scan import picture_of

ROOT = Path(__file__).resolve().parent
SETS = {"dev": "scans/dev_answers.json", "handwritten": "scans/handwritten_answers.json",
        "holdout_1": "scans/holdout_1_answers.json", "layouts": "scans/layout_answers.json",
        "holdout_2": "scans/holdout_2_answers.json"}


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


def rows_beside(true_rows, read_rows):
    """Each true row with the row read from the same place on the sheet: [(true row, its place in read_rows or None)], then [(None, place)].

    A point whose name is on one row only is matched by its name. The other rows are matched in the order of
    the sheet, by how many of their cells agree, so that two points with one name, or a row that was left out,
    cannot be mixed up. What is left between two matched rows is matched by name or order, and never past them.
    """
    names = [[plain(row["point_id"]) for row in rows] for rows in (true_rows, read_rows)]
    sure = {a: names[1].index(name) for a, name in enumerate(names[0]) if name and names[0].count(name) == names[1].count(name) == 1}
    if sure:
        rest = [n for n in range(len(true_rows)) if n not in sure], [n for n in range(len(read_rows)) if n not in sure.values()]
        found = rows_beside([true_rows[n] for n in rest[0]], [read_rows[n] for n in rest[1]]) if rest[0] or rest[1] else []
        places = {**sure, **{rest[0][k]: None if at is None else rest[1][at] for k, (true, at) in enumerate(found) if true is not None}}
        return [*((true, places[n]) for n, true in enumerate(true_rows)), *((None, rest[1][at]) for true, at in found if true is None)]
    alike = [[sum(a[f] is not None and same(f, a[f], b[f]) for f in ROW) for b in read_rows] for a in true_rows]
    best = [[0] * (len(read_rows) + 1) for _ in range(len(true_rows) + 1)]
    for i in range(len(true_rows) - 1, -1, -1):
        for j in range(len(read_rows) - 1, -1, -1):
            best[i][j] = max(best[i + 1][j], best[i][j + 1], best[i + 1][j + 1] + alike[i][j])
    places, i, j = [None] * len(true_rows), 0, 0
    while i < len(true_rows) and j < len(read_rows):
        if alike[i][j] and best[i][j] == best[i + 1][j + 1] + alike[i][j]:
            places[i], i, j = j, i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    extra = []
    matched = [(-1, -1), *((n, place) for n, place in enumerate(places) if place is not None), (len(true_rows), len(read_rows))]
    for (a, b), (c, d) in zip(matched, matched[1:]):
        alone, spare = range(a + 1, c), range(b + 1, d)
        for true, row in pair_rows([true_rows[n] for n in alone], [read_rows[n] for n in spare]):
            place = next((n for n in spare if read_rows[n] is row), None)
            if true is None:
                extra.append((None, place))
            else:
                places[next(n for n in alone if true_rows[n] is true)] = place
    return [*zip(true_rows, places), *extra]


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
    for true, n in rows_beside(truth["rows"], read["rows"]):
        row, place = (None, "missing") if n is None else (read["rows"][n], n)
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
