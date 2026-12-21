"""Word approval note generator.

Every name, number and letterhead comes from the caller. Anything missing is
written as "To be filled", never guessed.
"""

import os
import uuid
from datetime import datetime
from typing import Dict, Any, List, Optional
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

from server.tools.checks import METHOD_LABEL, TO_BE_FILLED, columns, text

SIGNATURE_ROLES = ["Prepared by", "Reviewed by", "Approved by"]

WORKSPACE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "workspace"))
os.makedirs(WORKSPACE_DIR, exist_ok=True)

def set_cell_background(cell, fill_hex):
    """Sets background shading of a docx table cell"""
    shading_elm = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading_elm)

def set_cell_margins(cell, top=100, bottom=100, left=150, right=150):
    """Sets cell padding"""
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('w:top', top), ('w:bottom', bottom), ('w:left', left), ('w:right', right)]:
        node = OxmlElement(m)
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)

class DocxApprovalNoteGenerator:
    def __init__(self, workspace_path: str = WORKSPACE_DIR):
        self.workspace_path = workspace_path

    def generate_note(
        self,
        *,
        subject: str,
        organisation: Optional[str] = None,
        department: Optional[str] = None,
        ref_no: Optional[str] = None,
        background: str = "",
        findings_table_data: Optional[List[Dict[str, Any]]] = None,
        calculations_text: str = "",
        references: str = "",
        financial_implication: str = "",
        recommendation: str = "",
        approvers: Optional[List[Dict[str, str]]] = None,
        filename_prefix: str = "approval_note",
        banner: str = "DRAFT: NOT APPROVED",
        findings_text: str = "",
        calculation_table_data: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """banner says whether a person has approved the note. It says "not approved" unless the caller knows better."""
        doc = Document()
        
        # Configure standard 1-inch margins
        for section in doc.sections:
            section.top_margin = Inches(0.8)
            section.bottom_margin = Inches(0.8)
            section.left_margin = Inches(1.0)
            section.right_margin = Inches(1.0)

        # 1. Draft banner
        banner_p = doc.add_paragraph()
        banner_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        banner_run = banner_p.add_run(text(banner))
        banner_run.font.name = "Arial"
        banner_run.font.size = Pt(8.5)
        banner_run.font.bold = True
        banner_run.font.color.rgb = RGBColor(180, 20, 20)

        # 2. Header
        header_table = doc.add_table(rows=2, cols=2)
        header_table.alignment = WD_TABLE_ALIGNMENT.CENTER
        header_table.autofit = False
        header_table.columns[0].width = Inches(4.5)
        header_table.columns[1].width = Inches(2.0)

        r0c0 = header_table.cell(0, 0)
        p_org = r0c0.paragraphs[0]
        r_org = p_org.add_run(f"Organisation: {text(organisation)}")
        r_org.font.name = "Arial"
        r_org.font.size = Pt(10)
        r_org.font.bold = True

        r0c1 = header_table.cell(0, 1)
        p_date = r0c1.paragraphs[0]
        p_date.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r_date = p_date.add_run(f"Date: {datetime.now().strftime('%d-%b-%Y')}")
        r_date.font.size = Pt(9.5)

        r1c0 = header_table.cell(1, 0)
        p_ref = r1c0.paragraphs[0]
        r_ref = p_ref.add_run(f"Ref file no: {text(ref_no)}\nDepartment: {text(department)}")
        r_ref.font.size = Pt(9.5)

        doc.add_paragraph() # Spacer

        # 3. Document Title
        p_title = doc.add_paragraph()
        p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r_title = p_title.add_run("NOTE FOR APPROVAL")
        r_title.font.name = "Arial"
        r_title.font.size = Pt(14)
        r_title.font.bold = True
        r_title.font.underline = True

        # 4. Subject Line
        p_sub = doc.add_paragraph()
        r_sub_label = p_sub.add_run("SUB: ")
        r_sub_label.font.bold = True
        r_sub_label.font.size = Pt(11)
        r_sub_val = p_sub.add_run(text(subject))
        r_sub_val.font.bold = True
        r_sub_val.font.size = Pt(11)

        # 5. Background
        p_c1 = doc.add_paragraph()
        r_c1 = p_c1.add_run("1.0 BACKGROUND")
        r_c1.font.bold = True
        r_c1.font.size = Pt(11)
        p_bg = doc.add_paragraph(text(background))
        p_bg.paragraph_format.line_spacing = 1.15

        # 6. Findings table
        p_c2 = doc.add_paragraph()
        r_c2 = p_c2.add_run("2.0 INSPECTION FINDINGS")
        r_c2.font.bold = True
        r_c2.font.size = Pt(11)

        if findings_text:
            doc.add_paragraph(text(findings_text)).paragraph_format.line_spacing = 1.15
        if findings_table_data:
            self._add_table(doc, findings_table_data)
        elif not findings_text:
            doc.add_paragraph(TO_BE_FILLED)

        # 7. Calculations, references and cost. A missing section is shown, not hidden.
        for heading, body in [
            ("3.0 CALCULATIONS", calculations_text),
            ("4.0 REFERENCES", references),
            ("5.0 COST AND SHUTDOWN IMPACT", financial_implication),
        ]:
            run = doc.add_paragraph().add_run(heading)
            run.font.bold = True
            run.font.size = Pt(11)
            doc.add_paragraph(text(body)).paragraph_format.line_spacing = 1.15
            if heading.startswith("3.0"):
                if calculation_table_data:
                    self._add_table(doc, calculation_table_data)
                label = doc.add_paragraph().add_run(METHOD_LABEL)
                label.font.bold = True
                label.font.color.rgb = RGBColor(180, 20, 20)

        # 8. Approval sought
        p_c6 = doc.add_paragraph()
        r_c6 = p_c6.add_run("6.0 APPROVAL SOUGHT")
        r_c6.font.bold = True
        r_c6.font.size = Pt(11)
        p_rec = doc.add_paragraph(text(recommendation))
        p_rec.paragraph_format.line_spacing = 1.15

        doc.add_paragraph() # Spacer

        # 9. Signature block. Names stay blank unless the caller supplies them.
        approvers = approvers or [{"role": role} for role in SIGNATURE_ROLES]

        sig_table = doc.add_table(rows=2, cols=len(approvers))
        sig_table.alignment = WD_TABLE_ALIGNMENT.CENTER
        sig_table.autofit = True

        for idx, app in enumerate(approvers):
            cell_top = sig_table.cell(0, idx)
            cell_top.text = f"\n\n\n___________________\n[{text(app.get('role'))}]"
            p_top = cell_top.paragraphs[0]
            p_top.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for r in p_top.runs:
                r.font.size = Pt(8.5)
                r.font.bold = True

            cell_bot = sig_table.cell(1, idx)
            # A missing name says "To be filled". A job title is shown only when one is given.
            cell_bot.text = "\n".join([text(app.get("name"))] + ([str(app["title"]).strip()] if str(app.get("title") or "").strip() else []))
            p_bot = cell_bot.paragraphs[0]
            p_bot.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for r in p_bot.runs:
                r.font.size = Pt(8.5)

        # Save generated file
        uid = str(uuid.uuid4())[:6]
        filename = f"{filename_prefix}_{uid}.docx"
        file_path = os.path.join(self.workspace_path, filename)
        doc.save(file_path)

        return {
            "success": True,
            "filename": filename,
            "file_path": file_path,
            "file_size_bytes": os.path.getsize(file_path),
            "subject": subject,
            "ref_no": ref_no
        }

    def _add_table(self, doc, rows: List[Dict[str, Any]]) -> None:
        headers = columns(rows)
        table = doc.add_table(rows=len(rows) + 1, cols=len(headers))
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = True

        # Header Row
        hdr_cells = table.rows[0].cells
        for idx, h_text in enumerate(headers):
            cell = hdr_cells[idx]
            cell.text = h_text.replace("_", " ")
            set_cell_background(cell, "2D3748") # Dark slate
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for run in p.runs:
                run.font.bold = True
                run.font.size = Pt(9.5)
                run.font.color.rgb = RGBColor(255, 255, 255)
            set_cell_margins(cell, top=120, bottom=120, left=150, right=150)

        # Data Rows
        for row_idx, row_data in enumerate(rows):
            row_cells = table.rows[row_idx + 1].cells
            bg_color = "F7FAFC" if row_idx % 2 == 0 else "FFFFFF"
            for col_idx, col_key in enumerate(headers):
                cell = row_cells[col_idx]
                val = text(row_data.get(col_key))
                cell.text = val
                set_cell_background(cell, bg_color)
                p = cell.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for run in p.runs:
                    run.font.size = Pt(9.0)
                set_cell_margins(cell, top=100, bottom=100, left=150, right=150)

        doc.add_paragraph() # Spacer

# Global singleton generator
docx_generator = DocxApprovalNoteGenerator()
