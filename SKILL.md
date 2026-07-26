---
name: boq-from-ifc
description: Turn an IFC/BIM model into a priced Bill of Quantities in Excel. Use when the user asks to run a quantity takeoff, generate a BOQ, price a BIM model, or estimate a project from an IFC file. Reads the model, classifies each element to a CSI MasterFormat code, applies the user's rate library, and writes a formatted Excel BOQ with HIGH/LOW confidence flags on every line.
---

# Priced BOQ from IFC/BIM

Deterministic 3-stage pipeline that turns a `.ifc` file into a priced Excel Bill
of Quantities, using the user's own rate library. Never invents quantities or
rates. Every line is flagged HIGH / LOW / RATE_NOT_FOUND so the estimator sees
exactly what to trust.

The scripts live in a cloned copy of the repo:
https://github.com/hamzaabduljabbar/autoconst-claude-boq-from-ifc

---

## When to invoke this skill

Trigger phrases like:
- "run the priced-BOQ pipeline" / "do the takeoff" / "price my IFC"
- "generate a BOQ from this BIM model" / "quantity takeoff on this IFC"
- Any request that asks for an Excel bill of quantities from a `.ifc` file.

Do NOT use this skill for: 2D drawing takeoffs (use the drawing-takeoff project),
generic project estimates without a BIM model, or MEP-only pricing without a
model (there is no MasterFormat classification for those).

---

## Step 1 — Find the project directory

The skill's Python scripts are in a cloned copy of the repo. In order of
preference, check for the repo at:

1. The **current working directory** — if it contains `scripts/extract_ifc.py`
   and `CLAUDE.md`, use it.
2. `~/autoconst-claude-boq-from-ifc/` (the user's home directory).
3. `~/Downloads/autoconst-claude-boq-from-ifc/`.

If none exist, tell the user:

> *"I need the boq-from-ifc scripts. Clone the repo first:*
> `git clone https://github.com/hamzaabduljabbar/autoconst-claude-boq-from-ifc ~/autoconst-claude-boq-from-ifc`
> *then ask me again."*

`cd` into whichever directory has the scripts before running any commands.

---

## Step 2 — Locate the IFC file and rate library

- **IFC:** look in `<repo>/inputs/` for a single `.ifc` file. If the user gave
  a path, use that instead. If none exist, tell them to drop one in `inputs/`.
  If several, ask which one.
- **Rate library:** must exist at `<repo>/rates/rate-library.csv`. If only
  `rate-library.template.csv` is present, stop and tell the user:
  > *"You need to set up your rate library first. Copy `rates/rate-library.template.csv`
  > to `rates/rate-library.csv` and fill in your prices. See
  > `docs/building-your-rate-library.md` for the format and sources."*

Never invent rates.

---

## Step 3 — Run the 3 stages in order

Use the base name of the IFC file (without extension) as `<name>`:

```
py scripts/extract_ifc.py inputs/<name>.ifc outputs/<name>_quantities.csv
py scripts/classify.py    outputs/<name>_quantities.csv outputs/<name>_classified.csv
py scripts/price_boq.py --quantities outputs/<name>_classified.csv \
                        --rates rates/rate-library.csv \
                        --out outputs/<name>-priced-boq.xlsx
```

**Timing:** small models (<100 elements) finish in seconds. Real Revit exports
(400–500 elements) take 30 s – 2 min for meshing. Federated MEP models
(5,000+ elements) take 3–5 min. That's normal — meshing is what makes the
quantities accurate. Do NOT try to skip geometry.

**Branded template (optional):** if `templates/boq-template.xlsx` exists AND
the user asked to use their template, add `--template templates/boq-template.xlsx`
to the Stage 3 command.

---

## Step 4 — Report the result honestly

After the pipeline finishes, tell the user:

- The **grand total** (from the "Estimated grand total" line).
- Confidence breakdown: `HIGH / LOW / RATE_NOT_FOUND` counts.
- The **output file path** as a clickable markdown link.

If any lines came back RATE_NOT_FOUND, name the MasterFormat codes so the user
knows exactly which rates to add to their library. If any elements were
unclassified, name the IFC classes so the user knows what fell through.

Do not editorialize the total — just report what the pipeline produced.

---

## Absolute rules

- Never invent a quantity. Missing → geometry fallback → LOW flag.
- Never invent a rate. Missing → blank + RATE_NOT_FOUND.
- Never skip a stage.
- Never apply an inflation or region multiplier — the tool has neither by design.
  Whatever's in the rate CSV is what gets used.
- If the user's rate library or IFC is missing, stop and tell them; do not
  fabricate substitutes.
