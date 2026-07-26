"""
parse_rsmeans.py — extract RSMeans unit-price line items from the scanned PDF's
OCR text layer, using word x-coordinates to reconstruct the price columns.

Output CSV columns:
  code, description, unit, material, labor, equipment, total, total_incl_op, pdf_page

NOTE: the source PDF is a SCAN with an OCR text layer. Numbers are extracted
faithfully from that layer but OCR can misread digits. Treat the output as a
DRAFT rate set to spot-verify, not audited data. This is for private use only —
RSMeans data is copyrighted and must not be redistributed.

Usage:
    py scripts/parse_rsmeans.py <pdf> <out.csv> <startPage> <endPage>
"""
import csv
import re
import sys

import pdfplumber

# Column centres (page x) derived from the header labels. Values are right-
# aligned under these; nearest-centre assignment is robust enough per column.
COL_CENTERS = {
    "unit": 400,
    "material": 438,
    "labor": 478,
    "equipment": 518,
    "total": 565,
    "total_incl_op": 605,
}
DESC_MAX_X = 315          # anything left of this is description / line code
NUM_RE = re.compile(r"^[\d,]+(?:\.\d+)?$|^\d+%$")
UNIT_RE = re.compile(r"^(S\.?F\.?|L\.?F\.?|C\.?F\.?|C\.?Y\.?|S\.?Y\.?|Ea\.?|"
                     r"C\.?S\.?F\.?|C\.?C\.?F\.?|M\.?L\.?F\.?|V\.?L\.?F\.?|"
                     r"Ton|Day|Week|Month|Job|Lb\.?|Gal\.?|M\.?B\.?F\.?|"
                     r"Pr\.?|Set|Hr\.?|C\.?|M\.?|\")$", re.I)
# A detailed RSMeans line code like  03 31 13.30  (may OCR the dot/space oddly)
SECTION_RE = re.compile(r"^(\d{2})\s?(\d{2})\s?(\d{2}(?:\.\d+)?)$")
LINE_NO_RE = re.compile(r"^\d{4}$")


def nearest_col(midx):
    return min(COL_CENTERS, key=lambda c: abs(COL_CENTERS[c] - midx))


def parse_page(page):
    words = page.extract_words(keep_blank_chars=False)
    rows_by_top = {}
    for w in words:
        rows_by_top.setdefault(round(w["top"]), []).append(w)

    out, current_code = [], None
    for top in sorted(rows_by_top):
        ws = sorted(rows_by_top[top], key=lambda w: w["x0"])
        texts = [w["text"] for w in ws]

        # section header row: three code tokens at low x (e.g. 03 31 13.30)
        joined = "".join(texts[:3])
        m = SECTION_RE.match(joined)
        if m and ws[0]["x0"] < 120:
            current_code = f"{m.group(1)} {m.group(2)} {m.group(3)}"
            continue

        # data row: starts with a 4-digit line number at far left
        if not (LINE_NO_RE.match(texts[0]) and ws[0]["x0"] < 40):
            continue

        desc_parts, cols = [], {}
        unit = ""
        for w in ws[1:]:
            midx = (w["x0"] + w["x1"]) / 2
            t = w["text"]
            if midx < DESC_MAX_X:
                desc_parts.append(t)
                continue
            if not unit and UNIT_RE.match(t):
                unit = t
                continue
            if NUM_RE.match(t):
                col = nearest_col(midx)
                if col == "unit":
                    if not unit and UNIT_RE.match(t):
                        unit = t
                    continue
                cols.setdefault(col, t.replace(",", ""))

        desc = " ".join(desc_parts).strip()
        if not desc or not current_code:
            continue
        out.append({
            "code": current_code,
            "line": texts[0],
            "description": desc,
            "unit": unit,
            "material": cols.get("material", ""),
            "labor": cols.get("labor", ""),
            "equipment": cols.get("equipment", ""),
            "total": cols.get("total", ""),
            "total_incl_op": cols.get("total_incl_op", ""),
            "pdf_page": page.page_number,
        })
    return out


def main():
    if len(sys.argv) != 5:
        sys.exit("Usage: py scripts/parse_rsmeans.py <pdf> <out.csv> <start> <end>")
    pdf_path, out_path = sys.argv[1], sys.argv[2]
    start, end = int(sys.argv[3]), int(sys.argv[4])

    all_rows = []
    with pdfplumber.open(pdf_path) as pdf:
        for i in range(start - 1, min(end, len(pdf.pages))):
            all_rows.extend(parse_page(pdf.pages[i]))

    fields = ["code", "line", "description", "unit", "material", "labor",
              "equipment", "total", "total_incl_op", "pdf_page"]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(all_rows)
    print(f"Parsed {len(all_rows)} line items from pages {start}-{end} -> {out_path}")
    priced = sum(1 for r in all_rows if r["total_incl_op"])
    print(f"  {priced} rows have a Total Incl O&P value")


if __name__ == "__main__":
    main()
