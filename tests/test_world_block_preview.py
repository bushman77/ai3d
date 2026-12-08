import unittest
from tools.unreal.world_block_preview import root_transform,render

class WorldBlockPreviewTests(unittest.TestCase):
    def test_root_coordinates(self):
        actor={"path":"A","root_component":{"decoded":True,"value":{"path":"A.Root"}}}
        root={"path":"A.Root","outer":"A","template":None,
              "relative_location_cm":{"decoded":True,"value":[-457100,-457000,300]}}
        t,q,s=root_transform(dict(actor=actor,root_component_record=root),[-457200,-457200,0])
        self.assertEqual(t,[1,2,3])
        self.assertEqual(q,[0,0,0,1])
        self.assertEqual(s,[1,1,1])
        root["template"]="UnknownTemplate"
        with self.assertRaises(ValueError):
            root_transform(dict(actor=actor,root_component_record=root),[-457200,-457200,0])
    def test_shared_mesh_and_exact_definition(self):
        index={"terrain_origin_cm":[0,0,0],"records":[
            dict(definition="D",status="candidate_root",position_m=[10,20,30],rotation_xyzw=[0,0,0,1],scale=[1,1,1]),
            dict(definition="Other",status="candidate_root",position_m=[0,0,0])]}
        assembly={"schema":"ai3d.unreal-assembly-inspection.v1","definition":"D","dependencies":[
            dict(role="visual",indexed_matches=["A"],status="serialized_metadata_read")]}
        preview=dict(schema="ai3d.environment-preview.v1",placement_status="provisional_assembly_local_manual_origin_not_world",
                     manual_origin_m=[0,0,0],source_package="A",meshes=[{"id":"m"}],
                     placements=[dict(mesh="m",position_m=[1,2,3],rotation_xyzw=[0,0,0,1],scale=[1,1,1])])
        d=render(index,assembly,preview)
        self.assertEqual(d["summary"]["rendered_blocks"],1)
        self.assertEqual(d["placements"][0]["position_m"],[11,22,33])
        self.assertIs(d["meshes"],preview["meshes"])
        self.assertFalse(d["placement_resolved"])

    def test_template_chain_provenance(self):
        actor={"path":"A","root_component":{"decoded":True,"value":{"path":"A.Root"}}}
        root={"path":"A.Root","outer":"A","template":"T",
              "relative_location_cm":{"decoded":True,"value":[100,200,300]}}
        source=dict(path="A.Root",outer="A",template_status="template_chain_ended",
                    source_chain=[{"path":"A.Root","template":"T"},{"path":"T","template":None}],
                    first_serialized_properties={
                        "RelativeLocation":{"depth":0,"property":{"decoded":True,"value":[100,200,300]}},
                        "RelativeRotation":{"depth":1,"property":{"decoded":True,"value":{"pitch":0,"yaw":90,"roll":0}}}},
                    parser_fields={"attach_parent":None,"scale":[1,1,1]})
        t,q,s=root_transform(dict(actor=actor,root_component_record=root),[0,0,0],source)
        self.assertEqual(t,[1,2,3])
        self.assertAlmostEqual(q[2],2**-0.5)
        self.assertEqual(s,[1,1,1])
        source["template_status"]="template_load_unavailable"
        with self.assertRaises(ValueError):
            root_transform(dict(actor=actor,root_component_record=root),[0,0,0],source)
