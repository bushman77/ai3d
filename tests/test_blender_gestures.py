"""Merging Mixamo clips onto the rig, run in real Blender.

Skipped unless Blender is available: set AI3D_BLENDER=/path/to/blender or
have `blender` on PATH. CI uses a wrapper around the `bpy` pip package.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

BLENDER = os.environ.get("AI3D_BLENDER") or shutil.which("blender")
FIXTURE = Path(__file__).with_name("blender_gestures_fixture.py")


@unittest.skipUnless(BLENDER, "Blender not available")
class GestureMergeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        out = cls.dir / "gestures.json"
        result = subprocess.run(
            [BLENDER, "--background", "--factory-startup", "--python", str(FIXTURE),
             "--", "--out", str(out)],
            capture_output=True, text=True, timeout=900)
        if not out.is_file():
            raise AssertionError(result.stdout[-3000:] + result.stderr[-3000:])
        cls.report = json.loads(out.read_text())

    def test_the_clip_is_named_after_its_file(self):
        self.assertEqual(self.report["made"], ["brush_shoulder"])

    def test_bones_the_skeleton_lacks_are_dropped(self):
        bones = self.report["bones"]
        self.assertTrue(bones, "the merged clip drives no bones")
        self.assertNotIn("mixamorig:LeftHandIndex1", bones,
                         "this rig has no fingers; Mixamo's finger curves must be dropped")
        self.assertIn("mixamorig:LeftArm", bones)

    def test_only_rotation_is_taken(self):
        # Translation would move an attendant off the spot the server gave it.
        self.assertTrue(self.report["rotation_only"])

    def test_limbs_point_where_the_source_pointed(self):
        # The clip's pose is reproduced outright rather than re-seated on this
        # rig's rest. Re-seating adds the rest difference to every frame,
        # which swings the arms behind the back and across the body.
        for name, error in self.report["aim_error_degrees"].items():
            self.assertLess(error, 2.0, f"{name} points {error:.1f} degrees off")

    def test_the_pose_is_reproduced_at_the_clip_start_too(self):
        # Not only at the sampled frame: an offset showing at the clip's rest
        # would leave the character standing wrong between gestures.
        for name, error in self.report["rest_frame_aim_error_degrees"].items():
            self.assertLess(error, 2.0,
                            f"{name} points {error:.1f} degrees off at the clip start")


    def test_a_moving_parent_is_not_applied_twice(self):
        # The spine turns in this clip. Writing absolute orientations into
        # bone-local rotations gives every child its ancestors' rotation a
        # second time, which wrings the upper body. The forearm is three
        # joints down, so it compounds most there.
        sweeps = self.report["source_sweep_degrees"]
        self.assertGreater(sweeps["mixamorig:Spine"], 5.0,
                           "the fixture must actually move the parent")
        self.assertLess(self.report["aim_error_degrees"]["mixamorig:LeftForeArm"], 2.0,
                        "a bone below the animated spine points the wrong way; "
                        "the parent chain is being counted more than once")

    def test_the_clavicle_keeps_the_angle_the_rig_was_built_with(self):
        # An A-pose and a T-pose differ at the shoulder joint, so the clip
        # owns the arm. The clavicle rests the same under either convention,
        # so a difference there is construction and must survive -- swinging
        # it to the source's angle slings the shoulders low.
        built = self.report["clavicle_build_difference_degrees"]
        self.assertGreater(built, 5.0, "the fixture must differ at the clavicle")
        self.assertLess(self.report["clavicle_kept_degrees"], 2.0,
                        "the clavicle was swung to the clip's rest angle")

    def test_the_rig_keeps_its_own_bone_roll(self):
        # The target's spine is built with a 30 degree roll the source does
        # not have. Which way a bone points is the clip's to set; how it is
        # rolled about its own length is this rig's, and overwriting it spins
        # the mesh around the limb -- the clavicles show it as shoulders
        # rotated forward.
        self.assertLess(self.report["roll_error_degrees"]["mixamorig:Spine"], 2.0,
                        "the clip's bone roll overwrote the rig's own")

    def test_the_import_leaves_no_stray_actions(self):
        # Blender's FBX importer sets a fake user on imported actions, so a
        # refcount check never removes them and they reach the exported GLB
        # as clips driving bones this skeleton does not have.
        self.assertEqual(self.report["actions_left"], ["brush_shoulder"],
                         "the imported clip's own action was left behind")

    def test_keys_never_flip_hemisphere(self):
        # q and -q are the same rotation, but a sign flip between keys makes
        # Blender interpolate the long way round, which spikes the mesh.
        self.assertGreater(self.report["baked_keys"], 1)
        self.assertGreaterEqual(self.report["worst_dot"], 0.0,
                                "a baked key flipped to the opposite hemisphere")

    def test_no_single_frame_spins_the_bone(self):
        # The source sweeps smoothly through a full turn, so no one frame
        # should carry a large jump however far the total rotation goes.
        self.assertLess(self.report["worst_step_degrees"], 90.0)


if __name__ == "__main__":
    unittest.main()
