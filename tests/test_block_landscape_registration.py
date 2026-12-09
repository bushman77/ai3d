import unittest
from tools.unreal.block_landscape_registration import transform,distance_xy,template

def prop(v):return dict(decoded=True,value=v)

class RegistrationTests(unittest.TestCase):
    def test_units(self):
        root=dict(relative_location_cm=prop([-50400,-50400,0]),relative_scale=prop([100,100,100]))
        self.assertEqual(transform(root,True)[0],[-504,-504,0])
        self.assertEqual(transform(root,True)[2],[1,1,1])
    def test_bounds(self):
        self.assertEqual(distance_xy(([0,0,-10],[10,10,20]),[5,5]),0)
        self.assertEqual(distance_xy(([0,0,-10],[10,10,20]),[13,14]),5)
    def test_withhold_unresolved(self):
        level=dict(package="p",roots=[],expected_components=1,section_checks=[dict(component="c",section_status="section_translation_mismatch")],components=[dict(component="c")],errors=[],neighbor_edge_checks=[])
        t=template(level,{})
        self.assertFalse(t["complete"])
        self.assertEqual(t["issues"][0]["issue"],"section_translation_mismatch")
    def test_valid_component(self):
        root=dict(path="r",relative_location_cm=prop([-100,0,0]),relative_scale=prop([100,100,100]))
        comp=dict(component="c",transform=dict(attach_parent=prop(dict(path="r"))),sample_audit=dict(status="decoded",logical_side=32,min_local_height=-2,max_local_height=3),visibility_name_candidates=0)
        level=dict(package="p",roots=[root],expected_components=1,section_checks=[dict(component="c",section_status="provisional_zero_translation",root="r",section_x=0,section_y=0,component_quads=31)],components=[comp],errors=[],neighbor_edge_checks=[])
        t=template(level,{})
        self.assertTrue(t["complete"])
        self.assertEqual(t["components"][0]["bounds_m"],([-1,0,-2],[30,31,3]))

    def test_coherent_root_relative_sections(self):
        from tools.unreal.block_landscape_registration import relative_sections
        components=[];checks=[]
        for i,(x,y) in enumerate([(-126,-126),(0,-126),(-126,0),(0,0)]):
            loc=[x+126,y+126,0]
            tr=dict(attach_parent=prop(dict(path="r")))
            if i:tr["relative_location_cm"]=prop(loc)
            components.append(dict(component=str(i),transform=tr))
            checks.append(dict(component=str(i),root="r",section_x=x,section_y=y,component_quads=126,serialized_location=loc if i else None,section_status="section_translation_mismatch" if i else "missing_nonzero_translation"))
        l=dict(package="p",components=components,section_checks=checks)
        result=relative_sections(l,{})
        self.assertEqual(len(result),4)
        self.assertEqual(result["0"]["section_origin_offset"],[-126,-126])
        offset=dict(package="p",property=prop([-126,-126]))
        self.assertEqual(relative_sections(l,{"r":offset})["0"]["evidence"],"serialized_actor_section_offset")
        self.assertEqual(relative_sections(l,{"r":dict(package="p",property=prop([0,0]))}),{})
        checks[1]["section_x"]=126
        self.assertEqual(relative_sections(l,{}),{})
    def test_recover_single_omitted_component(self):
        root=dict(path="r",relative_location_cm=prop([-6300,-6300,0]),relative_scale=prop([100,100,100]))
        comp=dict(component="c",transform=dict(attach_parent=prop(dict(path="r"))),sample_audit=dict(status="decoded",logical_side=127,min_local_height=-2,max_local_height=3),visibility_name_candidates=0)
        level=dict(package="p",roots=[root],expected_components=1,section_checks=[dict(component="c",section_status="missing_nonzero_translation",root="r",section_x=-126,section_y=-126,component_quads=126,serialized_location=None)],components=[comp],errors=[],neighbor_edge_checks=[])
        self.assertFalse(template(level,{})["complete"])
        t=template(level,{}, {})
        self.assertTrue(t["complete"])
        self.assertEqual(t["components"][0]["bounds_m"],([-63,-63,-2],[63,63,3]))
        self.assertEqual(t["components"][0]["root_relative_recovery"]["evidence"],"omitted_zero_root_relative_candidate")
