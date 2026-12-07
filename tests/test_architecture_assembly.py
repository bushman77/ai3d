import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from ai3d.architecture.assembly import assemble, plan


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.kit = self.root / "kit"
        self.kit.mkdir()
        (self.kit / "manifest.json").write_text(json.dumps({
            "schema": "ai3d.architecture.v1", "modules": []}))
        self.blueprint = self.root / "blueprint.json"
        self.parts = [
            {"id":"first","kind":"box","size":[2,2,2],"position":[3,4,0],"yaw_deg":90},
            {"id":"second","kind":"box","size":[2,2,2],"yaw_deg":90,
             "attach":{"to":"first","target_point":[1,0,0],"point":[-1,0,0]}}]

    def write(self):
        self.blueprint.write_text(json.dumps({"schema":"ai3d.building.v1","parts":self.parts}))

    def test_rotated_attachment(self):
        self.write()
        p = plan(self.blueprint, self.kit)
        for actual, expected in zip(p["parts"][1]["position"], [3,6,0]):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(p["expected_triangles"], 24)

    def test_invalid_attachment(self):
        self.parts[1]["attach"]["to"] = "missing"
        self.write()
        with self.assertRaises(RuntimeError):
            plan(self.blueprint, self.kit)

    def test_duplicate_id(self):
        self.parts[1]["id"] = "first"
        self.write()
        with self.assertRaises(RuntimeError):
            plan(self.blueprint, self.kit)

    @unittest.skipUnless(os.environ.get("AI3D_BLENDER") or shutil.which("blender"),
                         "Blender not installed")
    def test_blender_export(self):
        self.write()
        result = assemble(self.blueprint, self.kit, "test",
                          blender=os.environ.get("AI3D_BLENDER", "blender"),
                          output_root=self.root / "out")
        report = json.loads((result / "report.json").read_text())
        self.assertEqual(report["glb"]["triangles"], 24)
        for actual, expected in zip(report["dimensions_xyz"], [2,4,2]):
            self.assertAlmostEqual(actual, expected, places=4)
        self.assertTrue((result / "building.blend").is_file())
