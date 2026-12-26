"""Web server for Secure Workbench. Start it with ./run.sh."""


import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from server import confinement
from server.ask import Questions
from server.chat import Busy, Chat, read_events
from server.code_task import install_code_tasks
from server.inspection import Inspections, Refused
from server.jobs import JobRecord, NotFound
from server.library import MAX_BYTES as DOCUMENT_BYTES, BadDocument, Library
from server.ollama import OllamaClient, OllamaError
from server.packs import install_packs
from server.router import NoModel, choose, list_models
from server.sandbox_status import SandboxStatus
from server.scan import MAX_BYTES, BadScan
from server.typed import template

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"
LOCAL_NAMES = {"127.0.0.1", "localhost"}


class Message(BaseModel):
    task: Literal["chat", "summary"] = "chat"
    message: str = Field(min_length=1, max_length=12000)
    chat_id: Optional[str] = None
    model: Optional[str] = None  # A role from the model list. Empty means the app chooses.


class Readings(BaseModel):
    """A person's corrections and answers. See Inspections.confirm."""
    sheet: Dict[str, Any]
    start_date: Optional[str] = None
    left_out: Dict[str, Optional[str]] = {}
    accepted: Dict[str, Optional[str]] = {}
    checked: List[str] = []
    deleted: List[int] = []  # Rows of a typed sheet that a person deleted. A scan's rows are left out instead.
    version: int  # Of the job as the page showed it. An answer to an earlier state is refused.


class Columns(BaseModel):
    """What each column of a CSV holds: {column number: field, or "not_used"}."""
    mapping: Dict[str, str]
    version: int


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class Again(BaseModel):
    version: int


class Words(BaseModel):
    words: Dict[str, str]
    version: int


class Decision(BaseModel):
    decision: str
    words: Dict[str, str] = {}
    extras: Dict[str, str] = {}
    reason: str = Field(default="", max_length=500)
    version: int


def create_app(database: Path = ROOT / "workspace" / "jobs.db", client: Optional[OllamaClient] = None,
               automated: Optional[bool] = None, unsandboxed: Optional[str] = None,
               skills: Optional[Path] = None) -> FastAPI:
    """automated is for a test in which no person looks at the readings. Every page and file of such a job says so.

    The app refuses to start outside macOS's sandbox. Only tests and evals may start it without one,
    by saying why in unsandboxed. The Sandbox tab then shows the sandbox as off, with that reason.
    """
    if unsandboxed is None and not confinement.is_sandboxed():
        raise confinement.NotConfined("Secure Workbench will not start outside macOS's sandbox. Start it with ./run.sh.")
    if automated is None:
        automated = os.environ.get("WORKBENCH_AUTOMATED_TEST") == "1"
    client = client or OllamaClient()
    record = JobRecord(database)
    turn = threading.Lock()  # Chat and inspections share it, because only one large model fits in memory.
    chats = Chat(client, record, lambda: list_models(), turn)
    inspections = Inspections(client, record, lambda: list_models(), turn, database.parent / "jobs", automated)
    test_revision = os.environ.get("WORKBENCH_TEST_REVISION") if automated else None
    sandboxing = SandboxStatus(database.parent, unsandboxed)
    library = Library(database.parent / "library.db", database.parent / "documents")
    questions = Questions(client, record, lambda: list_models(), turn, library)

    # FastAPI's own /docs and /redoc pages load scripts from the internet, so they are off.
    app = FastAPI(title="Secure Workbench", docs_url=None, redoc_url=None, openapi_url=None)

    install_packs(app, record, inspections, questions, database.parent / "packs", automated,
                  **({"skills": skills} if skills else {}))
    install_code_tasks(app, client, record, turn, sandboxing, automated)

    @app.exception_handler(sqlite3.Error)
    def record_problem(request: Request, problem: sqlite3.Error):
        return JSONResponse({"detail": "The job record could not be read or written. Check the free disk space."}, 500)

    @app.exception_handler(NotFound)
    def not_found(request: Request, problem: NotFound):
        return JSONResponse({"detail": str(problem)}, 404)

    @app.exception_handler(Busy)
    def busy(request: Request, problem: Busy):
        return JSONResponse({"detail": str(problem)}, 409)

    @app.exception_handler(Refused)
    def refused(request: Request, problem: Refused):
        return JSONResponse({"detail": str(problem), "problems": problem.problems, "view": problem.view}, 422)

    @app.middleware("http")
    async def keep_page_local(request: Request, call_next):
        """Answers only this app's own page, and tells the browser to refuse anything from elsewhere."""
        origin = request.headers.get("origin")
        # A website open in the same browser must not be able to read or change the chats.
        foreign = request.url.path.startswith("/api/") and request.headers.get("sec-fetch-site") in ("cross-site", "same-site")
        if (request.url.hostname not in LOCAL_NAMES or foreign
                or (origin and urlsplit(origin).netloc != request.url.netloc)):
            response = JSONResponse({"detail": "Only the page on this computer may use this app."}, status_code=403)
        else:
            response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/status")
    def status():
        inventory = list_models()
        try:
            installed, unavailable = client.installed(), None
        except OllamaError as exc:
            installed, unavailable = {}, str(exc)

        def pick(task):
            if unavailable:
                raise OllamaError(unavailable)
            return choose(task, inventory, installed)

        chat = {"id": "chat", "name": "Chat", "available": True}
        try:
            choice = pick("chat")
            chat["detail"] = f"Ready with {choice['model']['name']}, on this computer."
        except (OllamaError, NoModel) as problem:
            chat.update(available=False, detail=str(problem))
        note = {"id": "inspection", "name": "Inspection note", "available": True,
                "detail": "Scan, typed sheet or gauge CSV to checked Word note and Excel sheet. One-page PNG, JPG or PDF, .xlsx or .csv."}
        try:
            for need in ["read_scans", "read_forms", "write"]:
                pick(need)
        except (OllamaError, NoModel) as problem:
            note.update(available=False, detail=str(problem))
        documents = {"id": "documents", "name": "Ask documents", "available": True}
        try:
            pick("write")
            try:
                pick("search")
                documents["detail"] = "PDF and text files, searched by keyword and by meaning, answered with page references."
            except NoModel as problem:
                documents["detail"] = f"Keyword search only. Search by meaning is not available: {problem}"
        except (OllamaError, NoModel) as problem:
            documents.update(available=False, detail=str(problem))
        parts = sandboxing.view()["parts"]
        ready = all(part["on"] for part in parts)
        code = {"id": "code", "name": "Code and test", "available": ready,
                "detail": "The app, model server and runner must all be sandboxed."}
        if ready:
            try:
                model = pick("code")["model"]["name"]
                code["detail"] = f"Generate Python with {model} and check the result in the isolated runner."
            except (OllamaError, NoModel) as problem:
                code.update(available=False, detail=str(problem))
        packs = {"id": "packs", "name": "Create files", "available": True,
                 "detail": "Prepare a report, study pack or slide deck. Review the draft before export."}
        network = {"id": "network", "name": "Sandbox", "available": ready,
                   "detail": "All three processes report a sandbox. See the Sandbox tab for checks and limits." if ready
                   else "One or more processes are unavailable or outside the sandbox."}
        return {"features": [chat, note, documents, code, packs, network], "automated": automated,
                "test_revision": test_revision}

    @app.get("/api/models")
    def models():
        try:
            installed, problem = client.installed(), None
        except OllamaError as error:
            installed, problem = {}, str(error)
        return {"problem": problem, "models": [{
            **m, "installed": m["id"] in installed,
            "installed_version": installed.get(m["id"], {}).get("digest"),
        } for m in list_models()]}

    @app.post("/api/chat")
    def chat(body: Message):
        if not body.message.strip():
            raise HTTPException(422, "Type a message first.")
        try:
            events = chats.start(body.message.strip(), body.chat_id, body.model, task=body.task)
        except Busy as problem:
            raise HTTPException(409, str(problem)) from None
        except NotFound:
            raise HTTPException(404, "That chat does not exist. It may have been deleted.") from None
        except (OllamaError, NoModel) as problem:
            raise HTTPException(503, str(problem)) from None
        # One line of JSON for each event. If the page is closed, the reply is still finished and saved.
        return StreamingResponse((json.dumps(event) + "\n" for event in read_events(events)),
                                 media_type="application/x-ndjson")

    @app.post("/api/replies/{step_id}/stop")
    def stop(step_id: int):
        return {"stopped": chats.stop(step_id)}

    @app.get("/api/chats")
    def list_chats():
        return {"chats": record.list_jobs("chat")}

    @app.get("/api/chats/{chat_id}")
    def open_chat(chat_id: str):
        try:
            return chats.open(chat_id)
        except NotFound:
            raise HTTPException(404, "That chat does not exist. It may have been deleted.") from None

    @app.delete("/api/chats/{chat_id}")
    def delete_chat(chat_id: str):
        try:
            chats.delete(chat_id)
        except Busy as problem:
            raise HTTPException(409, str(problem)) from None
        except NotFound:
            raise HTTPException(404, "That chat does not exist. It may have been deleted.") from None
        return {"deleted": chat_id}

    # Sandbox

    @app.get("/api/sandbox")
    def sandbox_view():
        return sandboxing.view()

    @app.post("/api/sandbox/challenge")
    def sandbox_challenge():
        """The app tries to reach the internet now. The page shows what stopped it, and the log keeps it."""
        try:
            return sandboxing.challenge()
        except RuntimeError as problem:
            raise HTTPException(409, str(problem)) from None

    # Inspections

    @app.post("/api/inspections")
    async def add_inspection(request: Request, name: str = "scan"):
        """The body is the file itself. It is read piece by piece, so a huge one is refused early."""
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > MAX_BYTES:
                raise HTTPException(413, f"The file is larger than {MAX_BYTES // 1024 // 1024} MB.")
        try:
            return {"id": await run_in_threadpool(inspections.create, bytes(data), name)}
        except BadScan as problem:
            raise HTTPException(422, str(problem)) from None

    @app.get("/api/inspections/template.xlsx")
    def blank_template():
        """The blank sheet to type an inspection into. Made by the app each time, so nothing is downloaded from elsewhere."""
        return Response(template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="inspection_template.xlsx"'})

    @app.get("/api/inspections")
    def list_inspections():
        return {"inspections": inspections.list()}

    @app.get("/api/inspections/{job_id}")
    def open_inspection(job_id: str):
        return inspections.view(job_id)

    @app.delete("/api/inspections/{job_id}")
    def delete_inspection(job_id: str):
        inspections.delete(job_id)
        return {"deleted": job_id}

    @app.get("/api/inspections/{job_id}/scan")
    def scan(job_id: str):
        return FileResponse(inspections.picture(job_id), media_type="image/png")

    @app.get("/api/inspections/{job_id}/files/{file_id}")
    def made_file(job_id: str, file_id: int):
        path = inspections.file(job_id, file_id)
        return FileResponse(path, filename=path.name, media_type="application/octet-stream")

    @app.post("/api/inspections/{job_id}/readings")
    def confirm(job_id: str, body: Readings):
        return inspections.confirm(job_id, body.model_dump())

    @app.post("/api/inspections/{job_id}/columns")
    def map_columns(job_id: str, body: Columns):
        return inspections.map_columns(job_id, body.mapping, body.version)

    @app.post("/api/inspections/{job_id}/again")
    def again(job_id: str, body: Again):
        return inspections.again(job_id, body.version)

    @app.post("/api/inspections/{job_id}/words")
    def save_words(job_id: str, body: Words):
        return inspections.save_words(job_id, body.words, body.version)

    @app.post("/api/inspections/{job_id}/decision")
    def decide(job_id: str, body: Decision):
        return inspections.decide(job_id, body.decision, body.words, body.extras, body.reason, body.version)

    @app.post("/api/inspections/{job_id}/stop")
    def stop_inspection(job_id: str):
        return {"stopped": inspections.stop(job_id)}

    # Ask documents

    @app.post("/api/documents")
    async def add_document(request: Request, name: str = "document"):
        """The body is the file itself. Plain code reads it, and the original is kept unchanged."""
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > DOCUMENT_BYTES:
                raise HTTPException(413, f"The file is larger than {DOCUMENT_BYTES // 1024 // 1024} MB.")
        try:
            document = await run_in_threadpool(library.add, bytes(data), name)
        except BadDocument as problem:
            raise HTTPException(422, str(problem)) from None
        return {"document": document, "meaning": await run_in_threadpool(index_now)}

    def index_now() -> Dict[str, Any]:
        """Gives the new passages their numbers for search by meaning, if no other model is working. Otherwise the next question does it."""
        try:
            choice = choose("search", list_models(), client.installed())
        except (OllamaError, NoModel) as problem:
            return {"done": False, "detail": f"Search by meaning is not available: {problem} Keyword search works."}
        if not turn.acquire(blocking=False):
            return {"done": False, "detail": "Another model is working now, so search by meaning is added when you next ask a question."}
        try:
            client.unload_others(choice["model"]["id"])
            count = library.index(client, choice["model"]["id"], choice["digest"])
            return {"done": True, "detail": f"{count} passages ready for search by meaning, with {choice['model']['name']}."}
        except OllamaError as problem:
            return {"done": False, "detail": f"Search by meaning could not be added: {problem} The next question tries again."}
        finally:
            turn.release()

    @app.get("/api/documents")
    def list_documents():
        return {"documents": library.documents()}

    def known(document_id: str) -> Dict[str, Any]:
        try:
            return library.document(document_id)
        except KeyError:
            raise HTTPException(404, "That document is not in the library. It may have been deleted.") from None

    @app.delete("/api/documents/{document_id}")
    def delete_document(document_id: str):
        known(document_id)
        library.delete(document_id)
        return {"deleted": document_id}

    @app.get("/api/documents/{document_id}/file")
    def original_document(document_id: str):
        """The original file, always as a download, so the browser never runs anything inside it."""
        document = known(document_id)
        return FileResponse(library.original(document_id), filename=document["name"], media_type="application/octet-stream",
                            content_disposition_type="attachment")

    @app.get("/api/documents/{document_id}/pages/{number}")
    def document_page(document_id: str, number: int):
        known(document_id)
        try:
            return library.page(document_id, number)
        except KeyError:
            raise HTTPException(404, "That page is not in this document.") from None

    @app.get("/api/documents/{document_id}/pages/{number}/picture")
    def document_picture(document_id: str, number: int):
        if known(document_id)["kind"] != "pdf":
            raise HTTPException(404, "A text file has no picture of its pages.")
        try:
            path = library.picture(document_id, number)
        except KeyError:
            raise HTTPException(404, "That page is not in this document.") from None
        except BadScan as problem:
            raise HTTPException(422, f"The page could not be drawn: {problem}") from None
        return FileResponse(path, media_type="image/png")

    @app.post("/api/questions")
    def ask(body: Question):
        try:
            return {"id": questions.ask(body.question)}
        except ValueError as problem:
            raise HTTPException(422, str(problem)) from None

    @app.get("/api/questions")
    def list_questions():
        return {"questions": questions.list()}

    @app.get("/api/questions/{job_id}")
    def open_question(job_id: str):
        return questions.view(job_id)

    @app.post("/api/questions/{job_id}/stop")
    def stop_question(job_id: str):
        return {"stopped": questions.stop(job_id)}

    @app.delete("/api/questions/{job_id}")
    def delete_question(job_id: str):
        questions.delete(job_id)
        return {"deleted": job_id}

    # For tests, which close the record as a restart would.
    app.state.record, app.state.inspections, app.state.sandboxing = record, inspections, sandboxing
    app.state.library, app.state.questions = library, questions
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
