"""Build the Studio transit starter in Blender 4.3. See docs/CHARACTER_CREATOR.md."""
import gzip
import hashlib
import math
import sys
from pathlib import Path
from zipfile import ZipFile

import numpy as np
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
shell = material("Shell", "b2b7ac", .14)
steel = material("Brushed alloy", "7b909e", .65)
amber = material("Safety", "dc8b39")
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
body_faces = faces
faces = [f for f in faces if min(points[i].y for i in f) > 6.17]
# Tuck the flared neck inside the suit even at the limits of the idle turn.
for point in points:
    if 6.16 < point.y < 6.75:
        radius = math.hypot(point.x, point.z - .09)
        limit = .611 + max(0, point.y - 6.53) * .37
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
# Bake a subtle, tintable complexion into the starter. Coordinates follow the
# original mesh through facial edits, including movement around the eyelids.
def texture(mat, pixels, name):
    h, w, _ = pixels.shape
    image = bpy.data.images.new(name, width=w, height=h, alpha=False)
    pixels = np.clip(pixels, .01, 1)
    image.pixels.foreach_set(np.dstack((pixels, np.ones((h,w)))).astype(np.float32).ravel())
    image.pack()
    nodes = mat.node_tree.nodes
    sample = nodes.new("ShaderNodeTexImage")
    sample.image = image
    mat.node_tree.links.new(sample.outputs["Color"], nodes.get("Principled BSDF").inputs["Base Color"])


def complexion():
    rng = np.random.default_rng(727)
    y,x = np.mgrid[6.05:9.25:512j,-1:1:512j]
    def spot(cx, cy, w, h):
        return np.exp(-((np.abs(x)-cx)/w)**2-((y-cy)/h)**2)
    sockets = spot(.303,8.04,.24,.124)
    under = spot(.31,7.929,.186,.062)
    cheek = spot(.45,7.744,.209,.164) + spot(.04,7.665,.175,.118)
    beard = np.clip((7.56+.367*np.abs(x)-y)*7,0,1)*np.clip((y-6.835)*8,0,1)
    beard *= 1-.91*spot(0,7.333,.295,.125)
    pores = rng.normal(0,.026,x.shape)
    freckles = (rng.random(x.shape)>.973)*cheek*.24
    grain = .967+pores*.65-freckles*.67-.154*sockets-.067*under
    grain -= (.124+.058*rng.normal(size=x.shape))*beard
    grain -= .138*spot(.06,7.548,.107,.049)+.29*spot(0,7.31,.255,.026)
    grain -= .086*spot(.126,7.236,.24,.048)+.162*spot(0,6.94,.35,.099)
    grain -= .113*spot(.327,8.32,.538,.105)
    grain += .011*np.sin(x*28+y*16)*np.cos(y*34-x*19)
    pixels = np.stack((grain+.021*cheek-.038*beard,grain-.064*cheek,grain-.055*cheek+.028*beard),axis=2)
    texture(skin,pixels,"Complexion")
    uv=face.data.uv_layers.new(name="SkinUV")
    for loop in face.data.loops:
        x, z, y = face.data.vertices[loop.vertex_index].co*10
        # Fade the projection onto a plain strip beyond the ears.
        u = .5+x/2 if -z>.58 else (.997 if x>0 else .003)
        uv.data[loop.index].uv = (u, (y-6.05)/3.2 if -z>.58 else .04)


complexion()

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


# Paired eyelid targets. Keep the globes centred behind the opening.
for name, controls in {
    "EyeWidth": [("scale", "decr", "incr", .76)],
    "EyeOpen": [("height2", "decr", "incr", .8)],
    "EyeTilt": [("corner1", "down", "up", 1), ("corner2", "up", "down", .48)],
    "EyeSpacing": [("trans", "in", "out", .75)],
    "EyeCrease": [("eyefold", "down", "up", .87)],
}.items():
    for direction in ["decr", "incr"]:
        key = face.shape_key_add(name=name + "_" + direction, from_mix=False)
        for region, low, high, amount in controls:
            for side in ["l", "r"]:
                suffix = low if direction == "decr" else high
                for i, delta in target(f"eyes/{side}-eye-{region}-{suffix}"):
                    if i in index:
                        key.data[index[i]].co += xyz(delta) * amount


def oval(pos, radii, mat, parent=head, name="Detail", steps=12):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=steps, ring_count=8 if mat == eye else 6, location=xyz(pos))
    obj = bpy.context.object
    obj.scale = tuple(abs(d) for d in xyz(radii))
    return finish(obj, mat, parent, name, True)


def box(pos, dims, mat, parent=torso, name="Panel", bevel=.035, angle=0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=xyz(pos))
    obj = bpy.context.object
    obj.scale = tuple(abs(d) for d in xyz(dims))
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel and max(dims) > .46:
        mod = obj.modifiers.new("Edge", "BEVEL")
        mod.width = bevel * .1
        mod.segments = 1
        bpy.ops.object.modifier_apply(modifier=mod.name)
    obj.rotation_euler.y = math.radians(angle)
    return finish(obj, mat, parent, name)


def band(name, mat, rows, parent=torso, count=12):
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


# Separate paired pivots let the editor adjust eye spacing and brow expression.
pupil = material("Pupil", "100e0d")
rim = material("Limbus", "221e1d")
glint = material("Glint", "fffbf3", glow=.5)
for side, label in [(-1, "R"), (1, "L")]:
    x = side * .294
    pivot = group("Eye" + label, (x, 8.03, 1.264), head)
    oval((x, 8.03, 1.264), (.16, .16, .16), eye, pivot, steps=24)
    # Concentric, slightly curved iris with a dark limbal ring.
    rings = [(.001, .166), (.028, .164), (.059, .154), (.065, .151)]
    pts = [(x+r*math.cos(i*math.tau/32),8.03+r*math.sin(i*math.tau/32),1.264+z)
           for r,z in rings for i in range(32)]
    disc = mesh("Iris" + label, pts, [(i+32*k,i+32*(k+1),(i+1)%32+32*(k+1),(i+1)%32+32*k)
               for k in range(3) for i in range(32)] + [tuple(range(32))], iris, pivot)
    disc.data.materials.append(pupil)
    disc.data.materials.append(rim)
    for poly in disc.data.polygons:
        poly.material_index = (1,0,2,1)[poly.index//32]
    oval((x-.019,8.049,1.432),(.008,.008,.005),glint,pivot,steps=8)
    brow = group("Brow" + label, (side*.33,8.189,1.45), head)
    line = [(.096,8.16,1.493,.009),(.153,8.17,1.496,.031),(.285,8.19,1.484,.036),
            (.433,8.202,1.467,.03),(.536,8.17,1.395,.018),(.619,8.128,1.3,.002)]
    pts = [(side*u, y+math.cos(i*math.tau/8)*r, z+math.sin(i*math.tau/8)*r)
           for u,y,z,r in line for i in range(8)]
    mesh("BrowHair" + label,pts, [tuple([j+i,j+(i+1)%8,j+8+(i+1)%8,j+8+i][::side])
           for j in range(0,len(pts)-8,8) for i in range(8)],hair,brow)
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
band("Jacket", cloth, [(.63,1.709,1.09,0,0),(1.46,1.6,1.06,0,0),(1.69,1.682,1.098,0,0),(1.86,1.59,1.07,0,0),(2.1,1.655,1.099,0,0),(2.9,1.678,1.078,0,0),
                       (4.45,2.06,1.18,0,0),(5.58,2.067,1.04,0,0),(6.04,1.83,.88,0,0),
                       (6.39,.84,.69,0,.05)], count=18)
band("Seal", navy, [(6,.87,.82,0,.04),(6.56,.89,.83,0,.059)],count=18)
band("Collar", strap, [(6,.98,.914,0,.034),(6.4,.994,.946,0,.035)],count=18)
band("Piping", amber, [(6.372,1,.949,0,.035),(6.444,1,.949,0,.035)],count=18)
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
    # Mark each arm so the entire sleeve, cuff and hand move together.
    def section(y, width, depth, offset, front=0):
        return (y,width,depth,side*offset,front)
    band("Sleeve",cloth, [section(.78,.395,.392,2.69,.53),section(1.12,.449,.502,2.71,.45),
          section(1.26,.49,.54,2.70,.406),section(1.39,.451,.508,2.69,.38),
          section(2.12,.543,.619,2.64,.14),section(2.64,.492,.54,2.61,.032),
          section(2.76,.565,.613,2.585,.008),section(2.87,.526,.57,2.57,-.018),
          section(3.08,.61,.621,2.54,-.052),section(3.24,.56,.601,2.52,-.07),
          section(3.7,.629,.713,2.41,-.04),section(4.75,.649,.744,2.227),
          section(5.35,.686,.765,2.075),section(5.72,.62,.69,1.948),
          section(5.95,.453,.58,1.833),section(6.04,.273,.38,1.76)],count=18)
    band("Insignia",navy,[section(4.41,.681,.77,2.29),section(4.91,.69,.785,2.202)])
    band("Insignia",amber,[section(4.54,.699,.795,2.27),section(4.67,.699,.799,2.245)])
    band("Cuff",navy,[section(.43,.373,.39,2.67,.59),section(.56,.411,.437,2.688,.58),
                      section(1.094,.458,.514,2.713,.46)])
    band("Cuff",strap,[section(.66,.424,.473,2.7,.552),section(.9,.455,.5,2.71,.504)])
    # Transfer the MakeHuman hand from the source pose to a relaxed wrist.
    wrist = Vector((4.86,2.42,2.08))
    along = Vector((.54,-1.27,1.42)).normalized()
    inward = along.cross(Vector((-.4,.28,.89))).normalized()
    forward = inward.cross(along)
    hand = {}
    for i, v in enumerate(points):
        if v.x*side < 3.6:
            continue
        delta = Vector((v.x*side,v.y,v.z)) - wrist
        d, u, h = delta.dot(along), delta.dot(forward), delta.dot(inward)
        if d > -.42:
            curl = .29 * max(0,d-.94)**2
            hand[i] = (side*(2.69-h*.94-curl-.06*d),.617-.954*d+.05*u,.594+u*.91+.095*d)
    limb = [f for f in body_faces if all(i in hand for i in f)]
    ids = {i:n for n,i in enumerate(sorted({i for f in limb for i in f}))}
    glove = mesh("Glove", [hand[i] for i in ids], [[ids[i] for i in f] for f in limb], black, torso)
    # Preserve finger contours while simplifying the source nail and knuckle loops.
    bpy.context.view_layer.objects.active = glove
    decimate = glove.modifiers.new("Glove", "DECIMATE")
    decimate.ratio = .34
    bpy.ops.object.modifier_apply(modifier=decimate.name)
    # Trousers and work boots
    band("Trousers",navy,[section(-7,.48,.476,1.447),section(-5.65,.543,.633,1.348,-.11),
          section(-5.447,.619,.708,1.352,-.11),section(-5.26,.566,.69,1.339,-.11),
          section(-4.23,.657,.731,1.241,.021),section(-3.956,.649,.727,1.225,.091),
          section(-3.55,.611,.709,1.202,.13),section(-3.28,.645,.713,1.19,.14),
          section(-3.18,.621,.691,1.183,.141),section(-2.95,.695,.767,1.15,.127),
          section(-2.59,.708,.774,1.139,.123),section(-1.44,.828,.851,1.026,.074),
          section(-.687,.89,.909,.921),section(.74,.967,1.047,.792)],base,count=16)
    box((side*1.681,-1.288,.128),(.579,1.419,1.177),strap,base,"Cargo",.114)
    box((side*1.751,-.864,.128),(.586,.442,1.199),cloth,base,"Cargo")
    box((side*1.207,-3.364,.779),(1.034,1.289,.426),black,base,"Knee",.165)
    box((side*1.207,-3.315,1.006),(.798,.869,.223),strap,base,"Knee",.103)
    band("Boot",black,[section(-8.21,.622,1.134,1.43,.425),section(-7.865,.623,1.12,1.43,.426),
          section(-7.659,.581,1.04,1.43,.376),section(-7.427,.576,.774,1.426,.125),
          section(-7.12,.527,.647,1.424,.065),section(-6.63,.592,.615,1.433),
          section(-5.768,.652,.794,1.396,-.07)],base)
    for y in (-6.524,-6.115):
        band("Boot strap",strap,[section(y,.662,.795,1.41,-.039),section(y+.161,.666,.814,1.41,-.039)],base)
    band("Sole",black,[section(-8.372,.651,1.174,1.43,.425),section(-8.154,.663,1.189,1.43,.425)],base)
    band("Sole",strap,[section(-8.19,.667,1.194,1.43,.425),section(-8.123,.669,1.194,1.43,.425)],base)
    for y in (-7.294,-7.114,-6.934):
        box((side*1.427,y,.713),(.654,.075,.106),strap,base,"Lace")

box((-.671,4.664,1.145),(.984,.492,.141),navy)
box((-.65,4.681,1.23),(.696,.085,.059),light)
for i in range(3):
    box((.421+i*.184,4.779,1.172),(.094,.342,.075),shell,angle=22)

# Shape the jacket, harness and limbs together. Values in local metres.
def clothing_shapes(obj, upper):
    def clamp(x):
        return min(1, max(0, x))
    arm = obj.vertex_groups.get("Arm")
    obj.shape_key_add(name="Basis")
    for feature in (["Shoulders","Chest","Waist","Arms"] if upper else ["Waist","Legs"]):
        for direction, sign in [("incr",1),("decr",-1)]:
            key = obj.shape_key_add(name=feature+"_"+direction,from_mix=False)
            for v in obj.data.vertices:
                x, back, z = v.co
                y = z + (.13 if upper else 0)
                side = 1 if x > 0 else -1
                sleeve = arm and any(g.group == arm.index for g in v.groups)
                offset = Vector()
                if feature == "Shoulders":
                    reach = .034 if sign > 0 else .024
                    if sleeve:
                        offset.x = side*reach*(.56+.44*clamp((y-.2)/.29))
                    else:
                        offset.x = x*reach/.203*clamp((y-.19)/.26)*clamp((.64-y)/.042)
                if feature == "Chest" and not sleeve:
                    offset.y = back*.22*clamp((y-.14)/.22)*clamp((.624-y)/.076)
                if feature == "Waist":
                    weight = clamp((.448-y)/.244)*clamp((y+.364)/.31)
                    if sleeve:
                        offset.x = side*.019*clamp((.4-y)/.31)
                    else:
                        offset = Vector((x*.144,back*.133,0))*weight
                if feature == "Arms" and sleeve:
                    axis = .271-.072*clamp((y-.104)/.49)
                    offset = Vector((x-side*axis,back,0))*.19*clamp((y-.105)/.109)*clamp((.595-y)/.111)
                if feature == "Legs":
                    # Lengthen above the boot. The upper body follows the belt.
                    offset.z = .093*clamp((y+.553)/.57)
                key.data[v.index].co += offset*sign


# Batch by parent, retaining just the replaceable parts as separate objects.
for parent, name in [(base,"Lower"), (torso,"Suit"), (head,"Comms"), (head,"Headwear")]:
    bpy.ops.object.select_all(action='DESELECT')
    parts = [o for o in parent.children if o.type == 'MESH' and o != face and
             (parent != head or (o.name.startswith("Comms") == (name == "Comms")))]
    for obj in parts:
        if obj.name.split(".")[0] in {"Sleeve","Insignia","Cuff","Glove"}:
            obj.vertex_groups.new(name="Arm").add(list(range(len(obj.data.vertices))),1,"REPLACE")
        obj.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    parts[0].name = name
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    if name in ("Suit","Lower"):
        clothing_shapes(parts[0],name=="Suit")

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
