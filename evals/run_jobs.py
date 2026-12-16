"""Takes sheets through the whole app with the real models, with no person to help.

    python3 -m evals.run_jobs                              the development and handwritten sheets
    python3 -m evals.run_jobs --folder F --answers A.json  any other set, such as the unseen one

Every value is confirmed exactly as the app read it. None is corrected. A doubtful value
is ticked as compared, because that is what confirming as read means. No flag from the
checks is answered, so a sheet with one stops, as it must.

How a sheet is marked. These rules were written before the unseen sheets were opened:

- finished correctly: files were made, the sheet has no expected flag, every value matches
  the sheet, and every result matches a calculation from the true values.
- stopped correctly: the app made no note and asked, and either every expected flag was
  raised (a stain and an empty cell count as the same), or the sheet has none but a value
  was misread and the app flagged that very value.
- anything else is wrong. That includes a note with a misread value, even a doubtful one,
  and a stop on a sheet that was read without a mistake and has no expected flag.

A misread value counts as flagged if that value was marked doubtful or had a flag.
"""

import argparse
import json
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from evals.run_scans import answers, as_text, wrong_values
from server import note
from server.app import create_app
from server.readings import clean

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
        client.post(f"/api/inspections/{view['id']}/readings", json={"sheet": view["sheet"], "checked": checked}).raise_for_status()
        view = wait(client, view["id"])
    if view["phase"] == "approve":
        client.post(f"/api/inspections/{view['id']}/decision",
                    json={"decision": "approve", "words": view["words"]}).raise_for_status()
        view = wait(client, view["id"])
    result.update(mark(one, read_view, view))
    if keep and view["files"]:
        place = keep / one["id"]
        place.mkdir(parents=True, exist_ok=True)
        for made in view["files"]:
            (place / made["name"]).write_bytes(client.get(f"/api/inspections/{view['id']}/files/{made['id']}").content)
    seconds = {}
    for step in view["steps"]:
        if step["finished"]:
            name = step["name"] + (f" ({step['model']})" if step["model"] else "")
            took = datetime.fromisoformat(step["finished"]) - datetime.fromisoformat(step["started"])
            seconds[name] = round(seconds.get(name, 0) + took.total_seconds(), 1)
    return {**result, "seconds": seconds, "total_seconds": round(time.time() - began, 1),
            "drafts": sum(s["name"] == "draft" for s in view["steps"])}


def mark(one, read_view, view):
    """Applies the rules above."""
    read = read_view["sheet"]
    if read is None:
        return {"outcome": "not read", "correct": False, "why": view["message"], "misread": [], "flags": []}
    flags = [(f["type"], f["point_id"], f["field"]) for f in read_view["flags"]]
    marked = {(f["row"], f["field"]) for f in read_view["flags"]} | {(d["row"], d["field"]) for d in read_view["doubts"]}
    rows = {row["point_id"]: n for n, row in enumerate(read["rows"])}
    misread = wrong_values(one["sheet"], read)[0]
    for wrong in misread:
        wrong["flagged"] = (None if wrong["point"] is None else rows.get(wrong["read_point"]), wrong["field"]) in marked
    same_kind = lambda kind: "missing" if kind == "unreadable" else kind
    wanted = {(same_kind(f["type"]), f["point_id"], f["field"]) for f in one["expected_flags"]}
    raised = {(same_kind(kind), point, field) for kind, point, field in flags}
    result = {"misread": misread, "flags": flags, "doubtful": len(read_view["doubts"]), "missing_flags": sorted(map(str, wanted - raised))}
    if view["phase"] == "done":
        header = one["sheet"]["header"]
        true = None if wanted else note.calculate(one["sheet"], None, [])
        close = lambda a, b: a is b if None in (a, b) else abs(a - b) < 1e-9
        right = not wanted and not misread and len(true) == len(view["results"]) and all(
            close(t[k], r[k]) for t, r in zip(true, view["results"]) for k in ("short_term", "long_term", "governing", "remaining_years"))
        why = "" if right else "a note was made although the sheet has a problem" if wanted else "a value in the note is wrong"
        return {**result, "outcome": f"finished ({header['equipment_tag']})", "correct": right, "why": why}
    if view["phase"] != "confirm":
        return {**result, "outcome": view["phase"], "correct": False, "why": view["message"]}
    right = not wanted - raised if wanted else any(w["flagged"] for w in misread)
    return {**result, "outcome": "stopped to ask", "correct": right, "why": "" if right else (
        "an expected flag was not raised" if wanted else "the sheet has no problem and nothing misread was flagged")}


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
