# Priced BOQ from IFC/BIM

Turn a BIM model (IFC) into a **priced Bill of Quantities** in Excel —
quantities extracted from the model, classified to CSI MasterFormat, priced from
your own rate library, adjusted for project location, with a HIGH/LOW
confidence flag on every line.

> Built by [Hamza Jabbar](https://hamzajabbar.online) · AutoConst

## Why

Manual quantity takeoff + pricing takes an estimator days. This does the
mechanical part in ~60 seconds and hands back a formatted BOQ to review. It works
on IFC, so any BIM tool can feed it — no Revit install required.

## Pipeline

```
model.ifc → [extract] → quantities.csv → [Claude classifies] → classified.csv → [price] → priced-boq.xlsx
```

1. **Extract** (`scripts/extract_ifc.py`) — pulls quantities from the IFC.
2. **Classify** (Claude, native) — tags each element with a MasterFormat code.
3. **Price** (`scripts/price_boq.py`) — joins to your rate library, writes Excel.

## Quick start

```bash
py -m pip install ifcopenshell openpyxl pandas

# put your model in inputs/, then:
py scripts/extract_ifc.py inputs/model.ifc outputs/_quantities.csv

# ask Claude: classify outputs/_quantities.csv -> outputs/_classified.csv

cp rates/rate-library.template.csv rates/rate-library.csv   # then add real rates

py scripts/price_boq.py --quantities outputs/_classified.csv \
    --rates rates/rate-library.csv \
    --out outputs/project-priced-boq.xlsx
```

## You must supply the rates

This repo ships with **no rate data** — only `rate-library.template.csv`. See
[docs/building-your-rate-library.md](docs/building-your-rate-library.md) for where
to source rates (RSMeans, 4BT, state DOT bid tabs, FHWA, or your own price book)
and the required format. Real rate libraries are git-ignored so licensed data
never gets committed.

## License

Code: MIT. Rate data is **not** included and is not covered by this license.
