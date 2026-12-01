"""
FastAPI Server for AegisWorkbench
Listens strictly on 127.0.0.1:8080 (Loopback only).
Provides REST endpoints for agent execution, deliverable downloads, and live air-gap telemetry.
"""

import os
from typing import Dict, Any, List, Optional
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, PlainTextResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from server.network_monitor import sovereign_monitor
from server.router import task_router
from server.agent import sovereign_agent

app = FastAPI(
    title="AegisWorkbench - Sovereign On-Premise Industrial AI",
    description="Air-Gapped Multi-Model Agentic Workbench for Refineries & Defense",
    version="1.0.0"
)

STATIC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "static"))
WORKSPACE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "workspace"))
DATA_SCANS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data", "sample_scans"))

os.makedirs(WORKSPACE_DIR, exist_ok=True)
os.makedirs(STATIC_DIR, exist_ok=True)
os.makedirs(DATA_SCANS_DIR, exist_ok=True)

class ChatRequest(BaseModel):
    prompt: str
    files: Optional[List[Dict[str, Any]]] = []
    manual_override: Optional[str] = None

@app.get("/", response_class=HTMLResponse)
async def serve_index():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_path):
        with open(index_path, "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>AegisWorkbench Server Online (127.0.0.1:8080)</h1>"

@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest):
    """Executes the ReAct multi-step agent workflow"""
    sovereign_monitor.record_activity("API_REQUEST", "POST /api/chat (Loopback)", len(req.prompt))
    result = sovereign_agent.run_agentic_workflow(
        prompt=req.prompt,
        files=req.files,
        manual_model_override=req.manual_override
    )
    return result

@app.get("/api/network-status")
async def network_status():
    """Returns live telemetry of active sockets and proves 0 WAN egress"""
    return sovereign_monitor.get_status()

@app.get("/api/network-audit")
async def download_network_audit():
    """Generates downloadable compliance certificate of data sovereignty"""
    report_text = sovereign_monitor.generate_audit_report()
    return PlainTextResponse(
        content=report_text,
        headers={"Content-Disposition": "attachment; filename=sovereign_airgap_audit_report.txt"}
    )

@app.get("/api/models")
async def get_models():
    """Lists registered open-weight models from models.yaml"""
    return {
        "models": task_router.get_all_models(),
        "runtime_provider": "Ollama / llama.cpp (On-Premises Local Host)",
        "airgap_enforced": True
    }

@app.get("/api/artifacts/{filename}")
async def get_artifact(filename: str):
    """Securely downloads generated office deliverables or preview plots"""
    safe_filename = os.path.basename(filename)
    file_path = os.path.join(WORKSPACE_DIR, safe_filename)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Artifact not found")

    # Determine media type
    media_type = "application/octet-stream"
    if safe_filename.endswith(".docx"):
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif safe_filename.endswith(".xlsx"):
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif safe_filename.endswith(".pptx"):
        media_type = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    elif safe_filename.endswith(".png"):
        media_type = "image/png"

    sovereign_monitor.record_activity("ARTIFACT_SERVED", f"127.0.0.1 file read ({safe_filename})", os.path.getsize(file_path))
    return FileResponse(file_path, media_type=media_type, filename=safe_filename)

@app.get("/api/samples/{name}")
async def get_sample_file(name: str):
    """Provides sample industrial scans (NDT report or P&ID schematic)"""
    safe_name = os.path.basename(name)
    file_path = os.path.join(DATA_SCANS_DIR, safe_name)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Sample not found")
    return FileResponse(file_path, media_type="image/png", filename=safe_name)

@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)):
    """Receives confidential local files into the workspace directory"""
    safe_filename = os.path.basename(file.filename)
    target_path = os.path.join(WORKSPACE_DIR, safe_filename)
    content = await file.read()
    with open(target_path, "wb") as f:
        f.write(content)
    
    sovereign_monitor.record_activity("LOCAL_FILE_UPLOAD", f"Staged {safe_filename} into workspace", len(content))
    return {
        "success": True,
        "filename": safe_filename,
        "size_bytes": len(content),
        "url": f"/api/artifacts/{safe_filename}"
    }

# Mount static files for CSS/JS
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
