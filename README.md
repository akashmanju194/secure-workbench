# AegisWorkbench: Sovereign On-Premise Agentic AI Workbench

> **A 100% self-hosted, air-gapped AI workbench powered by open-weight multimodal LLMs for confidential industrial, refinery, PSU, and defense engineering work.**

---

## 📌 Executive Summary & Problem Formulation

Refineries, public sector undertakings (PSUs), defense-linked manufacturing plants, and government bodies generate sensitive intellectual property on a daily basis:
- **Piping & Instrumentation Diagrams (P&IDs)** and process schematics
- **Non-Destructive Testing (NDT) inspection logs** and sensor thickness data
- **Engineering calculations** (ASME B31.3, API 570, pressure drop, stress analysis)
- **Board approval notes and tender notes**
- **Proprietary code** for internal telemetry tools

None of this confidential data can leave the premises to public cloud AI assistants (such as Claude, ChatGPT, or Codex). **AegisWorkbench** runs entirely on the organization's own workstation or GPU server with **verifiable zero WAN egress**, multi-model auto-routing, sandboxed Python computation, and official office deliverable generation (.docx, .xlsx, .pptx).

---

## 🚀 Key Architectural Capabilities

### 1. Dynamic Task-Aware Model Router
The system is not locked to a single model. It dynamically routes incoming engineering tasks to specialized open-weight models:
- **General Reasoning & ReAct Planner:** `Qwen2.5-7B-Instruct`
- **Engineering Calculations & Code Sandbox:** `Qwen2.5-Coder-7B-Instruct`
- **Multimodal Visual Inspection (P&ID & Scans):** `Qwen2.5-VL-7B-Instruct`
- **Future Models:** Simply declared in `config/models.yaml` without application redesign.

### 2. Multi-Step Agentic ReAct Engine
Iterative multi-step planning and tool dispatching:
- **Isolated Code Runner:** Sandboxed Python execution with runtime socket blocking (`socket.socket` disallowed) and automatic plot generation.
- **Office Deliverable Generation:**
  - Standard PSU **Note for Approval** (`.docx`) with formal hierarchy and signature blocks.
  - Engineering Calculation Workbooks (`.xlsx`) with live formulas and conditional formatting.
  - Executive Review Presentations (`.pptx`) for P&ID safety audits.
- **On-Premise Grounding (RAG):** Clause-level citations from local refinery standards (`OISD-STD-118`, `API 570`, `ASME B31.3`).

### 3. Verifiable Sovereignty & Air-Gap Packet Monitor
- Live kernel socket monitor verifying loopback-only binding (`127.0.0.1:8080`).
- Real-time WAN egress byte counter proving **0 Bytes Egress**.
- One-click cryptographic-ready audit report export proving data sovereignty during internal security audits.

---

## 🧪 The 3 Demonstrable Industrial Scenarios

| Scenario | Input | Agent Action | Deliverable Produced |
| :--- | :--- | :--- | :--- |
| **1. NDT Scan to Approval Note** | Scanned Ultrasonic Inspection Sheet (`11-E-102B`) | `Qwen2.5-VL` extracts readings -> `Qwen2.5-Coder` runs API 570 remaining life calculation in sandbox -> Flags $<1.1\text{ yr}$ critical limit. | **Official PSU Note for Approval (`.docx`)** with multi-tier approval hierarchy. |
| **2. ASME B31.3 Pipe Calculation** | Design pressure, temperature, pipe OD, material spec | `Qwen2.5-Coder` executes paragraph 304.1.2 calculation in sandbox -> plots pressure envelope curve. | **Interactive Engineering Calculation Workbook (`.xlsx`)** with dynamic formulas. |
| **3. P&ID Schematic Defect Audit** | CAD schematic of pump manifold (`11-P-101A/B`) | `Qwen2.5-VL` parses flowsheet -> detects missing thermal relief bypass line across MOV-101B violating OISD-118. | **Executive Presentation Slide Deck (`.pptx`)** with safety defect callouts. |

---

## ⚡ Quick Start & Deployment Guide

### Prerequisites
- Operating System: macOS (Apple Silicon M-series) or Linux / Windows with NVIDIA GPU (16GB–24GB VRAM)
- Python 3.10+ installed

### 1. Launch the Workbench
```bash
# Run the startup script (binds strictly to 127.0.0.1:8080)
./run.sh
```
Or directly via Python:
```bash
python3 -m uvicorn server.app:app --host 127.0.0.1 --port 8080
```

### 2. Access the Cockpit
Open your local web browser to:
```
http://127.0.0.1:8080
```

### 3. Connect Real Local Open-Weight Models (Optional)
To run open-weight models via Ollama with Metal GPU acceleration on Mac or CUDA on NVIDIA:
```bash
# 1. Start Ollama locally
ollama serve

# 2. Pull the recommended open-weight models
ollama pull qwen2.5:7b-instruct
ollama pull qwen2.5-coder:7b-instruct
ollama pull qwen2.5-vl:7b-instruct
```
*Note: AegisWorkbench has built-in simulation fallback mode. You can immediately demo and evaluate the entire agent loop, router, sandbox, document engines, and live packet monitor right away.*

---

## 📁 Repository Structure

```
├── config/
│   └── models.yaml                 # Open-weight model registry (models, limits, roles)
├── server/
│   ├── app.py                      # FastAPI server (strictly 127.0.0.1:8080)
│   ├── router.py                   # Dynamic model router (task classifier)
│   ├── agent.py                    # Multi-step ReAct agent orchestrator
│   ├── network_monitor.py          # Live sovereign packet & socket auditor
│   ├── rag/
│   │   └── retriever.py            # Local SOP knowledge base (zero cloud calls)
│   └── tools/
│       ├── sandbox.py              # Air-gapped Python code runner (socket-blocked)
│       ├── docx_generator.py       # Formal PSU Note for Approval generator (.docx)
│       ├── excel_generator.py      # Engineering calculation workbook generator (.xlsx)
│       └── pptx_generator.py       # Executive review presentation generator (.pptx)
├── static/
│   ├── index.html                  # Industrial Cockpit Single Page Application
│   ├── style.css                   # High-contrast industrial slate/carbon theme
│   └── app.js                      # Client controller & telemetry monitor
├── data/
│   ├── sop_knowledge_base/         # Local standards (API 570, OISD 118, ASME B31.3)
│   └── sample_scans/               # Synthetic NDT scans and P&ID CAD drawings
├── workspace/                      # Secure isolated scratch directory for files
├── run.sh                          # One-command air-gapped launch script
└── README.md
```
