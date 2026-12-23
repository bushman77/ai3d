"""Build the Studio transit starter in Blender 4.3. See docs/CHARACTER_CREATOR.md."""
import gzip
import hashlib
import math
import sys
from pathlib import Path
from zipfile import ZipFile

import bpy
from mathutils import Vector

ARCHIVE = "c075b3e9b94b8e5556a5f03f4653602d02ea306de08126e8f55ed6dee28a2dad"
source, output = sys.argv[sys.argv.index("--") + 1:]
if hashlib.sha256(Path(source).read_bytes()).hexdigest() != ARCHIVE:
    raise ValueError("Expected the official MPFB 2.0.18 archive")
assets = ZipFile(source)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = 24
scene.frame_end = 193


def target(name):
    data = gzip.decompress(assets.read(f"data/targets/{name}.target.gz"))
    for line in data.splitlines():
        if line and not line.startswith(b"#"):
            index, *offset = line.split()
            yield int(index), Vector(tuple(map(float, offset)))


def xyz(point):
    # Source coordinates in decimetres, Y up, +Z forward.
    x, y, z = point
    return Vector((x, -z, y)) * .1


def material(name, rgb, metal=0, glow=0):
    def linear(c):
        return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
    rgba = [linear(c / 255) for c in bytes.fromhex(rgb)] + [1]
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    inputs = mat.node_tree.nodes.get("Principled BSDF").inputs
    inputs["Base Color"].default_value = rgba
    inputs["Metallic"].default_value = metal
    inputs["Roughness"].default_value = .65 - .32 * metal
    if glow:
        inputs["Emission Color"].default_value = rgba
        inputs["Emission Strength"].default_value = glow
    return mat


skin = material("Skin", "b97552")
lips = material("Lips", "ad6148")
hair = material("Hair", "302526")
eye = material("Sclera", "e0d6cd")
iris = material("Iris", "584234")
black = material("Rubber", "101821")
cloth = material("Uniform", "226499")
navy = material("Underlayer", "202f42")
strap = material("Webbing", "334759")
shell = material("Shell", "d6dfdd", .34)
steel = material("Brushed alloy", "7b909e", .65)
amber = material("Safety", "f69228")
light = material("Indicator", "81ffff", .05, .9)


def group(name, pivot, parent=None):
    ob = bpy.data.objects.new(name, None)
    scene.collection.objects.link(ob)
    ob.parent = parent
    ob.location = xyz(pivot) - (parent.matrix_world.translation if parent else Vector())
    bpy.context.view_layer.update()
    return ob


base = group("Transit", (0, 0, 0))
torso = group("Breathing", (0, 1.3, 0), base)
head = group("Head", (0, 6.55, .45), torso)


def finish(obj, mat, parent, name, smooth=False):
    obj.name = name
    obj.data.materials.append(mat)
    obj.parent = parent
    obj.location -= parent.matrix_world.translation
    if smooth:
        for poly in obj.data.polygons:
            poly.use_smooth = True
    return obj


def mesh(name, points, faces, mat, parent):
    data = bpy.data.meshes.new(name)
    data.from_pydata([xyz(p) for p in points], [], faces)
    obj = bpy.data.objects.new(name, data)
    scene.collection.objects.link(obj)
    return finish(obj, mat, parent, name, True)


# Retain only the head and neck. No body helpers or hidden body inside the suit.
points, faces = [], []
for line in assets.read("data/3dobjs/base.obj").decode().splitlines():
    row = line.split()
    if not row:
        continue
    if row[0] == "v":
        points.append(Vector(tuple(map(float, row[1:]))))
    elif row[0] == "g":
        body = row[1] == "body"
    elif row[0] == "f" and body:
        faces.append([int(s.split("/")[0]) - 1 for s in row[1:]])
for origin in ("african", "asian", "caucasian"):
    for i, delta in target("macrodetails/" + origin + "-male-young"):
        points[i] += delta / 3
faces = [f for f in faces if min(points[i].y for i in f) > 6.17]
# Tuck the flared neck inside the suit even at the limits of the idle turn.
for point in points:
    if point.y < 6.75:
        radius = math.hypot(point.x, point.z - .09)
        limit = .74 + max(0, point.y - 6.57) * 1.2
        if radius > limit:
            point.x *= limit / radius
            point.z = .09 + (point.z - .09) * limit / radius
index = {i: n for n, i in enumerate(sorted({i for f in faces for i in f}))}
face = mesh("Face", [points[i] for i in index], [[index[i] for i in f] for f in faces], skin, head)
face.data.materials.append(lips)
for poly in face.data.polygons:
    x, z, y = poly.center * 10
    if -z > 1.45 and (x / .28) ** 2 + ((y - 7.315) / .093) ** 2 < 1:
        poly.material_index = 1
face.shape_key_add(name="Basis")
for name, paths in {
    "ChinWidth": ["chin/chin-width"],
    "ChinHeight": ["chin/chin-height"],
    "JawDrop": ["chin/chin-jaw-drop"],
    "Cheekbones": ["cheek/l-cheek-bones", "cheek/r-cheek-bones"],
    "NoseWidth": ["nose/nose-scale-horiz"],
    "NoseDepth": ["nose/nose-scale-depth"],
    "MouthWidth": ["mouth/mouth-scale-horiz"],
    "LipVolume": ["mouth/mouth-upperlip-volume", "mouth/mouth-lowerlip-volume"],
}.items():
    for direction in ["decr", "incr"]:
        key = face.shape_key_add(name=name + "_" + direction, from_mix=False)
        for path in paths:
            for i, delta in target(path + "-" + direction):
                if i in index:
                    key.data[index[i]].co += xyz(delta) * .8


def oval(pos, radii, mat, parent=head, name="Detail", steps=12):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=steps, ring_count=8, location=xyz(pos))
    obj = bpy.context.object
    obj.scale = tuple(abs(d) for d in xyz(radii))
    return finish(obj, mat, parent, name, True)


def box(pos, dims, mat, parent=torso, name="Panel", bevel=.035, angle=0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=xyz(pos))
    obj = bpy.context.object
    obj.scale = tuple(abs(d) for d in xyz(dims))
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel:
        mod = obj.modifiers.new("Edge", "BEVEL")
        mod.width = bevel * .1
        mod.segments = 1
        bpy.ops.object.modifier_apply(modifier=mod.name)
    obj.rotation_euler.y = math.radians(angle)
    return finish(obj, mat, parent, name)


def band(name, mat, rows, parent=torso, count=16):
    # Sections run from the bottom to the top, each (height, width, depth, x, z).
    verts, quads = [], []
    for y, w, d, x, z in rows:
        for i in range(count):
            t = math.tau * i / count
            verts.append((x + w * math.sin(t), y, z + d * math.cos(t)))
    for i in range(len(verts) - count):
        j = i + 1 if (i + 1) % count else i - count + 1
        quads.append((i, j, j + count, i + count))
    quads.extend([tuple(reversed(range(count))), tuple(range(len(verts) - count, len(verts)))])
    return mesh(name, verts, quads, mat, parent)


for side in (-1, 1):
    x = side * .294
    oval((x, 8.03, 1.264), (.158, .158, .158), eye, steps=20)
    oval((x, 8.03, 1.416), (.064, .064, .013), iris, steps=16)
    oval((x, 8.03, 1.429), (.031, .031, .006), black)
    oval((x - .019, 8.052, 1.435), (.011, .011, .005), light, steps=6)
    brow = oval((side * .31, 8.184, 1.467), (.217, .035, .033), hair)
    brow.rotation_euler.z = side * .32
    brow.rotation_euler.y = -side * .13
    brow = oval((side * .516, 8.185, 1.352), (.11, .026, .03), hair)
    brow.rotation_euler.z = side * .7
    brow.rotation_euler.y = side * .24
    oval((side * .705, 8.22, .513), (.089, .385, .48), hair)

band("Cap", cloth, [(8.385,.785,1.09,0,.505),(8.55,.804,1.105,0,.5),
                    (8.89,.73,.96,0,.46),(9.12,.47,.69,0,.47),(9.205,.2,.28,0,.47)], head, 24)
band("Cap trim", navy, [(8.34,.79,1.1,0,.5),(8.47,.81,1.113,0,.5)], head, 24)
oval((0,8.385,1.37),(.79,.063,.691), navy, head, "Bill", 24)
for side in (-1, 1):
    box((side*.081,8.672,1.552),(.212,.052,.05),shell,head,"Wings",.008,side*26)
    box((side*.139,8.61,1.56),(.116,.028,.045),amber,head,"Wings",.005,side*26)
    oval((side*.8,7.918,.541),(.195,.351,.298),black,head,"Comms")
    box((side*.96,7.937,.544),(.154,.506,.42),steel,head,"Comms",.075)
    box((side*1.05,7.936,.542),(.06,.31,.239),navy,head,"Comms")
    box((side*.86,8.32,.493),(.113,.533,.189),black,head,"Comms")
    box((side*.99,8.054,.761),(.081,.12,.049),light,head,"Comms")
for a, b in [((-.95,7.86,.71),(-.77,7.54,1.28)),((-.77,7.54,1.28),(-.38,7.4,1.7))]:
    p, q = xyz(a), xyz(b)
    bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=.003, depth=(q-p).length, location=(p+q)/2)
    obj = bpy.context.object
    obj.rotation_euler = (q-p).to_track_quat('Z','Y').to_euler()
    finish(obj, black, head, "Comms")
oval((-.36,7.4,1.705),(.119,.066,.069), black, head, "Comms")

# Duty suit, reflective shoulders, harness and radio. All dimensions in dm.
band("Jacket", cloth, [(.45,1.65,1.03,0,0),(1.46,1.6,1.06,0,0),(2.9,1.63,1.01,0,0),
                       (4.45,2.06,1.18,0,0),(5.58,2.21,1.04,0,0),(6.04,1.83,.88,0,0),
                       (6.39,.84,.69,0,.05)], count=24)
band("Seal", navy, [(6,.87,.82,0,.04),(6.56,.89,.83,0,.059)],count=24)
band("Collar", strap, [(6,.98,.914,0,.034),(6.4,.994,.946,0,.035)],count=24)
band("Piping", amber, [(6.372,1,.949,0,.035),(6.444,1,.949,0,.035)],count=24)
band("Duty belt", black, [(.83,1.76,1.137,0,0),(1.29,1.731,1.16,0,0)])
box((0,1.06,1.15),(.79,.405,.146),steel)
box((0,1.06,1.23),(.46,.246,.043),navy)
box((0,3.597,1.075),(.129,4.51,.254),navy)
box((0,5.55,1.21),(.089,.33,.069),steel)
box((0,4.49,-1.12),(2.49,2.16,.43),navy,bevel=.16)
box((0,4.66,-1.363),(1.77,1.081,.095),strap)
for side in (-1, 1):
    x = side * 1.32
    box((x,4.158,.817),(.39,3.76,.27),navy,angle=side*5)
    box((x,4.616,.97),(.235,2.613,.103),amber,angle=side*5)
    for y in (4.09,5.37):
        box((x+(y-4.15)*.089*side,y,1.026),(.419,.323,.105),steel,angle=side*5)
        box((x+(y-4.15)*.089*side,y,1.096),(.26,.142,.04),black,angle=side*5)
    box((side*.728,3.26,1.022),(1.06,1.123,.285),navy)
    box((side*.728,3.643,1.19),(1.04,.346,.115),strap)
    box((side*.728,3.638,1.258),(.475,.076,.025),shell)
    box((side*1.49,1.04,.634),(.588,.779,.565),strap)
    box((side*1.49,1.166,.94),(.509,.39,.06),navy)
    # Relaxed arms with slightly flexed elbows.
    def section(y, width, depth, offset, front=0):
        return (y,width,depth,side*offset,front)
    band("Sleeve",cloth, [section(1,.493,.52,2.83,.52),section(2.09,.591,.673,2.79,.22),
          section(2.79,.541,.548,2.72,0),section(3.05,.638,.62,2.694,-.105),
          section(3.24,.599,.6,2.665,-.114),section(4.75,.683,.776,2.35),
          section(5.48,.724,.796,2.15),section(5.952,.436,.54,2.074)])
    band("Shoulder",shell,[section(4.988,.774,.851,2.32),section(5.589,.783,.855,2.159),
        section(5.97,.599,.702,2),section(6.096,.32,.449,1.97)])
    band("Insignia",amber,[section(4.63,.712,.802,2.418),section(4.81,.711,.819,2.36)])
    band("Cuff",navy,[section(.685,.448,.472,2.845,.661),section(1.347,.558,.604,2.83,.48)])
    band("Light strip",shell,[section(1.04,.537,.609,2.83,.539),section(1.156,.558,.61,2.83,.511)])
    oval((side*2.836,.261,.753),(.383,.721,.486),black,torso,"Glove")
    oval((side*2.571,.285,1.16),(.19,.44,.178),strap,torso,"Glove")
    for i in range(4):
        oval((side*2.826,-.306+i*.022,.469+i*.212),(.294,.365,.128),black,torso,"Finger",8)
    # Trousers and work boots
    band("Trousers",navy,[section(-7,.48,.476,1.447),section(-5.236,.61,.757,1.338,-.11),
          section(-3.956,.701,.726,1.225,.091),section(-3.31,.618,.665,1.195,.14),
          section(-2.59,.708,.774,1.139,.123),section(-.687,.885,.909,.928),section(.7,.934,1.024,.807)],base)
    box((side*1.681,-1.288,.128),(.579,1.419,1.177),strap,base,"Cargo",.114)
    box((side*1.751,-.864,.128),(.586,.442,1.199),cloth,base,"Cargo")
    box((side*1.207,-3.364,.779),(1.034,1.289,.426),black,base,"Knee",.165)
    box((side*1.207,-3.315,1.006),(.798,.869,.223),strap,base,"Knee",.103)
    band("Boot",black,[section(-8.18,.621,.874,1.431,.136),section(-6.63,.592,.615,1.433),
          section(-5.768,.652,.794,1.396,-.07)],base)
    for y in (-6.524,-6.115):
        band("Boot strap",strap,[section(y,.662,.795,1.41,-.039),section(y+.161,.666,.814,1.41,-.039)],base)
    box((side*1.434,-7.867,.427),(1.329,.894,2.37),black,base,"Boot",.225)
    box((side*1.434,-8.256,.442),(1.374,.232,2.439),strap,base,"Sole",.078)
    box((side*1.434,-7.837,1.274),(1.309,.547,.788),navy,base,"Toe",.123)

box((-.671,4.664,1.145),(.984,.492,.141),navy)
box((-.65,4.681,1.23),(.696,.085,.059),light)
for i in range(3):
    box((.421+i*.184,4.779,1.172),(.094,.342,.075),shell,angle=22)

# Batch by parent, retaining just the replaceable parts as separate objects.
for parent, name in [(base,"Lower"), (torso,"Suit"), (head,"Comms"), (head,"Headwear")]:
    bpy.ops.object.select_all(action='DESELECT')
    parts = [o for o in parent.children if o.type == 'MESH' and o != face and
             (parent != head or (o.name.startswith("Comms") == (name == "Comms")))]
    for obj in parts:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    parts[0].name = name
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

# A seated or standing conversation idle only needs rigid chest and neck pivots.
for obj in [torso, head]:
    for frame in range(1, 194, 8):
        t = math.tau * (frame - 1) / 192
        obj.rotation_euler = ((.014*math.sin(2*t),0,.008*math.sin(t)) if obj == torso else
                              (.036*math.sin(t),.024*math.sin(t),.132*math.sin(t)**3))
        obj.keyframe_insert(data_path="rotation_euler", frame=frame)
scene.frame_set(1)
base.location.z = .8372
bpy.ops.export_scene.gltf(filepath=output, export_format="GLB", export_yup=True,
    export_morph_animation=False, export_morph_normal=False, export_try_sparse_sk=True, export_animation_mode="SCENE",
    export_anim_scene_split_object=False, export_frame_step=4, export_normals=True)
