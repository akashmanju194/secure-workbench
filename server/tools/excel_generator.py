"""Excel calculation sheet generator with live formulas.

Every value comes from the caller. A missing value stops the sheet from being
made; it is never replaced with a default.
"""

import os
import uuid
from typing import Dict, Any, List, Optional
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from server.tools.docx_generator import METHOD_LABEL, TO_BE_FILLED

REQUIRED = ["point_id", "desc", "nominal_thk", "t_min_req", "measured_thk", "corrosion_rate"]

WORKSPACE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "workspace"))
os.makedirs(WORKSPACE_DIR, exist_ok=True)

class ExcelWorkbookGenerator:
    def __init__(self, workspace_path: str = WORKSPACE_DIR):
        self.workspace_path = workspace_path

    def generate_calculation_workbook(
        self,
        title: str,
        system_tag: str,
        design_parameters: Dict[str, Any],
        calculation_rows: List[Dict[str, Any]],
        organisation: Optional[str] = None,
        standard: Optional[str] = None,
        filename_prefix: str = "engineering_calc"
    ) -> Dict[str, Any]:
        for number, item in enumerate(calculation_rows, 1):
            missing = [key for key in REQUIRED if item.get(key) is None]
            if missing:
                raise ValueError(f"Row {number} is missing: {', '.join(missing)}")
            if not float(item["corrosion_rate"]) > 0:
                raise ValueError(f"Row {number}: the corrosion rate must be above zero")

        wb = openpyxl.Workbook()
        
        # Styles
        font_title = Font(name="Calibri", size=14, bold=True, color="1A202C")
        font_section = Font(name="Calibri", size=11, bold=True, color="2D3748")
        font_header = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        font_data = Font(name="Calibri", size=10)
        font_formula = Font(name="Calibri", size=10, italic=True)
        
        fill_header = PatternFill(start_color="1A365D", end_color="1A365D", fill_type="solid") # Deep navy
        
        align_center = Alignment(horizontal="center", vertical="center")
        align_left = Alignment(horizontal="left", vertical="center")
        align_right = Alignment(horizontal="right", vertical="center")
        
        thin_border = Border(
            left=Side(style='thin', color="CBD5E0"),
            right=Side(style='thin', color="CBD5E0"),
            top=Side(style='thin', color="CBD5E0"),
            bottom=Side(style='thin', color="CBD5E0")
        )

        # ----------------------------------------------------------------------
        # SHEET 1: Summary
        # ----------------------------------------------------------------------
        ws_sum = wb.active
        ws_sum.title = "Summary"
        ws_sum.views.sheetView[0].showGridLines = True

        ws_sum["A1"] = f"Organisation: {organisation or TO_BE_FILLED}"
        ws_sum["A1"].font = Font(name="Calibri", size=9, bold=True, color="718096")

        ws_sum["A2"] = title.upper()
        ws_sum["A2"].font = font_title

        ws_sum["A3"] = f"Equipment tag: {system_tag} | Standard: {standard or TO_BE_FILLED}"
        ws_sum["A3"].font = font_section

        ws_sum["A4"] = METHOD_LABEL
        ws_sum["A4"].font = Font(name="Calibri", size=10, bold=True, color="9B2C2C")

        ws_sum["A5"] = "DESIGN & OPERATING BASIS"
        ws_sum["A5"].font = font_section

        row_ptr = 6
        for param, val in design_parameters.items():
            ws_sum.cell(row=row_ptr, column=1, value=param.replace("_", " ").title()).font = font_section
            ws_sum.cell(row=row_ptr, column=2, value=str(val)).font = font_data
            ws_sum.cell(row=row_ptr, column=1).border = thin_border
            ws_sum.cell(row=row_ptr, column=2).border = thin_border
            row_ptr += 1

        # ----------------------------------------------------------------------
        # SHEET 2: Calculation Engine with Dynamic Formulas
        # ----------------------------------------------------------------------
        ws_calc = wb.create_sheet(title="Calculations & Evaluation")
        ws_calc.views.sheetView[0].showGridLines = True

        ws_calc["A1"] = f"EVALUATION MATRIX: {system_tag}"
        ws_calc["A1"].font = font_title

        ws_calc["A2"] = METHOD_LABEL
        ws_calc["A2"].font = Font(name="Calibri", size=10, bold=True, color="9B2C2C")

        # Table Headers
        headers = [
            "Point ID", "Component Description", "Nominal Thk (mm)", 
            "Min Required Thk (mm)", "Measured Thk (mm)", "Corrosion Rate (mm/yr)",
            "Remaining Life (yrs)"
        ]

        for col_idx, h_text in enumerate(headers, 1):
            cell = ws_calc.cell(row=3, column=col_idx, value=h_text)
            cell.font = font_header
            cell.fill = fill_header
            cell.alignment = align_center
            cell.border = thin_border

        # Insert Data Rows
        calc_start_row = 4
        for idx, item in enumerate(calculation_rows):
            r = calc_start_row + idx
            nom_thk = float(item["nominal_thk"])
            t_min = float(item["t_min_req"])
            t_actual = float(item["measured_thk"])
            c_rate = float(item["corrosion_rate"])
            
            # Write static values
            ws_calc.cell(row=r, column=1, value=item["point_id"]).alignment = align_center
            ws_calc.cell(row=r, column=2, value=item["desc"])
            ws_calc.cell(row=r, column=3, value=nom_thk).alignment = align_right
            ws_calc.cell(row=r, column=4, value=t_min).alignment = align_right
            ws_calc.cell(row=r, column=5, value=t_actual).alignment = align_right
            ws_calc.cell(row=r, column=6, value=c_rate).alignment = align_right
            
            # Remaining life = (measured - minimum required) / corrosion rate.
            # At or below the minimum required thickness, no life remains.
            ws_calc.cell(row=r, column=7, value=f"=IF(E{r}<=D{r}, 0, ROUND((E{r}-D{r})/F{r}, 2))").alignment = align_right
            ws_calc.cell(row=r, column=7).font = font_formula

            for c in range(1, len(headers) + 1):
                ws_calc.cell(row=r, column=c).border = thin_border

        # Adjust column widths automatically
        for ws in [ws_sum, ws_calc]:
            for col in ws.columns:
                max_len = max((len(str(cell.value or "")) for cell in col if cell.row > 4 or cell.column > 1), default=0)
                col_letter = get_column_letter(col[0].column)
                ws.column_dimensions[col_letter].width = max(max_len + 3, 14)

        # Save workbook
        uid = str(uuid.uuid4())[:6]
        filename = f"{filename_prefix}_{uid}.xlsx"
        file_path = os.path.join(self.workspace_path, filename)
        wb.save(file_path)

        return {
            "success": True,
            "filename": filename,
            "file_path": file_path,
            "file_size_bytes": os.path.getsize(file_path),
            "rows_calculated": len(calculation_rows)
        }

# Global singleton generator
excel_generator = ExcelWorkbookGenerator()
