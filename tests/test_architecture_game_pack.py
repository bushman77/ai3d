import json
import os
from pathlib import Path
import shutil
import tempfile
import subprocess
import unittest

from ai3d.architecture.assembly import assemble
from ai3d.architecture.game_pack import build_pack, glb_stats
from ai3d.architecture.settlement import export_layout
from ai3d.config import REPO_ROOT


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

    @unittest.skipUnless(os.environ.get("AI3D_BLENDER") or shutil.which("blender"),
                         "Blender not installed")
    def test_multi_uv_mesh_is_preserved_and_compatible_meshes_batch(self):
        blender = os.environ.get("AI3D_BLENDER", "blender")
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp)/"check_uv.py"
            script.write_text(
                "import bpy, sys\n"
                f"sys.path.insert(0, {str(REPO_ROOT/'ai3d/blender')!r})\n"
                "from architecture_game_pack import merge_static\n"
                "from common import triangle_count\n"
                "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
                "def cube(name):\n"
                "    bpy.ops.mesh.primitive_cube_add(size=1)\n"
                "    obj = bpy.context.object\n"
                "    obj.name = name\n"
                "    return obj\n"
                "multi = cube('rear_0_0')\n"
                "multi.data.uv_layers[0].name = 'vendor_color'\n"
                "second = multi.data.uv_layers.new(name='vendor_lightmap')\n"
                "second.data[0].uv = (.17, .83)\n"
                "second.active_render = True\n"
                "a = cube('native_a')\n"
                "b = cube('native_b')\n"
                "different = cube('different')\n"
                "different.data.uv_layers[0].name = 'different_uv'\n"
                "result = merge_static([multi,a,b,different])\n"
                "assert len(result) == 3, [o.name for o in result]\n"
                "assert multi in result and different in result\n"
                "assert [l.name for l in multi.data.uv_layers] == ['vendor_color','vendor_lightmap']\n"
                "assert multi.data.uv_layers[1].active_render\n"
                "assert abs(multi.data.uv_layers[1].data[0].uv.x-.17) < 1e-5\n"
                "assert abs(multi.data.uv_layers[1].data[0].uv.y-.83) < 1e-5\n"
                "assert different.data.uv_layers[0].name == 'different_uv'\n"
                "assert sum(triangle_count(o) for o in result) == 48\n"
            )
            subprocess.run([blender,"--background","--factory-startup",
                            "--python-exit-code","1","--python",str(script),"--"],
                           check=True)
