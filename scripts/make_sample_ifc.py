"""Generate a tiny sample IFC with a few elements + quantities, so the pipeline
can be tested end-to-end without a real client model. Dev/testing only."""
import sys
import ifcopenshell
import ifcopenshell.api.root
import ifcopenshell.api.unit
import ifcopenshell.api.context
import ifcopenshell.api.project
import ifcopenshell.api.spatial
import ifcopenshell.api.aggregate
import ifcopenshell.api.pset

f = ifcopenshell.api.project.create_file(version="IFC4")
proj = ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name="Sample")
# Declare metres explicitly: the quantities below are written in metres, and
# assign_unit() on its own defaults the length unit to millimetres, which made
# every length come out 1000x too small after unit normalization.
ifcopenshell.api.unit.assign_unit(f, length={"is_metric": True, "raw": "METERS"})
site = ifcopenshell.api.root.create_entity(f, ifc_class="IfcSite", name="Site")
bldg = ifcopenshell.api.root.create_entity(f, ifc_class="IfcBuilding", name="Bldg")
storey = ifcopenshell.api.root.create_entity(f, ifc_class="IfcBuildingStorey", name="Level 1")
ifcopenshell.api.aggregate.assign_object(f, products=[site], relating_object=proj)
ifcopenshell.api.aggregate.assign_object(f, products=[bldg], relating_object=site)
ifcopenshell.api.aggregate.assign_object(f, products=[storey], relating_object=bldg)

def add(cls, name, qset, quantities):
    el = ifcopenshell.api.root.create_entity(f, ifc_class=cls, name=name)
    ifcopenshell.api.spatial.assign_container(f, products=[el], relating_structure=storey)
    ps = ifcopenshell.api.pset.add_qto(f, product=el, name=qset)
    ifcopenshell.api.pset.edit_qto(f, qto=ps, properties=quantities)
    return el

# a couple of concrete columns, a slab, a steel beam, and two doors
for i in range(4):
    add("IfcColumn", f"C{i+1} Concrete Column", "Qto_ColumnBaseQuantities",
        {"Length": 3.0, "GrossVolume": 0.36})
add("IfcSlab", "Ground Slab", "Qto_SlabBaseQuantities",
    {"GrossArea": 120.0, "GrossVolume": 24.0})
for i in range(6):
    add("IfcBeam", f"B{i+1} Steel Beam", "Qto_BeamBaseQuantities",
        {"Length": 6.0, "GrossWeight": 276.0})
for i in range(3):
    add("IfcDoor", f"D{i+1} Door", "Qto_DoorBaseQuantities", {})  # no qty -> count_only

out = sys.argv[1] if len(sys.argv) > 1 else "inputs/sample.ifc"
f.write(out)
print("wrote", out)
