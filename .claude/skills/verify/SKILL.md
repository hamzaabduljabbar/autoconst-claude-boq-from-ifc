---
name: verify
description: Check a change by really running the IFC-to-priced-BOQ pipeline the way a user would, on generated test data in a fresh clone, and show the output. Use before committing any change to scripts/, templates/ or rates/rate-library.template.csv, or when asked to verify, test or prove a change works.
---

# Verify a change by running the pipeline

This project has no app to click through. A user drops an IFC model into `inputs/`, runs three scripts (extract, classify, price) and opens the Excel BOQ in `outputs/`. Verifying a change means doing exactly that, on test data, and reading the result. Passing imports or a clean exit is not enough: open the workbook and check the numbers.

Everything below works from a fresh clone, without a screen, with test data only. It never touches the user's real `inputs/`, `outputs/` or `rates/rate-library.csv` (those are git-ignored and may hold client models or licensed rates, so a fresh clone is the safe place to work).

Commands are for bash on Linux or macOS (cloud sessions). On Windows with Git Bash, use `py -m venv` and `.venv/Scripts/python` instead of `python3 -m venv` and `.venv/bin/python`.

## 1. Fresh clone and install

```bash
WORK=$(mktemp -d)
git clone --quiet "$(git rev-parse --show-toplevel)" "$WORK/repo"   # or the GitHub URL in a cloud session
cd "$WORK/repo"
git checkout --quiet <branch-or-commit-under-test>                  # skip if the clone is already on it
python3 -m venv .venv
.venv/bin/python -m pip install --quiet ifcopenshell openpyxl
.venv/bin/python -c "import ifcopenshell, openpyxl; print(ifcopenshell.version, openpyxl.__version__)"
```

If your change is uncommitted, copy the changed files into the clone after checkout, or commit to a scratch branch first. The clone only has what git has.

The install takes about 30 seconds. There is no requirements file, so these two packages are the full dependency list (known working: ifcopenshell 0.9.0.post1, openpyxl 3.1.5).

## 2. Get test data in

```bash
P=.venv/bin/python
cp rates/rate-library.template.csv rates/rate-library.csv     # template rates are fake but stable
$P scripts/make_sample_ifc.py inputs/sample.ifc               # 4 columns, 1 slab, 6 beams, 3 doors
```

For a change to templating, also build the test house-style template: `$P scripts/make_sample_template.py templates/test-template.xlsx`.

## 3. Run the pipeline end to end

```bash
$P scripts/extract_ifc.py inputs/sample.ifc outputs/sample_quantities.csv
$P scripts/classify.py outputs/sample_quantities.csv outputs/sample_classified.csv
$P scripts/price_boq.py --quantities outputs/sample_classified.csv \
    --rates rates/rate-library.csv --out outputs/sample-priced-boq.xlsx
```

Add `--template templates/test-template.xlsx` to the last command when the change touches template filling. The three stages take about 3 seconds on the sample.

Baseline on the sample model with template rates, as of 2026-12-19 (branch add-verify-skill). Any difference has to be explained by your change:

- Extract: `length unit scale -> m: 1.0`, `Extracted 14 elements`, `model_qto=11 mixed=0 geometry=0 count_only=3`
- Classify: `Classified 14 elements`, `HIGH=13 LOW=1`, `unclassified (no code): 0`
- Price: `Estimated grand total (priced lines only): $14,490.72`, no unpriced lines, and `1 line(s) have a guessed classification` (the Ground Slab: amber, note `CLASS_GUESS: code 03 30 00.SLAB is a guess (assume concrete, on-grade/unknown level), verify`)
- Hand check of that total: concrete 25.44 m3 x $258 = $6,563.52 (parent-code rate `03 30 00`), steel 6 x 276 kg x $3.70 = $6,127.20 (billed per kg to match the rate), doors 3 x $600 = $1,800

## 4. Read the workbook

```bash
$P - outputs/sample-priced-boq.xlsx <<'EOF'
import sys, openpyxl
ws = openpyxl.load_workbook(sys.argv[1]).active
print(ws.title, ws.max_row, "rows")
for row in ws.iter_rows(values_only=True):
    if any(v is not None for v in row):
        print(row)
EOF
```

Check that: rows are grouped under DIVISION headers; Total cells are live `=F*G` formulas and the grand total is a `=SUM(...)`; lines that can't be priced show `RATE_NOT_FOUND` or `UNIT_MISMATCH` with Rate and Total blank; a line priced from a parent code or billed in the rate's unit says so in Notes; every line classify rated LOW carries `CLASS_GUESS` and amber shading, while HIGH and MED lines don't; every quantity and rate traces back to the model or the rate file (the project rule is never to invent either).

## 5. For every change

1. **Go through the part that changed.** Map the change to its stage and look hardest there:
   - `extract_ifc.py`: the `_quantities.csv` columns, counts and `qty_source` values. If the sample has nothing that exercises your change, add an element to a copy of `make_sample_ifc.py` in the clone and rerun.
   - `classify.py`: `masterformat_code`, `boq_unit` and `class_confidence` for the affected classes or materials.
   - `price_boq.py` or the templates: the workbook itself (rates, units, formulas, flags, template columns).
2. **Try something that should fail**, and confirm it fails clearly. Each of these should print an error and exit non-zero:
   - `$P scripts/extract_ifc.py inputs/nope.ifc outputs/x.csv` → `IFC file not found`, exit 1
   - `$P scripts/classify.py` → usage line, exit 1
   - `$P scripts/price_boq.py --quantities outputs/sample_classified.csv --rates rates/none.csv --out outputs/x.xlsx` → `FileNotFoundError`, exit 1
   Also try the failure closest to your change. Two that the sample can show: delete the `05 12 00` row from `rates/rate-library.csv` (beams should go `RATE_NOT_FOUND`), or blank the beams' `weight_kg` in the classified CSV (beams should go `UNIT_MISMATCH`, since the steel rate is per kg).
3. **Show the output.** Paste the stage summaries, the relevant workbook rows and the exit codes of the failure checks into your report. A claim that it works, with no output, doesn't count.

## Bugs fixed on 2026-12-19

If any of these come back, it's a regression:

- Lengths 1000x too small: the sample declared millimetres but wrote metres.
- Weights 1000x too small: an undeclared mass unit was read as grams; it's now kg.
- A per-kg steel rate multiplied by metres: lines are now billed in the rate's unit, or flagged `UNIT_MISMATCH`.
- Concrete never priced: refined codes like `03 30 00.SLAB` now fall back to the `03 30 00` rate.

## Clean up

```bash
cd / && rm -rf "$WORK"
```
