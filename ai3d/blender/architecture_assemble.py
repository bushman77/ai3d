"""Assemble an already validated static building plan in Blender."""
import json
import math
import random
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import export_glb, import_glb, reset_scene, script_args, triangle_count
from architecture_import import bounds


def weather_map():
    """Small tileable, deterministic material multiplier; no external source files."""
    size = 128
    rng = random.Random(42)
    image = bpy.data.images.new("ai3d_weathering", width=size, height=size, alpha=False)
    pixels = []
    for y in range(size):
        for x in range(size):
            broad = math.sin(2*math.pi*x/size)*math.cos(4*math.pi*y/size)
            value = max(.58, min(.98, .83 + .09*broad + rng.uniform(-.055,.055)))
            pixels.extend((value, value*.98, value*.95, 1))
    image.pixels.foreach_set(pixels)
    image.update()
    image.pack()
    return image


def main():
    planfile, output = map(Path, script_args())
    plan = json.loads(planfile.read_text())
    reset_scene()
    meshes = []
    materials = {}
    part_triangles = {}
    door_nodes = []
    weather = weather_map() if plan.get('weathered_native') else None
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
            textured = weather is not None and kind in ('box', 'cylinder') and not emission
            key = (color, emission, textured)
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
                if textured:
                    # Bake a small color variation into a glTF-compatible image.
                    # Use a tinted copy per finish rather than non-exportable shader math.
                    img = bpy.data.images.new(f"weather_{len(materials)}",
                                              width=128, height=128, alpha=False)
                    source = list(weather.pixels)
                    for i in range(0, len(source), 4):
                        for j in range(3):
                            source[i+j] *= color[j]
                    img.pixels.foreach_set(source)
                    img.update()
                    img.pack()
                    tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
                    tex.image = img
                    mat.node_tree.links.new(tex.outputs["Color"], shader.inputs["Base Color"])
                    shader.inputs["Roughness"].default_value = .78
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
        if "slide" in part:
            obj = objects[0]
            closed = obj.location.copy()
            slide = part["slide"]
            last = 1 + round(slide["seconds"] * 24)
            obj.keyframe_insert(data_path="location", frame=1)
            obj.location = closed + Vector(slide["travel"])
            obj.keyframe_insert(data_path="location", frame=last)
            obj.animation_data.action.name = part["id"] + "_open"
            door_nodes.append({"id": part["id"], "group": slide["group"],
                               "node": obj.name, "clip": obj.animation_data.action.name,
                               "closed_xyz": list(closed), "travel_xyz": slide["travel"],
                               "seconds": (last-1)/24})
            obj.location = closed
        part_triangles[part['id']] = sum(triangle_count(o) for o in objects)
        meshes.extend(objects)
    bpy.context.view_layer.update()
    bpy.context.scene.render.fps = 24
    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = max([1]+[1+round(d['seconds']*24) for d in door_nodes])
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()
    low, high = bounds(meshes)
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.ops.file.pack_all()
    export_glb(output / "building.glb", meshes, apply_modifiers=False, animations=bool(door_nodes))
    bpy.context.scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(output / "building.blend"))
    candidates = [{"id": p["id"], "shape": p["kind"], "size_xyz": p["size"],
                   "position_xyz": p["position"], "yaw_deg": p["yaw_deg"],
                   **({"door_group": p["slide"]["group"]} if "slide" in p else {})}
                  for p in plan["parts"] if p.get("collision")]
    (output / "interactions.json").write_text(json.dumps({
        "schema": "ai3d.interactions.v1",
        "coordinate_system": "Blender XYZ Z-up metres; glTF nodes use Y-up",
        "doors": door_nodes, "collision_candidates": candidates,
        "collision_status": "partial explicitly authored candidates; not authoritative"
    }, indent=2) + "\n")
    report = {"parts": len(plan["parts"]), "triangles": sum(triangle_count(o) for o in meshes),
              "part_triangles": part_triangles,
              "bounds_min_xyz": low, "bounds_max_xyz": high,
              "dimensions_xyz": [b-a for a,b in zip(low, high)],
              "warnings": ["Visual prototype only; collision, clearances and seams require review."]}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
