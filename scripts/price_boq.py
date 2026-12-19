"""
price_boq.py — Stage 3 of the priced-BOQ pipeline.

Takes:
  1. the classified quantities CSV  (Stage 2 output — Claude adds a
     `masterformat_code` + `boq_unit` column to the raw extract), and
  2. the rate library CSV           (rates/rate-library.csv)

...and produces a priced Bill of Quantities in Excel, grouped by CSI
MasterFormat division, with a HIGH/LOW confidence flag on every line.

Rates are applied as:  total = quantity * rate

Where a rate cannot be found for a MasterFormat code, the line is still written
with the quantity, the Rate/Total columns left blank, and RATE_NOT_FOUND placed
in Notes so the estimator sees exactly what is missing.

Usage:
    py scripts/price_boq.py \
        --quantities outputs/_classified.csv \
        --rates rates/rate-library.csv \
        --template templates/boq-template.xlsx \
        --out outputs/project-priced-boq.xlsx

Requires: openpyxl  (pip install openpyxl)
"""

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
except ImportError:
    sys.exit("openpyxl is not installed.  py -m pip install openpyxl")

# CSI MasterFormat 2018 division names (the common building ones).
DIVISION_NAMES = {
    "01": "General Requirements",
    "02": "Existing Conditions",
    "03": "Concrete",
    "04": "Masonry",
    "05": "Metals",
    "06": "Wood, Plastics & Composites",
    "07": "Thermal & Moisture Protection",
    "08": "Openings",
    "09": "Finishes",
    "10": "Specialties",
    "21": "Fire Suppression",
    "22": "Plumbing",
    "23": "HVAC",
    "26": "Electrical",
    "31": "Earthwork",
    "32": "Exterior Improvements",
    "33": "Utilities",
}

# ---- Excel styling ---------------------------------------------------------
HEADER_FILL = PatternFill("solid", fgColor="1F2937")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
DIV_FILL = PatternFill("solid", fgColor="D1D5DB")
DIV_FONT = Font(bold=True, size=11)
LOW_FILL = PatternFill("solid", fgColor="FEF3C7")
MISSING_FILL = PatternFill("solid", fgColor="FEE2E2")
THIN = Side(style="thin", color="D0D0D0")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

COLS = ["Item No", "Element", "Description", "Drawing/Model Ref", "Unit",
        "Quantity", "Rate", "Total", "Notes"]


def load_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def build_rate_index(rate_rows):
    """Index rates by masterformat_code -> {unit, total_rate}."""
    idx = {}
    for r in rate_rows:
        code = (r.get("masterformat_code") or "").strip()
        if not code:
            continue
        try:
            total = float(r.get("total_incl_op") or 0) or (
                float(r.get("material_cost") or 0)
                + float(r.get("labor_cost") or 0)
                + float(r.get("equipment_cost") or 0)
            )
        except ValueError:
            total = 0.0
        idx[code] = {"unit": (r.get("unit") or "").strip(), "rate": total,
                     "description": (r.get("description") or "").strip()}
    return idx


def _measure_column(unit):
    """The quantity column a given BOQ unit is billed on."""
    u = (unit or "").lower()
    if u in ("m", "lm", "m."):
        return "length_m"
    if u in ("m2", "sm", "sf", "sq.m"):
        return "area_m2"
    if u in ("m3", "cm", "cy", "cu.m"):
        return "volume_m3"
    if u in ("kg", "t", "tonne", "ton"):
        return "weight_kg"
    return "count"


def qty_for_unit(row, unit):
    """Pick the right quantity column based on the BOQ unit."""
    unit = (unit or "").lower()
    def num(key):
        v = row.get(key, "")
        try:
            return float(v)
        except (ValueError, TypeError):
            return 0.0
    if unit in ("ea", "no", "nr", "each"):
        return num("count") or 1.0
    if unit in ("m", "lm", "m."):
        return num("length_m")
    if unit in ("m2", "sm", "sf", "sq.m"):
        return num("area_m2")
    if unit in ("m3", "cm", "cy", "cu.m"):
        return num("volume_m3")
    if unit in ("kg", "t", "tonne", "ton"):
        return num("weight_kg")
    # fallback: whatever quantity the element carries
    for key in ("volume_m3", "area_m2", "length_m", "count"):
        if num(key):
            return num(key)
    return 0.0


def _is_unpriced(notes):
    """True for lines shaded red: no usable rate. Red outranks amber."""
    return "RATE_NOT_FOUND" in notes or "UNIT_MISMATCH" in notes


def find_rate(rate_idx, code):
    """Exact code first; then the parent code, so a refined Stage 2 code such as
    '03 30 00.SLAB' still prices against a library that only has '03 30 00'.
    Returns (rate_info, matched_code) or (None, None)."""
    if code in rate_idx:
        return rate_idx[code], code
    base = code.split(".", 1)[0].strip()
    if base and base != code and base in rate_idx:
        return rate_idx[base], base
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quantities", required=True)
    ap.add_argument("--rates", required=True)
    ap.add_argument("--currency", default="$")
    ap.add_argument("--template", default="")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    qrows = load_csv(args.quantities)
    rate_idx = build_rate_index(load_csv(args.rates))

    # group priced lines by division
    by_div = defaultdict(list)
    missing = 0
    for row in qrows:
        code = (row.get("masterformat_code") or "").strip()
        div = code[:2] if code else "00"
        rate_info, rate_code = find_rate(rate_idx, code) if code else (None, None)
        unit = (row.get("boq_unit") or (rate_info["unit"] if rate_info else "")).strip()
        unit_note = ""

        # The rate is the price per the rate's own unit, so the quantity has to
        # be measured in that unit. If Stage 2 chose a different billing unit
        # (e.g. steel classified per m, but the rate is per kg), bill on the
        # rate's unit when the model carries that quantity; otherwise refuse to
        # price the line rather than multiply mismatched units.
        rate_unit = rate_info["unit"] if rate_info else ""
        if rate_info and rate_unit and _measure_column(rate_unit) != _measure_column(unit):
            alt_qty = qty_for_unit(row, rate_unit)
            if alt_qty:
                unit_note = f"billed per {rate_unit} to match the rate (classified per {unit})"
                unit = rate_unit
            else:
                unit_note = (f"UNIT_MISMATCH: rate is per {rate_unit}, element has no "
                             f"{rate_unit} quantity (classified per {unit})")
                rate_info = None
        quantity = qty_for_unit(row, unit)

        src = row.get("qty_source", "")
        is_count_unit = unit.lower() in ("ea", "no", "nr", "each")
        # Confidence tracks the BILLING measure specifically: if the quantity
        # column this line is priced on was geometry-derived, it's LOW even if
        # other measures on the element came from the model (and vice-versa).
        billing_col = _measure_column(unit)
        geom_fields = (row.get("geom_fields") or "").split(";")
        billing_from_geom = billing_col in geom_fields

        notes = []
        if src == "count_only" and not is_count_unit:
            notes.append("no geometric quantity in model, verify manually")
        elif billing_from_geom and not is_count_unit:
            notes.append("billing qty computed from geometry, verify")
        if not code:
            notes.append("UNCLASSIFIED: no MasterFormat code assigned")
        # Stage 2 rates its own certainty separately from the quantity's. LOW
        # there means the code is a guess (e.g. material unknown, assumed
        # concrete), so the line may be priced on the wrong rate entirely.
        class_guess = bool(code) and (row.get("class_confidence") or "").strip().upper() == "LOW"
        if class_guess:
            reason = (row.get("class_reason") or "").strip()
            notes.append(f"CLASS_GUESS: code {code} is a guess"
                         + (f" ({reason})" if reason else "") + ", verify")
        if unit_note:
            notes.append(unit_note)
        if rate_info and rate_code != code:
            notes.append(f"rate from parent code {rate_code}")

        if rate_info and rate_info["rate"] > 0:
            rate = round(rate_info["rate"], 2)
            total = round(rate * quantity, 2)
            # HIGH when the billing quantity came straight from the model.
            confidence = "LOW" if (billing_from_geom or src == "count_only") \
                and not is_count_unit else "HIGH"
            notes.insert(0, confidence)
        else:
            rate = ""
            total = ""
            missing += 1
            if not unit_note.startswith("UNIT_MISMATCH"):
                notes.append("RATE_NOT_FOUND")

        by_div[div].append({
            "element": row.get("ifc_class", ""),
            "description": row.get("name") or row.get("type") or
                           (rate_info["description"] if rate_info else ""),
            "ref": row.get("level", "") or row.get("global_id", "")[:8],
            "unit": unit,
            "quantity": round(quantity, 3) if quantity else "",
            "rate": rate,
            "total": total,
            "notes": " | ".join(n for n in notes if n),
            "class_guess": class_guess,
        })

    if args.template and Path(args.template).exists():
        write_into_template(args, by_div, missing)
    else:
        write_workbook(args, by_div, missing)


# --- Filling the USER's own template --------------------------------------
# Header synonyms: template header text (lowercased) -> our logical field.
HEADER_SYNONYMS = {
    "item":        ("item no", "item", "no", "s.no", "sr no", "sr", "#", "sl no"),
    "element":     ("element", "category", "trade", "work section"),
    "description": ("description", "desc", "particulars", "item description", "work item"),
    "ref":         ("drawing ref", "drawing/model ref", "reference", "ref", "grid", "location"),
    "unit":        ("unit", "uom", "units", "u/m"),
    "quantity":    ("quantity", "qty", "quantities", "qnty"),
    "rate":        ("rate", "unit rate", "unit price", "price", "unit cost"),
    "total":       ("total", "amount", "total price", "extended", "total cost"),
    "notes":       ("notes", "remarks", "comment", "comments", "confidence"),
}


def _match_field(text):
    """Map a header cell to a logical field by the LONGEST matching synonym, so
    'Unit Rate' resolves to rate (via 'unit rate') rather than unit (via 'unit')."""
    t = str(text).strip().lower()
    if not t:
        return None
    best_field, best_len = None, 0
    for field, syns in HEADER_SYNONYMS.items():
        for s in syns:
            if (t == s or s in t) and len(s) > best_len:
                best_field, best_len = field, len(s)
    return best_field


def _detect_header(ws):
    """Return (header_row_index, {field: column_index}) for the best-matching
    header row in the first 25 rows, or (None, {})."""
    best_row, best_map = None, {}
    for r in range(1, min(ws.max_row, 25) + 1):
        colmap = {}
        for c in range(1, min(ws.max_column, 40) + 1):
            field = _match_field(ws.cell(row=r, column=c).value)
            if field and field not in colmap:
                colmap[field] = c
        if len(colmap) > len(best_map):
            best_row, best_map = r, colmap
    return best_row, best_map


def write_into_template(args, by_div, missing):
    from copy import copy
    from openpyxl.utils import get_column_letter

    wb = openpyxl.load_workbook(args.template)
    ws = wb.active
    header_row, colmap = _detect_header(ws)
    if not header_row or "description" not in colmap:
        print("  ! template headers not recognised — falling back to default layout")
        return write_workbook(args, by_div, missing)
    print(f"  template header row {header_row}; mapped columns: "
          + ", ".join(f"{k}->{get_column_letter(v)}" for k, v in colmap.items()))

    # Capture the style of the first data row (header_row+1) per mapped column,
    # so our rows inherit the template's look. Then clear old sample rows below.
    style_src = {}
    for field, ci in colmap.items():
        src = ws.cell(row=header_row + 1, column=ci)
        style_src[ci] = (copy(src.font), copy(src.border), copy(src.fill),
                         copy(src.alignment), src.number_format)
    for r in range(ws.max_row, header_row, -1):          # wipe below header
        for c in range(1, ws.max_column + 1):
            ws.cell(row=r, column=c).value = None

    qcol = colmap.get("quantity")
    rcol = colmap.get("rate")
    tcol = colmap.get("total")
    money_fmt = f'"{args.currency}"#,##0.00'

    def put(r, field, value, bold=False):
        ci = colmap.get(field)
        if not ci:
            return
        cell = ws.cell(row=r, column=ci, value=value)
        f, b, fl, al, nf = style_src.get(ci, (None,) * 5)
        if f: cell.font = copy(f)
        if b: cell.border = copy(b)
        if fl: cell.fill = copy(fl)
        if al: cell.alignment = copy(al)
        if nf: cell.number_format = nf
        if bold:
            cell.font = Font(bold=True)
        return cell

    r = header_row + 1
    item_no = 1
    first_data_row = r
    for div in sorted(by_div):
        put(r, "description",
            f"DIVISION {div} — {DIVISION_NAMES.get(div, 'Unclassified').upper()}", bold=True)
        r += 1
        for line in by_div[div]:
            put(r, "item", item_no)
            put(r, "element", line["element"])
            put(r, "description", line["description"])
            put(r, "ref", line["ref"])
            put(r, "unit", line["unit"])
            put(r, "quantity", line["quantity"])
            put(r, "rate", line["rate"])
            # Total: live formula when qty+rate columns exist and both have values
            if tcol and qcol and rcol and line["rate"] != "" and line["quantity"] != "":
                cell = ws.cell(row=r, column=tcol,
                               value=f"={get_column_letter(qcol)}{r}*{get_column_letter(rcol)}{r}")
                cell.number_format = money_fmt
            put(r, "notes", line["notes"])
            if rcol:
                ws.cell(row=r, column=rcol).number_format = money_fmt
            item_no += 1
            r += 1

    # grand total
    if tcol:
        put(r + 1, "description", "GRAND TOTAL", bold=True)
        gt = ws.cell(row=r + 1, column=tcol,
                     value=f"=SUM({get_column_letter(tcol)}{first_data_row}:{get_column_letter(tcol)}{r})")
        gt.font = Font(bold=True)
        gt.number_format = money_fmt

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    wb.save(args.out)
    print(f"\nPriced BOQ written into your template -> {args.out}")
    if missing:
        print(f"{missing} line(s) could not be priced (RATE_NOT_FOUND or UNIT_MISMATCH in notes).")
    guessed = sum(l["class_guess"] for lines in by_div.values() for l in lines)
    if guessed:
        print(f"{guessed} line(s) have a guessed classification (CLASS_GUESS in notes). "
              f"Check the code before trusting the rate.")


def write_workbook(args, by_div, missing):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Priced BOQ"

    # title block
    ws["A1"] = "PRICED BILL OF QUANTITIES"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = f"Generated from IFC model  |  Currency: {args.currency}"
    ws["A2"].font = Font(italic=True, size=9, color="6B7280")

    # header row
    header_r = 4
    for c, name in enumerate(COLS, start=1):
        cell = ws.cell(row=header_r, column=c, value=name)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BORDER

    r = header_r + 1
    item_no = 1
    grand_total = 0.0
    for div in sorted(by_div):
        # division header row
        div_label = f"DIVISION {div} — {DIVISION_NAMES.get(div, 'Unclassified').upper()}"
        ws.cell(row=r, column=1, value=div_label)
        for c in range(1, len(COLS) + 1):
            ws.cell(row=r, column=c).fill = DIV_FILL
            ws.cell(row=r, column=c).font = DIV_FONT
        r += 1

        for line in by_div[div]:
            ws.cell(row=r, column=1, value=item_no)
            ws.cell(row=r, column=2, value=line["element"])
            ws.cell(row=r, column=3, value=line["description"])
            ws.cell(row=r, column=4, value=line["ref"])
            ws.cell(row=r, column=5, value=line["unit"])
            ws.cell(row=r, column=6, value=line["quantity"])
            ws.cell(row=r, column=7, value=line["rate"])
            # H = F*G live formula when both present, else blank
            if line["rate"] != "" and line["quantity"] != "":
                ws.cell(row=r, column=8, value=f"=F{r}*G{r}")
                if isinstance(line["total"], (int, float)):
                    grand_total += line["total"]
            ws.cell(row=r, column=9, value=line["notes"])

            # row shading by confidence / missing rate
            if _is_unpriced(line["notes"]):
                fill = MISSING_FILL
            elif line["notes"].startswith("LOW") or line["class_guess"]:
                fill = LOW_FILL
            else:
                fill = None
            for c in range(1, len(COLS) + 1):
                cell = ws.cell(row=r, column=c)
                cell.border = BORDER
                if fill:
                    cell.fill = fill
            item_no += 1
            r += 1

    # grand total row
    r += 1
    ws.cell(row=r, column=7, value="GRAND TOTAL").font = Font(bold=True)
    tot_cell = ws.cell(row=r, column=8, value=f"=SUM(H{header_r+1}:H{r-1})")
    tot_cell.font = Font(bold=True)
    tot_cell.number_format = f'"{args.currency}"#,##0.00'

    # money formatting for rate/total columns
    for row_cells in ws.iter_rows(min_row=header_r + 1, min_col=7, max_col=8):
        for cell in row_cells:
            if isinstance(cell.value, (int, float)) or (isinstance(cell.value, str) and cell.value.startswith("=")):
                cell.number_format = f'"{args.currency}"#,##0.00'

    # column widths
    widths = [8, 22, 42, 16, 8, 12, 12, 14, 40]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    ws.freeze_panes = f"A{header_r+1}"

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    wb.save(args.out)
    print(f"\nPriced BOQ written -> {args.out}")
    print(f"Estimated grand total (priced lines only): {args.currency}{grand_total:,.2f}")
    if missing:
        print(f"{missing} line(s) could not be priced (RATE_NOT_FOUND or UNIT_MISMATCH, "
              f"red rows). Add the missing codes, or a rate in a unit the model measures.")
    # Count against the same shading rule as above, so the summary never
    # calls a red row amber.
    guesses = [l for lines in by_div.values() for l in lines if l["class_guess"]]
    guessed_red = sum(_is_unpriced(l["notes"]) for l in guesses)
    guessed_amber = len(guesses) - guessed_red
    if guessed_amber:
        print(f"{guessed_amber} line(s) have a guessed classification (CLASS_GUESS, amber rows). "
              f"Check the code before trusting the rate.")
    if guessed_red:
        print(f"{guessed_red} {'more ' if guessed_amber else ''}line(s) with a guessed classification are red, because "
              f"they also could not be priced (CLASS_GUESS in notes).")


if __name__ == "__main__":
    main()
