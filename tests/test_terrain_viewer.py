import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zlib
from tools.unreal.terrain_viewer import decode, image, Terrain


def fixture(c=2,q=3):
    side=c*(q+1)
    raw=bytearray()
    for y in range(side):
        for x in range(side):
            v=32768+x//(q+1)*q+x%(q+1)+10*(y//(q+1)*q+y%(q+1))
            raw.extend((0,v&255,v>>8,255))
    return raw


class TerrainViewerTests(unittest.TestCase):
    def test_decode(self):
        field=decode(fixture(),2,3)
        self.assertEqual(list(field),[32768+x+10*y for y in range(7) for x in range(7)])
        raw=fixture()
        raw[4*4+1]^=1
        with self.assertRaisesRegex(ValueError,"duplicate mismatch"):
            decode(raw,2,3)

    def test_slope_preserves_narrow_jump(self):
        f=decode(fixture(),2,3)
        f[3*7+3]+=20000
        base=decode(fixture(),2,3)
        self.assertNotEqual(image(f,7,2,"slope",1,1,0,1),image(base,7,2,"slope",1,1,0,1))
        p=image(f,7,7,"elevation",1,1,0,160)
        self.assertTrue(p.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_hash_and_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            raw=fixture()
            (root/"a.bgra").write_bytes(raw)
            m=dict(schema="ai3d.heightfield-atlas-grid.v1",width=1,height=1,components_per_axis=2,
                   subsection_quads=3,sample_spacing_m=1,height_unit_m=1,tiles=[dict(x=0,y=0,file="a.bgra")])
            a=dict(schema="ai3d.heightfield-spatial-audit.v1",sample_spacing_m=1,height_unit_m=1,
                   seam_tolerance_m=.1,summary={},seams=[],suspect_orientations=[],suspect_edge_candidates=[],
                   tiles=[dict(x=0,y=0,min_m=0,max_m=66/128,source_sha256=hashlib.sha256(raw).hexdigest())])
            (root/"m.json").write_text(json.dumps(m))
            (root/"a.json").write_text(json.dumps(a))
            t=Terrain(root/"m.json",root/"a.json")
            self.assertEqual(t.sample((0,0),3,4)["elevation_m"],43/128)
            raw[1]^=1
            (root/"a.bgra").write_bytes(raw)
            t.cache=None
            with self.assertRaisesRegex(ValueError,"hash differs"):
                t.field((0,0))
