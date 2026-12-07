import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ai3d.architecture.family import build_family, family_plan
from ai3d.config import REPO_ROOT


class FamilyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.kit = self.root / "kit"
        (self.kit / "modules").mkdir(parents=True)
        ids = ["sm_c_wall_x_002_5", "sm_c_wall_x_009_12", "sm_c_wall_x_003_6",
               "sm_c_wall_x_005_9", "sm_door_frame_20", "sm_glass_wall_frame_17",
               "sm_glass_wall_18"]
        modules = []
        for ident in ids:
            file = f"modules/{ident}.glb"
            (self.kit / file).touch()
            modules.append({"id": ident, "file": file, "triangles": 12})
        (self.kit / "manifest.json").write_text(json.dumps({
            "schema": "ai3d.architecture.v1", "modules": modules}))
        self.family = REPO_ROOT / "examples/architecture/continental_gateway_family.json"

    def test_example_family_preflight(self):
        result = family_plan(self.family, self.kit)
        self.assertEqual(len(result), 6)
        self.assertEqual(len({p["id"] for p in result}), 6)
        self.assertTrue(all(p["parts"] > 20 and p["text_parts"] >= 1 for p in result))

    def test_no_publication_if_build_fails(self):
        with patch("ai3d.architecture.family.assemble", side_effect=RuntimeError("failed")):
            with self.assertRaises(RuntimeError):
                build_family(self.family, self.kit, "failed", output_root=self.root)
        self.assertFalse((self.root / "failed").exists())

    def test_successful_batch_publication(self):
        def fake(blueprint, kit, ident, *, blender, output_root):
            dest = output_root / ident
            dest.mkdir()
            (dest / "report.json").write_text(json.dumps({
                "dimensions_xyz": [1,2,3], "triangles": 12, "glb": {"bytes": 100}}))
            return dest
        with patch("ai3d.architecture.family.assemble", side_effect=fake):
            dest = build_family(self.family, self.kit, "good", output_root=self.root)
        self.assertEqual(len(json.loads((dest / "family.json").read_text())["buildings"]), 6)
        with self.assertRaises(RuntimeError):
            build_family(self.family, self.kit, "good", output_root=self.root)

    def test_reject_duplicate_id(self):
        bp = self.root / "bp.json"
        bp.write_text("{}")
        family = self.root / "family.json"
        family.write_text(json.dumps({"schema":"ai3d.building.family.v1","buildings":[
            {"id":"duplicate","blueprint":"bp.json"},
            {"id":"duplicate","blueprint":"bp.json"}]}))
        with self.assertRaises(RuntimeError):
            family_plan(family, self.kit)
