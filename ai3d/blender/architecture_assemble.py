"""Assemble an already validated static building plan in Blender."""
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import export_glb, import_glb, reset_scene, script_args, triangle_count
from architecture_import import bounds


def main():
    planfile, output = map(Path, script_args())
    plan = json.loads(planfile.read_text())
    reset_scene()
    meshes = []
    materials = {}
    for part in plan["parts"]:
        if part["kind"] == "module":
            imported = import_glb(Path(part["file"]))
            bpy.context.view_layer.update()
            objects = [o for o in imported if o.type == "MESH"]
            if not objects:
                raise RuntimeError(f"No mesh: {part['id']}")
            matrices = {o: o.matrix_world.copy() for o in objects}
            for obj in objects:
                obj.parent = None
                obj.matrix_world = matrices[obj]
            for obj in imported:
                if obj not in objects:
                    bpy.data.objects.remove(obj, do_unlink=True)
        else:
            bpy.ops.mesh.primitive_cube_add(size=1)
            obj = bpy.context.object
            # Define a bottom-centered box directly in local mesh coordinates.
            x, y, z = part["size"]
            for v in obj.data.vertices:
                v.co.x *= x
                v.co.y *= y
                v.co.z = (v.co.z + .5) * z
            color = tuple(part["color"])
            if color not in materials:
                mat = bpy.data.materials.new(f"native_{len(materials)}")
                mat.diffuse_color = color
                mat.use_nodes = True
                shader = mat.node_tree.nodes.get("Principled BSDF")
                shader.inputs["Base Color"].default_value = color
                shader.inputs["Metallic"].default_value = .35
                shader.inputs["Roughness"].default_value = .65
                materials[color] = mat
            obj.data.materials.append(materials[color])
            objects = [obj]
        bpy.context.view_layer.update()
        transform = (Matrix.Translation(Vector(part["position"])) @
                     Matrix.Rotation(math.radians(part["yaw_deg"]), 4, "Z"))
        collection = bpy.data.collections.new(part["id"])
        bpy.context.scene.collection.children.link(collection)
        for i, obj in enumerate(objects):
            obj.matrix_world = transform @ obj.matrix_world
            obj.name = f"{part['id']}_{i}"
            collection.objects.link(obj)
            for old in list(obj.users_collection):
                if old != collection:
                    old.objects.unlink(obj)
        meshes.extend(objects)
    bpy.context.view_layer.update()
    low, high = bounds(meshes)
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.ops.file.pack_all()
    export_glb(output / "building.glb", meshes, apply_modifiers=False)
    bpy.ops.wm.save_as_mainfile(filepath=str(output / "building.blend"))
    report = {"parts": len(plan["parts"]), "triangles": sum(triangle_count(o) for o in meshes),
              "bounds_min_xyz": low, "bounds_max_xyz": high,
              "dimensions_xyz": [b-a for a,b in zip(low, high)],
              "warnings": ["Visual prototype only; collision, clearances and seams require review."]}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
