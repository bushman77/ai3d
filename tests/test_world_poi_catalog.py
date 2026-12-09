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

    def test_marker_and_seed_package_evidence(self):
        marker=dict(path="a",name="BP_ResourceMarker_C_1",**{"class":"BP_ResourceMarker_C"},root_component=prop(dict(path="r")))
        root=dict(path="r",outer="a",relative_location_cm=prop([100,200,300]))
        d=dict(package="Ship_Resources.umap",level_report=dict(records=[marker,root]))
        found,bad,_=resource_actors(d)
        self.assertEqual(found[0]["resource_evidence"],"resource_actor_name")
        self.assertFalse(bad)
        marker.update(name="StaticMeshActor_1",**{"class":"StaticMeshActor"})
        d["package"]="CB_Oodham_Generic_S_00_Resources_SaguaroSeeds.umap"
        root["static_mesh"]=prop(dict(path="/Game/Test/SM_Seed.SM_Seed"))
        found,bad,_=resource_actors(d)
        self.assertEqual(found[0]["mesh_path"],"/Game/Test/SM_Seed.SM_Seed")
        self.assertEqual(found[0]["resource_evidence"],"seed_named_package_static_mesh")
        self.assertFalse(bad)
        d["package"]="Ordinary_Resources.umap"
        self.assertFalse(resource_actors(d)[0])
        d["package"]="Resources_SaguaroSeeds.umap"
        del root["static_mesh"]
        found,bad,_=resource_actors(d)
        self.assertFalse(found)
        self.assertEqual(bad[0]["issue"],"seed_mesh_reference_unresolved")
