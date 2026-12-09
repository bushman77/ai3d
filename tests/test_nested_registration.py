import unittest
from tools.unreal.nested_registration import register

def root(actor,definition,package,position):
    return dict(actor=actor,definition=definition,package=package,status="candidate_root",
                position_m=position,rotation_xyzw=[0,0,0,1],scale=[1,1,1])

class NestedRegistrationTests(unittest.TestCase):
    def test_exact_chain_and_cycle(self):
        a=root("top","A","world",[100,200,30])
        b=root("nested","B","parent",[3,4,-10])
        c=root("deeper","C","interior",[1,2,-5])
        scene=dict(schema="ai3d.world-scene-candidate-index.v1",coordinate_space="viewer",
                   terrain_origin_cm=[-1000,-2000,0],cells=[dict(roots=[a])],
                   definitions={"A":{"packages":[dict(package="parent",roles=["base"])]}})
        nested=dict(schema="ai3d.world-block-root-preview.v1",terrain_origin_cm=[0,0,0],records=[b,c])
        local=dict(schema="ai3d.world-assembly-local-batch.v1",
                   packages=[dict(package=p,summary={"placements":2}) for p in ["interior","parent"]],
                   links=[dict(definition=d,indexed_matches=[p],status="unique_index_match",role="visual")
                          for d,p in [("B","interior"),("C","parent")]])
        out=register(scene,nested,local)
        self.assertEqual([r["position_m"] for r in out["records"]],[[103,204,20],[104,206,15]])
        self.assertEqual(out["summary"]["cycle"],1)
        self.assertEqual(out["summary"]["max_registered_depth"],2)
        self.assertFalse(out["placement_resolved"])
    def test_reject_nonlocal_roots(self):
        with self.assertRaises(ValueError):
            register({"schema":"ai3d.world-scene-candidate-index.v1"},
                     {"schema":"ai3d.world-block-root-preview.v1","terrain_origin_cm":[1,0,0]}, {})
