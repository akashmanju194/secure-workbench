# DR. AMBEDKAR INSTITUTE OF TECHNOLOGY
### (Affiliated to VTU, Belgaum) Mallathahalli, Bengaluru – 560056
### School of Computer Science and Engineering
### Computer Science and Engineering Programme

---

```
[ COLLEGE EMBLEM / LOGO ]
(Aided by Govt. of Karnataka)
```

## A MINI-PROJECT SYNOPSIS ON
# “PROMETHEUS: SOVEREIGN ON-PREMISE AGENTIC AI WORKBENCH FOR CONFIDENTIAL INDUSTRIAL AND DEFENSE ENGINEERING”

**Submitted by**
* **Arjun A R** - `1DA24CS026`
* **Bhavya R** - `1DA24CS039`
* **Chethan S** - `1DA24CS044`

**Under the Guidance of**
**Sunanda V K**  
ASSISTANT PROFESSOR  
DEPT OF CSE  
DR AIT  
2026-27  

<div style="page-break-after: always;"></div>

---

## Table of Contents

| Sl. No | Content | Page No |
| :---: | :--- | :---: |
| **1** | Introduction | 1 |
| **2** | Literature Review | 2 |
| **3** | Objectives | 3 |
| **4** | Methodology | 4 |
| **5** | Requirement Specifications | 5 |
| **6** | Application of the project | 6 |
| **7** | Expected Outcome | 6 |
| **8** | References | 6 |

<div style="page-break-after: always;"></div>

---

## 1. INTRODUCTION

Industrial engineering facilities, petroleum refineries, Public Sector Undertakings (PSUs), and defense-linked manufacturing plants generate voluminous quantities of highly confidential technical intellectual property daily. These critical assets include Piping and Instrumentation Diagrams (P&IDs), process schematics, Non-Destructive Testing (NDT) ultrasonic inspection logs, wall thickness sensor datasets, mathematical stress calculations governed by statutory standards (ASME B31.3, API 570), and sensitive board tender notes. Commercial cloud-hosted artificial intelligence solutions (e.g., ChatGPT, Claude, Azure OpenAI) pose severe risks of proprietary data exfiltration, regulatory infringement, and perimeter security breaches, rendering them unacceptable in sovereign, air-gapped engineering environments.

The proposed project, **PROMETHEUS**, is a sovereign, 100% self-hosted, air-gapped agentic AI workbench tailored specifically for confidential industrial, refinery, and defense engineering workflows. PROMETHEUS executes entirely on an organization's on-premise workstation or local GPU server with mathematically verifiable zero Wide Area Network (WAN) egress. The architecture integrates an intelligent task-aware model router that automatically dispatches incoming queries to specialized open-weight models (Qwen2.5 series: general reasoning, code/calculation, and multimodal vision), an isolated Python execution sandbox, and a local Retrieval-Augmented Generation (RAG) engine grounded in statutory refinery operating procedures.

PROMETHEUS operates as an autonomous engineering partner rather than a mere conversational chatbot. It automates end-to-end industrial workflows—from reading scanned raster schematics and running sandboxed numerical calculations to generating official multi-tier PSU deliverables (Word `.docx` Notes for Approval, formula-driven Excel `.xlsx` calculation workbooks, and PowerPoint `.pptx` executive presentation slide decks). Crucially, the workbench enforces strict localhost loopback confinement (`127.0.0.1`) and provides a real-time kernel socket monitor that continuously proves zero outbound WAN egress.

---

## 2. LITERATURE REVIEW

Large Language Models (LLMs) have achieved extraordinary breakthroughs in natural language understanding, code synthesis, and multimodal perception. However, the prevailing cloud-based Software-as-a-Service (SaaS) delivery paradigm creates an insurmountable vulnerability for critical national infrastructure and defense organizations. Research on corporate data sovereignty demonstrates that transmitting proprietary drawings and sensor readings to remote multi-tenant cloud servers introduces critical exposure to man-in-the-middle interception, persistent third-party logging, and unauthorized retraining. Consequently, on-premise execution is mandated for sovereign industrial workflows.

Recent advancements in open-weight models, notably the Qwen2.5 ecosystem (Qwen2.5-7B, Qwen2.5-Coder-7B, and Qwen2.5-VL-7B), have demonstrated reasoning and visual comprehension comparable to proprietary commercial models, while remaining compact enough for 4-bit/8-bit quantized execution on local workstation hardware (Apple Silicon unified memory or NVIDIA CUDA). This technological shift makes autonomous local AI feasible without external API dependencies.

The Reasoning and Acting (ReAct) paradigm synergizes chain-of-thought step-by-step reasoning with external tool dispatching. In engineering domains, ReAct agents can dynamically invoke Python symbolic solvers, calculators, and document generators. However, executing model-synthesized code introduces severe security risks. Contemporary literature on execution security stresses that sandboxes must implement Abstract Syntax Tree (AST) inspection, process isolation, and runtime socket interception to block unauthorized network calls.

Retrieval-Augmented Generation (RAG) is the industry standard for grounding model responses in authoritative technical standards. Typical RAG solutions rely on cloud-hosted vector databases, which violate air-gap protocols. A sovereign industrial assistant requires local token-based indexing and semantic cosine retrieval over engineering codes (API 570, ASME B31.3, OISD-STD-118), paired with deterministic document generation engines that convert calculation traces into standard enterprise deliverables.

PROMETHEUS synthesizes these paradigms into a unified, secure platform: coupling intent-based model routing, sandboxed code execution, local RAG knowledge grounding, and automated deliverable synthesis, validated by a kernel-level packet auditor that mathematically certifies zero WAN egress.

---

## 3. OBJECTIVES

* Develop a 100% self-hosted, air-gapped sovereign AI workbench that executes locally without external cloud dependencies.
* Implement a dynamic task-aware model router that automatically classifies task intent and attached media to dispatch queries to specialized open-weight models (reasoning, code, multimodal vision).
* Design an isolated, sandboxed Python execution engine with runtime socket network suppression (`socket.socket` disallowed) to safely run engineering calculations and generate parametric plots.
* Construct an on-premise Retrieval-Augmented Generation (RAG) knowledge engine referencing statutory engineering standards (ASME B31.3, API 570, OISD-STD-118).
* Engineer automated industrial deliverable engines to produce formal PSU Notes for Approval (`.docx`), dynamic calculation workbooks (`.xlsx`), and executive slide decks (`.pptx`).
* Build a real-time network sovereign monitor and air-gap packet auditor that verifies strict loopback binding (`127.0.0.1`) and logs verifiable proof of zero WAN egress.
* Construct an intuitive, high-contrast industrial cockpit web interface for seamless human-in-the-loop task orchestration and telemetry visualization.
* Validate the complete system through demonstrable industrial benchmark scenarios: NDT ultrasonic scan evaluation, ASME pipe wall thickness computation, and P&ID safety defect auditing.

<div style="page-break-after: always;"></div>

---

## 4. METHODOLOGY

The project is implemented across the following structured stages:

1. **Requirement Analysis:** Formulate engineering and compliance needs across refineries, PSUs, and defense organizations; define air-gap security constraints, P&ID visual standards, and statutory deliverable formats.
2. **Architecture Design & Model Registry:** Design a modular, loosely coupled architecture and establish a YAML-based model registry defining model IDs, roles, VRAM parameters, and local inference endpoints.
3. **Dynamic Task Router Development:** Implement intent detection and media classification heuristics to route incoming user queries to general reasoning, code execution, or multimodal vision models with manual override support.
4. **Sandboxed Code Execution Engine:** Develop an isolated subprocess sandbox with runtime socket suppression to prevent outbound network access while enabling NumPy and Matplotlib scientific computation.
5. **Local RAG Pipeline Engineering:** Ingest and index statutory engineering codes (API 570, ASME B31.3, OISD-STD-118) using local token embeddings and cosine similarity for clause-level citation.
6. **Multi-Format Deliverable Synthesis:** Implement programmatic generation of enterprise-grade deliverables: PSU Notes for Approval (`.docx`) with approval blocks, calculation workbooks (`.xlsx`) with dynamic formulas, and executive review presentations (`.pptx`).
7. **Sovereign Network Monitoring & Auditing:** Build a background socket monitoring daemon that inspects active network connections, verifies loopback binding (`127.0.0.1`), and records cryptographic audit logs proving 0 Bytes WAN egress.
8. **Cockpit Interface & Benchmark Evaluation:** Develop a high-contrast industrial single-page application (SPA) and evaluate the end-to-end pipeline across three benchmark industrial scenarios.

### Proposed System Workflow

$$\text{Operator Input (Text/P\&ID/Scans)} \longrightarrow \text{Dynamic Model Router} \longrightarrow \text{Specialized Open-Weight LLM/VLM}$$
$$\longrightarrow \text{Agentic ReAct Loop} \longrightarrow \text{Local SOP RAG \& Socket-Blocked Sandbox}$$
$$\longrightarrow \text{Multi-Format Deliverables (.docx, .xlsx, .pptx)} \longrightarrow \text{Network Sovereign Packet Auditor}$$
$$\longrightarrow \text{Air-Gap Verified Output \& Operator Review}$$

---

## 5. REQUIREMENT SPECIFICATIONS

### 5.1 Hardware Requirements
* **Computer / Workstation:** Modern multi-core x86_64 processor (Intel Core i7/i9 or AMD Ryzen 7/9) or Apple Silicon (M1/M2/M3/M4 Pro/Max).
* **System Memory (RAM):** Minimum 16 GB unified RAM; 32 GB or higher recommended for smooth quantized 7B/14B parameter model execution.
* **Dedicated GPU Acceleration:** Apple Metal Unified Memory architecture or NVIDIA RTX 3080/4080/4090 or A4000/A5000 with minimum 16 GB VRAM.
* **Storage:** Minimum 50 GB free high-speed NVMe SSD storage for quantized model weights (GGUF), vector indices, and project deliverables.
* **Network Interface:** Loopback / isolated LAN adapter strictly isolated from external WAN connectivity.

<div style="page-break-after: always;"></div>

---

### 5.2 Software Requirements
* **Operating System:** macOS (13+ Ventura/Sonoma/Sequoia), Linux (Ubuntu 22.04 LTS / Debian 22), or Windows 11 with WSL2.
* **Programming Language:** Python 3.10 or higher.
* **Model Inference Engine:** Ollama / vLLM / llama.cpp local server serving quantized GGUF/AWQ models.
* **Web Framework & Backend:** FastAPI, Uvicorn (ASGI server), HTTPX for asynchronous IPC.
* **Computation & Auditing Libraries:** NumPy, Matplotlib, psutil, PyYAML.
* **Office Deliverable Engines:** `python-docx` (Word), `openpyxl` (Excel), `python-pptx` (PowerPoint).
* **Frontend Cockpit:** Modern HTML5, Vanilla CSS3 (Slate/Carbon theme), Vanilla JavaScript (ES6+).
* **Development Environment:** Visual Studio Code, PyCharm, or Command Line Interface (CLI).

### 5.3 Functional Requirements
* **Accept Multimodal Inputs:** Process typed text prompts, engineering parameters, and raster images of P&IDs and NDT scans.
* **Dynamic Task Routing:** Automatically identify task intent and dispatch tasks to appropriate open-weight models with manual override support.
* **Sandboxed Execution:** Safely execute model-generated Python code in an isolated subprocess with runtime network socket interception.
* **Clause-Level SOP Grounding:** Ingest local engineering standards and retrieve verbatim citations without cloud dependency.
* **Automated Deliverable Generation:** Compile validated calculation results and visual plots into production Word, Excel, and PowerPoint files.
* **Air-Gap Monitoring:** Actively track open network sockets, verify loopback-only binding, and record audit events showing zero WAN egress.
* **Simulation Fallback Mode:** Seamlessly simulate execution workflows for testing and demonstration when local LLMs are inactive.

### 5.4 Non-Functional Requirements
* **Data Sovereignty & Security:** Strict on-premise execution guaranteeing 0 Bytes of WAN egress and complete prevention of data leakage.
* **Usability:** A clear, high-contrast industrial cockpit interface providing transparent execution steps and instantaneous artifact downloads.
* **Reliability & Fault Tolerance:** Resilient execution handling that intercepts code runtime errors and prevents system crashes.
* **Low Latency:** Sub-second model routing and rapid local tool execution optimized for engineering workstations.
* **Modularity & Extensibility:** Support for registering new open-weight models via YAML configuration without rewriting application logic.
* **Auditability & Transparency:** Complete inspectability of reasoning traces, sandboxed code, and network socket activity logs.

---

## 6. APPLICATION OF THE PROJECT

* **Petroleum Refineries & Petrochemical Plants:** Automated NDT ultrasonic thickness analysis, API 570 remaining life calculation, and generation of formal PSU Notes for Approval.
* **Piping & Pressure Vessel Engineering:** Verification of ASME B31.3 wall thickness calculations and generation of dynamic engineering workbooks.
* **Process Safety Audits:** Multimodal computer vision analysis of P&ID engineering schematics to detect missing safety bypasses and OISD-118 violations.
* **Defense & Public Sector Undertakings:** Secure, air-gapped drafting of confidential board approval notes, tender notes, and procurement specifications.
* **Critical Infrastructure Telemetry:** On-premise processing of proprietary telemetry logs and sensor time-series without exposing operational data.

---

## 7. EXPECTED OUTCOME

The expected outcome is a fully functional, production-ready sovereign agentic AI workbench titled **PROMETHEUS**. The system runs 100% locally on workstation hardware, autonomously ingesting complex industrial queries and schematics, routing them to specialized open-weight models, conducting multi-step ReAct reasoning, executing code in a network-blocked sandbox, and generating formal enterprise deliverables (`.docx`, `.xlsx`, `.pptx`). Furthermore, it provides real-time verification of zero WAN egress via an integrated network packet auditor, establishing a dependable benchmark for air-gapped, privacy-preserving AI in sensitive engineering domains.

<div style="page-break-after: always;"></div>

---

## 8. REFERENCES

1. American Petroleum Institute (API). (2016). *API 570: Piping Inspection Code: In-service Inspection, Rating, Repair, and Alteration of Piping Systems* (4th ed.). API Publishing Services, Washington, D.C.
2. American Society of Mechanical Engineers (ASME). (2022). *ASME B31.3: Process Piping Design Standard*. ASME Press, New York.
3. Devlin, J., Chang, M.-W., Lee, K., and Toutanova, K. (2019). BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding. *Proceedings of NAACL-HLT*, 4171–4186.
4. Lewis, P., Perez, E., Piktus, A., Petroni, F., Karpukhin, V., Goyal, N., Küttler, H., Lewis, M., Yih, W.-t., Rocktäschel, T., Riedel, S., and Kiela, D. (2020). Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks. *Advances in Neural Information Processing Systems (NeurIPS)*, 33, 9459–9474.
5. Oil Industry Safety Directorate (OISD). (2018). *OISD-STD-118: Layouts for Oil and Gas Installations*. Ministry of Petroleum & Natural Gas, Government of India.
6. Yang, A., Yang, B., Hui, B., Zheng, B., Yu, B., Zhou, C., ... and Zhu, T. (2024). Qwen2.5 Technical Report. *arXiv preprint arXiv:2412.15115*.
7. Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., and Cao, Y. (2023). ReAct: Synergizing Reasoning and Acting in Language Models. *Proceedings of the International Conference on Learning Representations (ICLR)*.
