import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from ai3d.architecture.assembly import assemble, plan
from ai3d.architecture.details import expand


class DetailTests(unittest.TestCase):
    def test_rotation_and_names(self):
        children = expand([{"id":"utility","kind":"detail","detail":"cabinet",
                            "position":[3,4,1],"yaw_deg":90}])
        door = next(p for p in children if p["id"] == "utility_door")
        self.assertAlmostEqual(door["position"][0], 3.36)
        self.assertAlmostEqual(door["position"][1], 4)
        self.assertAlmostEqual(door["position"][2], 1.12)
        self.assertEqual(len({p["id"] for p in children}), len(children))

    def test_unknown_detail(self):
        with self.assertRaises(RuntimeError):
            expand([{"id":"x","kind":"detail","detail":"missing","position":[0,0,0]}])

    @unittest.skipUnless(os.environ.get("AI3D_BLENDER") or shutil.which("blender"),
                         "Blender not installed")
    def test_detail_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "manifest.json").write_text(json.dumps({
                "schema":"ai3d.architecture.v1","modules":[]}))
            bp = root / "test.json"
            bp.write_text(json.dumps({"schema":"ai3d.building.v1","parts":[
                {"id":"vent","kind":"detail","detail":"hvac","position":[0,0,0]},
                {"id":"sign","kind":"detail","detail":"sign","label":"TERMINAL","position":[0,-2,0]},
                {"id":"ramp","kind":"detail","detail":"ramp","position":[0,-4,0]}
            ]}))
            self.assertIsNone(plan(bp, root)["expected_triangles"])
            result = assemble(bp, root, "test", blender=os.environ.get("AI3D_BLENDER","blender"),
                              output_root=root / "out")
            report = json.loads((result / "report.json").read_text())
            self.assertEqual(report["part_triangles"]["ramp_slope"], 8)
            self.assertEqual(report["part_triangles"]["vent_fan_a"], 60)
            self.assertGreater(report["part_triangles"]["sign_letters"], 0)
            self.assertEqual(report["glb"]["triangles"], report["triangles"])
