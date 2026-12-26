# CLAUDE.md — Priced BOQ from IFC/BIM
# AutoConst | Antigravity Project Brain

> This file is read by Claude at the start of every session in this project.
> It defines what the project does, the pipeline stages, and the output format.

---

## Quickstart (for a demo / first-time user)

You need two things in place:
1. An IFC file in `inputs/` (any name — Claude will pick it up)
2. A rate library at `rates/rate-library.csv` (copy `rate-library.template.csv` and fill in prices)

Then say to Claude:

> "Run the priced-BOQ pipeline on my IFC. Save to `outputs/`."

Claude will execute the 3 stages in order and hand back a formatted Excel BOQ.

### For Claude — what to do when the user asks to run the pipeline

When the user asks something like *"run the priced-BOQ pipeline"*, *"do the takeoff"*,
*"price my IFC"*, or *"generate the BOQ"* — execute these steps in order:

1. **Find the IFC.** Look for a single `.ifc` file in `inputs/`. If none, tell the user
   to drop one in. If several, ask which one to use.
2. **Check the rate library exists** at `rates/rate-library.csv`. If it doesn't, tell
   the user to copy `rate-library.template.csv` and fill in their prices. Do not
   invent rates.
3. **Run Stage 1** — extract quantities:
   `py scripts/extract_ifc.py inputs/<name>.ifc outputs/<name>_quantities.csv`
   (this can take 30 s – 5 min for big models; that's meshing, not a bug.)
4. **Run Stage 2** — classify. Prefer the deterministic script for reproducibility:
   `py scripts/classify.py outputs/<name>_quantities.csv outputs/<name>_classified.csv`
   For odd names/materials the script misses, refine specific rows natively — but the
   script is the baseline.
5. **Run Stage 3** — price and write the Excel:
   `py scripts/price_boq.py --quantities outputs/<name>_classified.csv --rates rates/rate-library.csv --out outputs/<name>-priced-boq.xlsx`
   Add `--template templates/<file>.xlsx` only if the user has placed a branded
   template there.
6. **Report** the grand total, HIGH/LOW/RATE_NOT_FOUND counts, and the output path.
   Show the counts honestly; if some elements are unclassified or missing rates,
   name them so the estimator can fix them.

Do not invent quantities. Do not invent rates. Do not skip stages.

---

## Project overview

This project turns a BIM model (IFC file) into a **priced Bill of Quantities**
in Excel. It extracts quantities directly from the model, classifies every
element to a CSI MasterFormat code, applies unit rates from a rate library,
and writes a fully formatted priced BOQ to the workspace.

The output is a file, not a chat response.

Input can also come from **Revit directly** via the Revit MCP (for live demos),
but the shippable, client-usable path is **IFC** — any BIM tool (Revit,
ArchiCAD, Tekla, Bentley) can export IFC with one click, and it needs no
software installed to process.

---

## The pipeline (3 stages)

```
  IFC model                Claude (native)            Rate library + Excel
 ┌──────────┐   Stage 1   ┌───────────────┐  Stage 2  ┌────────────────────┐
 │ model.ifc │──────────►│ _quantities.csv│─────────►│ _classified.csv     │
 └──────────┘  extract    └───────────────┘ classify └────────────────────┘
                                                             │  Stage 3
                                                             ▼  price
                                                  ┌────────────────────────┐
                                                  │ project-priced-boq.xlsx │
                                                  └────────────────────────┘
```

**Stage 1 — Extract (deterministic, Python):**
`scripts/extract_ifc.py` reads the IFC and writes `_quantities.csv` — one row
per physical element with count / length / area / volume / weight pulled from
the model's IfcElementQuantity sets. Flags any element that carries no geometric
quantity as `count_only`.

**Stage 2 — Classify (Claude native, or `scripts/classify.py` baseline):**
Adds `masterformat_code` + `boq_unit` (plus `class_confidence`, `class_reason`)
to each element. `scripts/classify.py` is a deterministic rule-based baseline
covering all element types — including IfcBuildingElementProxy, IfcPlate,
IfcRailing, IfcMember, IfcCovering, IfcCurtainWall — using element class +
material family (concrete/steel/aluminium/wood/masonry/gypsum/glass/insulation).
Claude reads the same `_quantities.csv` and classifies natively when odd names,
mixed materials, or project conventions need judgement the rules miss.
Non-structural proxies (furniture, plumbing fixtures) are correctly left
unclassified rather than force-priced. Save result as `outputs/_classified.csv`.

    py scripts/classify.py outputs/_quantities.csv outputs/_classified.csv

**Stage 3 — Price (deterministic, Python):**
`scripts/price_boq.py` joins the classified quantities to `rates/rate-library.csv`,
and writes the formatted Excel BOQ.

---

## How to run a takeoff

```
# Stage 1 — extract quantities from the model
py scripts/extract_ifc.py inputs/model.ifc outputs/_quantities.csv

# Stage 2 — ask Claude in chat:
#   "Read outputs/_quantities.csv, add masterformat_code and boq_unit columns
#    per CLAUDE.md, save as outputs/_classified.csv"

# Stage 3 — price it
py scripts/price_boq.py \
    --quantities outputs/_classified.csv \
    --rates rates/rate-library.csv \
    --out outputs/project-priced-boq.xlsx
```

---

## The rate library (REQUIRED — you must supply this)

**This project ships WITHOUT a working rate library.** `rates/` contains only
`rate-library.template.csv` (safe example headers). Before the priced output
means anything, copy the template and fill it with real rates:

```
cp rates/rate-library.template.csv rates/rate-library.csv
```

Then populate `rates/rate-library.csv` with real unit rates. See
`docs/building-your-rate-library.md` for exactly where to source them
(RSMeans, 4BT OpenCOST, state DOT bid tabs, FHWA handbook, or your own price
book) and the required column format.

`rate-library.csv` is **git-ignored** — it never gets committed, so
licensed/proprietary rates stay private.

---

## Output format — the priced BOQ

| Col | Header             | Filled by | Contents                                   |
|-----|--------------------|-----------|--------------------------------------------|
| A   | Item No            | Yes       | Sequential                                 |
| B   | Element            | Yes       | IFC class / element type                    |
| C   | Description        | Yes       | Element name / type / rate description      |
| D   | Drawing/Model Ref  | Yes       | Storey/level or IFC GlobalId               |
| E   | Unit               | Yes       | EA / m / m2 / m3 / kg                        |
| F   | Quantity           | Yes       | Number from the model                       |
| G   | Rate               | Yes*      | rate from your library                       |
| H   | Total              | Yes*      | `=F*G` live formula                         |
| I   | Notes              | Yes       | HIGH/LOW confidence, flags, RATE_NOT_FOUND  |

Rows are grouped under **DIVISION** header rows by MasterFormat.
\* Rate/Total are blank and flagged `RATE_NOT_FOUND` (red row) when no matching
rate exists — the estimator sees exactly what to add.

---

## Confidence rules (same standard as the drawing-takeoff project)

- **HIGH** — quantity read from the model's IfcElementQuantity set (`model_qto`).
- **LOW** — element exists but carries no geometric quantity (`count_only`);
  quantity must be verified manually. Row shaded amber. Exception: a
  `count_only` element billed per each (EA, e.g. doors) stays **HIGH**, because
  the count itself is exact.
- **CLASS_GUESS** — Stage 2 rated its own classification LOW (e.g. material
  unknown, assumed concrete), so the code, and therefore the rate, may be
  wrong even when the quantity is HIGH. Note says which code and why; row
  shaded amber.
- **RATE_NOT_FOUND** — element classified but no rate in the library, not even
  for the parent code (`03 30 00.SLAB` falls back to `03 30 00`). Row shaded
  red; Rate/Total left blank.
- **UNIT_MISMATCH** — a rate exists but in a unit the element has no quantity
  for (e.g. a per-kg steel rate on a beam with no weight). Row shaded red;
  Rate/Total left blank. When the element does carry that quantity, the line is
  billed in the rate's unit instead, with a note saying so.

---

## Operating rules

1. Always read this file before starting a takeoff.
2. Never invent quantities. If the model has no quantity, flag `count_only`.
3. Never invent rates. Missing rate → `RATE_NOT_FOUND`, leave blank.
4. Never commit `rates/rate-library.csv`.
5. Rates are guidance; the estimator verifies before bidding. State the city
   and rate-library version at the top of every output.
6. Confirm which model, city, and rate-library version were used at the end
   of each run.

---

## Built and maintained by

Hamza Jabbar — thehamzajabbar.com
