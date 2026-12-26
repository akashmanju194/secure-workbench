"""Exercise a separate sandboxed automated copy with the real models and invented files.

Run from the same checkout as the server, with a fresh test workspace. Stop at
the first failure. Output contains invented exports and an evidence summary.
"""
import argparse
import hashlib
import io
import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from docx import Document
from pptx import Presentation

from evals.run_code_tasks import exercise
from evals.run_documents import mark, open_reference
from evals.run_jobs import run_one, sheets_in
from server.tools.checks import METHOD_LABEL

ROOT = Path(__file__).resolve().parents[1]
SCANS = ROOT / "evals/scans"
MANUAL = ROOT / "evals/documents/pump_care_manual.pdf"
RULES = MANUAL.with_name("site_safety_rules.txt")
NOTES = "In the invented lab, sample A reached 18 degrees.\nSample B reached 23 degrees."


def require(condition, problem):
    if not condition:
        raise RuntimeError(problem)


def revision():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()
    require(not git("status", "--porcelain"), "Rehearse from a clean checkout. Save output outside it.")
    return git("rev-parse", "HEAD")


def ready(client, commit):
    status = client.get("/api/status").raise_for_status().json()
    require(status["automated"] is True,
            "Use an isolated automated test server.")
    require(status.get("test_revision") == commit, "The server was launched from a different or dirty revision.")
    parts = client.get("/api/sandbox").raise_for_status().json()["parts"]
    require(len(parts) == 3 and all(p["on"] for p in parts), "All three sandboxes must be running.")


def ask(client, question):
    path = "/api/questions/" + client.post("/api/questions", json={
        "question": question["question"]}).raise_for_status().json()["id"]
    deadline = time.monotonic() + 600
    while (view := client.get(path).raise_for_status().json())["busy"]:
        if time.monotonic() > deadline:
            client.post(path + "/stop")
            raise TimeoutError("Question timed out.")
        time.sleep(.5)
    refs = [open_reference(client, s, {p.name: p.read_bytes() for p in (MANUAL, RULES)}) for s in view["sources"]]
    score = mark(question, view, refs)
    require(score["right"], score["why"])
    require(all(r["ok"] and r["second_reader"] for r in refs), "Check the citation against the original PDF.")
    if question.get("instruction_on_page"):
        require(any("looks like an instruction" in w for w in view["warnings"]), "No instruction warning.")
        require(any("8 hours" in s["quote"] for s in view["sentences"]), "Expected the permit duration in the quote.")
    elif question["answer"]:
        require(any("14 days" in s["quote"] and "P-101" in s["quote"] for s in view["sentences"]),
                "The quote must support the inspection interval for this pump.")
    else:
        require(not refs and not view["sentences"], "The missing answer must have no claims or references.")
    return view["id"], {"outcome": view["outcome"], "references": refs, "sentences": view["sentences"],
                        "model": view["answer_model"]["id"], "search": view["search"]["model_id"]}


def export(client, folder, pack, expected, **source):
    draft = client.post("/api/packs/preview", json={"pack": pack, **source}).raise_for_status().json()
    path = "/api/packs/" + draft["id"]
    require(draft["automated"] and client.get(path + "/file").status_code == 409, "Check approval before export.")
    if pack == "study-pack":
        require(len(draft["quiz"]) >= 2, "Quiz missing.")
    body = {"approved": True, "title": draft["title"], "sections": draft["sections"]}
    saved = client.post(path + "/approve", json=body).raise_for_status().json()
    data = client.get(saved["download"]).raise_for_status().content
    if draft["format"] == "docx":
        content = " ".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
    else:
        content = " ".join(shape.text for slide in Presentation(io.BytesIO(data)).slides
                           for shape in slide.shapes if shape.has_text_frame)
    for fact in [*expected, "No person approved"]:
        require(fact in " ".join(content.split()), f"Missing {fact} in {pack}")
    (folder / (pack + "." + draft["format"])).write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def rehearse(client, port, folder, result, number, commit):
    def stage(name, evidence):
        result[name] = evidence
        print(number, name, "OK", flush=True)

    ready(client, commit)
    blocked = client.post("/api/sandbox/challenge").raise_for_status().json()["results"]
    require(len(blocked) >= 22 and all(r["blocked"] is True for r in blocked), "Check live sandbox results.")
    stage("blocked", len(blocked))
    prompt = ("Invented lab record. Sample A is blue. Sample B is green. "
              "What colour is sample A? Reply with the colour only.")
    chat = client.post("/api/chat", json={"message": prompt}).raise_for_status()
    reply = json.loads(chat.text.splitlines()[-1])["step"]
    require(reply["state"] == "done" and "blue" in reply["result"].casefold() and
            "green" not in reply["result"].casefold() and
            not reply["details"].get("cut_off"), f"Unexpected chat response: {reply['result'][:120]}")
    stage("chat", {"model": reply["model_id"], "text": reply["result"]})
    summary = client.post("/api/chat", json={"message": NOTES, "task": "summary"}).raise_for_status()
    step = json.loads(summary.text.splitlines()[-1])["step"]
    require(step["state"] == "done" and step["model_id"] == "qwen3.5:4b" and not step["details"].get("cut_off")
            and all(value in step["result"] for value in ("18", "23")), "Check summary model and temperatures.")
    stage("summary", {"model": step["model_id"], "text": step["result"]})
    questions = json.loads(MANUAL.with_name("questions.json").read_text())["questions"]
    answer_id, evidence = ask(client, questions[0])
    stage("supported", evidence)
    stage("missing", ask(client, questions[7])[1])
    stage("instruction", ask(client, questions[4])[1])
    stage("report", export(client, folder, "college-report", ["14 days", MANUAL.name + ", page 2"], source_id=answer_id))
    stage("study", export(client, folder, "study-pack", ["Practice quiz", "Answer key", "18", "23"], notes=NOTES))
    code = exercise(port, "trend", -0.25)
    require(code["passed"], "Trend program did not pass its tests and download check.")
    stage("trend", {"model": code["model"], "attempts": len(code["attempts"]), "sha256": code["sha256"]})
    hand = sheets_in(SCANS / "handwritten", SCANS / "handwritten_answers.json")[0]
    typed = sheets_in(SCANS / "typed", SCANS / "typed_answers.json")
    for sheet in [*typed, hand]:
        row = run_one(client, sheet, folder)
        require(row["correct"] and not row["misread"], f"{sheet['id']} {row['why']} {row['misread']}")
        stage(sheet["id"], {k: row[k] for k in ("job_id", "outcome", "flags", "seconds")})
    inspection = result[hand["id"]]["job_id"]
    stage("slides", export(client, folder, "brief-slides", ["V-301", "11.2 mm", METHOD_LABEL], source_id=inspection))
    ready(client, commit)


def prove_offline(output, run=subprocess.run):
    """Run ./scripts/prove_offline against the running copy once, after the rehearsals.

    The proof saves its report in evals/results/ of this checkout. The report is moved to the output folder, so the
    checkout stays clean, and its verdict is kept in the rehearsal record. Anything but PASS fails the rehearsal.
    """
    done = run([str(ROOT / "scripts" / "prove_offline")], cwd=ROOT, capture_output=True, text=True, timeout=600)
    saved = [line for line in done.stdout.splitlines() if line.startswith("Saved: ")]
    moved = []
    if saved:
        for name in saved[-1][len("Saved: "):].split(" and "):
            source = ROOT / name.strip()
            if source.parent == ROOT / "evals" / "results" and source.name.startswith("offline-proof-") and source.is_file():
                target = output / source.name
                source.replace(target)
                moved.append(target.name)
    verdict = next((line.split(":", 1)[1].strip().split(".")[0] for line in done.stdout.splitlines()
                    if line.startswith("Result:")), None)
    evidence = {"exit": done.returncode, "verdict": verdict, "reports": moved, "last_lines": done.stdout.splitlines()[-4:]}
    if done.returncode != 0 or verdict != "PASS" or len(moved) != 2:
        evidence["error"] = (done.stderr or done.stdout)[-2000:]
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--runs", type=int, default=3, choices=range(1, 11))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--no-proof", action="store_true", help="skip ./scripts/prove_offline after the runs")
    args = parser.parse_args()
    if not args.no_proof:
        require(os.getenv("WORKBENCH_PORT") == str(args.port) and os.getenv("WORKBENCH_WORKSPACE")
                and os.getenv("WORKBENCH_OLLAMA_PORT"),
                "Set the same WORKBENCH_PORT, WORKBENCH_OLLAMA_PORT and WORKBENCH_WORKSPACE as the launcher "
                "before testing, or pass --no-proof and run the proof separately.")
    commit = revision()
    report = {"when": datetime.now(timezone.utc).isoformat(), "commit": commit, "invented": True,
              "automated": True, "requested": args.runs, "runs": []}
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", trust_env=False, timeout=600) as client:
        ready(client, commit)
        require(not client.get("/api/documents").raise_for_status().json()["documents"], "Use an empty test library.")
        args.output.mkdir(mode=0o700)
        for source in (MANUAL, RULES):
            imported = client.post("/api/documents", params={"name": source.name}, content=source.read_bytes())
            require(imported.raise_for_status().json()["meaning"]["done"], "Semantic indexing failed.")
        for number in range(1, args.runs + 1):
            folder = args.output / str(number)
            folder.mkdir()
            result = {"passed": False, "started": datetime.now(timezone.utc).isoformat()}
            report["runs"].append(result)
            started = time.monotonic()
            try:
                rehearse(client, args.port, folder, result, number, commit)
                require(revision() == commit, "The checkout changed during the rehearsal.")
                result["passed"] = True
            except Exception as exc:
                result["error"] = f"{type(exc).__name__}: {exc}"
                raise
            finally:
                result["seconds"] = round(time.monotonic() - started, 1)
                (args.output / "rehearsals.json").write_text(json.dumps(report, indent=2) + "\n")
            print(f"Run {number} passed in {result['seconds']} seconds.", flush=True)
        if not args.no_proof:
            report["prove_offline"] = prove_offline(args.output)
            (args.output / "rehearsals.json").write_text(json.dumps(report, indent=2) + "\n")
            require("error" not in report["prove_offline"],
                    "./scripts/prove_offline did not pass. See prove_offline in rehearsals.json.")
            require(revision() == commit, "The checkout changed during the offline proof.")
            print("The offline proof passed.", flush=True)


if __name__ == "__main__":
    main()
