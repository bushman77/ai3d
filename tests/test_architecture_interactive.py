import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from ai3d.architecture.assembly import assemble, plan
from ai3d.architecture.settlement import export_layout


class InteractiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/"manifest.json").write_text(json.dumps({
            "schema":"ai3d.architecture.v1","modules":[]}))
        self.blueprint = self.root/"door.json"
        self.blueprint.write_text(json.dumps({"schema":"ai3d.building.v1",
            "weathered_native":True,"parts":[
                {"id":"door","kind":"box","size":[1,.2,2],"position":[0,0,0],
                 "yaw_deg":90,"slide":{"group":"entry","travel":[2,0,0],"seconds":1},
                 "collision":True},
                {"id":"desk","kind":"detail","detail":"reception_desk","position":[3,3,0]}
            ]}))

    def test_slide_and_furniture_plan(self):
        p = plan(self.blueprint,self.root)
        self.assertAlmostEqual(p["parts"][0]["slide"]["travel"][1],2)
        self.assertTrue(p["weathered_native"])
        self.assertGreater(len(p["parts"]),2)

    @unittest.skipUnless(os.environ.get("AI3D_BLENDER") or shutil.which("blender"),
                         "Blender not installed")
    def test_animated_export(self):
        target = assemble(self.blueprint,self.root,"interactive",
                          blender=os.environ.get("AI3D_BLENDER","blender"),output_root=self.root/"out")
        data = json.loads((target/"interactions.json").read_text())
        self.assertEqual(data["doors"][0]["clip"],"door_open")
        self.assertEqual(data["collision_candidates"][0]["door_group"],"entry")
        self.assertGreater(json.loads((target/"report.json").read_text())["glb"]["images"],0)

    def test_settlement_overlap(self):
        asset = self.root/"building.glb"
        asset.touch()
        (self.root/"report.json").write_text(json.dumps({
            "bounds_min_xyz":[-1,-1,0],"bounds_max_xyz":[1,1,3]}))
        (self.root/"family.json").write_text(json.dumps({
            "schema":"ai3d.building.family.report.v1","buildings":[{"id":"unit","file":"building.glb"}]}))
        layout = self.root/"layout_input.json"
        entries = [{"id":"a","building":"unit","position":[0,0,0]},
                   {"id":"b","building":"unit","position":[.5,0,0]}]
        layout.write_text(json.dumps({"schema":"ai3d.settlement.v1","buildings":entries}))
        with self.assertRaises(RuntimeError):
            export_layout(layout,self.root,"overlap",output_root=self.root/"out")
        entries[1]["position"]=[3,0,0]
        layout.write_text(json.dumps({"schema":"ai3d.settlement.v1","buildings":entries}))
        target = export_layout(layout,self.root,"valid",output_root=self.root/"out")
        self.assertEqual(len(json.loads((target/"layout.json").read_text())["buildings"]),2)
