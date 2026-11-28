"""Round-trips a synthetic Mixamo-style FBX through rig.add_gesture_actions.

Run inside Blender:
  blender --background --python tests/blender_gestures_fixture.py -- --out REPORT.json

Builds a source skeleton in a T-pose rest with Mixamo names and one finger
bone, animates an arm by a known rotation, exports FBX, then merges it onto a
target skeleton whose rest is an A-pose and which has no fingers. Writes what
the merge produced so the test can assert on it outside Blender.
"""
import argparse
import json
import math
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai3d" / "blender"))

import bpy  # noqa: E402
from mathutils import Quaternion, Vector  # noqa: E402

import rig as R  # noqa: E402
from common import reset_scene, select_only  # noqa: E402

CLIP = "brush_shoulder"
TURN_DEGREES = 40.0
SAMPLE_FRAME = 10
TARGET_SPINE_ROLL = 30.0

# Same joints, different rest: the source stands in a T, the target in an A,
# and only the source has a finger. A raw copy of local rotations would be
# wrong between the two; a retarget must not be.
SOURCE = [("mixamorig:Hips", (0, 0, 1), (0, 0, 1.2), None),
          ("mixamorig:Spine", (0, 0, 1.2), (0, 0, 1.5), "mixamorig:Hips"),
          ("mixamorig:LeftShoulder", (0.05, 0, 1.5), (0.2, 0, 1.5), "mixamorig:Spine"),
          ("mixamorig:LeftArm", (0.2, 0, 1.5), (0.7, 0, 1.5), "mixamorig:LeftShoulder"),
          ("mixamorig:LeftForeArm", (0.7, 0, 1.5), (1.1, 0, 1.5), "mixamorig:LeftArm"),
          ("mixamorig:LeftHand", (1.1, 0, 1.5), (1.25, 0, 1.5), "mixamorig:LeftForeArm"),
          ("mixamorig:LeftHandIndex1", (1.25, 0, 1.5), (1.35, 0, 1.5), "mixamorig:LeftHand")]
TARGET = [("mixamorig:Hips", (0, 0, 1), (0, 0, 1.2), None),
          ("mixamorig:Spine", (0, 0, 1.2), (0, 0, 1.5), "mixamorig:Hips"),
          # The clavicle is built angled up where the source's is level: a
          # difference of construction, not of pose, which must survive.
          ("mixamorig:LeftShoulder", (0.05, 0, 1.5), (0.2, 0, 1.56), "mixamorig:Spine"),
          ("mixamorig:LeftArm", (0.2, 0, 1.5), (0.55, 0, 1.15), "mixamorig:LeftShoulder"),
          ("mixamorig:LeftForeArm", (0.55, 0, 1.15), (0.83, 0, 0.87), "mixamorig:LeftArm"),
          ("mixamorig:LeftHand", (0.83, 0, 0.87), (0.93, 0, 0.77), "mixamorig:LeftForeArm")]


def bone_roll(obj, name):
    """How far the bone is spun about its own length, relative to its rest.
    Signed degrees. A Blender bone points along its local +Y, so this is the
    Y term of the quaternion taking rest to pose."""
    posed = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    bone = posed.pose.bones[name]
    world = posed.matrix_world.to_3x3()
    rest = world @ bone.bone.matrix_local.to_3x3()
    q = (rest.inverted() @ (world @ bone.matrix.to_3x3())).to_quaternion()
    return math.degrees(2.0 * math.atan2(q.y, q.w))


def build(name, bones, rolls=None):
    data = bpy.data.armatures.new(name)
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    select_only([obj])
    bpy.ops.object.mode_set(mode="EDIT")
    for bone_name, head, tail, parent in bones:
        edit = data.edit_bones.new(bone_name)
        edit.head, edit.tail = Vector(head), Vector(tail)
        if parent:
            edit.parent = data.edit_bones[parent]
    for bone_name, degrees in (rolls or {}).items():
        data.edit_bones[bone_name].roll = math.radians(degrees)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()
    return obj


def action_fcurves(action):
    """Blender 4.4+ moved F-curves into layers/slots; 5.x dropped
    action.fcurves. Read both shapes."""
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    found = []
    for layer in action.layers:
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                found.extend(bag.fcurves)
    return found


def world_delta(pose_bone):
    rest = pose_bone.bone.matrix_local.to_3x3()
    return (pose_bone.matrix.to_3x3() @ rest.inverted()).to_quaternion()


def goto(frame):
    """Seek and flush. Reading pose_bone.head straight after frame_set can
    return the previous evaluation, which silently measures the wrong frame."""
    bpy.context.scene.frame_set(frame)
    bpy.context.view_layer.update()


def limb_direction(obj, name):
    """Which way the bone points, in world space. Read through the evaluated
    depsgraph: the original object's pose lags a seek behind, which silently
    measures the previous frame. A Blender bone points along its own +Y."""
    posed = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    bone = posed.pose.bones[name]
    axis = posed.matrix_world.to_3x3() @ bone.matrix.to_3x3() @ Vector((0, 1, 0))
    return axis.normalized()


def rest_direction(obj, name):
    """Which way the bone points in its bind pose, taken from the rest matrix
    so that no pose state, stale or otherwise, can affect it."""
    bone = obj.pose.bones[name].bone
    axis = obj.matrix_world.to_3x3() @ bone.matrix_local.to_3x3() @ Vector((0, 1, 0))
    return axis.normalized()


def direction_error(a, b):
    return math.degrees(a.angle(b)) if a.length and b.length else 180.0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])

    folder = Path(tempfile.mkdtemp())
    turn = Quaternion(Vector((0, 0, 1)), math.radians(TURN_DEGREES))

    reset_scene()
    source = build("SOURCE", SOURCE)
    select_only([source])
    bpy.ops.object.mode_set(mode="POSE")
    action = bpy.data.actions.new(CLIP)
    action.use_fake_user = True
    source.animation_data_create()
    source.animation_data.action = action
    # Turn the spine as well as the arm. A retarget that ignores the parent
    # chain applies the spine's rotation to the arm a second time, so the
    # error only shows when an ancestor moves.
    spine = source.pose.bones["mixamorig:Spine"]
    spine.rotation_mode = "QUATERNION"
    for frame, degrees in ((1, 0.0), (10, 35.0), (40, 15.0)):
        twist = Quaternion(Vector((0, 1, 0)), math.radians(degrees))
        spine.rotation_quaternion = R.quat_world_to_local(spine, twist)
        spine.keyframe_insert("rotation_quaternion", frame=frame)

    bone = source.pose.bones["mixamorig:LeftArm"]
    bone.rotation_mode = "QUATERNION"
    # Sweep well past 180 degrees. Matrix.to_quaternion() returns w >= 0, so a
    # naive bake flips sign as the rotation crosses the half turn and the curve
    # then interpolates the long way round, spiking the mesh for a frame.
    sweep = [(1, 0.0), (10, TURN_DEGREES), (20, 170.0), (30, 190.0), (40, 300.0)]
    written = None
    for frame, degrees in sweep:
        spin = Quaternion(Vector((0, 0, 1)), math.radians(degrees))
        value = R.quat_world_to_local(bone, spin)
        # Author the source cleanly, the way a real exporter would, so the test
        # measures what the bake introduces rather than what the source had.
        if written is not None:
            value.make_compatible(written)
        written = value.copy()
        bone.rotation_quaternion = value
        bone.keyframe_insert("rotation_quaternion", frame=frame)
    bpy.ops.object.mode_set(mode="OBJECT")
    tracked = ("mixamorig:Spine", "mixamorig:LeftArm", "mixamorig:LeftForeArm")
    CLAVICLE = "mixamorig:LeftShoulder"
    source_rest = {n: rest_direction(source, n) for n in tracked}
    goto(SAMPLE_FRAME)
    # How far each limb travels from its own rest. The merge re-seats motion
    # on the target's rest rather than forcing the source's absolute pose, so
    # the two skeletons' limbs need not point the same way -- but they must
    # travel the same distance. Double-counting a parent shows up here.
    source_sweep = {n: direction_error(source_rest[n], limb_direction(source, n))
                    for n in tracked}
    source_aim = {n: limb_direction(source, n) for n in tracked}
    source_roll = {n: bone_roll(source, n) for n in tracked}
    source_clavicle_rest = rest_direction(source, CLAVICLE)
    # Export from the start of the range: the FBX bake follows the current
    # frame, so measuring the sweep first would shift the whole clip.
    goto(1)
    source_rest_aim = {n: limb_direction(source, n) for n in tracked}
    bpy.ops.export_scene.fbx(filepath=str(folder / f"{CLIP}.fbx"),
                             use_selection=False, add_leaf_bones=False)

    reset_scene()
    # The spine points the same way in both rigs, so rolling it here makes
    # the rest difference pure roll: a rig built with its own bone roll, which
    # the merge must keep rather than overwrite from the clip.
    target = build("TARGET", TARGET, rolls={"mixamorig:Spine": TARGET_SPINE_ROLL})
    target_rest = {n: rest_direction(target, n) for n in tracked}
    clavicle_rest = rest_direction(target, CLAVICLE)
    made = R.add_gesture_actions(target, folder)

    report = {"made": made, "bones": [], "rotation_only": True,
              "turn_degrees": TURN_DEGREES,
              # Anything the FBX import left behind would be exported as a
              # clip targeting the source skeleton, so the merge must clean up
              # after itself. Only the rig's own actions may remain.
              "actions_left": sorted(a.name for a in bpy.data.actions)}
    if made:
        merged = bpy.data.actions[made[0]]
        paths = [fc.data_path for fc in action_fcurves(merged)]
        report["bones"] = sorted({p.split('"')[1] for p in paths})
        report["curves"] = len(paths)
        report["rotation_only"] = all(p.endswith(".rotation_quaternion") for p in paths)
        target.animation_data_create()
        target.animation_data.action = merged
        # The bake maps source frames onto output frames one for one.
        goto(SAMPLE_FRAME)
        report["source_sweep_degrees"] = source_sweep
        # The clip's pose is reproduced outright, so both skeletons' limbs
        # point the same way however much their rest poses differ.
        report["aim_error_degrees"] = {
            n: direction_error(source_aim[n], limb_direction(target, n))
            for n in tracked}
        report["roll_error_degrees"] = {
            n: abs(source_roll[n] - bone_roll(target, n)) for n in tracked}
        report["clavicle_build_difference_degrees"] = direction_error(
            clavicle_rest, source_clavicle_rest)
        goto(1)
        # Measured at the clip's rest frame, where the spine it hangs from is
        # neutral, so this is the clavicle's own angle and not inherited
        # motion. It must still be the angle this rig was built with.
        report["clavicle_kept_degrees"] = direction_error(
            clavicle_rest, limb_direction(target, CLAVICLE))
        report["rest_frame_aim_error_degrees"] = {
            n: direction_error(source_rest_aim[n], limb_direction(target, n))
            for n in tracked}
        goto(1)
        report["rest_degrees"] = math.degrees(
            world_delta(target.pose.bones["mixamorig:LeftArm"]).angle)
        # Walk the baked curve itself: every key must sit on the same
        # hemisphere as the one before it, and no single frame may jump far.
        curves = {fc.array_index: fc for fc in action_fcurves(merged)
                  if fc.data_path == 'pose.bones["mixamorig:LeftArm"].rotation_quaternion'}
        keys = len(curves[0].keyframe_points) if curves else 0
        worst_dot, worst_step = 1.0, 0.0
        for index in range(1, keys):
            a = Quaternion([curves[i].keyframe_points[index - 1].co[1] for i in range(4)])
            b = Quaternion([curves[i].keyframe_points[index].co[1] for i in range(4)])
            worst_dot = min(worst_dot, a.dot(b))
            worst_step = max(worst_step, math.degrees(a.rotation_difference(b).angle))
        report["baked_keys"] = keys
        report["worst_dot"] = worst_dot
        report["worst_step_degrees"] = worst_step
    args.out.write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
