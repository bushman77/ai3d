import unittest
from tools.unreal.local_world_probe import column_pages
class ColumnTests(unittest.TestCase):
    def test_deep_and_broad(self):
        d=dict(broad=["wide"],bins={"0,0":["deep","miss"]},pages={
            "deep":dict(lo=[0,0,-500],hi=[10,10,-300]),
            "miss":dict(lo=[20,20,0],hi=[30,30,10]),
            "wide":dict(lo=[-1000,-1000,-10],hi=[1000,1000,10])})
        self.assertEqual(column_pages(d,[5,5]),["deep","wide"])
        self.assertEqual(column_pages(d,[15,15]),["wide"])
