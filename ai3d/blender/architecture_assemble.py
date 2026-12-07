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
    part_triangles = {}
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
            kind = part["kind"]
            if kind == "box":
                bpy.ops.mesh.primitive_cube_add(size=1)
                obj = bpy.context.object
                x, y, z = part["size"]
                for v in obj.data.vertices:
                    v.co.x *= x
                    v.co.y *= y
                    v.co.z = (v.co.z + .5) * z
            elif kind == "cylinder":
                bpy.ops.mesh.primitive_cylinder_add(
                    vertices=16, radius=part["radius"], depth=part["height"])
                obj = bpy.context.object
                for v in obj.data.vertices:
                    v.co.z += part["height"] / 2
            elif kind == "wedge":
                x, y, z = part["size"]
                mesh = bpy.data.meshes.new(part["id"])
                mesh.from_pydata([(-x/2,-y/2,0),(x/2,-y/2,0),
                                  (x/2,y/2,0),(-x/2,y/2,0),
                                  (-x/2,y/2,z),(x/2,y/2,z)], [],
                                 [(3,2,1,0),(0,1,5,4),(2,3,4,5),
                                  (0,4,3),(1,2,5)])
                mesh.update()
                obj = bpy.data.objects.new(part["id"], mesh)
                bpy.context.collection.objects.link(obj)
            else:
                bpy.ops.object.text_add()
                obj = bpy.context.object
                obj.data.body = part["text"]
                obj.data.align_x = "CENTER"
                bpy.ops.object.convert(target="MESH")
                obj = bpy.context.object
                coords = [v.co.copy() for v in obj.data.vertices]
                lo_x, hi_x = min(v.x for v in coords), max(v.x for v in coords)
                lo_y, hi_y = min(v.y for v in coords), max(v.y for v in coords)
                scale = min(part["size"][0] / max(hi_x-lo_x, 1e-6),
                            part["size"][1] / max(hi_y-lo_y, 1e-6))
                for v in obj.data.vertices:
                    v.co = ((v.co.x-(lo_x+hi_x)/2)*scale, 0,
                            (v.co.y-lo_y)*scale)
                obj.data.update()
            color = tuple(part["color"])
            emission = part.get("emission", 0)
            key = (color, emission)
            if key not in materials:
                mat = bpy.data.materials.new(f"native_{len(materials)}")
                mat.diffuse_color = color
                mat.use_nodes = True
                shader = mat.node_tree.nodes.get("Principled BSDF")
                shader.inputs["Base Color"].default_value = color
                shader.inputs["Metallic"].default_value = .0 if emission else .35
                shader.inputs["Roughness"].default_value = .65
                shader.inputs["Emission Color"].default_value = color
                shader.inputs["Emission Strength"].default_value = emission
                materials[key] = mat
            obj.data.materials.append(materials[key])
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
        part_triangles[part['id']] = sum(triangle_count(o) for o in objects)
        meshes.extend(objects)
    bpy.context.view_layer.update()
    low, high = bounds(meshes)
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.ops.file.pack_all()
    export_glb(output / "building.glb", meshes, apply_modifiers=False)
    bpy.ops.wm.save_as_mainfile(filepath=str(output / "building.blend"))
    report = {"parts": len(plan["parts"]), "triangles": sum(triangle_count(o) for o in meshes),
              "part_triangles": part_triangles,
              "bounds_min_xyz": low, "bounds_max_xyz": high,
              "dimensions_xyz": [b-a for a,b in zip(low, high)],
              "warnings": ["Visual prototype only; collision, clearances and seams require review."]}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
