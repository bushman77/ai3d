import json
import tempfile
import unittest
from pathlib import Path

from tools.unreal.terrain_manifest import boundaries, load_manifest, validate_seams


class TerrainGridTests(unittest.TestCase):
    def tile(self,x,y,z=0):
        points=[(x,-y,z),(x+1,-y,z),(x+1,-y-1,z),(x,-y-1,z)]
        return boundaries(points,[(0,2,1),(0,3,2)],(x,x+1,-y-1,-y),.001)

    def test_grid(self):
        sides={(x,y):self.tile(x,y) for x in range(8) for y in range(8)}
        report=validate_seams(sides,8,8,.001)
        self.assertEqual(report["adjacent_boundaries"],112)
        self.assertEqual(report["max_elevation_error_m"],0)

    def test_mismatch(self):
        with self.assertRaisesRegex(ValueError,"elevation mismatch"):
            validate_seams({(0,0):self.tile(0,0),(1,0):self.tile(1,0,.1)},2,1,.001)
        with self.assertRaisesRegex(ValueError,"outside"):
            boundaries([(0,0,0),(1.1,0,0),(1,-1,0),(0,-1,0)],
                       [(0,2,1),(0,3,2)],(0,1,-1,0),.001)
        with self.assertRaisesRegex(ValueError,"perimeter"):
            boundaries([(0,0,0),(1,0,0),(1,-1,0)],[(0,2,1)],(0,1,-1,0),.001)
        with self.assertRaisesRegex(ValueError,"overlap"):
            p=[(0,0,0),(1,0,0),(1,-1,0),(0,-1,0)]
            boundaries(p,[(0,2,1),(0,3,2),(0,2,1)],(0,1,-1,0),.001)

    def test_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"a.glb").touch()
            path=root/"manifest.json"
            t={"x":0,"y":0,"file":"a.glb","translation_m":[0,0,0],"rotation_deg":[0,0,0],"scale":[1,1,1]}
            d={"schema":"ai3d.terrain-grid.v1","coordinate_space":"blender_z_up_m",
               "width":2,"height":1,"tile_size_m":1,"origin_m":[0,0],"tolerance_m":.001,"tiles":[t]}
            path.write_text(json.dumps(d))
            with self.assertRaisesRegex(ValueError,"Missing"):
                load_manifest(path)
            d["tiles"]=[t,t]
            path.write_text(json.dumps(d))
            with self.assertRaisesRegex(ValueError,"Duplicate"):
                load_manifest(path)
            d["tiles"]=[t,{**t,"x":1,"translation_m":[1,0,0]}]
            path.write_text(json.dumps(d))
            self.assertEqual(len(load_manifest(path)[0]),2)

    def test_partial_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"a.glb").touch()
            path=root/"manifest.json"
            t={"x":1,"y":0,"file":"a.glb","translation_m":[1,0,0],"rotation_deg":[0,0,0],"scale":[1,1,1]}
            d={"schema":"ai3d.terrain-grid-preview.v1","coordinate_space":"blender_z_up_m",
               "width":2,"height":1,"tile_size_m":1,"origin_m":[0,0],"tolerance_m":.001,
               "tiles":[t],"excluded_tiles":[{"x":0,"y":0}]}
            path.write_text(json.dumps(d))
            with self.assertRaisesRegex(ValueError,"explicit opt-in"):
                load_manifest(path)
            self.assertEqual(set(load_manifest(path,allow_preview=True)[0]),{(1,0)})
            self.assertEqual(validate_seams({(1,0):self.tile(1,0)},2,1,.001,{(0,0)})["adjacent_boundaries"],0)
            with self.assertRaisesRegex(ValueError,"Missing"):
                validate_seams({(1,0):self.tile(1,0)},2,1,.001)
            d["excluded_tiles"]=[{"x":1,"y":0}]
            path.write_text(json.dumps(d))
            with self.assertRaisesRegex(ValueError,"Missing"):
                load_manifest(path,allow_preview=True)
