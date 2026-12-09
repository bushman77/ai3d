import unittest
from tools.unreal.local_world_probe import coverage,nearby,distance

class LocalProbeTests(unittest.TestCase):
    def test_coverage(self):
        self.assertEqual(coverage(([-1,0,0],[1,1,1])),[(-1,0),(0,0)])
        self.assertIsNone(coverage(([0,0,0],[10000,10000,1])))
    def test_nearby(self):
        d=dict(broad=["far"],bins={"0,0":["p","high"]},pages={"p":dict(lo=[0,0,-5],hi=[20,20,5]),"high":dict(lo=[0,0,300],hi=[20,20,400]),"far":dict(lo=[1000,1000,0],hi=[2000,2000,100])})
        self.assertEqual(nearby(d,[10,10,0],30),["p"])
        self.assertEqual(distance(d["pages"]["high"],[10,10,0]),300)

    def test_augment_rejects_wrong_library(self):
        from unittest.mock import patch
        from pathlib import Path
        from tools.unreal.local_world_probe import augment_facilities
        with patch("tools.unreal.local_world_probe.load",return_value={"schema":"ai3d.world-preview-pages.v1"}), patch("tools.unreal.local_world_probe.digest",return_value="actual"):
            with self.assertRaises(ValueError):
                augment_facilities(Path("."),{"schema":"ai3d.local-page-spatial-index.v1","bin_m":128,"page_index_sha256":"wrong"})

    def test_isolated_diagnostics_exact_duplicates_and_variant_isolation(self):
        import json
        import tempfile
        from pathlib import Path
        from tools.unreal.local_world_probe import isolated_diagnostics
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"pages").mkdir()
            a,b,c="c9800p0001","c9800p0002","c9800p0003"
            row=dict(mesh="m00001",position_m=[1,2,3],rotation_xyzw=[0,0,0,1],scale=[1,1,1])
            other=dict(row,rotation_xyzw=[0,0,0,-1])
            for ident,r in [(a,row),(b,other),(c,row)]:
                (root/"pages"/(ident+".json")).write_text(json.dumps({"placements":[r]}))
            index=dict(facilities=[dict(id="f",label="test",page_ids=[a,b]),dict(id="other",label="other",page_ids=[c])],
                       pages={i:dict(placements=1) for i in (a,b,c)},meshes={"m00001":{"mesh_path":"test"}})
            box=dict(lo=[0,0,0],hi=[5,5,5])
            result=isolated_diagnostics(root,index,{"pages":{},"facility_pages":{a:box,b:box,c:box}},"f",[1,2,4])
            self.assertEqual(result["total_pages"],2)
            self.assertEqual(result["exact_duplicate_groups"],1)
            self.assertEqual(result["redundant_exact_placements"],1)
            self.assertEqual({r["page_id"] for r in result["duplicate_examples"][0]["references"]},{a,b})
            self.assertTrue(all(r["column_bounds_overlap"] for r in result["pages"]))
