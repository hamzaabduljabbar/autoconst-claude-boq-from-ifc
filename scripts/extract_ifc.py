"""
extract_ifc.py — Stage 1 of the priced-BOQ pipeline.

Reads an IFC file and pulls out every physical building element with its
quantities (count, length, area, volume, weight). Writes a flat CSV that the
pricing stage (price_boq.py) then classifies and prices.

Quantity sourcing, in priority order (per quantity, per element):
  1. model_qto  — read from the model's IfcElementQuantity sets, unit-normalized
                  to metres / m2 / m3 / kg using the model's declared units
                  (and any per-quantity unit override).
  2. geometry   — computed from the element's 3D geometry when the model carries
                  no quantity set (mesh volume, surface area, bounding-box length).
                  Flagged LOW confidence downstream.
  3. count_only — geometry also unavailable; only a unit count is known.

This stage does NOT price anything and does NOT invent numbers.

Usage:
    py scripts/extract_ifc.py inputs/model.ifc outputs/_quantities.csv
    py scripts/extract_ifc.py inputs/model.ifc outputs/_quantities.csv --no-geometry

Requires: ifcopenshell  (pip install ifcopenshell)
"""

import csv
import math
import sys
from pathlib import Path

try:
    import ifcopenshell
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.unit as uu
except ImportError:
    sys.exit(
        "ifcopenshell is not installed.\n"
        "Install it with:  py -m pip install ifcopenshell\n"
    )

# Geometry fallback is optional (heavier import); load lazily.
_GEOM_OK = True
try:
    import ifcopenshell.geom as ifc_geom
    import ifcopenshell.util.shape as ush
except Exception:
    _GEOM_OK = False

# IFC classes we treat as real, priceable building elements.
PRICEABLE_CLASSES = [
    "IfcWall", "IfcWallStandardCase",
    "IfcSlab", "IfcRoof",
    "IfcColumn", "IfcBeam", "IfcMember",
    "IfcFooting", "IfcPile",
    "IfcStair", "IfcStairFlight", "IfcRamp",
    "IfcDoor", "IfcWindow",
    "IfcCovering",
    "IfcPlate", "IfcRailing",
    "IfcCurtainWall",
    "IfcBuildingElementProxy",
    # --- MEP ---
    "IfcPipeSegment", "IfcPipeFitting",
    "IfcDuctSegment", "IfcDuctFitting",
    "IfcCableCarrierSegment", "IfcCableCarrierFitting", "IfcCableSegment",
    "IfcSanitaryTerminal",
    "IfcAirTerminal",
    "IfcLightFixture",
    # --- MEP equipment & terminals (all counted, never measured/meshed) ---
    "IfcFireSuppressionTerminal",
    "IfcFlowTerminal",
    "IfcValve",
    "IfcPump",
    "IfcTank",
    "IfcBoiler",
    "IfcChiller",
    "IfcCoil",
    "IfcFan",
    "IfcAirTerminalBox",
    "IfcUnitaryEquipment",
    "IfcTransformer",
    "IfcElectricGenerator",
    "IfcElectricDistributionBoard",
    "IfcSwitchingDevice",
    "IfcOutlet",
    "IfcProtectiveDevice",
    "IfcElectricAppliance",
    # NOTE: IfcDistributionPort is deliberately NOT here — it is a logical
    # connection node, not a physical item. Counting ports would massively
    # inflate the takeoff.
]

# Which normalized column each IfcQuantity name feeds, and its measure family.
# family drives unit scaling: L=length, A=area, V=volume, M=mass.
QUANTITY_MAP = {
    "length": ("length_m", "L"),
    "grossvolume": ("volume_m3", "V"),
    "netvolume": ("volume_m3", "V"),
    "grossarea": ("area_m2", "A"),
    "netarea": ("area_m2", "A"),
    "grosssidearea": ("area_m2", "A"),
    "netsidearea": ("area_m2", "A"),
    "grossfootprintarea": ("area_m2", "A"),
    "netfootprintarea": ("area_m2", "A"),
    "grossweight": ("weight_kg", "M"),
    "netweight": ("weight_kg", "M"),
}


# ---------------------------------------------------------------------------
# FIX 2: unit normalization
# ---------------------------------------------------------------------------
def project_length_scale(model):
    """Metres per model length unit (e.g. 0.001 if the model is in mm)."""
    try:
        return uu.calculate_unit_scale(model)
    except Exception:
        return 1.0


def _si_named_unit_scale(unit, family):
    """Scale to base SI (m / m2 / m3 / kg) for a single IfcNamedUnit, or None
    if it can't be resolved cheaply (non-SI/imperial handled by caller)."""
    if unit is None:
        return None
    if unit.is_a("IfcSIUnit"):
        mult = uu.get_prefix_multiplier(unit.Prefix) if getattr(unit, "Prefix", None) else 1.0
        if family == "A":
            return mult * mult
        if family == "V":
            return mult * mult * mult
        if family == "M":
            # IFC SI mass base is GRAM; we want kg -> divide by 1000
            return mult / 1000.0
        return mult  # length
    if unit.is_a("IfcConversionBasedUnit"):
        try:
            factor = unit.ConversionFactor.ValueComponent.wrappedValue
            base = _si_named_unit_scale(unit.ConversionFactor.UnitComponent, family)
            return factor * (base if base is not None else 1.0)
        except Exception:
            return None
    return None


def make_unit_scaler(model):
    """Return scale(family) giving the default model-unit -> SI multiplier.

    Each measure family reads its OWN declared project unit — a model can (and
    Revit routinely does) declare length in mm while declaring area/volume in
    m2/m3. Deriving area/volume scale from the length scale is WRONG for those
    models, so we read AREAUNIT/VOLUMEUNIT/MASSUNIT directly and only fall back
    to length-derived scaling when a measure's unit isn't declared."""
    lscale = project_length_scale(model)

    def declared(ut_name, family, fallback):
        u = uu.get_project_unit(model, ut_name)
        s = _si_named_unit_scale(u, family) if u is not None else None
        return s if s is not None else fallback

    defaults = {
        "L": lscale,
        "A": declared("AREAUNIT", "A", lscale ** 2),
        "V": declared("VOLUMEUNIT", "V", lscale ** 3),
        # No MASSUNIT declared: assume kg, which is what BIM exporters write.
        # (A declared SI unit is still read as GRAM + prefix, above.) Assuming
        # grams here made every undeclared weight 1000x too small.
        "M": declared("MASSUNIT", "M", 1.0),
    }

    def scale(family, quantity=None):
        # per-quantity unit override wins if present
        q_unit = getattr(quantity, "Unit", None) if quantity is not None else None
        if q_unit is not None:
            s = _si_named_unit_scale(q_unit, family)
            if s is not None:
                return s
        return defaults[family]

    return scale, defaults


def get_quantities(element, scale):
    """Unit-normalized quantities from IfcElementQuantity sets by walking the
    real quantity objects (so per-quantity Unit overrides are honored)."""
    result = {"length_m": "", "area_m2": "", "volume_m3": "", "weight_kg": ""}
    for rel in getattr(element, "IsDefinedBy", []) or []:
        if not rel.is_a("IfcRelDefinesByProperties"):
            continue
        pdef = rel.RelatingPropertyDefinition
        if not (pdef and pdef.is_a("IfcElementQuantity")):
            continue
        for q in pdef.Quantities or []:
            mapping = QUANTITY_MAP.get(q.Name.lower().replace(" ", "")) if q.Name else None
            if not mapping:
                continue
            col, family = mapping
            raw = _raw_quantity_value(q, family)
            if raw is None or raw == 0:      # treat a literal 0 as "not reported"
                continue
            val = round(raw * scale(family, q), 4)
            if result[col] == "" or val > result[col]:
                result[col] = val
    return result


def _raw_quantity_value(q, family):
    attr = {"L": "LengthValue", "A": "AreaValue",
            "V": "VolumeValue", "M": "WeightValue"}[family]
    v = getattr(q, attr, None)
    return float(v) if isinstance(v, (int, float)) else None


# MEP segment classes get their length from the routing axis (cheap + exact for
# bends); no MEP class needs 3D meshing (segments -> axis, others -> count).
SEGMENT_CLASSES = {"IfcPipeSegment", "IfcDuctSegment",
                   "IfcCableCarrierSegment", "IfcCableSegment"}
MEP_NO_MESH = SEGMENT_CLASSES | {
    "IfcPipeFitting", "IfcDuctFitting", "IfcCableCarrierFitting",
    "IfcSanitaryTerminal", "IfcAirTerminal", "IfcLightFixture",
    "IfcFireSuppressionTerminal", "IfcFlowTerminal", "IfcValve", "IfcPump",
    "IfcTank", "IfcBoiler", "IfcChiller", "IfcCoil", "IfcFan",
    "IfcAirTerminalBox", "IfcUnitaryEquipment", "IfcTransformer",
    "IfcElectricGenerator", "IfcElectricDistributionBoard", "IfcSwitchingDevice",
    "IfcOutlet", "IfcProtectiveDevice", "IfcElectricAppliance"}


# ---------------------------------------------------------------------------
# Axis-length fast path for MEP segments (no meshing)
# ---------------------------------------------------------------------------
def _polyline_len(points):
    """Length of an ordered list of coordinate tuples."""
    total = 0.0
    for a, b in zip(points, points[1:]):
        n = min(len(a), len(b))
        total += math.dist(a[:n], b[:n])
    return total


def _curve_length(curve):
    """Length of an IFC curve in model units (common MEP cases)."""
    try:
        t = curve.is_a()
        if t == "IfcPolyline":
            return _polyline_len([p.Coordinates for p in curve.Points])
        if t == "IfcIndexedPolyCurve":
            coords = curve.Points.CoordList
            return _polyline_len([tuple(c) for c in coords])
        if t in ("IfcCompositeCurve", "IfcCompositeCurveSegment"):
            segs = getattr(curve, "Segments", None) or [curve]
            return sum(_curve_length(getattr(s, "ParentCurve", s)) for s in segs)
        if t == "IfcTrimmedCurve":
            base = curve.BasisCurve
            if base.is_a("IfcLine") or base.is_a("IfcPolyline"):
                pts = [x for x in curve.Trim1 + curve.Trim2
                       if x.is_a("IfcCartesianPoint")]
                if len(pts) >= 2:
                    return _polyline_len([p.Coordinates for p in pts[:2]])
            if base.is_a("IfcCircle"):
                r = base.Radius
                angs = [x.wrappedValue for x in curve.Trim1 + curve.Trim2
                        if x.is_a("IfcParameterValue")]
                if len(angs) >= 2:
                    return r * math.radians(abs(angs[1] - angs[0]))
    except Exception:
        pass
    return 0.0


def _item_length(item):
    """Length contributed by a representation item (swept solids / curves)."""
    try:
        t = item.is_a()
        if t == "IfcMappedItem":
            return sum(_item_length(i) for i in
                       item.MappingSource.MappedRepresentation.Items)
        if t in ("IfcSweptDiskSolid", "IfcSweptDiskSolidPolygonal",
                 "IfcSurfaceCurveSweptAreaSolid", "IfcFixedReferenceSweptAreaSolid"):
            return _curve_length(item.Directrix)
        if t == "IfcExtrudedAreaSolid":
            return float(item.Depth)
        if "Curve" in t or t == "IfcPolyline":
            return _curve_length(item)
    except Exception:
        pass
    return 0.0


def axis_length(element, lscale):
    """Routed length of a segment from its Axis representation, else its swept
    body directrix / extrusion depth. Returns metres, or None."""
    rep = getattr(element, "Representation", None)
    if rep is None:
        return None
    reps = rep.Representations or []
    for sr in reps:                       # prefer an explicit Axis curve
        if getattr(sr, "RepresentationIdentifier", None) == "Axis":
            L = sum(_item_length(it) for it in sr.Items)
            if L > 0:
                return L * lscale
    for sr in reps:                       # else derive from the body sweep
        if getattr(sr, "RepresentationIdentifier", None) in ("Body", None):
            L = sum(_item_length(it) for it in sr.Items)
            if L > 0:
                return L * lscale
    return None


# ---------------------------------------------------------------------------
# FIX 1: geometry fallback
# ---------------------------------------------------------------------------
def geometry_reference(element, settings):
    """Geometry-derived reference values in SI (metres), used to (a) fill missing
    quantities and (b) sanity-check quantity-set values whose units can't be
    trusted. ifcopenshell.geom returns geometry already in SI metres.

    Returns {volume_m3, area_m2, length_m}:
      volume_m3 — mesh volume (accurate for solids)
      length_m  — longest bounding-box dimension (member length)
      area_m2   — product of the two largest bbox dims (primary face area;
                  a good proxy for a wall/slab net side area, and far more
                  reliable than total mesh surface area which double-counts)
    """
    out = {}
    try:
        shape = ifc_geom.create_shape(settings, element)
        geom = shape.geometry
        verts = ush.get_vertices(geom)
        vol = ush.get_volume(geom)
        if vol and vol > 0:
            out["volume_m3"] = round(vol, 4)
        if len(verts):
            xs = [v[0] for v in verts]; ys = [v[1] for v in verts]; zs = [v[2] for v in verts]
            dims = sorted([max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)],
                          reverse=True)
            if dims[0] > 0:
                out["length_m"] = round(dims[0], 4)
            if dims[0] > 0 and dims[1] > 0:
                out["area_m2"] = round(dims[0] * dims[1], 4)
    except Exception:
        pass
    return out


# Candidate unit-scale corrections per measure family. Real exporters sometimes
# report a quantity in mm-based units while declaring m-based ones (or mix both
# within one file), so we try these multipliers and keep whichever best matches
# the geometry reference. 1 = value already correct; others = mm/cm slips.
_UNIT_CANDIDATES = {
    "L": [1.0, 1e-3, 1e-2],
    "A": [1.0, 1e-6, 1e-4],
    "V": [1.0, 1e-9, 1e-6],
}


def reconcile(qval, gval, family):
    """Return (value, source) reconciling a quantity-set value against geometry.

      source = 'qto'        value from the model, corroborated by geometry (HIGH)
             = 'qto_unitfix' model value, unit-magnitude auto-corrected (HIGH)
             = 'geometry'    model value missing/irreconcilable, geometry used (LOW)
             = ''            neither available
    """
    if qval in ("", None):
        if gval is not None:
            return gval, "geometry"
        return "", ""
    if gval is None or gval <= 0:
        return qval, "qto"                      # can't cross-check; trust model
    # pick the unit correction that lands closest to geometry
    best = min(_UNIT_CANDIDATES[family],
               key=lambda s: abs(math.log10((qval * s) / gval)) if qval > 0 else 9)
    corrected = round(qval * best, 4)
    ratio = corrected / gval
    if 0.5 <= ratio <= 2.0:                      # within 2x of geometry -> trust
        return corrected, ("qto" if best == 1.0 else "qto_unitfix")
    return gval, "geometry"                      # irreconcilable -> use geometry


def _storey_name(element):
    try:
        container = ue.get_container(element)
        while container is not None:
            if container.is_a("IfcBuildingStorey"):
                return container.Name or ""
            container = ue.get_container(container)
    except Exception:
        pass
    return ""


def get_material(element):
    mat = ue.get_material(element)
    if mat is None:
        return ""
    # single material with a usable name
    if mat.is_a("IfcMaterial") and mat.Name:
        return mat.Name
    # composite materials: pull the constituent/layer material names
    for attr in ("MaterialConstituents", "MaterialLayers", "Materials"):
        val = getattr(mat, attr, None)
        if val:
            try:
                names = [m.Material.Name for m in val
                         if getattr(m, "Material", None) and m.Material.Name]
                if names:
                    return " / ".join(dict.fromkeys(names))
            except Exception:
                pass
    # layer set usage -> underlying layer set
    layerset = getattr(mat, "ForLayerSet", None)
    if layerset is not None and getattr(layerset, "MaterialLayers", None):
        try:
            names = [l.Material.Name for l in layerset.MaterialLayers
                     if getattr(l, "Material", None) and l.Material.Name]
            if names:
                return " / ".join(dict.fromkeys(names))
        except Exception:
            pass
    name = getattr(mat, "Name", "") or ""
    # don't return the bare class name of an unresolved set as if it were a material
    return "" if name in ("MaterialConstituentSet", "MaterialLayerSet") else name


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    use_geometry = "--no-geometry" not in sys.argv
    if len(args) != 2:
        sys.exit("Usage: py scripts/extract_ifc.py <input.ifc> <output.csv> [--no-geometry]")

    ifc_path, out_path = Path(args[0]), Path(args[1])
    if not ifc_path.exists():
        sys.exit(f"IFC file not found: {ifc_path}")

    print(f"Opening {ifc_path.name} ...")
    model = ifcopenshell.open(str(ifc_path))
    scale, defaults = make_unit_scaler(model)
    print(f"IFC schema: {model.schema}  |  length unit scale -> m: {defaults['L']}")

    settings = None
    if use_geometry and _GEOM_OK:
        settings = ifc_geom.settings()
    elif use_geometry and not _GEOM_OK:
        print("  (geometry fallback unavailable in this ifcopenshell build)")

    rows, geom_used, count_only, unitfix = [], 0, 0, 0
    seen_ids = set()   # dedup: by_type() includes subtypes, so a class and its
                       # supertype (e.g. IfcFlowTerminal) can both match one
                       # element. Count every physical element exactly once.
    for cls in PRICEABLE_CLASSES:
        try:
            elements = model.by_type(cls)
        except Exception:
            continue
        for el in elements:
            gid = el.GlobalId
            if gid in seen_ids:
                continue
            seen_ids.add(gid)
            q = get_quantities(el, scale)
            cls = el.is_a()
            # MEP segments: reference length from the routing axis (exact for
            # bends, no meshing). Other MEP (fittings/terminals/lights): no
            # geometry at all — they are billed by count. Everything else meshes.
            if cls in SEGMENT_CLASSES:
                L = axis_length(el, defaults["L"])
                if L:
                    gref = {"length_m": round(L, 4)}
                elif settings is not None:      # rare: axis unreadable -> mesh
                    gref = geometry_reference(el, settings)
                else:
                    gref = {}
            elif cls in MEP_NO_MESH:
                gref = {}
            elif settings is not None:
                gref = geometry_reference(el, settings)
            else:
                gref = {}

            # Reconcile each geometric measure against the geometry reference.
            geom_fields, fixed_here = [], False
            for col, fam in (("length_m", "L"), ("area_m2", "A"), ("volume_m3", "V")):
                val, src = reconcile(q[col], gref.get(col), fam)
                q[col] = val
                if src == "geometry":
                    geom_fields.append(col)
                elif src == "qto_unitfix":
                    fixed_here = True
            if fixed_here:
                unitfix += 1

            has_any = any(q[k] != "" for k in ("length_m", "area_m2", "volume_m3", "weight_kg"))
            all_geom = has_any and all(
                (q[k] == "" or k in geom_fields)
                for k in ("length_m", "area_m2", "volume_m3"))
            if not has_any:
                source = "count_only"; count_only += 1
            elif geom_fields and all_geom:
                source = "geometry"; geom_used += 1
            elif geom_fields:
                source = "mixed"
            else:
                source = "model_qto"

            rows.append({
                "ifc_class": el.is_a(),
                "global_id": el.GlobalId,
                "name": (el.Name or "").strip(),
                "type": (ue.get_type(el).Name if ue.get_type(el) else "") or "",
                "material": get_material(el),
                "level": _storey_name(el),
                "count": 1,
                **q,
                "qty_source": source,
                "geom_fields": ";".join(geom_fields),
            })

    fieldnames = ["ifc_class", "global_id", "name", "type", "material", "level",
                  "count", "length_m", "area_m2", "volume_m3", "weight_kg",
                  "qty_source", "geom_fields"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    from collections import Counter
    by_class = Counter(r["ifc_class"] for r in rows)
    by_source = Counter(r["qty_source"] for r in rows)
    print(f"\nExtracted {len(rows)} elements -> {out_path}")
    for cls, n in sorted(by_class.items(), key=lambda x: -x[1]):
        print(f"  {cls:28} {n}")
    print("\nQuantity sources:  " + "  ".join(
        f"{s}={by_source.get(s, 0)}"
        for s in ("model_qto", "mixed", "geometry", "count_only")))
    if unitfix:
        print(f"{unitfix} element(s) had a quantity unit auto-corrected against "
              f"geometry (mm/m mismatch in the model).")
    if count_only:
        print(f"{count_only} element(s) have no geometric quantity -> LOW confidence "
              f"unless billed per each (a count is still exact), verify manually.")


if __name__ == "__main__":
    main()
