"""Exercise all ten code tasks on a running, automated, sandboxed test copy.

    WORKBENCH_WORKSPACE="$(mktemp -d)" WORKBENCH_AUTOMATED_TEST=1 WORKBENCH_PORT=8091 WORKBENCH_OLLAMA_PORT=11435 ./run.sh
    python3 -m evals.run_code_tasks --url http://127.0.0.1:8091

Use a separate, clean checkout with its own workspace. The test jobs stay in that copy.
All readings are invented. The model is never given this series or the expected values.
The commit recorded is the evaluator's checkout. Run the app from that same checkout.
"""
import argparse
import hashlib
import http.client
import json
import math
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

VALUES = [10.5, 10.0, 10.9, 9.0, 9.5]
EXPECTED = {"trend": -0.25, "loss": 1.0, "mean": 9.98, "range": 1.9, "latest": -0.5,
            "minimum": 9.0, "maximum": 10.9, "percent": 100 / 10.5, "offset": -0.48, "midrange": 9.95}


def request(port, path, body=None, file=False):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=45)
    try:
        connection.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        data = response.read()
        if response.status != 200:
            raise RuntimeError(f"Request to {path} failed ({response.status}): {data[:300]!r}")
        return data if file else json.loads(data)
    finally:
        connection.close()


def exercise(port, task, expected):
    path = "/api/code/" + request(port, "/api/code", {"task": task, "values": VALUES})["id"]
    deadline = time.monotonic() + 600
    while (job := request(port, path))["state"] == "running":
        if time.monotonic() >= deadline:
            request(port, path + "/stop", {})
            raise RuntimeError(f"Timed out on {task}.")
        time.sleep(0.5)
    step = job["steps"][0]
    attempts = step["details"].get("attempts", [])
    last = attempts[-1] if attempts else {}
    row = {"task": task, "model": step["model_id"], "digest": step["model_digest"], "ollama": step["runtime_version"],
           "expected": expected, "attempts": attempts, "error": step["error"], "passed": False}
    if job["state"] == "review" and job["automated"] and len(last.get("held_out", [])) == 3:
        actual = last["requested"]["actual"]
        if (all(check["passed"] for check in last["held_out"])
                and math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-10)):
            approval = request(port, path + "/approve", {"version": job["version"]})
            data = request(port, path + "/file", file=True)
            row["sha256"] = hashlib.sha256(data).hexdigest()
            row["passed"] = (approval["steps"][-1]["details"]["sha256"] == row["sha256"]
                             and b"No person approved" in data and last["code"].encode() in data)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8091")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    addr = re.fullmatch(r"http://127\.0\.0\.1:(\d{1,5})/?", args.url)
    if not addr or not 0 < int(addr[1]) < 65536:
        parser.error("Give the local app's address, http://127.0.0.1:port.")
    port = int(addr[1])
    if not request(port, "/api/code")["automated"]:
        parser.error("Use a test instance with WORKBENCH_AUTOMATED_TEST=1.")
    parts = request(port, "/api/sandbox")["parts"]
    if len(parts) != 3 or not all(p["on"] for p in parts):
        parser.error("The app, model server and runner must all be sandboxed.")
    root = Path(__file__).resolve().parents[1]
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=root, text=True)
    when = datetime.now(timezone.utc)
    report = {"when": when.isoformat(), "commit": commit, "uncommitted_changes": bool(dirty), "invented": True,
              "automated": True, "sandboxed_at_start": [p["name"] for p in parts], "values": VALUES, "cases": []}
    for task, expected in EXPECTED.items():
        row = exercise(port, task, expected)
        report["cases"].append(row)
        print(task, "PASS" if row["passed"] else "FAIL", len(row["attempts"]), "attempt(s)", row["error"] or "", flush=True)
    passed = sum(row["passed"] for row in report["cases"])
    report["summary"] = {"passed": passed, "total": len(EXPECTED), "target": 8}
    path = args.output or root / "evals" / "results" / f"code-{when:%Y%m%dT%H%M%SZ}.json"
    with path.open("x", encoding="utf8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    print(f"{passed}/{len(EXPECTED)} passed. Report saved to {path}")
    return 0 if passed >= 8 else 1


if __name__ == "__main__":
    raise SystemExit(main())
