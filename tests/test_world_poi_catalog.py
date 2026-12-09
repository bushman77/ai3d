import unittest
from tools.unreal.world_poi_catalog import resource_actors,union
def prop(v):return dict(decoded=True,value=v)
class PoiTests(unittest.TestCase):
    def test_explicit_resource_actor(self):
        actor=dict(path="a",name="ResourceNode_1",**{"class":"BP_ResourceNode_C"},root_component=prop(dict(path="r")))
        root=dict(path="r",outer="a",relative_location_cm=prop([100,200,300]))
        d=dict(package="ResourceNodes.umap",level_report=dict(records=[actor,root]))
        found,bad,classes=resource_actors(d)
        self.assertEqual(found[0]["local_position_m"],[1,2,3])
        self.assertFalse(bad)
        self.assertEqual(classes["BP_ResourceNode_C"],1)
        del root["relative_location_cm"]
        found,bad,_=resource_actors(d)
        self.assertFalse(found)
        self.assertEqual(bad[0]["issue"],"omitted_location_review")
    def test_union(self):
        self.assertEqual(union([([1,2,3],[4,5,6]),([-1,3,1],[2,7,4])]),[[-1,2,1],[4,7,6]])
