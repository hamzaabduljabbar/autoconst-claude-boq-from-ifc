# Priced BOQ from your BIM model

Drop in a **BIM model (.ifc file)**, get back a **priced Bill of Quantities in Excel** — organized by trade, with a HIGH/LOW confidence flag on every line so your estimator knows what to trust and what to verify.

Works with any BIM tool that can export IFC (Revit, ArchiCAD, Tekla, etc.). Runs on your machine — nothing gets uploaded anywhere.

> Built by [Hamza Jabbar](https://hamzajabbar.online) · AutoConst

---

## How to use it (the easy way — no coding)

You need [**Claude Code**](https://claude.com/product/claude-code) installed. That's it.

**1. Clone this repo** (one-time)
Open Claude Code, and in its chat say:
> *Clone https://github.com/hamzaabduljabbar/autoconst-claude-boq-from-ifc into my home folder.*

**2. Install it as a slash command** (one-time — makes it invocable from ANY Claude session)
Ask Claude:
> *Install the boq-from-ifc skill: copy `SKILL.md` from the cloned repo to `~/.claude/skills/boq-from-ifc/SKILL.md`.*

Now `/boq-from-ifc` works from any Claude session, anywhere on your machine.

**3. Set up your rates** (one-time)
Copy `rates/rate-library.template.csv` → `rates/rate-library.csv` and fill in your prices.
(Details: [docs/building-your-rate-library.md](docs/building-your-rate-library.md).)

**4. Run it — from any session, forever after**
Put an IFC in the repo's `inputs/` folder, then in any Claude session type:
> `/boq-from-ifc`

Or just describe what you want:
> *Run the priced-BOQ pipeline on my IFC.*

Claude finds the repo, runs the three stages (extract → classify → price), and lands a formatted Excel BOQ in `outputs/`. Open it. Done.

**No re-cloning, no cd-ing around. Once installed, it's a slash command.**

---

## What you get

- Every element extracted from the model (walls, columns, beams, slabs, doors, windows, pipes, ducts, lights…) with real quantities.
- Each one tagged with its **CSI MasterFormat trade code** and grouped into divisions (Concrete, Metals, Openings, MEP, etc.).
- Priced using **your** rate library — nothing invented, nothing made up.
- Live `=Qty × Rate` formulas in Excel so your estimator can tweak.
- Every line marked **HIGH** (trust it), **LOW** (verify — usually a computed/geometric value), or **RATE_NOT_FOUND** (add a rate) — never hidden.

---

## About the rates — important

**This repo ships with no rate data.** You bring your own. That's on purpose:

- **Legal** — construction cost data (RSMeans, etc.) is copyrighted; we can't redistribute it.
- **Accuracy** — your company's prices, or your region's, are always better than a generic average.

Format your CSV like `rate-library.template.csv` in the `rates/` folder. Sources you can use: RSMeans (if you have a subscription), 4BT OpenCOST, your state DOT's published bid data, your company's own price book. Full walkthrough: [docs/building-your-rate-library.md](docs/building-your-rate-library.md).

Your rate CSV is **git-ignored** — it stays on your machine.

---

## Optional: use your own branded Excel template

Have a company BOQ template? Drop it in `templates/boq-template.xlsx` and tell Claude:
> *Run the priced-BOQ pipeline and fill my template.*

The tool auto-detects your column names (Sr No / Particulars / Unit Rate / Amount / …) and fills them in — keeping your branding, fonts, colors, and any formulas.

---

## For the technical crowd

If you'd rather run the scripts yourself instead of asking Claude:

```bash
pip install ifcopenshell openpyxl

py scripts/extract_ifc.py inputs/model.ifc outputs/_quantities.csv
# then classify _quantities.csv (add masterformat_code + boq_unit columns) → _classified.csv
py scripts/price_boq.py --quantities outputs/_classified.csv \
    --rates rates/rate-library.csv --out outputs/priced-boq.xlsx
```

Full pipeline details, output format, and design notes are in [CLAUDE.md](CLAUDE.md).

---

## License

Code: MIT. Rate data is not included and is not covered by this license.
