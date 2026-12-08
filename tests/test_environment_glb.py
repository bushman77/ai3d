import unittest
import tempfile
from pathlib import Path
from test_eqemu_grid_stream import make_tile
from tools.unreal.environment_glb import make_preview, convert_points

class EnvironmentGlbTests(unittest.TestCase):
    def test_axes(self):
        self.assertEqual(convert_points([(1,2,3)],[(0,1,2)],"ai3d-unreal"), ([(1,3,2)],[0,2,1]))
        self.assertEqual(convert_points([(1,2,3)],[(0,1,2)],"gltf"), ([(1,-3,2)],[0,1,2]))
    def test_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"fixture.glb"
            make_tile(path,z=2)
            d=make_preview(path,"ai3d-unreal",anchor={"grid_m":[100,200],"elevation_m":30},scale=2)
            self.assertEqual(d["placements"][0]["position_m"],[100,200,26])
            self.assertEqual(len(d["meshes"][0]["indices"]),6)
            self.assertEqual(d["placement_status"],"manual_grounded_preview_not_source_placement")
            with self.assertRaises(ValueError):
                make_preview(path,"ai3d-unreal",placements=[{"position_m":[0,0,0],"rotation_xyzw":[0,0,0,2],"scale":[1,1,1]}])
