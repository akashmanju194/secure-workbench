"""Web server for Secure Workbench. Start it with ./run.sh."""


import json
import sqlite3
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from server.chat import Busy, Chat, read_events
from server.jobs import JobRecord, NotFound
from server.ollama import OllamaClient, OllamaError
from server.router import NoModel, choose, list_models

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"
LOCAL_NAMES = {"127.0.0.1", "localhost"}

# What is not built yet. The page shows this list as it is.
NOT_BUILT = [
    {"id": "files", "name": "File upload", "available": False, "detail": "Nothing can read uploaded files."},
    {"id": "inspection", "name": "Inspection note", "available": False, "detail": "Scan to checked Word note and Excel sheet."},
    {"id": "documents", "name": "Ask documents", "available": False, "detail": "No reference documents are loaded."},
    {"id": "code", "name": "Run code", "available": False, "detail": "Switched off until the sandbox is rebuilt."},
    {"id": "network", "name": "Network check", "available": False, "detail": "Network traffic is not being measured."},
]


class Message(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    chat_id: Optional[str] = None
    model: Optional[str] = None  # A role from the model list. Empty means the app chooses.


def create_app(database: Path = ROOT / "workspace" / "jobs.db", client: Optional[OllamaClient] = None) -> FastAPI:
    client = client or OllamaClient()
    record = JobRecord(database)
    chats = Chat(client, record, list_models)

    # FastAPI's own /docs and /redoc pages load scripts from the internet, so they are off.
    app = FastAPI(title="Secure Workbench", docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(sqlite3.Error)
    def record_problem(request: Request, problem: sqlite3.Error):
        return JSONResponse({"detail": "The job record could not be read or written. Check the free disk space."}, 500)

    @app.middleware("http")
    async def keep_page_local(request: Request, call_next):
        """Answers only this app's own page, and tells the browser to refuse anything from elsewhere."""
        origin = request.headers.get("origin")
        # A website open in the same browser must not be able to read or change the chats.
        if request.url.hostname not in LOCAL_NAMES or (origin and urlsplit(origin).netloc != request.url.netloc):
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
        chat = {"id": "chat", "name": "Chat", "available": True}
        try:
            choice = choose("chat", list_models(), client.installed())
            chat["detail"] = f"Ready with {choice['model']['name']}, on this computer."
        except (OllamaError, NoModel) as problem:
            chat.update(available=False, detail=str(problem))
        return {"features": [chat, *NOT_BUILT]}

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
            events = chats.start(body.message.strip(), body.chat_id, body.model)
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

    @app.post("/api/upload")
    def upload():
        files = next(f for f in NOT_BUILT if f["id"] == "files")
        raise HTTPException(503, f"{files['name']} is not available yet. {files['detail']}")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
