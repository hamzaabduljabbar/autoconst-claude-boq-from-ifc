# Building Your Rate Library

The priced BOQ is only as good as the rates you feed it. This project ships with
**no rates** — you supply them. Here's how to get a working library in ~30 min.

## 1. The file format

Copy the template and fill it in:

```
cp rates/rate-library.template.csv rates/rate-library.csv
```

Required columns (exact header names):

| Column             | Meaning                                    | Example        |
|--------------------|--------------------------------------------|----------------|
| `masterformat_code`| CSI MasterFormat code (matches Stage 2)    | `03 30 00`     |
| `description`      | What the rate is for                        | Cast-in-place concrete 4000 psi |
| `unit`             | Billing unit (must match `boq_unit`)        | `m3`           |
| `material_cost`    | Material cost per unit                       | `145.00`       |
| `labor_cost`       | Labor cost per unit                          | `95.00`        |
| `equipment_cost`   | Equipment cost per unit                      | `18.00`        |
| `total_incl_op`    | Total incl. overhead & profit per unit       | `258.00`       |

If `total_incl_op` is blank, the pricing script sums the three cost columns.
Units should line up with what Stage 2 assigns as `boq_unit`. If they don't,
the pricing script bills the line in the rate's unit when the model has that
quantity (e.g. a per-kg steel rate uses the element's weight), and otherwise
flags it `UNIT_MISMATCH` and leaves it unpriced.

Stage 2 often refines codes (`03 30 00.SLAB`, `03 30 00.FTG`, `05 12 00.HV`).
A rate for the exact code wins; if there is none, the parent code's rate
(`03 30 00`) is used and the line notes it. Each code may appear only once:
a repeated code silently replaces the earlier rate.

## 2. Where to get real rates

**Paid (industry standard):**
- **RSMeans** (rsmeans.com) — the US gold standard, ~24,500 line items in
  MasterFormat. 30-day free trial lets you export a starter set. Filter to the
  divisions you need (03 Concrete, 05 Metals, 08 Openings...) and export.
- **4BT OpenCOST** (4bt.us) — ~90,000 items, cheaper RSMeans alternative.

**Free (government / public):**
- **FHWA Western Federal Lands Estimating Handbook** — civil/site items
  (earthwork, asphalt, culverts, guardrail). Free PDF.
- **State DOT bid tabs** — Caltrans, TxDOT, FDOT etc. publish recent winning
  unit prices for free. This is *real market* pricing.
- **GSA Unit Pricer** — eis-public-pricer.eos.gsa.gov

**Your own:** a company price book / historical bid data is the best source —
it's yours to use freely and reflects your actual costs.

## 3. Legal note

Do **not** commit a licensed rate library (e.g. an RSMeans export) to a public
repo or redistribute it. `.gitignore` already blocks `rate-library.csv` and
`rsmeans*.csv` / `us-rates*.csv`. Use licensed data privately to power your
own estimates; ship only the empty template to others.

## 4. Imperial → metric conversion (IMPORTANT)

RSMeans and most US sources price in **imperial** units (C.Y., S.F., L.F., Ton),
but the extractor outputs **metric** (m, m2, m3, kg). Convert rates before adding
them, or every number is wrong by 1.3–35×. Multiply the imperial $/unit by:

| From (imperial) | To (metric) | Multiply $/unit by |
|-----------------|-------------|--------------------|
| $ / C.Y.        | $ / m3      | 1.30795            |
| $ / C.F.        | $ / m3      | 35.3147            |
| $ / S.F.        | $ / m2      | 10.7639            |
| $ / L.F.        | $ / m       | 3.28084            |
| $ / Ton (2000lb)| $ / kg      | 0.00110231         |
| $ / Lb          | $ / kg      | 2.20462            |

Example: RSMeans 2014 cast-in-place wall = $390 / C.Y. Incl O&P
→ 390 × 1.30795 = **$510.10 / m3**.

Note: RSMeans "...In Place" concrete rates are *all-in* (they already include
formwork and reinforcement), so you don't add a separate rebar/formwork line for
those elements — that would double-count.

## 5. Keeping rates current

Update `rate-library.csv` when your source data updates — that's the whole story.
The tool prices with whatever numbers are in the CSV; there is no runtime
"inflation" multiplier and no hidden markup. If your rates are from a dated
source (e.g. RSMeans 2014), escalate them once at the source using the current
BLS PPI construction index and save the updated CSV.
