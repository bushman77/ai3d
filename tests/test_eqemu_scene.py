"""Host tests; optional real Blender integration when AI3D_BLENDER is set."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from ai3d.export.eqemu.scene import export_scene


class SceneTests(unittest.TestCase):
    def test_bad_scene_and_scale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                export_scene(root/"out", root/"absent.blend", "test")
            with self.assertRaises(ValueError):
                export_scene(root/"out", root/"absent.blend", "test", scale=0)

    @unittest.skipUnless(os.environ.get("AI3D_BLENDER") or shutil.which("blender"),
                         "Blender not available")
    def test_blender_cube(self):
        blender = os.environ.get("AI3D_BLENDER") or shutil.which("blender")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scene = root/"cube.blend"
            script = ("import bpy; bpy.ops.object.select_all(action='SELECT'); "
                      "bpy.ops.object.delete(use_global=False); "
                      "bpy.ops.mesh.primitive_cube_add(size=2, location=(3,4,5)); "
                      f"bpy.ops.wm.save_as_mainfile(filepath={str(scene)!r})")
            subprocess.run([blender, "--background", "--factory-startup",
                            "--python-exit-code", "1", "--python-expr", script],
                           check=True, capture_output=True, timeout=90)
            source, report = export_scene(root/"source", scene, "test", blender, 2)
            self.assertEqual(report["triangles"], 12)
            self.assertEqual(report["bounds_min"], [-10,4,8])
            self.assertEqual(report["bounds_max"], [-6,8,12])
            obj = (source/"test.obj").read_text()
            self.assertEqual(sum(line.startswith("f ") for line in obj.splitlines()), 12)
            self.assertEqual(json.loads((source/"geometry.json").read_text())["triangles"], 12)

    @unittest.skipUnless(os.environ.get("AI3D_BLENDER") or shutil.which("blender"),
                         "Blender not available")
    def test_diffuse_materials(self):
        blender = os.environ.get("AI3D_BLENDER") or shutil.which("blender")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scene = root/"materials.blend"
            script = ("import bpy; bpy.ops.object.select_all(action='SELECT'); "
                      "bpy.ops.object.delete(use_global=False); "
                      "bpy.ops.mesh.primitive_cube_add(); obj=bpy.context.object; "
                      "mat=bpy.data.materials.new('solid'); mat.use_nodes=True; "
                      "mat.node_tree.nodes.get('Principled BSDF').inputs['Base Color'].default_value=(.2,.4,.6,1); "
                      "obj.data.materials.append(mat); "
                      "mat2=bpy.data.materials.new('image'); mat2.use_nodes=True; "
                      "img=bpy.data.images.new('test_image',width=16,height=16); img.generated_color=(.8,.1,.1,1); "
                      "img.pack(); tex=mat2.node_tree.nodes.new('ShaderNodeTexImage'); tex.image=img; "
                      "mat2.node_tree.links.new(tex.outputs['Color'],mat2.node_tree.nodes.get('Principled BSDF').inputs['Base Color']); "
                      "obj.data.materials.append(mat2); obj.data.polygons[0].material_index=1; "
                      f"bpy.ops.wm.save_as_mainfile(filepath={str(scene)!r})")
            subprocess.run([blender, "--background", "--factory-startup",
                            "--python-exit-code", "1", "--python-expr", script],
                           check=True, capture_output=True, timeout=90)
            source, report = export_scene(root/"source", scene, "test", blender, 2, "diffuse")
            self.assertEqual(report["triangles"], 12)
            self.assertEqual(report["material_count"], 2)
            self.assertEqual(len(report["textures"]), 2)
            self.assertEqual({row["kind"] for row in report["material_inventory"]}, {"solid", "image"})
            for texture in report["textures"]:
                self.assertTrue((source/texture).read_bytes().startswith(b"\x89PNG"))
            self.assertIn("usemtl mat_0001", (source/"test.obj").read_text())
