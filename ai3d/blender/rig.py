"""Mixamo-compatible humanoid rig with automatic weights (run inside Blender).

blender --background --factory-startup --python-exit-code 1 \
  --python ai3d/blender/rig.py -- --input 06_game.glb --output 07_rigged.glb

* Finds the character's joints from the mesh itself (crotch, arm tips,
  limb cross-section centres) instead of fixed percentages only.
* Turns the character to face -Y (glTF/Three.js forward) if needed, using
  the direction the toes point.
* Builds Mixamo bone names ("mixamorig:Hips" ... ) so Mixamo animations
  retarget by name in Three.js (three strips the colon: mixamorigHips).
* Blender automatic (heat) weights; any vertex heat misses gets the
  nearest bone. Max 4 influences, normalised, as glTF expects.
* Optional short test action (arms up/down, knee bends, head turn) so you
  can scrub deformation in Blender or a Three.js viewer.
Writes the rigged GLB, an editable .blend next to it, and stats JSON.
"""
import argparse
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy  # noqa: E402
from mathutils import Matrix, Quaternion, Vector  # noqa: E402

from common import (  # noqa: E402
    export_glb, import_glb, join_meshes, reset_scene, script_args, select_only, write_json,
)

SIDES = (("Left", 1.0), ("Right", -1.0))


def parse():
    p = argparse.ArgumentParser()
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--prefix", default="mixamorig:")
    p.add_argument("--gestures", type=Path, default=None,
                   help="Folder of Mixamo .fbx clips to merge as extra actions "
                        "(file name becomes the clip name)")
    p.add_argument("--gesture-step", type=int, default=1,
                   help="Keep every Nth source frame when baking a gesture")
    p.add_argument("--no-test-animation", action="store_true")
    p.add_argument("--image-format", choices=("JPEG", "AUTO"), default="JPEG")
    p.add_argument("--jpeg-quality", type=int, default=90)
    p.add_argument("--stats", type=Path)
    a = p.parse_args(script_args())
    if a.input.resolve() == a.output.resolve():
        p.error("output must differ from input")
    return a


# ---------------------------------------------------------------- geometry

def world_points(obj):
    mw = obj.matrix_world
    return [mw @ v.co for v in obj.data.vertices]


def centre(points, fallback):
    if not points:
        return fallback.copy()
    total = Vector((0.0, 0.0, 0.0))
    for p in points:
        total += p
    return total / len(points)


def runs(values, gap):
    """Group sorted 1-D values into contiguous runs separated by > gap."""
    values = sorted(values)
    groups, current = [], []
    for v in values:
        if current and v - current[-1] > gap:
            groups.append(current)
            current = []
        current.append(v)
    if current:
        groups.append(current)
    return groups


def slab(points, z, half):
    return [p for p in points if abs(p.z - z) <= half]


def torso_half_width(points, z, H):
    # Gap tolerance must exceed the vertex spacing of an ~8k-quad mesh (a few
    # cm across the belly), yet stay below the torso-to-arm gap.
    xs = [p.x for p in slab(points, z, 0.01 * H)]
    for group in runs(xs, 0.03 * H):
        if group[0] <= 0.0 <= group[-1]:
            return max(abs(group[0]), abs(group[-1]))
    return 0.11 * H


def facing_sign(points, zmin, H):
    """-1 if toes point to -Y (already facing -Y), +1 if to +Y, 0 unknown."""
    feet = [p for p in points if p.z < zmin + 0.035 * H]
    shins = [p for p in points if zmin + 0.12 * H < p.z < zmin + 0.22 * H]
    if not feet or not shins:
        return 0
    diff = centre(feet, Vector()).y - centre(shins, Vector()).y
    if abs(diff) < 0.006 * H:
        return 0
    return 1 if diff > 0 else -1


def find_crotch(points, zmin, H):
    """Lowest height where the middle of the body is solid (legs have merged).

    Human crotch height is ~0.44-0.50 of standing height; the search is
    clamped to 0.42-0.52 so touching thighs cannot pull it down to the knees.
    """
    z = zmin + 0.42 * H
    while z < zmin + 0.52 * H:
        if any(abs(p.x) < 0.006 * H for p in slab(points, z, 0.004 * H)):
            return z
        z += 0.004 * H
    return zmin + 0.47 * H


def track_arm(points, s, H):
    """Follow one arm from the fingertip inward to the shoulder.

    Steps inward in thin X slices. In each slice it keeps only the cluster of
    points closest in height to the previous slice, so hips or thighs at the
    same X never get mixed in. It stops where the cluster suddenly becomes
    much taller than the arm has been: that is the arm joining the torso.
    This works for T-poses and steep A-poses alike, without needing to know
    how wide the chest is (arms hanging close to the body fool that).
    Returns the fingertip and the arm centreline from the tip inward.
    """
    zmin = min(q.z for q in points)
    side = [p for p in points if s * p.x > 0.03 * H and p.z > zmin + 0.3 * H]
    if len(side) < 10:
        return None, []
    tip = max(side, key=lambda p: s * p.x)
    step = 0.02 * H
    x = s * tip.x - step
    prev = tip
    line, extents = [], []
    while x > 0.03 * H:
        slab = [p for p in side if abs(s * p.x - x) <= step / 2]
        if slab:
            clusters = []
            for group in runs([p.z for p in slab], 0.02 * H):
                lo, hi = group[0], group[-1]
                clusters.append(([p for p in slab if lo <= p.z <= hi], hi - lo))
            best, extent = min(clusters, key=lambda c: abs(centre(c[0], prev).z - prev.z))
            if len(extents) >= 3:
                typical = sorted(extents)[len(extents) // 2]
                if extent > max(2.2 * typical, typical + 0.06 * H):
                    break  # reached the torso
            c = centre(best, prev)
            if abs(c.z - prev.z) < 0.08 * H:
                line.append(c)
                extents.append(extent)
                prev = c
        x -= step
    return tip, line


def along(line, fraction):
    """Point at `fraction` of the polyline's length (line[0] = start)."""
    if len(line) == 1:
        return line[0].copy()
    lengths = [(b - a).length for a, b in zip(line, line[1:])]
    target = sum(lengths) * fraction
    for (a, b), seg in zip(zip(line, line[1:]), lengths):
        if target <= seg and seg > 0:
            return a.lerp(b, target / seg)
        target -= seg
    return line[-1].copy()


def limb_centre(points, origin, direction, distance, half):
    """Centre of the limb cross-section `distance` along `direction`."""
    sel = [p for p in points if abs((p - origin).dot(direction) - distance) <= half]
    return centre(sel, origin + direction * distance)


def landmarks(obj):
    pts = world_points(obj)
    zmin = min(p.z for p in pts)
    zmax = max(p.z for p in pts)
    H = zmax - zmin
    lm = {"_height": H, "_zmin": zmin}

    crotch = find_crotch(pts, zmin, H)
    hip_z = crotch + 0.035 * H
    torso_y = centre([p for p in slab(pts, hip_z + 0.1 * H, 0.02 * H) if abs(p.x) < 0.08 * H],
                     Vector((0, 0, 0))).y

    # Shoulders: torso width at chest height, arm points outside it.
    chest_z = zmin + 0.72 * H
    chest_half = torso_half_width(pts, chest_z, H)
    shoulder_guess_z = zmin + 0.815 * H
    lm["Hips"] = Vector((0.0, torso_y, hip_z + 0.01 * H))
    lm["_hip_half"] = max(torso_half_width(pts, crotch + k * 0.03 * H, H) for k in range(5))
    lm["Spine"] = Vector((0.0, torso_y, hip_z + 0.07 * H))
    lm["Spine1"] = Vector((0.0, torso_y, hip_z + 0.14 * H))
    lm["Spine2"] = Vector((0.0, torso_y, hip_z + 0.21 * H))

    shoulder_zs = []
    for side, s in SIDES:
        root_guess = Vector((s * chest_half, torso_y, shoulder_guess_z))
        tip, line = track_arm(pts, s, H)
        if tip is None or len(line) < 3:
            tip = root_guess + Vector((s * 0.35 * H, 0, -0.25 * H))
            line = [tip, root_guess]
        path = [*reversed(line), tip]            # shoulder -> fingertip
        root = path[0].copy()
        # Steep A-poses: the upper arm touches the body before the shoulder,
        # so tracing stops low. Continue along the arm's own direction to a
        # typical shoulder width (~11% of height).
        shoulder_x = 0.11 * H
        if len(line) >= 3 and s * root.x > shoulder_x:
            far = line[max(0, len(line) - 4)]
            d = root - far
            if abs(d.x) > 1e-6:
                t = (s * root.x - shoulder_x) / abs(d.x)
                root = root + d * min(t, 3.0)
        # Shoulder height check: at shoulder width the highest point of the
        # body is the top of the shoulder; the joint sits ~3.5% of height
        # below it. If tracing stopped well below that, move the joint up.
        top = [p for p in pts if abs(s * p.x - shoulder_x) < 0.012 * H]
        if top:
            joint_z = max(p.z for p in top) - 0.035 * H
            if root.z < joint_z - 0.03 * H:
                root = Vector((s * min(s * root.x, shoulder_x), root.y, joint_z))
        path[0] = root
        elbow = along(path, 0.42)
        wrist = along(path, 0.80)
        lm[f"{side}Arm"] = root
        lm[f"{side}ForeArm"] = elbow
        lm[f"{side}Hand"] = wrist
        lm[f"{side}HandEnd"] = tip
        lm[f"{side}Shoulder"] = Vector((s * 0.025 * H, torso_y, root.z))
        shoulder_zs.append(root.z)

    sh_z = sum(shoulder_zs) / len(shoulder_zs)
    lm["Neck"] = Vector((0.0, torso_y, sh_z + 0.02 * H))
    # Mixamo-like spacing of the three spine joints between hips and neck.
    span = lm["Neck"].z - lm["Hips"].z
    for name, frac in (("Spine", 0.22), ("Spine1", 0.44), ("Spine2", 0.66)):
        z = lm["Hips"].z + span * frac
        sl = [p for p in slab(pts, z, 0.015 * H) if abs(p.x) < 0.06 * H]
        lm[name] = Vector((0.0, centre(sl, lm["Hips"]).y, z))
    head_pts = [p for p in pts if p.z > sh_z + 0.07 * H and abs(p.x) < 0.1 * H]
    head_y = centre(head_pts, lm["Neck"]).y
    lm["Head"] = Vector((0.0, head_y, sh_z + 0.075 * H))
    lm["HeadTop_End"] = Vector((0.0, head_y, zmax))

    for side, s in SIDES:
        leg = [p for p in pts if s * p.x > 0.0 and p.z < crotch]
        hip_slice = [p for p in leg if p.z > crotch - 0.05 * H]
        hip = centre(hip_slice, Vector((s * 0.06 * H, torso_y, hip_z)))
        hip.z = hip_z
        knee_z = zmin + (hip_z - zmin) * 0.52
        knee = centre(slab(leg, knee_z, 0.012 * H), Vector((hip.x, torso_y, knee_z)))
        ankle_z = zmin + 0.055 * H
        ankle_pts = [p for p in slab(leg, ankle_z, 0.01 * H)]
        ankle = centre(ankle_pts, Vector((knee.x, knee.y, ankle_z)))
        # Behind-most part of the slice is the ankle, the rest is the foot.
        if ankle_pts:
            ys = sorted(p.y for p in ankle_pts)
            ankle.y = ys[len(ys) * 3 // 4]
        foot = [p for p in leg if p.z < zmin + 0.05 * H]
        toe = min(foot, key=lambda p: p.y) if foot else ankle + Vector((0, -0.08 * H, 0))
        toe_end = Vector((ankle.x, toe.y, zmin + 0.012 * H))
        toe_base = ankle.lerp(toe_end, 0.62)
        toe_base.z = zmin + 0.02 * H
        lm[f"{side}UpLeg"] = hip
        lm[f"{side}Leg"] = knee
        lm[f"{side}Foot"] = ankle
        lm[f"{side}ToeBase"] = toe_base
        lm[f"{side}Toe_End"] = toe_end
    return lm


# ---------------------------------------------------------------- skeleton

def bone_specs():
    """(name, head landmark, tail landmark, parent, deform)."""
    specs = [
        ("Hips", "Hips", "Spine", None, True),
        ("Spine", "Spine", "Spine1", "Hips", True),
        ("Spine1", "Spine1", "Spine2", "Spine", True),
        ("Spine2", "Spine2", "Neck", "Spine1", True),
        ("Neck", "Neck", "Head", "Spine2", True),
        ("Head", "Head", "HeadTop_End", "Neck", True),
    ]
    for side, _s in SIDES:
        specs += [
            (f"{side}Shoulder", f"{side}Shoulder", f"{side}Arm", "Spine2", True),
            (f"{side}Arm", f"{side}Arm", f"{side}ForeArm", f"{side}Shoulder", True),
            (f"{side}ForeArm", f"{side}ForeArm", f"{side}Hand", f"{side}Arm", True),
            (f"{side}Hand", f"{side}Hand", f"{side}HandEnd", f"{side}ForeArm", True),
            (f"{side}UpLeg", f"{side}UpLeg", f"{side}Leg", "Hips", True),
            (f"{side}Leg", f"{side}Leg", f"{side}Foot", f"{side}UpLeg", True),
            (f"{side}Foot", f"{side}Foot", f"{side}ToeBase", f"{side}Leg", True),
            (f"{side}ToeBase", f"{side}ToeBase", f"{side}Toe_End", f"{side}Foot", True),
        ]
    return specs


def build_armature(lm, prefix):
    H = lm["_height"]
    data = bpy.data.armatures.new("AI3D_Armature")
    arm = bpy.data.objects.new("Armature", data)
    bpy.context.collection.objects.link(arm)
    select_only([arm])
    bpy.ops.object.mode_set(mode="EDIT")
    bones = {}
    for name, head, tail, parent, deform in bone_specs():
        b = data.edit_bones.new(prefix + name)
        b.head = lm[head]
        b.tail = lm[tail]
        if (b.tail - b.head).length < 0.01 * H:
            b.tail = b.head + Vector((0, 0, 0.03 * H))
        b.use_deform = deform
        if parent:
            b.parent = bones[parent]
            b.use_connect = (bones[parent].tail - b.head).length < 1e-4
        bones[name] = b
    leaf = data.edit_bones.new(prefix + "HeadTop_End")
    leaf.head = lm["HeadTop_End"]
    leaf.tail = lm["HeadTop_End"] + Vector((0, 0, 0.04 * H))
    leaf.parent = bones["Head"]
    leaf.use_deform = False
    for side, _s in SIDES:
        end = data.edit_bones.new(prefix + f"{side}Toe_End")
        end.head = lm[f"{side}Toe_End"]
        end.tail = end.head + Vector((0, -0.03 * H, 0))
        end.parent = bones[f"{side}ToeBase"]
        end.use_deform = False
    for b in data.edit_bones:
        direction = (b.tail - b.head).normalized()
        up = Vector((0, 0, 1)) if abs(direction.y) > 0.7 else Vector((0, -1, 0))
        b.align_roll(up)
    bpy.ops.object.mode_set(mode="OBJECT")
    return arm


# ---------------------------------------------------------------- weights

def segment_distance(p, a, b):
    ab = b - a
    t = 0.0 if ab.length_squared == 0 else max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
    return (p - (a + ab * t)).length


def weight_report(mesh_obj, deform_names):
    groups = {g.index: g.name for g in mesh_obj.vertex_groups}
    unweighted, max_inf = 0, 0
    used = set()
    for v in mesh_obj.data.vertices:
        ws = [(groups[g.group], g.weight) for g in v.groups
              if g.weight > 1e-4 and groups.get(g.group) in deform_names]
        if not ws:
            unweighted += 1
        max_inf = max(max_inf, len(ws))
        used.update(n for n, _ in ws)
    return unweighted, max_inf, sorted(set(deform_names) - used)


def weld(obj):
    """Join vertices glTF split at UV seams and drop degenerate faces.

    Heat weighting fails outright ("failed to find solution") on a mesh cut
    into islands along its UV seams. Blender keeps UVs per face corner, so
    welding does not damage the texture layout.
    """
    select_only([obj])
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=1e-4)
    bpy.ops.mesh.dissolve_degenerate(threshold=1e-4)
    bpy.ops.mesh.normals_make_consistent(inside=False)
    bpy.ops.object.mode_set(mode="OBJECT")


def heat(mesh_obj, arm):
    select_only([mesh_obj, arm], active=arm)
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")


def heat_via_proxy(body, arm, deform_names, height):
    """Heat-weight a voxel-remeshed copy, then copy weights to the real mesh."""
    from mathutils.kdtree import KDTree
    proxy = body.copy()
    proxy.data = body.data.copy()
    bpy.context.collection.objects.link(proxy)
    proxy.parent = None
    proxy.modifiers.clear()
    proxy.vertex_groups.clear()
    select_only([proxy])
    proxy.data.remesh_voxel_size = 0.006 * height
    bpy.ops.object.voxel_remesh()
    weld(proxy)
    heat(proxy, arm)
    tree = KDTree(len(proxy.data.vertices))
    for v in proxy.data.vertices:
        tree.insert(proxy.matrix_world @ v.co, v.index)
    tree.balance()
    names = {g.index: g.name for g in proxy.vertex_groups}
    source = [[(names[g.group], g.weight) for g in v.groups if names.get(g.group) in deform_names]
              for v in proxy.data.vertices]
    for g in list(body.vertex_groups):
        body.vertex_groups.remove(g)
    mw = body.matrix_world
    for v in body.data.vertices:
        total = {}
        for _co, idx, dist in tree.find_n(mw @ v.co, 3):
            w = 1.0 / (dist + 1e-4)
            for name, weight in source[idx]:
                total[name] = total.get(name, 0.0) + weight * w
        for name, weight in total.items():
            group = body.vertex_groups.get(name) or body.vertex_groups.new(name=name)
            group.add([v.index], weight, "REPLACE")
    bpy.data.objects.remove(proxy, do_unlink=True)


def bone_regions(lm, prefix):
    """Where each limb bone may have influence (Blender coords, facing -Y).

    Heat weighting lets a T-posed arm bone 'see' the flank and hips below it,
    so raising the arm drags the hips out. Arm bones are therefore limited to
    skin near the arm itself, legs to below the hips, head to above the neck.
    Returns {bone name: predicate(point) -> bool}; unlisted bones are free.
    """
    H = lm["_height"]
    rules = {}
    for side, s in SIDES:
        chain = [lm[f"{side}Arm"], lm[f"{side}ForeArm"], lm[f"{side}Hand"], lm[f"{side}HandEnd"]]
        root = lm[f"{side}Arm"]

        def near_arm(p, chain=chain, root=root, s=s):
            if s * p.x <= 0:
                return False
            if (p - root).length < 0.10 * H:
                return True
            return min(segment_distance(p, a, b) for a, b in zip(chain, chain[1:])) < 0.075 * H

        for name in ("Arm", "ForeArm", "Hand"):
            rules[prefix + side + name] = near_arm
        rules[prefix + side + "Shoulder"] = (
            lambda p, s=s, z=root.z: s * p.x > 0 and p.z > z - 0.10 * H)
        top = lm["Hips"].z + 0.08 * H
        for name in ("UpLeg", "Leg", "Foot", "ToeBase"):
            rules[prefix + side + name] = lambda p, s=s, top=top: s * p.x > -0.015 * H and p.z < top
    rules[prefix + "Head"] = lambda p, z=lm["Neck"].z - 0.02 * H: p.z > z
    return rules


def apply_regions(mesh_obj, arm, deform_names, rules):
    """Remove weights outside each bone's region; renormalise. Returns #changed."""
    names = {g.index: g.name for g in mesh_obj.vertex_groups}
    groups = {g.name: g for g in mesh_obj.vertex_groups}
    mw = mesh_obj.matrix_world
    changed = 0
    for v in mesh_obj.data.vertices:
        p = mw @ v.co
        bad = [g for g in v.groups if g.weight > 0 and names.get(g.group) in rules
               and not rules[names[g.group]](p)]
        if not bad:
            continue
        changed += 1
        for g in bad:
            groups[names[g.group]].remove([v.index])
        keep = [(names[g.group], g.weight) for g in v.groups
                if names.get(g.group) in deform_names and g.weight > 0]
        total = sum(w for _, w in keep)
        for name, w in keep:
            groups[name].add([v.index], w / total, "REPLACE")
    return changed


def arm_leak(mesh_obj, lm, prefix, rules):
    """Largest arm-bone weight on body skin away from the arms (should be 0).

    Measured on vertices below the armpits that are not near either arm, so
    hands hanging low in an A-pose do not count.
    """
    names = {g.index: g.name for g in mesh_obj.vertex_groups}
    arm_bones = {prefix + side + n for side, _ in SIDES for n in ("Arm", "ForeArm", "Hand")}
    near = [rules[prefix + side + "Arm"] for side, _ in SIDES]
    limit = min(lm["LeftArm"].z, lm["RightArm"].z) - 0.15 * lm["_height"]
    worst = 0.0
    for v in mesh_obj.data.vertices:
        p = mesh_obj.matrix_world @ v.co
        if p.z < limit and not any(rule(p) for rule in near):
            worst = max(worst, sum(g.weight for g in v.groups if names.get(g.group) in arm_bones))
    return round(worst, 4)


def fill_unweighted(mesh_obj, arm, deform_names, rules=None):
    """Last resort for vertices with no weight: blend the two nearest bones."""
    groups = {g.index: g.name for g in mesh_obj.vertex_groups}
    rules = rules or {}
    segments = []
    for bone in arm.data.bones:
        if bone.name in deform_names:
            segments.append((bone.name, arm.matrix_world @ bone.head_local,
                             arm.matrix_world @ bone.tail_local))
    fixed = 0
    mw = mesh_obj.matrix_world
    for v in mesh_obj.data.vertices:
        if any(g.weight > 1e-4 and groups.get(g.group) in deform_names for g in v.groups):
            continue
        p = mw @ v.co
        allowed = [s for s in segments if s[0] not in rules or rules[s[0]](p)] or segments
        near = sorted((segment_distance(p, s[1], s[2]), s[0]) for s in allowed)[:2]
        inv = [(1.0 / (d + 1e-4) ** 4, name) for d, name in near]
        total = sum(w for w, _ in inv)
        for w, name in inv:
            group = mesh_obj.vertex_groups.get(name) or mesh_obj.vertex_groups.new(name=name)
            group.add([v.index], w / total, "REPLACE")
        fixed += 1
    return fixed


# ---------------------------------------------------------------- test action

def world_rotation_to_local(pbone, axis, degrees):
    rest = pbone.bone.matrix_local.to_3x3()
    q = Quaternion(axis, math.radians(degrees)).to_matrix()
    return (rest.inverted() @ q @ rest).to_quaternion()


def bone_key(name):
    """Bone names ignoring ":" and case, so "mixamorig:LeftArm" matches
    "mixamorigLeftArm" or "LeftArm" from whatever wrote the clip."""
    return "".join(c for c in str(name) if c.isalnum()).lower()


def quat_world_to_local(pbone, q):
    """A rotation given in armature space, expressed in the bone's own space."""
    rest = pbone.bone.matrix_local.to_3x3()
    return (rest.inverted() @ q.to_matrix() @ rest).to_quaternion()


# An A-pose and a T-pose differ at the shoulder joint: the upper arm and
# everything hanging below it rest at different angles, and the clip has to
# override that. Every other bone -- clavicle, spine, neck, legs -- rests the
# same way under either convention, so a difference there is only how this rig
# was built and must survive, or the shoulders end up slung low.
def posed_by_clip(bone_name):
    key = bone_key(bone_name)
    return "arm" in key or "hand" in key  # Shoulder (the clavicle) is neither


def twist_about_bone(q):
    """The part of a rotation that spins about the bone's own axis.

    A Blender bone points along its local +Y, so the Y component of the
    quaternion's axis is the spin along the limb and the rest is the swing
    that changes where it points.
    """
    if abs(q.y) < 1e-9:
        return Quaternion()
    spin = Quaternion((q.w, 0.0, q.y, 0.0))
    spin.normalize()
    return spin


def ordered_bones(arm):
    """Pose bones parents first, so a child's local rotation can be worked out
    from the orientation its parent has already been given."""
    out, seen = [], set()

    def visit(pbone):
        if pbone.name in seen:
            return
        if pbone.parent is not None:
            visit(pbone.parent)
        seen.add(pbone.name)
        out.append(pbone)

    for pbone in arm.pose.bones:
        visit(pbone)
    return out


def remove_objects(objects):
    """Drop imported objects and any datablock they leave behind. Removing an
    object can free its data with it, so every later touch is guarded."""
    leftovers = [(obj.type, getattr(obj, "data", None)) for obj in objects]
    for obj in objects:
        try:
            bpy.data.objects.remove(obj, do_unlink=True)
        except ReferenceError:
            pass
    for kind, data in leftovers:
        collection = {"ARMATURE": bpy.data.armatures, "MESH": bpy.data.meshes}.get(kind)
        if data is None or collection is None:
            continue
        try:
            if data.users == 0:
                collection.remove(data)
        except (ReferenceError, RuntimeError):
            pass


def add_gesture_actions(arm, folder, step=1):
    """Merge every .fbx under folder onto arm as one extra action each.

    Mixamo exports carry the bone names this rig is built with, so the
    transfer is by name. Three things make it a retarget rather than a copy:

    * Only rotation is taken. Mixamo authors at its own proportions, and
      copied translation would slide a station attendant off its spot or sink
      it through the floor. Attendants stand where the server puts them.
    * Rest poses differ between the two skeletons, so a bone's rotation is
      read as its difference from its own rest in armature space, carried
      through world space (the two armature objects may not share an
      orientation) and re-expressed in the target bone's space.
    * Bones this skeleton does not have are skipped, which is how Mixamo's
      finger curves are dropped: this rig ends at the hand.

    The clip is baked frame by frame with keyframe_insert, as the idle is,
    rather than by copying F-curves, so it does not depend on the action API
    of any one Blender version. The file name becomes the clip name.
    """
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        print(f"[rig] gestures: no folder at {folder}", flush=True)
        return []
    files = sorted(folder.glob("*.fbx")) + sorted(folder.glob("*.FBX"))
    if not files:
        print(f"[rig] gestures: no .fbx files in {folder}", flush=True)
        return []
    targets = {bone_key(b.name): b for b in arm.pose.bones}
    made = []
    for path in files:
        before = set(bpy.data.objects)
        before_actions = set(bpy.data.actions)
        try:
            bpy.ops.import_scene.fbx(filepath=str(path), ignore_leaf_bones=True,
                                     automatic_bone_orientation=True)
        except RuntimeError as err:
            print(f"[rig] gesture {path.name}: import failed ({err})", flush=True)
            continue
        imported = [o for o in bpy.data.objects if o not in before]
        src = next((o for o in imported if o.type == "ARMATURE"), None)
        source_action = src.animation_data.action if src and src.animation_data else None
        if source_action is None:
            print(f"[rig] gesture {path.name}: no animated armature", flush=True)
            remove_objects(imported)
            continue
        pairs = [(sb, targets[bone_key(sb.name)]) for sb in src.pose.bones
                 if bone_key(sb.name) in targets]
        if not pairs:
            print(f"[rig] gesture {path.name}: no bone names in common", flush=True)
            remove_objects(imported)
            continue
        first, last = (int(round(v)) for v in source_action.frame_range)
        name = path.stem
        dest = bpy.data.actions.new(name)
        dest.use_fake_user = True
        select_only([arm])
        bpy.ops.object.mode_set(mode="POSE")
        arm.animation_data_create()
        kept = arm.animation_data.action
        arm.animation_data.action = dest
        src_world = src.matrix_world.to_3x3()
        dst_world = arm.matrix_world.to_3x3()
        into_target = dst_world.inverted()
        # q and -q are the same rotation, but Matrix.to_quaternion() returns
        # w >= 0, so a bone passing through 180 degrees flips sign between one
        # frame and the next. Blender then interpolates the long way round and
        # the bone spins almost a full turn in a single frame, which tears the
        # mesh into a spike. Keep every key on the same hemisphere as the one
        # before it.
        # How much of each bone's rest offset to keep. See posed_by_clip.
        roll = {}
        for sb, tb in pairs:
            source_rest = src_world @ sb.bone.matrix_local.to_3x3()
            target_rest = dst_world @ tb.bone.matrix_local.to_3x3()
            offset = source_rest.inverted() @ target_rest
            # For the arm chain only the roll is kept, so the clip decides
            # where the limb points. Elsewhere the whole rest offset is kept,
            # so the bone keeps the angle this rig was built with.
            roll[tb.name] = (twist_about_bone(offset.to_quaternion()).to_matrix()
                             if posed_by_clip(tb.name) else offset)

        previous: dict[str, Quaternion] = {}
        order = ordered_bones(arm)
        upright = Matrix.Identity(3)
        out = 1
        for frame in range(first, last + 1, max(1, int(step))):
            bpy.context.scene.frame_set(frame)
            # Where each mapped bone should point, as an absolute orientation
            # in the target's space: exactly where the clip puts the source's
            # bone.
            #
            # Re-seating the source's rotation on the target's rest instead
            # looks reasonable and is wrong. Mixamo rests in a T-pose, so a
            # clip of someone standing holds a large "arms down" rotation.
            # Added to a rig that already rests with its arms down, that
            # swings them a further 45 degrees, past the legs and out behind
            # the character. The clip's own frames are ordinary standing
            # poses, never the T-pose, so matching them outright lands close
            # to this rig's idle and crossfades cleanly.
            wanted = {}
            for sb, tb in pairs:
                wanted[tb.name] = into_target @ (
                    src_world @ sb.matrix.to_3x3() @ roll[tb.name])
            # A bone's stored rotation is relative to its parent, not to the
            # armature, so the parent's share has to be taken out first.
            # Writing the absolute orientation straight into the bone applies
            # every ancestor's rotation a second time, which wrings the whole
            # upper body as the spine and shoulders move.
            reached: dict[str, Matrix] = {}
            for tb in order:
                rest = tb.bone.matrix_local.to_3x3()
                parent = tb.parent
                parent_rest = parent.bone.matrix_local.to_3x3() if parent else upright
                parent_pose = reached.get(parent.name, upright) if parent else upright
                carried = parent_pose @ parent_rest.inverted() @ rest
                if tb.name not in wanted:
                    reached[tb.name] = carried  # unmapped: inherits and nothing more
                    continue
                reached[tb.name] = wanted[tb.name]
                value = (carried.inverted() @ wanted[tb.name]).to_quaternion()
                last_value = previous.get(tb.name)
                if last_value is not None:
                    value.make_compatible(last_value)
                previous[tb.name] = value.copy()
                tb.rotation_mode = "QUATERNION"
                tb.rotation_quaternion = value
                tb.keyframe_insert("rotation_quaternion", frame=out)
            out += 1
        for bone in arm.pose.bones:
            bone.rotation_quaternion = Quaternion()
        bpy.ops.object.mode_set(mode="OBJECT")
        # Clearing the pose does not re-evaluate it, and anything reading
        # bone positions next would see the last baked frame.
        bpy.context.view_layer.update()
        arm.animation_data.action = kept
        remove_objects(imported)
        # Everything the import brought in goes, not just the action we read.
        # Checking users is not enough: Blender's FBX importer sets a fake
        # user on imported actions, so the count never reaches zero and the
        # raw "Armature|mixamo.com|Layer0" clips end up in the exported GLB,
        # where they target a skeleton this rig does not have.
        for stray in list(bpy.data.actions):
            if stray is dest or stray in before_actions:
                continue
            stray.use_fake_user = False
            try:
                bpy.data.actions.remove(stray)
            except (ReferenceError, RuntimeError):
                pass
        made.append(name)
        print(f"[rig] gesture {name}: {out - 1} frames, {len(pairs)} bones", flush=True)
    return made


def hang_angle(lm, side):
    """Degrees out from vertical so the hanging hand clears the hips."""
    H = lm["_height"]
    root, tip = lm[f"{side}Arm"], lm[f"{side}HandEnd"]
    length = max((tip - root).length, 1e-6)
    clear = lm["_hip_half"] + 0.04 * H - abs(root.x)  # hip edge + hand thickness
    need = math.degrees(math.asin(max(-1.0, min(1.0, clear / length))))
    return max(12.0, min(35.0, need + 3.0))


def add_idle_action(arm, prefix, lm, seconds=8.0, fps=24):
    """Looping game idle: arms relaxed at the sides, breathing, slow look-around.

    Arms are rotated from their rest direction (T or A pose) to hang down and
    slightly out, so the hands clear the hips. Every curve starts and ends on
    the same value, so the clip loops seamlessly.
    """
    select_only([arm])
    bpy.ops.object.mode_set(mode="POSE")
    action = bpy.data.actions.new("idle")
    action.use_fake_user = True
    arm.animation_data_create()
    arm.animation_data.action = action
    pb = arm.pose.bones
    frames = int(seconds * fps)

    def world_quat_to_local(pbone, q):
        rest = pbone.bone.matrix_local.to_3x3()
        return (rest.inverted() @ q.to_matrix() @ rest).to_quaternion()

    hang = {}
    for side, s in SIDES:
        bone = pb.get(prefix + side + "Arm")
        if bone is None:
            continue
        d = (bone.bone.tail_local - bone.bone.head_local).normalized()
        angle = math.radians(hang_angle(lm, side))
        target = Vector((s * math.sin(angle), 0.0, -math.cos(angle)))
        hang[bone.name] = world_quat_to_local(bone, d.rotation_difference(target))

    def pose_at(t):
        """Rotations (local quaternions) at time t seconds."""
        phase = 2 * math.pi * t / seconds
        out = dict(hang)
        breathe = math.sin(phase * 2)          # two breaths per loop
        look = math.sin(phase)                 # one slow look left/right per loop
        for name, axis, deg in (
            ("Spine1", (1, 0, 0), 1.2 * breathe),
            ("Spine2", (1, 0, 0), 1.0 * breathe),
            ("Neck", (0, 0, 1), 6.0 * look),
            ("Head", (0, 0, 1), 8.0 * look),
            ("Head", (1, 0, 0), 3.0 * math.sin(phase * 3)),
            ("Hips", (0, 0, 1), 1.5 * math.sin(phase)),
        ):
            bone = pb.get(prefix + name)
            if bone is None:
                continue
            q = world_rotation_to_local(bone, Vector(axis), deg)
            out[bone.name] = out[bone.name] @ q if bone.name in out else q
        return out

    for frame in range(1, frames + 2, 6):
        t = (frame - 1) / fps
        rots = pose_at(t % seconds)
        for bone in pb:
            bone.rotation_mode = "QUATERNION"
            bone.rotation_quaternion = rots.get(bone.name, Quaternion())
            bone.keyframe_insert("rotation_quaternion", frame=frame)
    for bone in pb:
        bone.rotation_quaternion = Quaternion()
    bpy.ops.object.mode_set(mode="OBJECT")
    return action.name


def add_test_action(arm, prefix):
    select_only([arm])
    bpy.ops.object.mode_set(mode="POSE")
    action = bpy.data.actions.new("ai3d_pose_test")
    arm.animation_data_create()
    arm.animation_data.action = action
    pb = arm.pose.bones
    keys = {
        1: {},
        20: {"LeftArm": ((0, 1, 0), -50), "RightArm": ((0, 1, 0), 50)},
        40: {"LeftArm": ((0, 1, 0), 45), "RightArm": ((0, 1, 0), -45),
             "LeftForeArm": ((0, 0, 1), 30), "RightForeArm": ((0, 0, 1), -30)},
        60: {"LeftUpLeg": ((1, 0, 0), -45), "LeftLeg": ((1, 0, 0), 70),
             "Spine1": ((0, 0, 1), 15), "Head": ((0, 0, 1), 30)},
        80: {"RightUpLeg": ((1, 0, 0), -45), "RightLeg": ((1, 0, 0), 70),
             "Spine1": ((0, 0, 1), -15), "Head": ((1, 0, 0), 15)},
        100: {},
    }
    for frame, pose in keys.items():
        for bone in pb:
            bone.rotation_mode = "QUATERNION"
            bone.rotation_quaternion = Quaternion()
        for name, (axis, deg) in pose.items():
            bone = pb.get(prefix + name)
            if bone:
                bone.rotation_quaternion = world_rotation_to_local(bone, Vector(axis), deg)
        for bone in pb:
            bone.keyframe_insert("rotation_quaternion", frame=frame)
    bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, 100
    for bone in pb:
        bone.rotation_quaternion = Quaternion()
    bpy.ops.object.mode_set(mode="OBJECT")
    return action.name


# ---------------------------------------------------------------- main

def main():
    a = parse()
    reset_scene()
    imported = import_glb(a.input)
    for obj in imported:
        if obj.type == "ARMATURE":
            raise SystemExit("Input already has an armature; give the unrigged 06_game.glb")
    body = join_meshes(imported, "AI3D_Character")
    pts = world_points(body)
    zmin = min(p.z for p in pts)
    H = max(p.z for p in pts) - zmin

    sign = facing_sign(pts, zmin, H)
    turned = False
    if sign > 0:
        body.matrix_world = Matrix.Rotation(math.pi, 4, "Z") @ body.matrix_world
        select_only([body])
        bpy.ops.object.transform_apply(rotation=True)
        turned = True
    # Centre on X/Y, feet on the floor.
    pts = world_points(body)
    cx = (min(p.x for p in pts) + max(p.x for p in pts)) / 2
    cy = (min(p.y for p in pts) + max(p.y for p in pts)) / 2
    body.location -= Vector((cx, cy, min(p.z for p in pts)))
    select_only([body])
    bpy.ops.object.transform_apply(location=True)

    weld(body)
    lm = landmarks(body)
    arm = build_armature(lm, a.prefix)
    deform = {b.name for b in arm.data.bones if b.use_deform}

    method = "heat"
    try:
        heat(body, arm)
    except RuntimeError as exc:
        print("[rig] automatic weights failed:", exc, flush=True)
        select_only([body, arm], active=arm)
        bpy.ops.object.parent_set(type="ARMATURE_NAME")
    missed, _, _ = weight_report(body, deform)
    if missed / max(1, len(body.data.vertices)) > 0.05:
        print(f"[rig] heat weights missed {missed} vertices; retrying on a voxel proxy", flush=True)
        heat_via_proxy(body, arm, deform, lm["_height"])
        method = "heat (voxel proxy)"
    unweighted_heat, _, _ = weight_report(body, deform)
    rules = bone_regions(lm, a.prefix)
    leak_before = arm_leak(body, lm, a.prefix, rules)
    trimmed = apply_regions(body, arm, deform, rules)
    filled = fill_unweighted(body, arm, deform, rules)
    # Soften the edges the trim left, then trim again so nothing leaks back.
    select_only([body])
    bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
    bpy.ops.object.vertex_group_smooth(group_select_mode="ALL", factor=0.5, repeat=2)
    bpy.ops.object.mode_set(mode="OBJECT")
    apply_regions(body, arm, deform, rules)
    fill_unweighted(body, arm, deform, rules)

    select_only([body])
    bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    unweighted, max_inf, unused = weight_report(body, deform)

    # The generated idle only rotates spine, neck and head: the arms never
    # leave the rest pose, so the character stands like a mannequin between
    # gestures. A real standing idle dropped in as gestures/idle.fbx takes
    # over the name, and this one is not built at all.
    supplied_idle = bool(a.gestures) and any(
        (Path(a.gestures).expanduser() / f"idle{ext}").is_file()
        for ext in (".fbx", ".FBX"))
    actions = [] if supplied_idle else [add_idle_action(arm, a.prefix, lm)]
    if not a.no_test_animation:
        actions.append(add_test_action(arm, a.prefix))
    action = actions[-1] if actions else None
    gestures = add_gesture_actions(arm, a.gestures, a.gesture_step) if a.gestures else []
    actions += gestures
    if supplied_idle:
        print("[rig] idle: using gestures/idle.fbx instead of the generated one",
              flush=True)
    for act in bpy.data.actions:
        act.use_fake_user = True

    export_glb(a.output, [body, arm], animations=True, apply_modifiers=False,
               image_format=a.image_format, jpeg_quality=a.jpeg_quality)
    blend = a.output.with_suffix(".blend")
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))

    total = len(body.data.vertices)
    stats = {
        "bones": len(arm.data.bones),
        "deform_bones": len(deform),
        "bone_prefix": a.prefix,
        "turned_to_face_minus_y": turned,
        "facing_detected": {1: "+Y", -1: "-Y", 0: "unknown (assumed -Y)"}[sign],
        "weight_method": method,
        "vertices": total,
        "unweighted_after_heat_fraction": round(unweighted_heat / max(1, total), 4),
        "nearest_bone_filled": filled,
        "unweighted_final": unweighted,
        "arm_leak_before_trim": leak_before,
        "shoulder_height_fraction": round(
            (min(lm["LeftArm"].z, lm["RightArm"].z) - lm["_zmin"]) / lm["_height"], 3),
        "hip_height_fraction": round((lm["Hips"].z - lm["_zmin"]) / lm["_height"], 3),
        "arm_leak": arm_leak(body, lm, a.prefix, rules),
        "vertices_trimmed": trimmed,
        "max_influences": max_inf,
        "deform_bones_without_vertices": unused,
        "supplied_idle": supplied_idle,
        "test_action": action if not a.no_test_animation else None,
        "actions": actions,
        "gestures": gestures,
        "idle_arm_angle_deg": round(hang_angle(lm, "Left"), 1),
        "height_m": round(H, 4),
        "blend": str(blend),
    }
    print("[rig]", stats, flush=True)
    if a.stats:
        write_json(a.stats, stats)


if __name__ == "__main__":
    main()
