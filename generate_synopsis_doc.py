"""
Script to generate the formatted Word document for PROMETHEUS Mini-Project Synopsis
matching the exact college format (Dr. Ambedkar Institute of Technology / VTU).
"""

import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

def set_cell_margins(cell, top=100, bottom=100, left=150, right=150):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('top', top), ('bottom', bottom), ('left', left), ('right', right)]:
        node = OxmlElement(f'w:{m}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)

def create_synopsis_doc(filename="PROMETHEUS_Synopsis.docx"):
    doc = docx.Document()

    # Set Margins (1 inch all around)
    for section in doc.sections:
        section.top_margin = Inches(1.0)
        section.bottom_margin = Inches(1.0)
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)
        section.different_first_page_header_footer = True

    # Base Styles
    normal_style = doc.styles['Normal']
    normal_style.font.name = 'Times New Roman'
    normal_style.font.size = Pt(12)
    normal_style.font.color.rgb = RGBColor(0, 0, 0)
    normal_style.paragraph_format.line_spacing = 1.15
    normal_style.paragraph_format.space_after = Pt(6)

    # -------------------------------------------------------------
    # PAGE 1: TITLE / COVER PAGE
    # -------------------------------------------------------------
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("DR. AMBEDKAR INSTITUTE OF TECHNOLOGY\n")
    r.bold = True
    r.font.size = Pt(17)
    r.font.name = 'Times New Roman'
    
    r2 = p.add_run("(Affiliated to VTU, Belgaum) Mallathahalli, Bengaluru – 560056\n")
    r2.font.size = Pt(11)
    r2.font.name = 'Times New Roman'

    r3 = p.add_run("School of Computer Science and Engineering\n")
    r3.bold = True
    r3.font.size = Pt(14)
    r3.font.name = 'Times New Roman'

    r4 = p.add_run("Computer Science and Engineering Programme\n")
    r4.bold = True
    r4.font.size = Pt(13)
    r4.font.name = 'Times New Roman'

    p.paragraph_format.space_after = Pt(28)

    # College Emblem Note / Placeholder Box
    p_logo = doc.add_paragraph()
    p_logo.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_logo = p_logo.add_run("[ COLLEGE EMBLEM / LOGO ]\n")
    r_logo.font.size = Pt(11)
    r_logo.font.italic = True
    r_logo_sub = p_logo.add_run("(Aided by Govt. of Karnataka)")
    r_logo_sub.font.size = Pt(10)
    r_logo_sub.font.bold = True
    p_logo.paragraph_format.space_after = Pt(36)

    # Synopsis Header & Title
    p_syn = doc.add_paragraph()
    p_syn.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_syn1 = p_syn.add_run("A MINI-PROJECT SYNOPSIS ON\n")
    r_syn1.bold = True
    r_syn1.font.size = Pt(12)

    r_title = p_syn.add_run("“PROMETHEUS: SOVEREIGN ON-PREMISE AGENTIC AI WORKBENCH FOR CONFIDENTIAL INDUSTRIAL AND DEFENSE ENGINEERING”\n")
    r_title.bold = True
    r_title.font.size = Pt(13.5)
    p_syn.paragraph_format.space_after = Pt(36)

    # Submitted By & Guidance
    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_sub = p_sub.add_run("Submitted by\n")
    r_sub.font.size = Pt(11)
    
    # Placeholders for names / USNs matching template
    r_names = p_sub.add_run(
        "Arjun A R - 1DA24CS026\n"
        "Bhavya R - 1DA24CS039\n"
        "Chethan S - 1DA24CS044\n"
    )
    r_names.bold = True
    r_names.font.size = Pt(12)
    p_sub.paragraph_format.space_after = Pt(28)

    p_guide = doc.add_paragraph()
    p_guide.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_guide.add_run("Under the Guidance of\n").font.size = Pt(11)
    
    r_gname = p_guide.add_run("Sunanda V K\n")
    r_gname.bold = True
    r_gname.font.size = Pt(12)
    
    r_gdes = p_guide.add_run(
        "ASSISTANT PROFESSOR\n"
        "DEPT OF CSE\n"
        "DR AIT\n"
        "2026-27"
    )
    r_gdes.font.size = Pt(11)
    p_guide.paragraph_format.space_after = Pt(0)

    # Page Break to Page 2
    doc.add_page_break()

    # -------------------------------------------------------------
    # PAGE 2: TABLE OF CONTENTS
    # -------------------------------------------------------------
    p_toc_head = doc.add_paragraph()
    p_toc_head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_th = p_toc_head.add_run("Table of Contents")
    r_th.bold = True
    r_th.font.size = Pt(16)
    p_toc_head.paragraph_format.space_after = Pt(18)

    table = doc.add_table(rows=1, cols=3)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    # Header Row
    hdr_cells = table.rows[0].cells
    hdr_cells[0].text = "Sl. No"
    hdr_cells[1].text = "Content"
    hdr_cells[2].text = "Page. No"

    col_widths = [Inches(1.0), Inches(4.3), Inches(1.2)]
    for i, w in enumerate(col_widths):
        hdr_cells[i].width = w

    for cell in hdr_cells:
        set_cell_margins(cell, top=120, bottom=120, left=150, right=150)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER if cell != hdr_cells[1] else WD_ALIGN_PARAGRAPH.LEFT
        for run in p.runs:
            run.font.bold = True
            run.font.size = Pt(12)
            run.font.name = 'Times New Roman'
        # Shading
        shading = parse_xml(r'<w:shd {} w:fill="E8E8E8"/>'.format(nsdecls('w')))
        cell._tc.get_or_add_tcPr().append(shading)

    toc_items = [
        ("1", "Introduction", "1"),
        ("2", "Literature Review", "2"),
        ("3", "Objectives", "3"),
        ("4", "Methodology", "4"),
        ("5", "Requirement Specifications", "5"),
        ("6", "Application of the project", "6"),
        ("7", "Expected Outcome", "6"),
        ("8", "References", "6")
    ]

    for sl, title, pg in toc_items:
        row_cells = table.add_row().cells
        for i, w in enumerate(col_widths):
            row_cells[i].width = w
            set_cell_margins(row_cells[i], top=90, bottom=90, left=150, right=150)

        row_cells[0].text = sl
        row_cells[0].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        row_cells[1].text = title
        row_cells[1].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.LEFT
        row_cells[2].text = pg
        row_cells[2].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER

        for c in row_cells:
            for r in c.paragraphs[0].runs:
                r.font.name = 'Times New Roman'
                r.font.size = Pt(11.5)

    # Set table borders to clean thin lines
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        r'<w:tblBorders {} >'
        r'  <w:top w:val="single" w:sz="6" w:space="0" w:color="888888"/>'
        r'  <w:bottom w:val="single" w:sz="6" w:space="0" w:color="888888"/>'
        r'  <w:left w:val="single" w:sz="6" w:space="0" w:color="888888"/>'
        r'  <w:right w:val="single" w:sz="6" w:space="0" w:color="888888"/>'
        r'  <w:insideH w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
        r'  <w:insideV w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
        r'</w:tblBorders>'.format(nsdecls('w'))
    )
    tblPr.append(borders)

    # Page Break to Page 3
    doc.add_page_break()

    # -------------------------------------------------------------
    # PAGE 3: 1. INTRODUCTION, 2. LITERATURE REVIEW, 3. OBJECTIVES
    # -------------------------------------------------------------
    def add_section_heading(num_and_title):
        p = doc.add_paragraph()
        r = p.add_run(num_and_title)
        r.bold = True
        r.font.size = Pt(13)
        r.font.name = 'Times New Roman'
        p.paragraph_format.space_before = Pt(14)
        p.paragraph_format.space_after = Pt(6)
        return p

    def add_body_p(text):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        r = p.add_run(text)
        r.font.name = 'Times New Roman'
        r.font.size = Pt(11)
        p.paragraph_format.line_spacing = 1.15
        p.paragraph_format.space_after = Pt(6)
        return p

    def add_bullet_p(text):
        p = doc.add_paragraph(style='List Bullet')
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        r = p.add_run(text)
        r.font.name = 'Times New Roman'
        r.font.size = Pt(11)
        p.paragraph_format.line_spacing = 1.15
        p.paragraph_format.space_after = Pt(4)
        return p

    # 1. INTRODUCTION
    add_section_heading("1. INTRODUCTION")
    add_body_p(
        "Industrial engineering facilities, petroleum refineries, Public Sector Undertakings (PSUs), and defense "
        "manufacturing units generate voluminous quantities of highly confidential technical intellectual property daily. "
        "These assets comprise Piping and Instrumentation Diagrams (P&IDs), Non-Destructive Testing (NDT) ultrasonic inspection logs, "
        "mathematical safety calculations governed by ASME and API codes, and sensitive executive notes for board approval. "
        "Traditional cloud-hosted artificial intelligence solutions (e.g., ChatGPT, Claude) pose severe risks of data exfiltration, "
        "intellectual property infringement, and regulatory non-compliance, making them unacceptable for air-gapped sovereign environments."
    )
    add_body_p(
        "The proposed project, PROMETHEUS, is a sovereign, 100% self-hosted, air-gapped agentic AI workbench tailored specifically "
        "for confidential industrial and defense engineering workflows. PROMETHEUS operates entirely on an organization's local workstation "
        "or on-premise GPU server with mathematically verifiable zero Wide Area Network (WAN) egress. The system incorporates an intelligent "
        "task-aware model router that dynamically dispatches incoming queries to specialized open-weight models (Qwen2.5 series for reasoning, "
        "code computation, and multimodal vision), an isolated Python execution sandbox, and a local Retrieval-Augmented Generation (RAG) "
        "engine grounded in refinery and industrial standards."
    )
    add_body_p(
        "PROMETHEUS acts as an autonomous engineering co-pilot rather than an opaque chat interface. It automates end-to-end industrial "
        "pipelines—from reading scanned raster schematics to running sandboxed calculation scripts and generating formal multi-tier deliverables "
        "(Word .docx Notes for Approval, live Excel .xlsx calculation workbooks, and PowerPoint .pptx executive slides). Crucially, the workbench "
        "enforces strict loopback network confinement and provides an active socket audit trail to certify absolute data sovereignty."
    )

    # 2. LITERATURE REVIEW
    add_section_heading("2. LITERATURE REVIEW")
    add_body_p(
        "Large Language Models (LLMs) have demonstrated extraordinary proficiency in natural language reasoning and code synthesis. "
        "However, commercial cloud deployment models create an insurmountable barrier for defense installations and critical infrastructure. "
        "Research in data sovereignty highlights the vulnerability of proprietary corporate data to man-in-the-middle interception, cloud provider "
        "logging, and secondary model retraining without enterprise consent. Consequently, on-premise execution is mandated for sensitive engineering."
    )
    add_body_p(
        "Recent breakthroughs in open-weight models, specifically the Qwen2.5 family (Qwen2.5-7B, Qwen2.5-Coder-7B, and Qwen2.5-VL-7B), "
        "have demonstrated reasoning benchmarks competitive with proprietary frontier models while remaining compact enough for quantized execution "
        "on local workstation hardware (Apple Silicon unified memory or NVIDIA RTX GPUs). This shift enables high-performance local AI inference "
        "without external API connectivity."
    )
    add_body_p(
        "The Reasoning and Acting (ReAct) paradigm combines chain-of-thought prompting with dynamic tool execution, allowing language models "
        "to interleave reasoning traces with external tool dispatching. In engineering domains, applying ReAct enables models to invoke symbolic "
        "solvers, calculators, and file parsers. However, running LLM-generated code presents security hazards. Research in sandboxing emphasizes "
        "the necessity of AST parsing, process isolation, and runtime socket blocking to eliminate arbitrary network requests and data leakage."
    )
    add_body_p(
        "Retrieval-Augmented Generation (RAG) has emerged as the standard architecture for mitigating model hallucinations by grounding responses "
        "in authoritative source documents. Conventional RAG frameworks depend on cloud vector databases, which defeats air-gap constraints. An effective "
        "industrial assistant requires fully local vectorization and clause-level citation across specialized standards such as API 570, ASME B31.3, "
        "and OISD-STD-118, coupled with deterministic programmatic document generation engines."
    )
    add_body_p(
        "PROMETHEUS integrates these disparate domains into a unified, sovereign architecture: combining intent-based model routing, sandboxed "
        "computational isolation, local RAG knowledge grounding, and automated multi-format deliverable generation, validated by a kernel-level "
        "air-gap packet monitor."
    )

    # 3. OBJECTIVES
    add_section_heading("3. OBJECTIVES")
    add_bullet_p("Develop a 100% self-hosted, air-gapped sovereign AI workbench that executes locally with verifiable zero WAN egress.")
    add_bullet_p("Implement a dynamic task-aware model router that automatically dispatches tasks across specialized open-weight models (reasoning, code, multimodal vision).")
    add_bullet_p("Design an isolated, sandboxed Python execution engine with runtime socket network blocking to safely compute engineering equations and generate plots.")
    add_bullet_p("Build an on-premise Retrieval-Augmented Generation (RAG) knowledge engine referencing statutory engineering standards (ASME B31.3, API 570, OISD-118).")
    add_bullet_p("Engineer automated document generators to produce standard PSU Notes for Approval (.docx), dynamic calculation workbooks (.xlsx), and review slides (.pptx).")
    add_bullet_p("Implement an active network sovereign monitor and air-gap auditor that inspects OS sockets and certifies zero WAN egress bytes in real time.")
    add_bullet_p("Construct an intuitive, high-contrast industrial cockpit web interface for seamless human-in-the-loop task orchestration and telemetry visualization.")
    add_bullet_p("Validate the prototype through demonstrable industrial scenarios including NDT scan processing, pipe thickness calculation, and P&ID defect auditing.")

    # Page Break to Page 4
    doc.add_page_break()

    # -------------------------------------------------------------
    # PAGE 4: 4. METHODOLOGY & 5.1 HARDWARE REQUIREMENTS
    # -------------------------------------------------------------
    add_section_heading("4. METHODOLOGY")
    add_body_p("The project will be implemented across the following structured stages:")
    
    stages = [
        ("1. Requirement Analysis", "Identify target workflows across refineries, PSUs, and defense engineering; establish data privacy constraints, P&ID visual standards, and deliverable format templates."),
        ("2. Architecture Design & Model Registry", "Formulate a modular, loosely coupled architecture and establish a YAML-based model registry defining roles, context limits, and local inference endpoints."),
        ("3. Dynamic Task Router Development", "Implement intent detection and media classifier heuristics to route incoming user queries to general reasoning, code execution, or multimodal vision models."),
        ("4. Sandboxed Code Execution Engine", "Develop an isolated subprocess sandbox with runtime socket suppression (blocking socket.socket) to prevent outbound network access while enabling NumPy and Matplotlib computation."),
        ("5. Local RAG Pipeline Engineering", "Ingest and index statutory engineering codes (API 570, ASME B31.3, OISD-118) using local token embeddings and cosine similarity for clause-level citation."),
        ("6. Multi-Format Deliverable Synthesis", "Programmatic generation of enterprise-grade deliverables: PSU Notes for Approval (.docx) with signature blocks, calculation workbooks (.xlsx) with dynamic formulas, and executive slides (.pptx)."),
        ("7. Sovereign Network Monitoring & Auditing", "Build a background socket monitoring daemon that inspects active network connections, verifies loopback binding (127.0.0.1), and records cryptographic audit logs."),
        ("8. Cockpit Interface & Test Bench Evaluation", "Develop a high-contrast industrial single-page application (SPA) and evaluate the complete system across three benchmark industrial scenarios.")
    ]

    for title, desc in stages:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.line_spacing = 1.15
        p.paragraph_format.space_after = Pt(4)
        r_t = p.add_run(f"{title}: ")
        r_t.bold = True
        r_t.font.name = 'Times New Roman'
        r_t.font.size = Pt(11)
        r_d = p.add_run(desc)
        r_d.font.name = 'Times New Roman'
        r_d.font.size = Pt(11)

    p_wf_h = doc.add_paragraph()
    r_wf = p_wf_h.add_run("Proposed System Workflow")
    r_wf.bold = True
    r_wf.font.size = Pt(11.5)
    p_wf_h.paragraph_format.space_before = Pt(8)
    p_wf_h.paragraph_format.space_after = Pt(3)

    add_body_p(
        "Operator input (text/P&ID schematics/NDT logs) → dynamic task router → specialized open-weight model "
        "(Qwen2.5 / Coder / VL) → agentic ReAct loop → local RAG standard retrieval & sandboxed code runner "
        "→ multi-format deliverable generators (.docx, .xlsx, .pptx) → network sovereign packet monitor "
        "→ air-gap verified output & operator review."
    )

    add_section_heading("5. REQUIREMENT SPECIFICATIONS")
    
    p_subh = doc.add_paragraph()
    r_sh = p_subh.add_run("5.1 Hardware Requirements")
    r_sh.bold = True
    r_sh.font.size = Pt(11.5)
    p_subh.paragraph_format.space_before = Pt(4)
    p_subh.paragraph_format.space_after = Pt(3)

    add_bullet_p("Computer / Workstation: Modern multi-core x86_64 processor (Intel Core i7/i9 or AMD Ryzen 7/9) or Apple Silicon (M1/M2/M3/M4 Pro/Max).")
    add_bullet_p("System Memory (RAM): Minimum 16 GB unified RAM; 32 GB or higher recommended for smooth quantized 7B/14B parameter model execution.")
    add_bullet_p("Dedicated GPU Acceleration: Apple Metal Unified Memory architecture or NVIDIA RTX 3080/4080/4090 or A4000/A5000 with minimum 16 GB VRAM.")
    add_bullet_p("Storage: Minimum 50 GB free high-speed NVMe SSD storage for quantized model weights (GGUF), vector indices, and project deliverables.")
    add_bullet_p("Network Interface: Loopback / isolated LAN adapter strictly isolated from external WAN connectivity.")

    # Page Break to Page 5
    doc.add_page_break()

    # -------------------------------------------------------------
    # PAGE 5: 5.2 - 5.4, 6. APPLICATION, 7. EXPECTED OUTCOME
    # -------------------------------------------------------------
    p_subh = doc.add_paragraph()
    r_sh = p_subh.add_run("5.2 Software Requirements")
    r_sh.bold = True
    r_sh.font.size = Pt(11.5)
    p_subh.paragraph_format.space_before = Pt(4)
    p_subh.paragraph_format.space_after = Pt(3)

    add_bullet_p("Operating System: macOS (13+ Ventura/Sonoma/Sequoia), Linux (Ubuntu 22.04 LTS / Debian 12), or Windows 11 with WSL2.")
    add_bullet_p("Programming Language: Python 3.10 or higher.")
    add_bullet_p("Model Inference Engine: Ollama / vLLM / llama.cpp local server serving quantized GGUF/AWQ models.")
    add_bullet_p("Web Framework & Backend: FastAPI, Uvicorn (ASGI server), HTTPX for asynchronous IPC.")
    add_bullet_p("Computation & Auditing Libraries: NumPy, Matplotlib, psutil, PyYAML.")
    add_bullet_p("Office Deliverable Engines: python-docx (Word), openpyxl (Excel), python-pptx (PowerPoint).")
    add_bullet_p("Frontend Cockpit: Modern HTML5, Vanilla CSS3 (Slate/Carbon theme), Vanilla JavaScript (ES6+).")
    add_bullet_p("Development Environment: Visual Studio Code, PyCharm, or Command Line Interface (CLI).")

    p_subh = doc.add_paragraph()
    r_sh = p_subh.add_run("5.3 Functional Requirements")
    r_sh.bold = True
    r_sh.font.size = Pt(11.5)
    p_subh.paragraph_format.space_before = Pt(4)
    p_subh.paragraph_format.space_after = Pt(3)

    add_bullet_p("Accept multimodal inputs: Process typed text prompts, engineering parameters, and raster images of P&IDs and NDT scans.")
    add_bullet_p("Dynamic Task Routing: Automatically identify task intent and dispatch tasks to appropriate open-weight models with manual override support.")
    add_bullet_p("Sandboxed Execution: Safely execute model-generated Python code in an isolated subprocess with runtime network socket interception.")
    add_bullet_p("Clause-Level SOP Grounding: Ingest local engineering standards and retrieve verbatim citations without cloud dependency.")
    add_bullet_p("Automated Deliverable Generation: Compile validated calculation results and visual plots into production Word, Excel, and PowerPoint files.")
    add_bullet_p("Air-Gap Monitoring: Actively track open network sockets, verify loopback-only binding, and record audit events showing zero WAN egress.")
    add_bullet_p("Simulation Fallback Mode: Seamlessly simulate execution workflows for testing and demonstration when local LLMs are inactive.")

    p_subh = doc.add_paragraph()
    r_sh = p_subh.add_run("5.4 Non-Functional Requirements")
    r_sh.bold = True
    r_sh.font.size = Pt(11.5)
    p_subh.paragraph_format.space_before = Pt(4)
    p_subh.paragraph_format.space_after = Pt(3)

    add_bullet_p("Data Sovereignty & Security: Strict on-premise execution guaranteeing 0 Bytes of WAN egress and prevention of data leakage.")
    add_bullet_p("Usability: A clear, high-contrast industrial cockpit interface providing transparent execution steps and instantaneous artifact downloads.")
    add_bullet_p("Reliability & Fault Tolerance: Resilient execution handling that intercepts code runtime errors and prevents system crashes.")
    add_bullet_p("Low Latency: Sub-second model routing and rapid local tool execution optimized for engineering workstations.")
    add_bullet_p("Modularity & Extensibility: Support for registering new open-weight models via YAML configuration without rewriting application logic.")
    add_bullet_p("Auditability & Transparency: Complete inspectability of reasoning traces, sandboxed code, and network socket activity logs.")

    add_section_heading("6. APPLICATION OF THE PROJECT")
    add_bullet_p("Petroleum Refineries & Petrochemical Plants: Automated NDT ultrasonic thickness analysis, API 570 remaining life calculation, and generation of formal PSU Notes for Approval.")
    add_bullet_p("Piping & Pressure Vessel Engineering: Verification of ASME B31.3 wall thickness calculations and generation of dynamic engineering workbooks.")
    add_bullet_p("Process Safety Audits: Multimodal computer vision analysis of P&ID engineering schematics to detect missing safety bypasses and OISD-118 violations.")
    add_bullet_p("Defense & Public Sector Undertakings: Secure, air-gapped drafting of confidential board approval notes, tender notes, and procurement specifications.")
    add_bullet_p("Critical Infrastructure Telemetry: On-premise processing of proprietary telemetry logs and sensor time-series without exposing operational data.")

    add_section_heading("7. EXPECTED OUTCOME")
    add_body_p(
        "The expected outcome is a fully functional, production-ready sovereign agentic AI workbench titled PROMETHEUS. "
        "The system runs 100% locally on workstation hardware, autonomously ingesting complex industrial queries and schematics, "
        "routing them to specialized open-weight models, conducting multi-step ReAct reasoning, executing code in a network-blocked sandbox, "
        "and generating formal enterprise deliverables (.docx, .xlsx, .pptx). Furthermore, it provides real-time verification of zero WAN egress "
        "via an integrated network packet auditor, establishing a dependable benchmark for air-gapped, privacy-preserving AI in sensitive engineering domains."
    )

    # Page Break to Page 6
    doc.add_page_break()

    # -------------------------------------------------------------
    # PAGE 6: 8. REFERENCES
    # -------------------------------------------------------------
    add_section_heading("8. REFERENCES")
    
    refs = [
        "American Petroleum Institute (API). (2016). API 570: Piping Inspection Code: In-service Inspection, Rating, Repair, and Alteration of Piping Systems (4th ed.). API Publishing Services, Washington, D.C.",
        "American Society of Mechanical Engineers (ASME). (2022). ASME B31.3: Process Piping Design Standard. ASME Press, New York.",
        "Devlin, J., Chang, M.-W., Lee, K., and Toutanova, K. (2019). BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding. Proceedings of NAACL-HLT, 4171–4186.",
        "Lewis, P., Perez, E., Piktus, A., Petroni, F., Karpukhin, V., Goyal, N., Küttler, H., Lewis, M., Yih, W.-t., Rocktäschel, T., Riedel, S., and Kiela, D. (2020). Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks. Advances in Neural Information Processing Systems (NeurIPS), 33, 9459–9474.",
        "Oil Industry Safety Directorate (OISD). (2018). OISD-STD-118: Layouts for Oil and Gas Installations. Ministry of Petroleum & Natural Gas, Government of India.",
        "Yang, A., Yang, B., Hui, B., Zheng, B., Yu, B., Zhou, C., ... and Zhu, T. (2024). Qwen2.5 Technical Report. arXiv preprint arXiv:2412.15115.",
        "Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., and Cao, Y. (2023). ReAct: Synergizing Reasoning and Acting in Language Models. Proceedings of the International Conference on Learning Representations (ICLR)."
    ]

    for ref in refs:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.line_spacing = 1.15
        p.paragraph_format.space_after = Pt(6)
        r = p.add_run(ref)
        r.font.name = 'Times New Roman'
        r.font.size = Pt(11)

    doc.save(filename)
    print(f"Document successfully created and saved to {filename}")

if __name__ == "__main__":
    create_synopsis_doc("/Users/akash/Desktop/mini project/PROMETHEUS_Synopsis.docx")
