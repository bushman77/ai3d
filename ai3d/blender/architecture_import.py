"""Import an existing static glTF kit without remeshing or repainting."""
import argparse
from collections import defaultdict
import fnmatch
import json
from pathlib import Path
import re
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import export_glb, import_glb, reset_scene, script_args, triangle_count


def bounds(objects):
    points = [obj.matrix_world @ Vector(corner)
              for obj in objects for corner in obj.bound_box]
    return ([min(p[i] for p in points) for i in range(3)],
            [max(p[i] for p in points) for i in range(3)])


def slug(name):
    return re.sub(r"[^a-z0-9_-]+", "_", name.lower()).strip("_-") or "module"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--group-parent", action="store_true")
    parser.add_argument("--include", action="append", default=[])
    args = parser.parse_args(script_args())
    reset_scene()
    imported = import_glb(args.source)
    bpy.context.view_layer.update()
    groups = defaultdict(list)
    for obj in imported:
        if obj.type != "MESH":
            continue
        parent = obj.parent
        key = parent if args.group_parent and parent and parent.type == "EMPTY" else obj
        groups[key.name].append(obj)
    groups = {name: objs for name, objs in groups.items()
              if not args.include or any(fnmatch.fnmatchcase(name, pat) for pat in args.include)}
    if not groups:
        raise RuntimeError("No matching static mesh groups")
    selected = {obj for objs in groups.values() for obj in objs}
    # Snapshot every world transform before changing any parent.
    transforms = {obj: obj.matrix_world.copy() for obj in selected}
    for obj in selected:
        obj.parent = None
        obj.matrix_world = transforms[obj]
    for obj in list(bpy.context.scene.objects):
        if obj not in selected:
            bpy.data.objects.remove(obj, do_unlink=True)
    bpy.context.view_layer.update()
    # Reject unavailable external textures instead of silently publishing pink assets.
    for image in bpy.data.images:
        if image.source == "FILE" and image.users and not image.packed_file:
            path = Path(bpy.path.abspath(image.filepath))
            if not path.is_file():
                raise RuntimeError(f"Missing texture: {image.name}: {path}")
    bpy.ops.file.pack_all()

    modules = []
    gallery = []
    ids = set()
    for name, objects in sorted(groups.items()):
        objects.sort(key=lambda obj: obj.name)
        module_id = slug(name)
        stem = module_id
        suffix = 2
        while module_id in ids:
            module_id = f"{stem}_{suffix}"
            suffix += 1
        ids.add(module_id)
        low, high = bounds(objects)
        anchor = Vector(((low[0] + high[0]) / 2,
                         (low[1] + high[1]) / 2, low[2]))
        for obj in objects:
            obj.matrix_world = Matrix.Translation(-anchor) @ obj.matrix_world
        bpy.context.view_layer.update()
        local_min, local_max = bounds(objects)
        dimensions = [local_max[i] - local_min[i] for i in range(3)]
        relative = Path("modules") / f"{module_id}.glb"
        export_glb(args.output / relative, objects, apply_modifiers=False)
        modules.append({
            "id": module_id, "source_group": name, "file": relative.as_posix(),
            "source_meshes": [obj.name for obj in objects],
            "triangles": sum(triangle_count(obj) for obj in objects),
            "materials": sorted({slot.material.name for obj in objects
                                 for slot in obj.material_slots if slot.material}),
            "dimensions_xyz": dimensions, "bounds_min_xyz": local_min,
            "bounds_max_xyz": local_max,
            "source_anchor_xyz": list(anchor),
        })
        gallery.append((module_id, objects, dimensions))
    # Gallery is intentionally separate from the exported module transforms.
    # Place groups in rows, preserving spacing and multi-mesh relationships.
    cursor_x = cursor_y = row_depth = 0.0
    for i, (module_id, objects, dimensions) in enumerate(gallery):
        width, depth, _ = dimensions
        if i and i % 4 == 0:
            cursor_y += row_depth + 2.0
            cursor_x = row_depth = 0.0
        offset = Vector((cursor_x + width / 2, cursor_y + depth / 2, 0))
        collection = bpy.data.collections.new(module_id)
        bpy.context.scene.collection.children.link(collection)
        for obj in objects:
            obj.matrix_world = Matrix.Translation(offset) @ obj.matrix_world
            for existing in list(obj.users_collection):
                existing.objects.unlink(obj)
            collection.objects.link(obj)
        cursor_x += width + 2.0
        row_depth = max(row_depth, depth)
    bpy.context.view_layer.update()
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = 1.0
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output / "catalogue.blend"))
    manifest = {
        "schema": "ai3d.architecture.v1",
        "source": args.source.name,
        "units": "meters (glTF convention; source scale not independently verified)",
        "coordinate_system": "Blender XYZ, Z up; exported GLBs use glTF Y up",
        "module_origin": "center of horizontal bounds, bottom of vertical bounds",
        "source_orientation": "preserved in world coordinates; no inferred attachment points",
        "group_parent": args.group_parent,
        "includes": args.include,
        "modules": modules,
    }
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Extracted {len(modules)} modules")


if __name__ == "__main__":
    main()
