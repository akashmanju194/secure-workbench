"""Excel calculation sheet generator with live formulas.

Every value comes from the caller. A missing value stops the sheet from being
made; it is never replaced with a default. Every thickness in a sheet is in the
job's own unit. Rows in another unit are refused, not converted.
"""

import os
import uuid
from typing import Dict, Any, List, Optional
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from server.tools.checks import METHOD_LABEL, check_thickness_unit, is_missing, length_unit, positive_number, text

NAMES = ["point_id", "desc"]
CELL_LIMIT = 32767  # Excel cuts anything longer without saying so.
NUMBERS = ["nominal_thk", "t_min_req", "measured_thk", "corrosion_rate"]


def put_text(cell, value):
    """Writes supplied text as text, even when it starts with "=" like a formula."""
    value = text(value)
    if len(value) > CELL_LIMIT:
        raise ValueError(f"This text is too long for a spreadsheet cell: {value[:40]!r}...")
    cell.value = value
    cell.data_type = "s"
    return cell

WORKSPACE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "workspace"))
os.makedirs(WORKSPACE_DIR, exist_ok=True)

class ExcelWorkbookGenerator:
    def __init__(self, workspace_path: str = WORKSPACE_DIR):
        self.workspace_path = workspace_path

    def generate_calculation_workbook(
        self,
        *,
        title: str,
        system_tag: str,
        unit: str,
        design_parameters: Dict[str, Any],
        calculation_rows: List[Dict[str, Any]],
        organisation: Optional[str] = None,
        standard: Optional[str] = None,
        filename_prefix: str = "engineering_calc"
    ) -> Dict[str, Any]:
        if not calculation_rows:
            raise ValueError("There are no readings to calculate")
        length_unit(unit, "The job's unit")
        for name, value in design_parameters.items():
            check_thickness_unit(name, value, unit)
        for number, item in enumerate(calculation_rows, 1):
            for key in NAMES:
                if is_missing(item.get(key)):
                    raise ValueError(f"Row {number}: {key} is missing")
            row_unit = length_unit(item.get("unit"), f"Row {number}: unit")
            if row_unit != unit:
                raise ValueError(f"Row {number}: unit is {row_unit}, but the job's unit is {unit}")
            for key in NUMBERS:
                positive_number(item.get(key), f"Row {number}: {key}")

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

        put_text(ws_sum["A1"], f"Organisation: {text(organisation)}")
        ws_sum["A1"].font = Font(name="Calibri", size=9, bold=True, color="718096")

        put_text(ws_sum["A2"], title)
        ws_sum["A2"].font = font_title

        put_text(ws_sum["A3"], f"Equipment tag: {text(system_tag)} | Standard: {text(standard)}")
        ws_sum["A3"].font = font_section

        ws_sum["A4"] = METHOD_LABEL
        ws_sum["A4"].font = Font(name="Calibri", size=10, bold=True, color="9B2C2C")

        ws_sum["A5"] = "DESIGN & OPERATING BASIS"
        ws_sum["A5"].font = font_section

        row_ptr = 6
        for param, val in design_parameters.items():
            put_text(ws_sum.cell(row=row_ptr, column=1), param.replace("_", " ")).font = font_section
            put_text(ws_sum.cell(row=row_ptr, column=2), val).font = font_data
            ws_sum.cell(row=row_ptr, column=1).border = thin_border
            ws_sum.cell(row=row_ptr, column=2).border = thin_border
            row_ptr += 1

        # ----------------------------------------------------------------------
        # SHEET 2: Calculation Engine with Dynamic Formulas
        # ----------------------------------------------------------------------
        ws_calc = wb.create_sheet(title="Calculations & Evaluation")
        ws_calc.views.sheetView[0].showGridLines = True

        put_text(ws_calc["A1"], f"Calculations: {text(system_tag)}")
        ws_calc["A1"].font = font_title

        ws_calc["A2"] = METHOD_LABEL
        ws_calc["A2"].font = Font(name="Calibri", size=10, bold=True, color="9B2C2C")

        # Table Headers
        headers = [
            "Point ID", "Component Description", f"Nominal Thk ({unit})",
            f"Min Required Thk ({unit})", f"Measured Thk ({unit})", f"Corrosion Rate ({unit}/yr)",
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
            nom_thk, t_min, t_actual, c_rate = (float(item[key]) for key in NUMBERS)
            
            # Write static values
            put_text(ws_calc.cell(row=r, column=1), item["point_id"]).alignment = align_center
            put_text(ws_calc.cell(row=r, column=2), item["desc"])
            ws_calc.cell(row=r, column=3, value=nom_thk).alignment = align_right
            ws_calc.cell(row=r, column=4, value=t_min).alignment = align_right
            ws_calc.cell(row=r, column=5, value=t_actual).alignment = align_right
            ws_calc.cell(row=r, column=6, value=c_rate).alignment = align_right
            
            # Remaining life = (measured - minimum required) / corrosion rate.
            # At or below the minimum required thickness, no life remains.
            # If someone clears a cell or types an impossible number, the sheet says so.
            life = f"IF(E{r}<=D{r}, 0, ROUND((E{r}-D{r})/F{r}, 2))"
            formula = (f'=IF(OR(COUNT(C{r}:F{r})<4, MIN(C{r}:F{r})<=0, TRIM(A{r})="", TRIM(B{r})=""), '
                       f'"Check inputs", {life})')
            ws_calc.cell(row=r, column=7, value=formula).alignment = align_right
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
            "rows_written": len(calculation_rows)
        }

# Global singleton generator
excel_generator = ExcelWorkbookGenerator()
