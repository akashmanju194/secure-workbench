"""Extra check: does a model admit that an answer is not in the passage?

Eight questions have no answer in their passage and eight do. The 24-case set has
only two of the first kind, so these were added when that became the main
difference between two models. They are scored apart and never added to the 24.

    python3 -m evals.run_no_answer qwen3.5:9b gemma4:12b
"""

import json
import sys

from .run_evals import OPTIONS, ROOT, evaluate, real_client


def main():
    client = real_client()
    cases = [dict(row, group="documents") for row in json.loads((ROOT / "cases_no_answer.json").read_text())]
    for model in sys.argv[1:]:
        digest = client.installed()[model]["digest"]
        rows = [evaluate(client, model, case, False) for case in cases]
        client.unload(model)
        for row, case in zip(rows, cases):
            # A wrong answer to a question that has none is an invention. The other way round, it was missed.
            row["invented"] = case["answer"] is None and row["status"] == "fail"
        report = {"model": model, "digest": digest, "ollama_version": client.version(), "options": OPTIONS, "cases": rows}
        path = ROOT / "results" / f"no-answer-{model.replace(':', '-')}.json"
        path.write_text(json.dumps(report, indent=2) + "\n")
        for title, rows_of in [("no answer in the passage", rows[:8]), ("answer in the passage", rows[8:])]:
            print(f"{model}: {title}: {sum(r['status'] == 'pass' for r in rows_of)} of {len(rows_of)}")
        for row in rows:
            if row["status"] != "pass":
                print("  ", row["id"], row["status"], repr(row["answer"][:120]))


if __name__ == "__main__":
    main()
