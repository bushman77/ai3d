import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from ai3d.architecture.cli import import_kit


class ArchitectureTests(unittest.TestCase):
    def test_invalid_names_and_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "kit.gltf"
            source.write_text("{}")
            for name in ("../bad", "a/b", "", "."):
                with self.assertRaises(RuntimeError):
                    import_kit(source, name, output_root=tmp)
            with self.assertRaises(RuntimeError):
                import_kit(Path(tmp) / "missing.glb", "kit", output_root=tmp)

    def test_existing_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "kit.gltf"
            source.write_text("{}")
            target = Path(tmp) / "kit"
            target.mkdir()
            (target / "keep").write_text("original")
            with self.assertRaises(RuntimeError):
                import_kit(source, "kit", output_root=tmp)
            self.assertEqual((target / "keep").read_text(), "original")

    @unittest.skipUnless(os.environ.get("AI3D_BLENDER") or shutil.which("blender"),
                         "Blender not installed")
    def test_grouped_meshes_are_exported_with_normalized_bounds(self):
        blender = os.environ.get("AI3D_BLENDER", "blender")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.glb"
            script = root / "fixture.py"
            script.write_text(
                "import bpy\n"
                "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
                "parent = bpy.data.objects.new('SM_Test', None)\n"
                "bpy.context.collection.objects.link(parent)\n"
                "parent.location = (10, 20, 30)\n"
                "for x in (0, 4):\n"
                "    bpy.ops.mesh.primitive_cube_add(size=2)\n"
                "    obj = bpy.context.object\n"
                "    obj.parent = parent\n"
                "    obj.location = (x, 0, 1)\n"
                "bpy.context.view_layer.update()\n"
                f"bpy.ops.export_scene.gltf(filepath={str(source)!r}, export_format='GLB')\n"
            )
            subprocess.run([blender, "--background", "--factory-startup",
                            "--python-exit-code", "1", "--python", str(script), "--"],
                           check=True)
            result = import_kit(source, "test", blender=blender, group_parent=True,
                                includes=["SM_*"], output_root=root / "out")
            manifest = json.loads((result / "manifest.json").read_text())
            self.assertEqual(len(manifest["modules"]), 1)
            module = manifest["modules"][0]
            self.assertEqual(len(module["source_meshes"]), 2)
            self.assertEqual(module["triangles"], 24)
            for actual, expected in zip(module["dimensions_xyz"], [6, 2, 2]):
                self.assertAlmostEqual(actual, expected, places=4)
            for actual, expected in zip(module["bounds_min_xyz"], [-3, -1, 0]):
                self.assertAlmostEqual(actual, expected, places=4)
            self.assertEqual(module["glb"]["triangles"], 24)
            self.assertTrue((result / "catalogue.blend").is_file())
