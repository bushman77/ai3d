"""Runs the real Blender stages on a generated mannequin.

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

from ai3d.blender.commands import blender_command
from ai3d.export.validation import readable_glb
from ai3d.repair_character import repair

BLENDER = os.environ.get("AI3D_BLENDER") or shutil.which("blender")
FIXTURE = Path(__file__).with_name("blender_fixture.py")


def gltf_json(path):
    import struct
    data = Path(path).read_bytes()
    length = struct.unpack("<I", data[12:16])[0]
    return json.loads(data[20:20 + length])


def blender(script_cmd):
    result = subprocess.run(script_cmd, capture_output=True, text=True, timeout=900)
    if result.returncode != 0:
        raise AssertionError(result.stdout[-3000:] + result.stderr[-3000:])
    return result.stdout


@unittest.skipUnless(BLENDER, "Blender not available (set AI3D_BLENDER)")
class BlenderStageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        for name, extra in (("mannequin-y", ["--face", "-y"]), ("mannequin+y", ["--face", "+y"]),
                            ("wide_tpose", ["--hips", "wide", "--pose", "t"]),
                            ("steep_apose", ["--arm-drop", "65"])):
            out = cls.dir / f"{name}.glb"
            blender([BLENDER, "--background", "--factory-startup", "--python-exit-code", "1",
                     "--python", str(FIXTURE), "--", str(out), *extra])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def stage(self, script, args):
        return blender(blender_command(BLENDER, script, [str(a) for a in args]))

    def stats(self, name):
        return json.loads((self.dir / name).read_text())

    def test_full_chain(self):
        src = self.dir / "mannequin-y.glb"
        pm, game, rigged = (self.dir / n for n in ("pm.glb", "game.glb", "rigged.glb"))
        self.stage("prepaint.py", ["--input", src, "--output", pm, "--target-faces", 2000,
                                   "--stats", self.dir / "pm.json"])
        self.assertLessEqual(self.stats("pm.json")["output_triangles"], 2000)

        self.stage("retopo_bake.py", ["--input", src, "--output", game, "--target-faces", 2500,
                                      "--texture-size", 256, "--samples", 1,
                                      "--stats", self.dir / "game.json"])
        g = self.stats("game.json")
        self.assertEqual(set(g["baked"]), {"basecolor", "normal", "roughness"})
        self.assertEqual(g["low_pieces"], 1)
        self.assertEqual(g["shape_pieces"], 1)
        self.assertGreater(g["head_uv_share"], 0.15)  # head boost on
        self.assertGreater(g["hand_uv_share"], 0.0)
        self.assertGreater(g["source_gutters_filled"]["fixture_albedo"], 0.1)
        if g["method"] == "quadriflow":
            self.assertGreater(g["low_quads_fraction"], 0.95)
        self.assertLess(g["surface_error_mean"], 0.01)
        info = readable_glb(game, need_texture=True)
        self.assertEqual(info["images"], 3)

        self.stage("rig.py", ["--input", game, "--output", rigged, "--stats", self.dir / "rig.json"])
        r = self.stats("rig.json")
        self.assertEqual(r["weight_method"], "heat")
        self.assertLess(r["unweighted_after_heat_fraction"], 0.02)
        self.assertEqual(r["unweighted_final"], 0)
        self.assertLessEqual(r["max_influences"], 4)
        self.assertEqual(r["deform_bones"], 22)
        self.assertEqual(r["deform_bones_without_vertices"], [])
        self.assertFalse(r["turned_to_face_minus_y"])
        self.assertEqual(r["arm_leak"], 0.0)
        self.assertTrue(rigged.with_suffix(".blend").is_file())
        self.assertEqual(r["actions"], ["idle", "ai3d_pose_test"])
        self.assertGreaterEqual(r["idle_arm_angle_deg"], 12.0)
        names = [anim["name"] for anim in gltf_json(rigged)["animations"]]
        self.assertIn("idle", names)

        self.stage("quality.py", ["--mesh", rigged, "--stats", self.dir / "q.json",
                                  "--previews", self.dir, "--preview-size", "96", "--frames", "20"])
        q = self.stats("q.json")
        self.assertEqual(q["mesh"]["pieces"], 1)
        self.assertEqual(q["mesh"]["boundary_edges"], 0)
        self.assertEqual(q["rig"]["bones"], 25)
        for view in ("front", "left", "back", "right", "face", "face_threequarter",
                     "face_left", "face_back", "face_right", "left_hand", "right_hand"):
            image = f"{rigged.stem}_{view}.png"
            self.assertIn(image, q["previews"])
            self.assertTrue((self.dir / image).is_file())
        self.assertAlmostEqual(q["mesh"]["size_m"][2], 1.74, delta=0.05)

    def test_decimated_triangle_mesh_still_gets_heat_weights(self):
        # Regression: glTF splits vertices at UV seams; heat weighting failed on
        # 100% of vertices for decimated meshes until the rig stage welded them.
        src = self.dir / "mannequin-y.glb"
        game, rigged = self.dir / "dec_game.glb", self.dir / "dec_rigged.glb"
        self.stage("retopo_bake.py", ["--input", src, "--output", game, "--method", "decimate",
                                      "--target-faces", 4000, "--texture-size", 128, "--samples", 1])
        self.stage("rig.py", ["--input", game, "--output", rigged, "--no-test-animation",
                              "--stats", self.dir / "dec_rig.json"])
        r = self.stats("dec_rig.json")
        self.assertLess(r["unweighted_after_heat_fraction"], 0.02)
        self.assertEqual(r["unweighted_final"], 0)

    def test_wide_hips_do_not_pull_the_shoulders_down(self):
        # Regression (Mara): hips wider than the chest were averaged into the
        # shoulder joint, so the arm bones sat by the hips and moved them.
        src = self.dir / "wide_tpose.glb"
        game, rigged = self.dir / "wide_game.glb", self.dir / "wide_rigged.glb"
        self.stage("retopo_bake.py", ["--input", src, "--output", game, "--target-faces", 3000,
                                      "--texture-size", 128, "--samples", 1])
        self.stage("rig.py", ["--input", game, "--output", rigged, "--no-test-animation",
                              "--stats", self.dir / "wide_rig.json"])
        r = self.stats("wide_rig.json")
        # fixture shoulders at 1.40 m of 1.74 m = 0.80
        self.assertAlmostEqual(r["shoulder_height_fraction"], 0.80, delta=0.03)
        self.assertLess(r["arm_leak_before_trim"], 0.05)
        self.assertEqual(r["arm_leak"], 0.0)

    def test_steep_a_pose_shoulders(self):
        # Regression (Ilya): arms hanging at ~55-65 degrees sit so close to the
        # torso that the shoulders were placed at 0.62 of the height.
        game, rigged = self.dir / "steep_game.glb", self.dir / "steep_rigged.glb"
        self.stage("retopo_bake.py", ["--input", self.dir / "steep_apose.glb", "--output", game,
                                      "--target-faces", 3000, "--texture-size", 128,
                                      "--samples", 1])
        self.stage("rig.py", ["--input", game, "--output", rigged, "--no-test-animation",
                              "--stats", self.dir / "steep_rig.json"])
        r = self.stats("steep_rig.json")
        self.assertAlmostEqual(r["shoulder_height_fraction"], 0.80, delta=0.035)
        self.assertEqual(r["arm_leak"], 0.0)

    def test_views_are_projected_sharper_than_paint3d(self):
        views = self.dir / "views"
        views.mkdir(exist_ok=True)
        blender([BLENDER, "--background", "--factory-startup", "--python-exit-code", "1",
                 "--python", str(Path(__file__).with_name("blender_views.py")), "--",
                 str(self.dir / "wide_tpose.glb"), str(views)])
        blurry = views / "blurry.glb"
        common = ["--input", blurry, "--target-faces", 2500, "--texture-size", 512,
                  "--samples", 1, "--image-format", "AUTO"]
        self.stage("retopo_bake.py", [*common, "--output", self.dir / "plain.glb",
                                      "--stats", self.dir / "plain.json"])
        args = [a for k in ("front", "back", "left", "right")
                for a in ("--view", f"{k}={views / f'view_{k}.png'}")]
        self.stage("retopo_bake.py", [*common, *args, "--output", self.dir / "proj.glb",
                                      "--stats", self.dir / "proj.json"])
        projected = {v["view"]: v for v in self.stats("proj.json")["projected_views"]}
        self.assertEqual(projected["left"]["camera"], [1.0, 0.0, 0.0])
        self.assertEqual(projected["right"]["camera"], [-1.0, 0.0, 0.0])
        self.assertGreater(projected["front"]["head_detail_vertices"], 0)
        for angle in ("left", "right", "back"):
            self.assertEqual(projected[angle]["head_detail_vertices"], 0)
        for v in projected.values():
            self.assertGreater(v["outline_match"], 0.9)

        def sharpness(png):
            # mean absolute neighbour difference of the baked colour
            # mean neighbour difference inside painted areas only (island borders
            # against the empty background are excluded with an eroded mask)
            code = (
                "import bpy,numpy as n;i=bpy.data.images.load(%r);"
                "p=n.array(i.pixels[:]).reshape(i.size[1],i.size[0],4)[...,:3];"
                "m=p.max(axis=2)>0.02\n"
                "for _ in range(3): m=m&n.roll(m,1,0)&n.roll(m,-1,0)&n.roll(m,1,1)&n.roll(m,-1,1)\n"
                "d=n.abs(n.diff(p,axis=1)).sum(axis=2);mm=m[:,1:]&m[:,:-1]\n"
                "print('SHARP',float(d[mm].mean()))" % str(png))
            out = blender([BLENDER, "--background", "--factory-startup", "--python-expr", code])
            return float(out.split("SHARP", 1)[1].split()[0])

        plain = sharpness(self.dir / "plain_textures" / "basecolor.png")
        proj = sharpness(self.dir / "proj_textures" / "basecolor.png")
        self.assertLess(plain, 0.01, "grey source bakes flat")
        self.assertGreater(proj, 0.03, f"projected views carry the checker detail ({proj})")

    def test_repair_keeps_skin_clips_and_original_files(self):
        home = self.dir / "pilot"
        home.mkdir()
        painted = home / "05_painted.glb"
        game = home / "06_game.glb"
        rig = home / "07_rigged.glb"
        shutil.copyfile(self.dir / "mannequin-y.glb", painted)
        blender([BLENDER, "--background", "--factory-startup", "--python-exit-code", "1",
                 "--python", str(Path(__file__).with_name("blender_views.py")), "--",
                 str(painted), str(home)])
        (home / "view_front.png").rename(home / "02_hd_cutout_front.png")
        self.stage("retopo_bake.py", ["--input", painted, "--output", game, "--target-faces",
                                      2000, "--texture-size", 256, "--samples", 1])
        self.stage("rig.py", ["--input", game, "--output", rig])
        original = {path: path.read_bytes() for path in (painted, game, rig)}
        (self.dir / "pilot_repaired").mkdir()
        out = repair(home, BLENDER, "hd", home / "view_right.png")
        self.assertEqual(out.name, "pilot_repaired_2")
        for path, content in original.items():
            self.assertEqual(path.read_bytes(), content)
        for path in (game, rig):
            new = out / path.name
            a, b = gltf_json(path), gltf_json(new)
            for key in ("meshes", "accessors", "skins", "animations", "nodes"):
                self.assertEqual(a.get(key), b.get(key))

            def buffers(file, doc):
                data = file.read_bytes()
                payload = data[28 + int.from_bytes(data[12:16], "little"):]
                return [payload[v.get("byteOffset", 0):][:v["byteLength"]]
                        for v in doc["bufferViews"]]

            tex = a["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
            base = a["images"][a["textures"][tex]["source"]]["bufferView"]
            old, updated = buffers(path, a), buffers(new, b)
            self.assertEqual([i for i in range(len(old)) if old[i] != updated[i]], [base])
        self.stage("quality.py", ["--mesh", out / rig.name, "--stats", out / "check.json"])
        self.assertEqual(json.loads((out / "check.json").read_text())["rig"]["bones"], 25)

    def test_backwards_character_is_turned(self):
        src = self.dir / "mannequin+y.glb"
        game, rigged = self.dir / "back_game.glb", self.dir / "back_rigged.glb"
        self.stage("retopo_bake.py", ["--input", src, "--output", game, "--target-faces", 1500,
                                      "--texture-size", 128, "--samples", 1])
        self.stage("rig.py", ["--input", game, "--output", rigged, "--no-test-animation",
                              "--stats", self.dir / "back_rig.json"])
        r = self.stats("back_rig.json")
        self.assertTrue(r["turned_to_face_minus_y"])
        self.assertIsNone(r["test_action"])
        self.assertEqual(r["actions"], ["idle"])


if __name__ == "__main__":
    unittest.main()
