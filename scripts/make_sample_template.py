"""Build a realistic 'user's own' BOQ template with DIFFERENT column names and
order than our default output, to test that write_into_template auto-detects and
fills any template. Represents e.g. a QS firm's house style. Dev/testing only."""
import sys
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "BOQ"

# --- branding / title block (their house style) ---
ws.merge_cells("A1:G1")
ws["A1"] = "ACME QUANTITY SURVEYORS  —  BILL OF QUANTITIES"
ws["A1"].font = Font(bold=True, size=14, color="1F4E79")
ws["A1"].alignment = Alignment(horizontal="center")
ws["A2"] = "Project:"
ws["A2"].font = Font(italic=True, size=10)
ws["A3"] = "Prepared by:"
ws["A3"].font = Font(italic=True, size=10)

# --- header row (deliberately different names + order than our output) ---
headers = ["Sr No", "Particulars", "Unit", "Qty", "Unit Rate (USD)", "Amount", "Remarks"]
hdr_row = 5
hfill = PatternFill("solid", fgColor="1F4E79")
thin = Side(style="thin", color="BBBBBB")
border = Border(left=thin, right=thin, top=thin, bottom=thin)
for c, name in enumerate(headers, start=1):
    cell = ws.cell(row=hdr_row, column=c, value=name)
    cell.font = Font(bold=True, color="FFFFFF")
    cell.fill = hfill
    cell.alignment = Alignment(horizontal="center", vertical="center")
    cell.border = border

# --- one pre-formatted sample data row (style gets cloned by the tool) ---
for c in range(1, len(headers) + 1):
    cell = ws.cell(row=hdr_row + 1, column=c)
    cell.border = border
    cell.alignment = Alignment(horizontal="left" if c == 2 else "center")
ws.cell(row=hdr_row + 1, column=5).number_format = '"$"#,##0.00'
ws.cell(row=hdr_row + 1, column=6).number_format = '"$"#,##0.00'

# column widths
for c, w in zip("ABCDEFG", [8, 44, 8, 12, 16, 16, 34]):
    ws.column_dimensions[c].width = w

out = sys.argv[1] if len(sys.argv) > 1 else "templates/boq-template.xlsx"
wb.save(out)
print("wrote", out)
