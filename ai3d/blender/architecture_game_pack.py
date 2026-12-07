"""Consolidate static building meshes; export a conservative exterior distance LOD."""
import json
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import select_only, export_glb


# Prefixes of authored interior props / minor exterior details.
# Keep all structural modules, native wall fillers, roof, door leaves and signage.
OMIT_FAR = (
    "reception_", "service_bench_", "inspection_desk_", "records_rack_",
    "control_bench_", "spares_", "bunk_", "lab_bench_", "lab_storage_",
    "rack_a_", "rack_b_", "cargo_workbench_", "cargo_crate_",
    "vent_a_", "vent_b_", "hvac_", "stack_", "exhaust_", "antenna_",
    "transformer_", "power_cabinet_", "power_", "hazard_", "bollard_",
    "entry_bollard_", "cargo_light_", "reinforce_",
)


def load_source(path):
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()
    return [o for o in bpy.context.scene.objects if o.type == "MESH"]


def merge_static(objects):
    """Join into one mesh, retaining material slots, UVs and authored transforms."""
    if not objects:
        return []
    for obj in objects:
        if obj.parent or obj.animation_data:
            raise RuntimeError(f"Unexpected hierarchy or animation on static mesh {obj.name}")
        if len(obj.data.uv_layers) > 1:
            raise RuntimeError(f"Multi-UV static mesh needs explicit merge policy: {obj.name}")
        if obj.data.uv_layers:
            obj.data.uv_layers[0].name = "UVMap"
    mesh = bpy.data.meshes.new("static_batch")
    anchor = bpy.data.objects.new("static_batch", mesh)
    bpy.context.scene.collection.objects.link(anchor)
    select_only([anchor] + objects, active=anchor)
    bpy.ops.object.join()
    # Blender joins by material data block. No guessed material equivalence.
    bpy.ops.object.material_slot_remove_unused()
    bpy.context.view_layer.update()
    return [anchor]


def main():
    blend, planfile, output = map(Path, sys.argv[sys.argv.index("--")+1:])
    parts = json.loads(planfile.read_text())["parts"]
    door_names = {p["id"]+"_0" for p in parts if "slide" in p}
    meshes = load_source(blend)
    doors = [o for o in meshes if o.name in door_names]
    if {o.name for o in doors} != door_names:
        raise RuntimeError("Source building is missing animated door nodes")
    near = merge_static([o for o in meshes if o.name not in door_names]) + doors
    export_glb(output/"near.glb", near, animations=bool(doors), apply_modifiers=False)

    meshes = load_source(blend)
    kept = []
    for obj in meshes:
        if obj.name not in door_names and obj.name.startswith(OMIT_FAR):
            bpy.data.objects.remove(obj, do_unlink=True)
            continue
        if obj.animation_data:
            matrix = obj.matrix_world.copy()
            obj.animation_data_clear()
            obj.matrix_world = matrix
        kept.append(obj)
    far = merge_static(kept)
    export_glb(output/"far.glb",far,apply_modifiers=False)


if __name__ == "__main__":
    main()
