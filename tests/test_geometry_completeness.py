import unittest
from tools.unreal.geometry_completeness import geological,near_roots
from tools.unreal.assembly_local import resolve

class CompletenessTests(unittest.TestCase):
    def test_names(self):
        self.assertTrue(geological("/Game/Dune/SM_Cliff_01.SM_Cliff_01"))
        self.assertFalse(geological("/Game/Dune/SM_Chair.SM_Chair"))
        self.assertFalse(geological(None))
    def test_root_proximity(self):
        scene=dict(cells=[dict(roots=[dict(actor="a",definition="d",position_m=[100,200,0]),dict(actor="b",definition="d",position_m=[10000,200,0])])],definitions={"d":dict(packages=[dict(package="p")])})
        self.assertEqual([r["actor"] for r in near_roots(scene,[100,200],500)["p"]],["a"])
    def test_diagnostic_does_not_accept_unresolved_mesh(self):
        dep=dict(role="visual",indexed_matches=["p"],status="serialized_metadata_read",level_report=dict(records=[]),mesh_hierarchy_audit=[dict(component_path="c",mesh_path=None)])
        a=dict(schema="ai3d.unreal-assembly-inspection.v1",dependencies=[dep])
        s=dict(schema="ai3d.unreal-component-transform-sources.v1",package="p",records=[])
        i=dict(schema="ai3d.unreal-assembly-instance-inspection.v1",records=[])
        old=resolve(a,s,i);new=resolve(a,s,i,diagnostics=True)
        self.assertEqual(new.pop("failures"),[dict(component_path="c",mesh_path=None,issue="mesh_reference_unresolved")])
        self.assertEqual(old,new)
