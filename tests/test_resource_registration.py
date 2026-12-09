import unittest
from tools.unreal.resource_registration import project,points,inside
class ResourceRegistrationTests(unittest.TestCase):
    def test_project(self):
        root=dict(position_m=[100,200,300],rotation_xyzw=[0,0,1,0],scale=[2,2,2])
        self.assertEqual(project([100,200,300],root),[98,196,306])
        self.assertTrue(inside([30,30,999],[[0,0,0],[10,10,10]]))
        self.assertFalse(inside([40,30,0],[[0,0,0],[10,10,10]]))
    def test_counts(self):
        r=dict(status="decoded",zone_count=1,group_count=1,cluster_count=1,point_count=1,zones=[
            dict(zone_index=0,group_count=1,groups=[dict(resource_name="Test",center_native=[0,0,0],cluster_count=1,
                clusters=[dict(point_count=1,points=[dict(location_native=[100,200,300],rotation_xyzw=[0,0,0,1],point_type="EResourcePointType::Core")])])])])
        self.assertEqual(points(r)[0]["location_native"],[100,200,300])
        r["point_count"]=2
        with self.assertRaises(ValueError):points(r)
