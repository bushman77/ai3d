import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from ai3d.architecture.assembly import assemble
from ai3d.architecture.settlement import export_layout


class SettlementSceneTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("AI3D_BLENDER") or shutil.which("blender"),
                         "Blender not installed")
    def test_full_scene_preserves_source_and_exports_infrastructure(self):
        blender = os.environ.get("AI3D_BLENDER","blender")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"manifest.json").write_text(json.dumps({
                "schema":"ai3d.architecture.v1","modules":[]}))
            blueprint = root/"unit.json"
            blueprint.write_text(json.dumps({"schema":"ai3d.building.v1","parts":[
                {"id":"base","kind":"box","size":[2,2,.2],"position":[0,0,0]}]}))
            family = root/"family"
            asset = assemble(blueprint,root,"unit",blender=blender,output_root=family)
            source = asset/"building.glb"
            original = source.read_bytes()
            (family/"family.json").write_text(json.dumps({
                "schema":"ai3d.building.family.report.v1",
                "buildings":[{"id":"unit","file":"unit/building.glb"}]}))
            layout = root/"layout.json"
            layout.write_text(json.dumps({"schema":"ai3d.settlement.v1",
                "buildings":[{"id":"one","building":"unit","position":[-5,0,0]},
                             {"id":"two","building":"unit","position":[5,0,0],"yaw_deg":90}],
                "infrastructure":[{"id":"road","kind":"road","size":[2,10,.1],"position":[0,0,0]},
                                  {"id":"walk","kind":"path","size":[3,1,.1],"position":[2,0,0]},
                                  {"id":"pad","kind":"landing_pad","size":[4,4,.2],"position":[0,8,0]},
                                  {"id":"utility","kind":"utility","size":[3,3,.2],"position":[0,-8,0]},
                                  {"id":"lamp","kind":"light","size":[.2,.2,3],"position":[2,2,0]}]}))
            dest = export_layout(layout,family,"scene",scene=True,blender=blender,output_root=root/"out")
            report = json.loads((dest/"scene_report.json").read_text())
            self.assertEqual(report["building_instances"],2)
            self.assertEqual(report["building_triangles"],24)
            self.assertEqual(report["infrastructure_items"],5)
            self.assertEqual(report["preview_lights"],1)
            self.assertGreater(report["infrastructure_glb"]["triangles"],60)
            self.assertTrue((dest/"settlement.blend").is_file())
            self.assertEqual(source.read_bytes(),original)
            with self.assertRaises(RuntimeError):
                export_layout(layout,family,"scene",scene=True,blender=blender,output_root=root/"out")
