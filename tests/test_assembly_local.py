import unittest
from tools.unreal.assembly_local import compose,rotator,rotate

class AssemblyLocalTests(unittest.TestCase):
    def test_yaw_and_parent_scale(self):
        q=rotator(dict(pitch=0,yaw=90,roll=0))
        t,r,s=compose(([10,20,30],q,[2,2,2]),([5,0,0],[0,0,0,1],[1,1,1]))
        for a,b in zip(t,[10,30,30]):self.assertAlmostEqual(a,b)
        self.assertEqual(s,[2,2,2])
    def test_unreal_pitch(self):
        q=rotator(dict(pitch=90,yaw=0,roll=0))
        for a,b in zip(rotate(q,[1,0,0]),[0,0,1]):self.assertAlmostEqual(a,b)
    def test_shear_rejected(self):
        q=rotator(dict(pitch=0,yaw=45,roll=0))
        with self.assertRaises(ValueError):
            compose(([0,0,0],[0,0,0,1],[1,2,3]),([0,0,0],q,[1,1,1]))

    def test_signed_scale_validation(self):
        from tools.unreal.assembly_local import checked_scale
        self.assertEqual(checked_scale([-1,2,3],"component",True),[-1,2,3])
        with self.assertRaisesRegex(ValueError,"nonpositive_component_scale"):
            checked_scale([-1,2,3],"component")
        with self.assertRaisesRegex(ValueError,"zero_component_scale"):
            checked_scale([-1,0,3],"component",True)

    def test_mirrored_component_resolver(self):
        from tools.unreal.assembly_local import resolve
        p="test.umap";path="actor.mesh";ref="mesh"
        scale=[-1,1,1]
        component=dict(path=path,outer="actor",template_status="template_chain_ended",
                       source_chain=[path],first_serialized_properties={
                           "RelativeScale3D":{"depth":0,"property":{"decoded":True,"value":scale}}},
                       parser_fields={"translation_cm":[0,0,0],
                                      "rotation_deg":{"pitch":0,"yaw":0,"roll":0},
                                      "scale":scale,"attach_parent":None})
        dep=dict(role="visual",indexed_matches=[p],status="serialized_metadata_read",
                 level_report={"records":[{"path":"actor","root_component":{"value":{"path":path}}},
                                           {"path":path,"mesh_kind":"static"}]},
                 mesh_hierarchy_audit=[{"component_path":path,"mesh_path":ref}])
        a=dict(schema="ai3d.unreal-assembly-inspection.v1",dependencies=[dep])
        s=dict(schema="ai3d.unreal-component-transform-sources.v1",package=p,records=[component])
        i=dict(schema="ai3d.unreal-assembly-instance-inspection.v1",records=[])
        old=resolve(a,s,i,allow_static=True)
        self.assertEqual(old["summary"]["issues"],{"nonpositive_component_scale":1})
        new=resolve(a,s,i,allow_static=True,allow_mirrored=True)
        self.assertEqual(new["summary"]["resolved_components"],1)
        self.assertEqual(new["placements"][0]["scale"],scale)
        self.assertTrue(new["mirrored_scale_enabled"])

    def test_signed_parent_translation_and_shear_guard(self):
        t,q,s=compose(([10,20,30],[0,0,0,1],[-1,1,1]),([5,2,0],[0,0,0,1],[1,1,1]))
        self.assertEqual(t,[5,22,30])
        self.assertEqual(s,[-1,1,1])
        with self.assertRaisesRegex(ValueError,"nonuniform_parent_rotation_requires_matrix"):
            compose(([0,0,0],[0,0,0,1],[-1,1,1]),([0,0,0],rotator(dict(pitch=0,yaw=45,roll=0)),[1,1,1]))
