import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from ai3d.architecture.assembly import assemble
from ai3d.architecture.game_pack import build_pack, glb_stats
from ai3d.architecture.settlement import export_layout


class GamePackTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("AI3D_BLENDER") or shutil.which("blender"),
                         "Blender not installed")
    def test_near_batch_far_shell_and_door(self):
        blender = os.environ.get("AI3D_BLENDER", "blender")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"manifest.json").write_text(json.dumps({
                "schema":"ai3d.architecture.v1","modules":[]}))
            bp = root/"unit.json"
            bp.write_text(json.dumps({"schema":"ai3d.building.v1","parts":[
                {"id":"foundation","kind":"box","size":[4,4,.2],"position":[0,0,0]},
                {"id":"roof","kind":"box","size":[4,4,.2],"position":[0,0,3]},
                {"id":"door","kind":"box","size":[1,.1,2],"position":[0,-2,.2],
                 "slide":{"group":"entry","travel":[1.1,0,0],"seconds":1}},
                {"id":"reception","kind":"detail","detail":"reception_desk","position":[0,1,.2]}
            ]}))
            family = root/"family"
            unit = assemble(bp,root,"unit",blender=blender,output_root=family)
            source = unit/"building.glb"
            original = source.read_bytes()
            (family/"family.json").write_text(json.dumps({
                "schema":"ai3d.building.family.report.v1",
                "buildings":[{"id":"unit","file":"unit/building.glb"}]}))
            layout = root/"layout.json"
            layout.write_text(json.dumps({"schema":"ai3d.settlement.v1",
                "buildings":[{"id":"unit_a","building":"unit","position":[0,0,0]}],
                "infrastructure":[{"id":"road","kind":"road",
                                   "position":[5,0,0],"size":[2,10,.1]}]}))
            scene = export_layout(layout,family,"site",scene=True,blender=blender,
                                  output_root=root/"scenes")
            result = build_pack(scene,"pack",blender=blender,output_root=root/"packs")
            doc = json.loads((result/"pack.json").read_text())
            data = doc["assets"]["unit"]
            self.assertEqual(data["near_stats"]["triangles"],glb_stats(source)["triangles"])
            self.assertLess(data["near_stats"]["draw_primitives"],data["source_stats"]["draw_primitives"])
            self.assertEqual(data["far_stats"]["triangles"],36)
            self.assertEqual(data["far_stats"]["animations"],[])
            self.assertIn("door_open",data["near_stats"]["animations"])
            self.assertEqual(source.read_bytes(),original)
            self.assertTrue((result/data["interactions"]).is_file())
            with self.assertRaises(RuntimeError):
                build_pack(scene,"pack",blender=blender,output_root=root/"packs")
