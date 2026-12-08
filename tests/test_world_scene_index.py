import unittest
from tools.unreal.world_scene_index import plan

class WorldSceneIndexTests(unittest.TestCase):
    def test_signed_cells_roles_and_reuse(self):
        world=dict(schema="ai3d.world-block-root-preview.v1",terrain_origin_cm=[0,0,0],records=[
            dict(actor="a",definition="d",status="candidate_root",position_m=[-1,5,0]),
            dict(actor="b",definition="d",status="candidate_root",position_m=[100,5,0])])
        local=dict(schema="ai3d.world-assembly-local-batch.v1",engine="test",mesh_paths=["m"],
                   packages=[dict(package="a",status="composed",file="local_0001.json",summary=dict(placements=10)),
                             dict(package="b",status="composed",file="local_0002.json",summary=dict(placements=20))],
                   links=[dict(definition="d",indexed_matches=["a"],role="visual",status="unique_index_match"),
                          dict(definition="d",indexed_matches=["b"],role="unclassified",status="unique_index_match")])
        library=dict(schema="ai3d.world-preview-mesh-library.v1",engine="test",
                     records=[dict(mesh_path="m",status="exported")])
        d=plan(world,local,library,100)
        self.assertEqual([c["x"] for c in d["cells"]],[-1,1])
        self.assertEqual(d["summary"]["primary_candidate_placements"],20)
        self.assertEqual(d["summary"]["other_candidate_placements"],40)
        self.assertEqual(d["summary"]["exported_meshes"],1)
        self.assertFalse(d["placement_resolved"])
        self.assertFalse(d["runtime_activation_resolved"])
