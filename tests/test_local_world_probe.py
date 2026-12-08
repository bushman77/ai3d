import unittest
from tools.unreal.local_world_probe import coverage,nearby,distance

class LocalProbeTests(unittest.TestCase):
    def test_coverage(self):
        self.assertEqual(coverage(([-1,0,0],[1,1,1])),[(-1,0),(0,0)])
        self.assertIsNone(coverage(([0,0,0],[10000,10000,1])))
    def test_nearby(self):
        d=dict(broad=["far"],bins={"0,0":["p","high"]},pages={"p":dict(lo=[0,0,-5],hi=[20,20,5]),"high":dict(lo=[0,0,300],hi=[20,20,400]),"far":dict(lo=[1000,1000,0],hi=[2000,2000,100])})
        self.assertEqual(nearby(d,[10,10,0],30),["p"])
        self.assertEqual(distance(d["pages"]["high"],[10,10,0]),300)
