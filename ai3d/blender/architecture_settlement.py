"""Build a flat settlement preview without altering the source building GLBs."""
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import export_glb, import_glb, reset_scene, script_args, triangle_count


def material(name, color, emission=0):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1)
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = .83
    shader.inputs["Emission Color"].default_value = (*color, 1)
    shader.inputs["Emission Strength"].default_value = emission
    return mat


def move_to(obj, collection):
    if collection not in obj.users_collection:
        collection.objects.link(obj)
    for old in list(obj.users_collection):
        if old != collection:
            old.objects.unlink(obj)


def collection(name):
    col = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    return col


def box(name, size, pos, mat, col, yaw=0):
    bpy.ops.mesh.primitive_cube_add(size=1)
    obj = bpy.context.object
    for v in obj.data.vertices:
        v.co.x *= size[0]
        v.co.y *= size[1]
        v.co.z *= size[2]
    obj.location = pos
    obj.rotation_euler.z = yaw
    obj.name = name
    obj.data.materials.append(mat)
    move_to(obj, col)
    return obj


def point_light(name, position, col):
    data = bpy.data.lights.new(name, "POINT")
    data.energy = 180
    data.color = (.85, .93, 1)
    data.shadow_soft_size = .22
    obj = bpy.data.objects.new(name, data)
    col.objects.link(obj)
    obj.location = position
    return obj


def infrastructure(item, mats, col, lights):
    ident, kind = item["id"], item["kind"]
    w, d, h = item["size"]
    x, y, z = item["position"]
    yaw = math.radians(item.get("yaw_deg", 0))
    c, s = math.cos(yaw), math.sin(yaw)
    out = []

    def world(px, py, pz):
        return (x+c*px-s*py, y+s*px+c*py, z+pz)

    def add(label, size, pos, finish, angle=0):
        out.append(box(f"{ident}_{label}", size, world(*pos),
                       mats[finish], col, yaw+angle))

    if kind == "light":
        add("base", [w*1.65,d*1.65,.16], [0,0,.08], "steel")
        add("pole", [w,d,max(.2,h-.16)], [0,0,(h+.16)/2], "steel")
        add("head", [w*3,d*2,.18], [0,0,h], "steel")
        add("emitter", [w*2.5,d*1.5,.035], [0,0,h-.108], "emission")
        point_light(ident+"_preview", world(0,0,h-.18), lights)
        return out
    # Descriptor position is the bottom center. Preview ground is excluded.
    finish = {"road":"asphalt","path":"concrete","landing_pad":"asphalt",
              "utility":"concrete"}[kind]
    add("surface",[w,d,h],[0,0,h/2],finish)
    marking_z = h+.006
    if kind == "road":
        long_y = d >= w
        length = max(w,d)
        count = int(length/5)
        for i in range(count):
            along = (i-(count-1)/2)*5
            pos = [0,along,marking_z] if long_y else [along,0,marking_z]
            size = [.12,2.3,.012] if long_y else [2.3,.12,.012]
            add(f"dash_{i}",size,pos,"yellow")
    elif kind == "landing_pad":
        line = min(.18,min(w,d)/20)
        for side in (-1,1):
            add(f"border_x_{side}",[line,d-.6,.012],
                [side*(w/2-.3),0,marking_z],"yellow")
            add(f"border_y_{side}",[w-.6,line,.012],
                [0,side*(d/2-.3),marking_z],"yellow")
        # Native H marking, made from three simple strips.
        scale = min(w,d)/8
        for side in (-1,1):
            add(f"h_{side}",[.16*scale,1.6*scale,.012],
                [side*.48*scale,0,marking_z],"white")
        add("h_cross",[1.12*scale,.16*scale,.012],[0,0,marking_z],"white")
        for i,(px,py) in enumerate([(-w/2+.6,-d/2+.6),(w/2-.6,-d/2+.6),
                                    (-w/2+.6,d/2-.6),(w/2-.6,d/2-.6)]):
            add(f"beacon_{i}",[.22,.22,.14],[px,py,h+.07],"emission")
    elif kind == "utility":
        for i in (-1,1):
            add(f"cabinet_{i}",[w*.27,d*.38,1.45],[i*w*.23,0,h+.725],"steel")
            add(f"cap_{i}",[w*.30,d*.41,.12],[i*w*.23,0,h+1.51],"steel")
            add(f"status_{i}",[w*.09,.04,.10],[i*w*.23,-d*.19-.025,h+1.15],"emission")
    return out


def main():
    layout_path, output = map(Path, script_args())
    layout = json.loads(layout_path.read_text())
    reset_scene()
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.render.fps = 24
    scene.frame_start = 1
    imported_meshes = []
    building_report = []
    for instance in layout["buildings"]:
        ident = instance["id"]
        col = collection("building_"+ident)
        root = bpy.data.objects.new("instance_"+ident,None)
        col.objects.link(root)
        root.empty_display_size = .5
        imported = import_glb(Path(instance["asset"]))
        if not any(o.type == "MESH" for o in imported):
            raise RuntimeError(f"No meshes in {ident}")
        bpy.context.view_layer.update()
        group = set(imported)
        # Attach only roots while the instance transform is identity.
        # Keep animation channels in building-local coordinates.
        for obj in imported:
            if obj.parent not in group:
                local = obj.matrix_world.copy()
                obj.parent = root
                obj.matrix_parent_inverse = Matrix.Identity(4)
                obj.matrix_world = local
            move_to(obj,col)
        root.location = instance["position"]
        root.rotation_euler.z = math.radians(instance["yaw_deg"])
        meshes = [o for o in imported if o.type == "MESH"]
        imported_meshes.extend(meshes)
        building_report.append({"id":ident,"meshes":len(meshes),
                                "triangles":sum(triangle_count(o) for o in meshes)})
    col = collection("infrastructure")
    lights = collection("preview_lights")
    mats = {
        "asphalt":material("asphalt",(.085,.10,.12)),
        "concrete":material("concrete",(.30,.32,.34)),
        "yellow":material("road_yellow",(.85,.59,.08)),
        "white":material("pad_white",(.85,.87,.88)),
        "steel":material("utility_steel",(.17,.21,.25)),
        "emission":material("fixture_emission",(.65,.85,1),2.0),
    }
    infrastructure_meshes = []
    for item in layout["infrastructure"]:
        infrastructure_meshes.extend(infrastructure(item,mats,col,lights))
    bpy.context.view_layer.update()
    if infrastructure_meshes:
        export_glb(output/"infrastructure.glb",infrastructure_meshes,apply_modifiers=False)
    # Neutral flat review ground, camera and sun are never exported.
    preview = collection("preview_only")
    coords = [(b["bounds_xy"][0],b["bounds_xy"][1]) for b in layout["buildings"]]
    coords += [(b["bounds_xy"][2],b["bounds_xy"][3]) for b in layout["buildings"]]
    for item in layout["infrastructure"]:
        x,y,_ = item["position"]
        radius = math.hypot(*item["size"][:2])/2
        coords.extend([(x-radius,y-radius),(x+radius,y+radius)])
    if not coords:
        coords = [(-5,-5),(5,5)]
    lo_x,lo_y = map(min,zip(*coords))
    hi_x,hi_y = map(max,zip(*coords))
    cx,cy = (lo_x+hi_x)/2,(lo_y+hi_y)/2
    extent = max(hi_x-lo_x,hi_y-lo_y,10)
    box("review_ground",[extent+16,extent+16,.12],[cx,cy,-.13],
        material("review_ground",(.22,.25,.20)),preview)
    sun_data = bpy.data.lights.new("Review sun","SUN")
    sun_data.energy = 2.5
    sun_data.angle = math.radians(12)
    sun = bpy.data.objects.new("Review sun",sun_data)
    preview.objects.link(sun)
    sun.rotation_euler = (math.radians(28),math.radians(-25),math.radians(-30))
    camera_data = bpy.data.cameras.new("Settlement overview")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = extent*1.4
    camera_data.clip_end = max(1000,extent*5)
    camera = bpy.data.objects.new("Settlement overview",camera_data)
    preview.objects.link(camera)
    camera.location = (cx+extent*.65,cy-extent*.88,extent*.95)
    camera.rotation_euler = (Vector((cx,cy,0))-camera.location).to_track_quat("-Z","Y").to_euler()
    scene.camera = camera
    scene.render.resolution_x = 1600
    scene.render.resolution_y = 1200
    scene.render.resolution_percentage = 100
    if scene.world is None:
        scene.world = bpy.data.worlds.new("Review sky")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes.get("Background").inputs[0].default_value = (.20,.24,.30,1)
    scene.world.node_tree.nodes.get("Background").inputs[1].default_value = .6
    scene.frame_end = max(59,scene.frame_end)
    scene.frame_set(1)
    # Frame the preview without requiring a manual camera navigation.
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                space = area.spaces.active
                space.clip_end = max(1000,extent*5)
                space.region_3d.view_location = (cx,cy,0)
                space.region_3d.view_distance = extent*1.3
                space.region_3d.view_rotation = camera.rotation_euler.to_quaternion()
                space.region_3d.view_perspective = "ORTHO"
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(output/"settlement.blend"))
    report = {
        "building_instances":len(building_report),
        "buildings":building_report,
        "building_triangles":sum(b["triangles"] for b in building_report),
        "infrastructure_items":len(layout["infrastructure"]),
        "infrastructure_triangles":sum(triangle_count(o) for o in infrastructure_meshes),
        "preview_lights":len(lights.objects),
        "warnings":["Flat review scene; terrain and authoritative physics not generated.",
                    "Original building assets are unchanged. Preview animation playback is not game interaction."]
    }
    (output/"scene_report.json").write_text(json.dumps(report,indent=2)+"\n")


if __name__ == "__main__":
    main()
