"""Web server for Secure Workbench. Start it with ./run.sh."""

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from server.router import list_models

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

# The single list of what works. The page shows it as it is.
FEATURES = [
    {"id": "chat", "name": "Chat", "available": False, "detail": "No model is connected."},
    {"id": "files", "name": "File upload", "available": False, "detail": "Nothing can read uploaded files."},
    {"id": "inspection", "name": "Inspection note", "available": False, "detail": "Scan to checked Word note and Excel sheet."},
    {"id": "documents", "name": "Ask documents", "available": False, "detail": "No reference documents are loaded."},
    {"id": "code", "name": "Run code", "available": False, "detail": "Switched off until the sandbox is rebuilt."},
    {"id": "network", "name": "Network check", "available": False, "detail": "Network traffic is not being measured."},
]

# FastAPI's own /docs and /redoc pages load scripts from the internet, so they are off.
app = FastAPI(title="Secure Workbench", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def keep_page_local(request: Request, call_next):
    """Tells the browser to refuse anything that does not come from this app."""
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/status")
def status():
    return {"features": FEATURES}


@app.get("/api/models")
def models():
    return {"models": list_models()}


def not_available(feature_id: str):
    feature = next(f for f in FEATURES if f["id"] == feature_id)
    raise HTTPException(status_code=503, detail=f"{feature['name']} is not available yet. {feature['detail']}")


@app.post("/api/chat")
def chat():
    not_available("chat")


@app.post("/api/upload")
def upload():
    not_available("files")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
