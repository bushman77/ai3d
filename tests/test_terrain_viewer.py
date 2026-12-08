from array import array
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zlib
from tools.unreal.terrain_viewer import decode, image, Terrain, mesh_samples, edge_samples, slope_preview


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

    def test_mesh_and_edges(self):
        f=decode(fixture(),2,3)
        axis,h=mesh_samples(f,7,4)
        self.assertEqual(axis,[0,4,6])
        self.assertEqual(h,[32768+x+10*y for y in axis for x in axis])
        self.assertEqual(edge_samples(f,7,"east"),[32774+10*y for y in range(7)])
        self.assertEqual(edge_samples(f,7,"south"),[32828+x for x in range(7)])
        with self.assertRaises(ValueError):
            mesh_samples(f,7,0)

    def test_profile_keeps_both_edges(self):
        t=Terrain.__new__(Terrain)
        t.n=7;t.unit=1;t.spacing=1
        f=decode(fixture(),2,3)
        t.paths={(0,0):None,(1,0):None}
        t.field=lambda k:f
        p=t.profile((0,0),"east")
        self.assertEqual(p["max_abs_m"],6/128)
        self.assertEqual(p["a_m"][0],6/128)
        self.assertEqual(p["b_m"][0],0)
        self.assertEqual(len(p["a_m"]),7)
        with self.assertRaises(ValueError):
            t.profile((0,0),"west")

    def test_interior_slope_preview_preserves_edges_and_source(self):
        n=9
        f=array("H",[32768])*(n*n)
        f[4*n+4]=32768+12800
        original=f.tolist()
        p=slope_preview(f,n,1,1,2,3,1)
        self.assertEqual(p["native_samples"],81)
        self.assertEqual(p["native_neighbor_pairs"],144)
        self.assertEqual(p["steep_pairs"],4)
        self.assertEqual(p["axis"],list(range(n)))
        self.assertLess(p["deltas_m"][4*n+4],-90)
        for i in range(n):
            self.assertEqual(p["deltas_m"][i],0)
            self.assertEqual(p["deltas_m"][(n-1)*n+i],0)
            self.assertEqual(p["deltas_m"][i*n],0)
            self.assertEqual(p["deltas_m"][i*n+n-1],0)
        self.assertEqual(f.tolist(),original)

    def test_slope_preview_flat_and_strength(self):
        f=array("H",[32768])*81
        self.assertEqual(slope_preview(f,9,1,1,2,3,1)["deltas_m"],[])
        f[40]+=12800
        full=slope_preview(f,9,1,1,2,3,1)
        half=slope_preview(f,9,1,1,2,3,.5)
        self.assertAlmostEqual(half["deltas_m"][40],full["deltas_m"][40]/2,places=5)
        self.assertEqual(slope_preview(f,9,1,1,2,3,0)["deltas_m"],[])


class SparseTerrainTests(unittest.TestCase):
    def test_sparse_signed_coordinates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            raw=fixture()
            (root/"a.bgra").write_bytes(raw)
            (root/"b.bgra").write_bytes(raw)
            rows=[dict(x=-1,y=0,file="a.bgra"),dict(x=0,y=1,file="b.bgra")]
            m=dict(schema="ai3d.heightfield-atlas-sparse-grid.v1",width=2,height=2,min_x=-1,min_y=0,
                   components_per_axis=2,subsection_quads=3,sample_spacing_m=1,height_unit_m=1,tiles=rows)
            a=dict(schema="ai3d.heightfield-spatial-audit.v1",sample_spacing_m=1,height_unit_m=1,
                   seam_tolerance_m=.1,summary={},seams=[],suspect_orientations=[],suspect_edge_candidates=[],
                   tiles=[dict(x=r["x"],y=r["y"],min_m=0,max_m=66/128,source_sha256=hashlib.sha256(raw).hexdigest()) for r in rows])
            (root/"m.json").write_text(json.dumps(m));(root/"a.json").write_text(json.dumps(a))
            t=Terrain(root/"m.json",root/"a.json")
            self.assertEqual(t.sample((-1,0),0,0)["grid_m"],[-6,0])
            self.assertEqual(len(t.paths),2)
            with self.assertRaises(ValueError):t.field((0,0))


class CoverageElevationTests(unittest.TestCase):
    def test_profile_and_sample_use_local_root_offset(self):
        t=Terrain.__new__(Terrain)
        t.n=7;t.unit=1;t.spacing=1
        t.paths={(0,0):None,(1,0):None}
        t.z_offsets={(0,0):0,(1,0):-23.49}
        f=decode(fixture(),2,3)
        t.field=lambda k:f
        self.assertAlmostEqual(t.sample((1,0),0,0)["elevation_m"],-23.49)
        self.assertEqual(t.mesh((1,0),2)["z_offset_m"],-23.49)
        self.assertAlmostEqual(t.profile((0,0),"east")["max_abs_m"],23.49+6/128)
