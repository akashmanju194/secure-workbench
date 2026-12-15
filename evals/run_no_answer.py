"""Extra check: does a model admit that an answer is not in the passage?

Eight questions have no answer in their passage and eight do. The 24-case set has
only two of the first kind, so these were added when that became the main
difference between two models. They are scored apart and never added to the 24.
Read the failed answers too: a model can be right and still miss the asked format.

    python3 -m evals.run_no_answer qwen3.5:9b gemma4:12b
"""

from datetime import datetime, timezone
import json
import sys

from .run_evals import OPTIONS, ROOT, evaluate, real_client, save, test_hash


def run(client, model, out=ROOT / "results"):
    """Asks every question once and returns the path of a new report. It never replaces an earlier one."""
    digest = client.installed()[model]["digest"]
    cases = [dict(row, group="documents") for row in json.loads((ROOT / "cases_no_answer.json").read_text())]
    date = datetime.now(timezone.utc)
    try:
        rows = [evaluate(client, model, case, False) for case in cases]
    finally:
        client.unload(model)
    path = out / date.strftime("no-answer-%Y%m%dT%H%M%S-%fZ.json")
    save(path, dict(date=date.isoformat(), model=model, digest=digest, ollama_version=client.version(),
                    options=OPTIONS, think=False, test_hash=test_hash(cases), cases=rows))
    return path


def main():
    client, failed = real_client(), False
    for model in sys.argv[1:]:
        path = run(client, model)
        rows = json.loads(path.read_text())["cases"]
        print(path)
        for title, part in [("no answer in the passage", rows[:8]), ("answer in the passage", rows[8:])]:
            print(f"{model}: {title}: {sum(r['status'] == 'pass' for r in part)} of {len(part)}")
        for row in rows:
            failed = failed or row["status"] == "error"
            if row["status"] != "pass":
                print("  ", row["id"], row["status"], repr(row["answer"][:120]))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
