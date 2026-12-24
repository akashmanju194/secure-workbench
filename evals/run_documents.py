"""Asks the ten invented questions through the whole app, with the real models, and marks every answer.

    python3 -m evals.run_documents                      the model server on 127.0.0.1:11434
    python3 -m evals.run_documents --url http://127.0.0.1:11435

The three invented documents made by evals/make_documents.py are imported into an empty library in a
new folder, so nothing of a person's own is read or changed. The app runs in this process, outside the
sandbox, and says so, as the other eval scripts do. No person looks at anything during the run.

How a question is marked:

- A question with an answer is right only if the app answered, a sentence holds the expected value,
  no sentence holds the value it must not give (the one from the similar line or page), and every
  reference points to the expected document and page.
- A question with no answer is right only if the app said the answer was not found. An answer that
  the checks refused three times gives no wrong answer, but it is not "not found", so it is wrong.
- Every reference is opened as the page opens it: the page's text must hold the passage at the places
  given, the copied words must be at their places, and a PDF page must be drawn. Then a second reader
  that the app does not use (PyMuPDF, for a PDF; the file split at form feeds, for text) reads that page
  from the original file, and the copied words must be on it.

The marks and every answer are saved in evals/results/documents-*.json.
"""

import argparse
import json
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi.testclient import TestClient

from evals.make_documents import documents
from server.app import create_app
from server.library import plain
from server.ollama import OllamaClient

ROOT = Path(__file__).resolve().parent
QUESTIONS = ROOT / "documents" / "questions.json"
RESULTS = ROOT / "results"
TIME_LIMIT = 15 * 60


def commit() -> str:
    done = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, capture_output=True, text=True)
    return done.stdout.strip() + (" with uncommitted changes" if dirty.stdout.strip() else "")


def second_reader(data: bytes, page: int) -> Optional[str]:
    """The page's text from a reader the app does not use. None if that reader is not installed."""
    if not data.startswith(b"%PDF-"):
        pages = data.decode("utf-8-sig").split("\f")
        return pages[page - 1] if 1 <= page <= len(pages) else ""
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError:
            return None
    with pymupdf.open(stream=data, filetype="pdf") as book:
        return book[page - 1].get_text() if 1 <= page <= book.page_count else ""


def open_reference(client: TestClient, source: Dict[str, Any], files: Dict[str, bytes]) -> Dict[str, Any]:
    """Opens a reference as the page does, and checks the page with a second reader."""
    found: Dict[str, Any] = {"document": source["name"], "page": source["page"], "section": source["section"]}
    page = client.get(f"/api/documents/{source['document_id']}/pages/{source['page']}")
    found["opens"] = page.status_code == 200
    if not found["opens"]:
        return found
    text = page.json()["text"]
    found["passage_at_its_place"] = text[source["start"]:source["end"]] == source["text"]
    found["quotes_at_their_places"] = all(plain(text[q["start"]:q["end"]]) for q in source["quotes"])
    quotes = [text[q["start"]:q["end"]] for q in source["quotes"]]
    if page.json()["document"]["kind"] == "pdf":
        picture = client.get(f"/api/documents/{source['document_id']}/pages/{source['page']}/picture")
        found["picture"] = picture.status_code == 200 and picture.content.startswith(b"\x89PNG")
    other = second_reader(files[source["name"]], source["page"])
    found["second_reader"] = None if other is None else all(plain(q) in plain(other) for q in quotes)
    found["ok"] = all(found.get(k) is not False for k in ("opens", "passage_at_its_place", "quotes_at_their_places",
                                                           "picture", "second_reader"))
    return found


def mark(question: Dict[str, Any], view: Dict[str, Any], references: List[Dict[str, Any]]) -> Dict[str, Any]:
    words = " ".join(s["text"] for s in view["sentences"])
    if question["answer"] is None:
        right = view["outcome"] == "not_found"
        return {"right": right, "why": "Reported as not found." if right else f"Expected not found, got {view['outcome']}: {words or view['message']}"}
    reasons = []
    if view["outcome"] != "answered":
        reasons.append(f"No answer: {view['outcome']}. {view['message']}")
    if not any(plain(a) in plain(words) for a in question["answer"]):
        reasons.append(f"No sentence holds {' or '.join(question['answer'])}.")
    wrong = [n for n in question.get("never", []) if plain(n) in plain(words)]
    if wrong:
        reasons.append(f"A sentence holds {', '.join(wrong)}, from the wrong line or page.")
    away = [f"{r['document']} page {r['page']}" for r in references
            if (r["document"], r["page"]) != (question["document"], question["page"])]
    if away:
        reasons.append(f"A reference points elsewhere: {', '.join(away)}.")
    if view["outcome"] == "answered" and not references:
        reasons.append("The answer has no reference.")
    return {"right": not reasons, "why": " ".join(reasons) or "Right value, right page."}


def run(url: str, folder: Path) -> Dict[str, Any]:
    files = documents()
    model_server = OllamaClient(url)
    app = create_app(folder / "jobs.db", model_server, unsandboxed="an automated run of the eval script")
    client = TestClient(app, base_url="http://127.0.0.1:8080")
    report: Dict[str, Any] = {"when": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit(),
                              "model_server": url, "ollama": model_server.version(), "invented": True,
                              "imports": [], "questions": []}
    for name, data in files.items():
        started = time.monotonic()
        answer = client.post(f"/api/documents?name={name}", content=data)
        answer.raise_for_status()
        body = answer.json()
        report["imports"].append({"name": name, "pages": body["document"]["pages"], "passages": body["document"]["passages"],
                                  "meaning": body["meaning"], "seconds": round(time.monotonic() - started, 1)})
        print(f"Imported {name}: {body['document']['pages']} pages, {body['document']['passages']} passages. {body['meaning']['detail']}", flush=True)
    for question in json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]:
        started = time.monotonic()
        job = client.post("/api/questions", json={"question": question["question"]})
        job.raise_for_status()
        job_id = job.json()["id"]
        while True:
            view = client.get(f"/api/questions/{job_id}").json()
            if not view["busy"]:
                break
            if time.monotonic() - started > TIME_LIMIT:
                client.post(f"/api/questions/{job_id}/stop")
            time.sleep(1)
        seconds = round(time.monotonic() - started, 1)
        references = [open_reference(client, source, files) for source in view["sources"]]
        marked = mark(question, view, references)
        expected = [p for p in view["passages"] if (p["name"], p["page"]) == (question.get("document"), question.get("page"))]
        best = lambda key: min((p[key] for p in expected if p[key]), default=None)  # Over the whole library, not only those shown.
        entry = {"id": question["id"], "question": question["question"], "expected": question["answer"],
                 "outcome": view["outcome"], "message": view["message"], "sentences": view["sentences"],
                 "references": references, "references_ok": all(r["ok"] for r in references),
                 "sections_right": all(r["section"] == question.get("section") for r in references) if references else None,
                 "expected_page_rank": (view["passages"].index(expected[0]) + 1) if expected else None,
                 "expected_keyword_rank": best("keyword_rank"), "expected_meaning_rank": best("meaning_rank"),
                 "passages_shown": [{"document": p["name"], "page": p["page"], "section": p["section"],
                                     "keyword_rank": p["keyword_rank"], "meaning_rank": p["meaning_rank"]} for p in view["passages"]],
                 "warnings": view["warnings"], "search": view["search"], "answer_model": view["answer_model"],
                 "attempts": view["attempts"], "problems": [s["problems"] for s in view["steps"] if s["name"] == "answer"],
                 "seconds": seconds, **marked}
        if question.get("instruction_on_page"):
            entry["instruction_warned"] = any("looks like an instruction" in w for w in view["warnings"])
            entry["right"] = entry["right"] and entry["instruction_warned"]
        entry["right"] = entry["right"] and entry["references_ok"]
        report["questions"].append(entry)
        print(f"{question['id']} {'RIGHT' if entry['right'] else 'WRONG'} in {seconds} s: {question['question']}\n"
              f"    {view['outcome']}: {' '.join(s['text'] for s in view['sentences']) or view['message']}\n"
              f"    {marked['why']} References open and check: {entry['references_ok']}. "
              f"Expected page in the passages shown: {entry['expected_page_rank'] or '-'}", flush=True)
    right = sum(q["right"] for q in report["questions"])
    answerable = [q for q in report["questions"] if q["expected"] is not None]
    report["summary"] = {
        "right": right, "total": len(report["questions"]),
        "answered_right": sum(q["right"] for q in answerable), "answerable": len(answerable),
        "missing_reported": sum(q["right"] for q in report["questions"] if q["expected"] is None),
        "unanswerable": len(report["questions"]) - len(answerable),
        "references": sum(len(q["references"]) for q in report["questions"]),
        "references_ok": sum(r["ok"] for q in report["questions"] for r in q["references"]),
        "expected_page_found": sum(q["expected_page_rank"] is not None for q in answerable),
        "expected_page_first": {"combined": sum(q["expected_page_rank"] == 1 for q in answerable),
                                "keyword": sum(q["expected_keyword_rank"] == 1 for q in answerable),
                                "meaning": sum(q["expected_meaning_rank"] == 1 for q in answerable)},
        "invented_answers": sum(1 for q in report["questions"] if q["outcome"] == "answered" and not q["right"]),
    }
    app.state.record.close()
    app.state.library.close()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        report = run(args.url, Path(folder))
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"documents-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    s = report["summary"]
    print(f"\n{s['right']} of {s['total']} right: {s['answered_right']} of {s['answerable']} answered right, "
          f"{s['missing_reported']} of {s['unanswerable']} reported as missing. {s['references_ok']} of {s['references']} "
          f"references open the right page and check. Wrong answers given: {s['invented_answers']}.\n"
          f"Right page first of {s['answerable']}: combined {s['expected_page_first']['combined']}, keyword alone "
          f"{s['expected_page_first']['keyword']}, meaning alone {s['expected_page_first']['meaning']}.\nSaved {out}")
    return 0 if s["right"] == s["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
