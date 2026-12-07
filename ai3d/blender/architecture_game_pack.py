"""Consolidate static building meshes; export a conservative exterior distance LOD."""
import json
from collections import defaultdict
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
    """Batch compatible meshes without renaming or dropping any UV layers.

    Keep multi-UV meshes independent: their material texture-coordinate
    bindings and layer order are part of the purchased asset's appearance.
    Single-UV meshes batch only when their UV names/selection agree.
    """
    batches = defaultdict(list)
    retained = []
    for obj in sorted(objects, key=lambda o: o.name):
        if obj.parent or obj.animation_data:
            raise RuntimeError(f"Unexpected hierarchy or animation on static mesh {obj.name}")
        layers = obj.data.uv_layers
        if len(layers) > 1:
            print(f"Preserving multi-UV mesh: {obj.name} ({len(layers)} layers)")
            retained.append(obj)
            continue
        key = (tuple((layer.name, layer.active_render) for layer in layers),
               layers.active_index if layers else -1)
        batches[key].append(obj)

    for index, group in enumerate(batches.values()):
        if len(group) == 1:
            retained.extend(group)
            continue
        # An existing active mesh preserves its UV layer names and order.
        # Make the active mesh single-user before modifying it.
        anchor = group[0]
        if anchor.data.users > 1:
            anchor.data = anchor.data.copy()
        select_only(group, active=anchor)
        bpy.ops.object.join()
        anchor.name = f"static_batch_{index:03d}"
        bpy.ops.object.material_slot_remove_unused()
        retained.append(anchor)
    bpy.context.view_layer.update()
    return retained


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
