"""
classify.py — Stage 2 of the priced-BOQ pipeline (deterministic baseline).

Reads the quantities CSV from Stage 1 and adds:
  masterformat_code — CSI MasterFormat code the element is priced under
  boq_unit          — billing unit (EA / m / m2 / m3 / kg)
  class_reason      — short note on how it was classified (transparency)
  class_confidence  — HIGH (material confirms) / MED (class default) / LOW (guess)

This is a rule-based BASELINE. In interactive use, Claude reads the same
quantities file and classifies natively (handling odd names, mixed materials,
and project-specific conventions better) — but this script gives a reproducible,
testable starting point and a fallback, with broad coverage so IfcBuildingElement
Proxy / IfcPlate / IfcRailing / IfcMember / IfcCovering don't fall through
unclassified.

Usage:
    py scripts/classify.py outputs/_quantities.csv outputs/_classified.csv
"""
import csv
import re
import sys

# Default billing unit per MasterFormat code used here.
CODE_UNIT = {
    "03 30 00": "m3",   # cast-in-place concrete (generic fallback)
    "03 30 00.FTG": "m3",   # footings
    "03 30 00.CAP": "m3",   # pile cap / foundation mat
    "03 30 00.WALL": "m3",  # concrete wall
    "03 30 00.COL": "m3",   # concrete column
    "03 30 00.SLAB": "m3",  # slab on grade
    "03 30 00.SLABSUS": "m3",  # suspended / elevated slab
    "03 30 00.BEAM": "m3",  # suspended beam & slab
    "05 12 00.LT": "m",     # light steel member
    "05 12 00.HV": "m",     # heavy steel member
    "05 12 00": "m",    # structural steel member (length; rate is $/m)
    "05 50 00": "m",    # aluminium / metal railing & misc (length)
    "06 10 00": "m",    # dimensional lumber framing (length)
    "04 20 00": "m2",   # CMU / masonry wall (face area)
    "06 16 00": "m2",   # wood sheathing / decking (area)
    "07 20 00": "m2",   # thermal insulation (area)
    "08 11 00": "ea",   # doors (count)
    "08 50 00": "m2",   # windows / glazing / curtain-wall panels (area)
    "09 20 00": "m2",   # gypsum board / finishes (area)
    "05 51 00": "ea",   # stairs / ramps (count)
    # --- MEP ---
    "22 10 00": "m",    # plumbing pipe (length)
    "22 40 00": "ea",   # plumbing fixtures (count)
    "23 30 00": "m",    # HVAC ductwork (length)
    "23 37 00": "ea",   # air terminals / diffusers (count)
    "26 05 00": "m",    # electrical conductors & cable (length)
    "26 51 00": "ea",   # interior lighting fixtures (count)
    # --- MEP equipment & terminals (all counted) ---
    "21 10 00": "ea",   # fire-suppression sprinklers/terminals
    "22 05 00": "ea",   # plumbing valves / specialties
    "22 11 23": "ea",   # domestic water pumps
    "22 12 00": "ea",   # plumbing tanks
    "23 05 00": "ea",   # HVAC valves / general equipment
    "23 21 23": "ea",   # HVAC pumps
    "23 36 00": "ea",   # air terminal (VAV) boxes
    "23 52 00": "ea",   # boilers
    "23 64 00": "ea",   # chillers
    "23 70 00": "ea",   # HVAC unitary equipment (AHU/coil/fan)
    "26 22 00": "ea",   # transformers
    "26 24 00": "ea",   # switchboards / distribution boards
    "26 27 00": "ea",   # wiring devices (outlets/switches)
    "26 32 00": "ea",   # generators
}

# Material keyword families.
MATS = {
    "concrete": ("concrete", "cast-in-place", "cast in place", "c.i.p", "rc ", "reinforced concrete"),
    "steel":    ("steel", "metal - steel", "a992", "a572", "s355", "s275", "345 mpa", "350 mpa",
                 "hss", "universal beam", "universal column"),
    "aluminium":("aluminum", "aluminium", "alum"),
    "wood":     ("wood", "timber", "lumber", "softwood", "hardwood", "glulam", "lvl"),
    "sheathing":("plywood", "osb", "sheathing", "particle"),
    "masonry":  ("masonry", "cmu", "concrete masonry", "block", "brick", "blockwork"),
    "gypsum":   ("gypsum", "drywall", "plasterboard", "gwb", "stud", "partition"),
    "glass":    ("glass", "glazing", "glazed", "curtain"),
    "insulation":("insulation", "rigid board", "mineral wool", "rockwool", "rigid"),
}


def steel_size_suffix(name, type_):
    """Parse a steel section label and return a size-tier code suffix:
      '.LT' light, '.HV' heavy, '' normal/unknown.
    Supports US W-shapes (W10x22 -> 22 lb/ft) and AUS/metric UB/UC/PFC
    (200UB25 -> 25 kg/m)."""
    s = f"{name} {type_}".upper()
    m = re.search(r"W\s?\d+\s?X\s?(\d+(?:\.\d+)?)", s)      # US, lb/ft
    if m:
        wt = float(m.group(1))
        return ".LT" if wt < 16 else ".HV" if wt > 45 else ""
    m = re.search(r"\d+\s?(?:UB|UC|UBP|PFC)\s?(\d+(?:\.\d+)?)", s)   # AUS, kg/m
    if m:
        wt = float(m.group(1))
        return ".LT" if wt < 22 else ".HV" if wt > 54 else ""
    return ""


# Lowest storey number seen in the model = on-grade datum (set per-run in main).
_GROUND_LEVEL_NUM = None


def slab_is_ground(level):
    """True = on-grade, False = suspended, None = unknown.

    A slab on the model's LOWEST storey (or a level named ground/foundation/
    basement) is on-grade; anything on a higher storey is suspended. Using the
    lowest storey as the datum avoids the 'Level 1 = ground vs first floor'
    convention ambiguity."""
    l = (level or "").lower()
    if not l:
        return None
    if any(k in l for k in ("ground", " gf", "foundation", "basement",
                            "slab on grade", "sog")):
        return True
    m = re.search(r"-?\d+", l)
    if m is not None and _GROUND_LEVEL_NUM is not None:
        return int(m.group(0)) <= _GROUND_LEVEL_NUM
    return None


def mat_family(material, name, type_):
    """Return the first material family matched from material/name/type text."""
    hay = f"{material} {name} {type_}".lower()
    for fam, kws in MATS.items():
        if any(k in hay for k in kws):
            return fam
    return None


def classify(row):
    """Return (code, unit, confidence, reason)."""
    c = row["ifc_class"]
    fam = mat_family(row.get("material", ""), row.get("name", ""), row.get("type", ""))

    def out(code, conf, reason):
        return code, CODE_UNIT.get(code, ""), conf, reason

    # ---- structural volumes / members --------------------------------------
    if c == "IfcFooting":
        return out("03 30 00.FTG", "HIGH" if fam == "concrete" else "MED", "footing concrete")
    if c == "IfcPile":
        return out("03 30 00.CAP", "HIGH" if fam == "concrete" else "MED", "pile/cap concrete")
    if c in ("IfcColumn", "IfcBeam"):
        if fam == "concrete":
            return out("03 30 00.COL" if c == "IfcColumn" else "03 30 00.BEAM",
                       "HIGH", f"{c} concrete")
        if fam == "steel":
            sfx = steel_size_suffix(row.get("name", ""), row.get("type", ""))
            tier = {".LT": "light", ".HV": "heavy"}.get(sfx, "std")
            return out("05 12 00" + sfx, "HIGH", f"{c} steel {tier}")
        if fam == "aluminium":return out("05 50 00", "HIGH", f"{c} aluminium")
        if fam == "wood":     return out("06 10 00", "HIGH", f"{c} timber")
        return out("05 12 00", "LOW", f"{c} unknown material -> assume steel")
    if c == "IfcMember":
        # curtain-wall mullions are usually aluminium; else steel framing
        if fam == "aluminium" or fam == "glass": return out("05 50 00", "MED", "member -> aluminium mullion")
        if fam == "wood":  return out("06 10 00", "HIGH", "member timber")
        if fam == "steel": return out("05 12 00", "HIGH", "member steel")
        return out("05 12 00", "LOW", "member unknown -> assume steel")

    # ---- slabs / roofs ------------------------------------------------------
    if c in ("IfcSlab", "IfcRoof"):
        if fam == "concrete":
            g = slab_is_ground(row.get("level", ""))
            if g is True:  return out("03 30 00.SLAB", "HIGH", "slab on-grade (ground level)")
            if g is False: return out("03 30 00.SLABSUS", "HIGH", "suspended slab (upper level)")
            return out("03 30 00.SLAB", "MED", "slab, level unknown -> assumed on-grade, verify")
        if fam is None:  # material-less slab: still split by level, flag LOW
            g = slab_is_ground(row.get("level", ""))
            if g is False: return out("03 30 00.SLABSUS", "LOW", "assume concrete, suspended (upper level)")
            return out("03 30 00.SLAB", "LOW", "assume concrete, on-grade/unknown level")
        if fam == "sheathing" or fam == "wood": return out("06 16 00", "HIGH", f"{c} wood/ply deck")
        if fam == "insulation":return out("07 20 00", "HIGH", f"{c} insulation")
        if fam == "steel":     return out("06 16 00", "MED", f"{c} metal deck")
        return out("03 30 00", "LOW", f"{c} unknown -> assume concrete")

    # ---- walls --------------------------------------------------------------
    if c in ("IfcWall", "IfcWallStandardCase"):
        if fam == "concrete": return out("03 30 00.WALL", "HIGH", "wall concrete")
        if fam == "masonry":  return out("04 20 00", "HIGH", "wall CMU/masonry")
        if fam == "gypsum":   return out("09 20 00", "HIGH", "wall gypsum partition")
        return out("09 20 00", "LOW", "wall unknown -> assume partition")

    # ---- openings / curtain wall / plates ----------------------------------
    if c == "IfcDoor":
        return out("08 11 00", "HIGH", "door")
    if c == "IfcWindow":
        return out("08 50 00", "HIGH", "window")
    if c == "IfcCurtainWall":
        return out("08 50 00", "HIGH", "curtain wall glazing")
    if c == "IfcPlate":
        # IfcPlate is overwhelmingly a curtain-wall glazing/infill panel
        if fam == "steel": return out("05 12 00", "LOW", "steel plate (verify: per-m rate)")
        return out("08 50 00", "MED", "plate -> curtain-wall panel/glazing")

    # ---- railings / stairs / ramps -----------------------------------------
    if c == "IfcRailing":
        return out("05 50 00", "HIGH" if fam in ("aluminium", "steel") else "MED",
                   "railing -> metal railing")
    if c in ("IfcStair", "IfcStairFlight", "IfcRamp"):
        return out("05 51 00", "MED", f"{c} -> metal stair")

    # ---- MEP ---------------------------------------------------------------
    if c in ("IfcPipeSegment", "IfcPipeFitting"):
        return out("22 10 00", "HIGH", "plumbing pipe")
    if c in ("IfcDuctSegment", "IfcDuctFitting"):
        return out("23 30 00", "HIGH", "HVAC duct")
    if c in ("IfcCableCarrierSegment", "IfcCableCarrierFitting", "IfcCableSegment"):
        return out("26 05 00", "HIGH", "electrical cable/carrier")
    if c == "IfcSanitaryTerminal":
        return out("22 40 00", "HIGH", "plumbing fixture")
    if c == "IfcAirTerminal":
        return out("23 37 00", "HIGH", "air terminal/diffuser")
    if c == "IfcLightFixture":
        return out("26 51 00", "HIGH", "light fixture")
    # MEP equipment & terminals — all counted (EA)
    if c == "IfcFireSuppressionTerminal":
        return out("21 10 00", "HIGH", "fire sprinkler/terminal")
    if c == "IfcValve":
        return out("23 05 00" if fam != "glass" else "22 05 00", "HIGH", "valve")
    if c == "IfcPump":
        return out("22 11 23", "HIGH", "pump")
    if c == "IfcTank":
        return out("22 12 00", "HIGH", "tank")
    if c == "IfcBoiler":
        return out("23 52 00", "HIGH", "boiler")
    if c == "IfcChiller":
        return out("23 64 00", "HIGH", "chiller")
    if c in ("IfcCoil", "IfcFan", "IfcUnitaryEquipment"):
        return out("23 70 00", "HIGH", f"{c} -> HVAC unitary equip")
    if c == "IfcAirTerminalBox":
        return out("23 36 00", "HIGH", "VAV air-terminal box")
    if c == "IfcTransformer":
        return out("26 22 00", "HIGH", "transformer")
    if c in ("IfcElectricDistributionBoard", "IfcSwitchingDevice", "IfcProtectiveDevice"):
        return out("26 24 00", "HIGH", f"{c} -> switchboard/distribution")
    if c in ("IfcOutlet", "IfcElectricAppliance"):
        return out("26 27 00", "HIGH", f"{c} -> wiring device")
    if c == "IfcElectricGenerator":
        return out("26 32 00", "HIGH", "generator")
    if c == "IfcFlowTerminal":
        # generic terminal — route by material/name hint, else leave for review
        if fam == "glass" or "diffuser" in f"{row.get('name','')} {row.get('type','')}".lower():
            return out("23 37 00", "MED", "flow terminal -> air diffuser")
        return out("22 40 00", "LOW", "generic flow terminal -> assume plumbing fixture, verify")

    # ---- coverings / finishes ----------------------------------------------
    if c == "IfcCovering":
        return out("09 20 00", "MED", "covering -> finish")

    # ---- proxies & anything else: classify by material alone ---------------
    if c == "IfcBuildingElementProxy" or True:
        if fam == "concrete":  return out("03 30 00", "LOW", "proxy by material: concrete")
        if fam == "steel":     return out("05 12 00", "LOW", "proxy by material: steel")
        if fam == "aluminium": return out("05 50 00", "LOW", "proxy by material: aluminium")
        if fam == "wood":      return out("06 10 00", "LOW", "proxy by material: timber")
        if fam == "masonry":   return out("04 20 00", "LOW", "proxy by material: masonry")
        if fam == "glass":     return out("08 50 00", "LOW", "proxy by material: glazing")
        return "", "", "LOW", f"{c}: unclassified (no material match)"


def main():
    if len(sys.argv) != 3:
        sys.exit("Usage: py scripts/classify.py <quantities.csv> <classified.csv>")
    rows = list(csv.DictReader(open(sys.argv[1], newline="", encoding="utf-8")))
    if not rows:
        sys.exit("no rows in quantities file")

    # Establish the on-grade datum = lowest numeric storey in the model.
    global _GROUND_LEVEL_NUM
    nums = []
    for r in rows:
        m = re.search(r"-?\d+", (r.get("level") or ""))
        if m:
            nums.append(int(m.group(0)))
    _GROUND_LEVEL_NUM = min(nums) if nums else None

    out_fields = list(rows[0].keys()) + ["masterformat_code", "boq_unit",
                                         "class_confidence", "class_reason"]
    from collections import Counter
    conf_ct, unclassified = Counter(), 0
    with open(sys.argv[2], "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=out_fields)
        w.writeheader()
        for r in rows:
            code, unit, conf, reason = classify(r)
            r["masterformat_code"] = code
            r["boq_unit"] = unit
            r["class_confidence"] = conf
            r["class_reason"] = reason
            conf_ct[conf] += 1
            if not code:
                unclassified += 1
            w.writerow(r)

    print(f"Classified {len(rows)} elements -> {sys.argv[2]}")
    print(f"  confidence: " + "  ".join(f"{k}={v}" for k, v in conf_ct.most_common()))
    print(f"  unclassified (no code): {unclassified}")


if __name__ == "__main__":
    main()
