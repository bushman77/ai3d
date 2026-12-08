import math
import unittest
from tools.unreal.underground_audit import OpeningIndex,transform_bounds,category

class UndergroundAuditTests(unittest.TestCase):
    def test_opening_overlap(self):
        f=bytearray(33*33);f[8*33+8]=255
        o=OpeningIndex({(0,0):bytes(f)},33)
        self.assertEqual(o.overlaps(([0,0,-10],[10,10,5])),{(0,0):1})
        self.assertEqual(o.overlaps(([20,20,-10],[30,30,5])),{})
        self.assertEqual(o.overlaps(([-100,-100,0],[-1,-1,1])),{})
    def test_rotated_bounds(self):
        lo,hi=transform_bounds(([0,0,0],[2,1,1]),([10,20,-100],[0,0,math.sqrt(.5),math.sqrt(.5)],[2,1,1]))
        for a,b in zip(lo,[9,20,-100]):self.assertAlmostEqual(a,b)
        for a,b in zip(hi,[10,24,-99]):self.assertAlmostEqual(a,b)
    def test_category(self):
        self.assertEqual(category("foo_Cave_01.umap"),"cave_candidate")
        self.assertIsNone(category("foo_Art.umap"))
