"""
Engineering Calculation & Process Data Excel Generator (.xlsx)
Generates professional multi-sheet workbooks with:
- Live dynamic Excel formulas (=SUM, =IF, math formulas)
- Industrial conditional formatting (Green = Compliant, Red = Action Required)
- High-contrast engineering headers and aligned units
- Executive summary sheet + detailed sensor/thickness logs
"""

import os
import uuid
from typing import Dict, Any, List, Optional
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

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
        filename_prefix: str = "engineering_calc"
    ) -> Dict[str, Any]:
        wb = openpyxl.Workbook()
        
        # Styles
        font_title = Font(name="Calibri", size=14, bold=True, color="1A202C")
        font_section = Font(name="Calibri", size=11, bold=True, color="2D3748")
        font_header = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        font_data = Font(name="Calibri", size=10)
        font_formula = Font(name="Calibri", size=10, italic=True)
        
        fill_header = PatternFill(start_color="1A365D", end_color="1A365D", fill_type="solid") # Deep navy
        fill_sub_header = PatternFill(start_color="2B6CB0", end_color="2B6CB0", fill_type="solid")
        fill_pass = PatternFill(start_color="C6F6D5", end_color="C6F6D5", fill_type="solid") # Soft green
        fill_fail = PatternFill(start_color="FED7D7", end_color="FED7D7", fill_type="solid") # Soft red
        fill_zebra = PatternFill(start_color="F7FAFC", end_color="F7FAFC", fill_type="solid")
        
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
        # SHEET 1: Executive Summary & Design Basis
        # ----------------------------------------------------------------------
        ws_sum = wb.active
        ws_sum.title = "Executive Summary"
        ws_sum.views.sheetView[0].showGridLines = True

        ws_sum["A1"] = "INDIAN REFINING & PETROCHEMICALS CORPORATION (SOVEREIGN ARCHIVE)"
        ws_sum["A1"].font = Font(name="Calibri", size=9, bold=True, color="718096")

        ws_sum["A2"] = title.upper()
        ws_sum["A2"].font = font_title

        ws_sum["A3"] = f"Equipment Tag: {system_tag} | Standard: ASME B31.3 / API 570"
        ws_sum["A3"].font = font_section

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

        # Table Headers
        headers = [
            "Point ID", "Component Description", "Nominal Thk (mm)", 
            "Min Required Thk (mm)", "Measured Thk (mm)", "Corrosion Rate (mm/yr)",
            "Remaining Life (yrs)", "Compliance Status", "Required Action"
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
            nom_thk = float(item.get("nominal_thk", 12.0))
            t_min = float(item.get("t_min_req", 4.2))
            t_actual = float(item.get("measured_thk", 6.5))
            c_rate = float(item.get("corrosion_rate", 0.45))
            
            # Write static values
            ws_calc.cell(row=r, column=1, value=item.get("point_id", f"PT-{idx+1:02d}")).alignment = align_center
            ws_calc.cell(row=r, column=2, value=item.get("desc", "Pipe Shell"))
            ws_calc.cell(row=r, column=3, value=nom_thk).alignment = align_right
            ws_calc.cell(row=r, column=4, value=t_min).alignment = align_right
            ws_calc.cell(row=r, column=5, value=t_actual).alignment = align_right
            ws_calc.cell(row=r, column=6, value=c_rate).alignment = align_right
            
            # Dynamic Excel Formula for Remaining Life: =(Measured - t_min) / Corrosion_Rate
            # Column E is Measured (col 5), Column D is t_min (col 4), Column F is c_rate (col 6)
            ws_calc.cell(row=r, column=7, value=f"=ROUND((E{r}-D{r})/F{r}, 2)").alignment = align_right
            ws_calc.cell(row=r, column=7).font = font_formula
            
            # Dynamic Excel Formula for Status: =IF(G{r}>=2.0, "SAFE / COMPLIANT", "CRITICAL / RETIRE")
            status_cell = ws_calc.cell(row=r, column=8, value=f'=IF(G{r}>=2.0, "SAFE / COMPLIANT", "CRITICAL / RETIRE")')
            status_cell.alignment = align_center
            
            # Action formula
            action_cell = ws_calc.cell(row=r, column=9, value=f'=IF(G{r}>=2.0, "Continue Service", "Retire in Next Shutdown")')
            action_cell.alignment = align_left
            
            # Highlight critical / pass
            rem_life = (t_actual - t_min) / c_rate if c_rate > 0 else 99
            if rem_life < 2.0:
                status_cell.fill = fill_fail
                status_cell.font = Font(name="Calibri", size=10, bold=True, color="9B2C2C")
            else:
                status_cell.fill = fill_pass
                status_cell.font = Font(name="Calibri", size=10, bold=True, color="22543D")

            for c in range(1, len(headers) + 1):
                ws_calc.cell(row=r, column=c).border = thin_border

        # Adjust column widths automatically
        for ws in [ws_sum, ws_calc]:
            for col in ws.columns:
                max_len = max(len(str(cell.value or "")) for cell in col)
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
            "download_url": f"/api/artifacts/{filename}",
            "file_size_bytes": os.path.getsize(file_path),
            "rows_calculated": len(calculation_rows)
        }

# Global singleton generator
excel_generator = ExcelWorkbookGenerator()
