import unittest
import struct
from tools.unreal.block_landscape_pages import geometry

class LandscapePageTests(unittest.TestCase):
    def test_geometry_and_root_scale(self):
        row=dict(logical_side=3,section_xy=[0,0],root_transform=([-2,4,1],[0,0,0,1],[1,1,2]))
        raw=struct.pack("<9H",*[32768+128*i for i in range(9)])
        v,i,m=geometry(row,raw,None,2)
        self.assertEqual(v,[-2,4,1,0,4,5,-2,6,13,0,6,17])
        self.assertEqual(i,[0,1,2,1,3,2])
        self.assertEqual(m,0)
    def test_conservative_mask(self):
        row=dict(logical_side=3,section_xy=[0,0],root_transform=([0,0,0],[0,0,0,1],[1,1,1]))
        raw=struct.pack("<9H",*[32768]*9)
        _,i,m=geometry(row,raw,bytes([0,0,0,0,255,0,0,0,0]),2)
        self.assertEqual(i,[])
        self.assertEqual(m,1)
    def test_endpoint(self):
        row=dict(logical_side=4,section_xy=[0,0],root_transform=([0,0,0],[0,0,0,1],[1,1,1]))
        v,i,_=geometry(row,struct.pack("<16H",*[32768]*16),None,2)
        self.assertEqual(v[-3:],[3,3,0])
        self.assertEqual(len(i),24)

class CoverageTests(unittest.TestCase):
    def test_all_primary_inventory(self):
        from tools.unreal.block_landscape_pages import coverage_inventory
        p=dict(actor="a",package="p",classification="primary_candidate",status="provisional_bounds",component_count=4)
        q=dict(actor="b",package="q",classification="other_candidate",status="provisional_bounds",component_count=8)
        r=dict(actor="c",package="r",classification="primary_candidate",status="template_review_required")
        d=coverage_inventory(dict(placements=[p,q,r]),[p],True)
        self.assertEqual(d["selected_components"],4)
        self.assertEqual(d["withheld_reasons"],{"nonprimary_variant":1,"template_review_required":1})
        with self.assertRaises(ValueError):coverage_inventory(dict(placements=[p,q,r]),[],True)
