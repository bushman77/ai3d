import json
import math
import tempfile
import unittest
from pathlib import Path
from tools.unreal.facility_floor_audit import audit

class FacilityFloorAuditTests(unittest.TestCase):
    def test_all_pages_and_multiple_hits_per_instance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ("pages","meshes"):(root/name).mkdir()
            def write(kind,ident,data):
                (root/kind/(ident+".json")).write_text(json.dumps(data))
            mid="m00001"
            p=[0,0,0, 2,0,0, 0,2,0, 0,0,-2, 2,0,-2, 0,2,-2]
            write("meshes",mid,dict(id=mid,positions=p,indices=[0,1,2,3,5,4]))
            a,b,c="c9800p0001","c9800p0002","c9800p0003"
            def row(z,x=10):
                return dict(mesh=mid,position_m=[x,20,z],rotation_xyzw=[0,0,0,1],scale=[2,3,2])
            write("pages",a,dict(placements=[row(12),row(8,100)]))
            write("pages",b,dict(placements=[row(6)]))
            write("pages",c,dict(placements=[row(9)]))
            index=dict(facilities=[dict(id="selected",page_ids=[a,b]),dict(id="other",page_ids=[c])],
                       pages={a:dict(placements=2),b:dict(placements=1),c:dict(placements=1)},
                       meshes={mid:dict(vertices=6,indices=6,mesh_path="floor fixture")})
            result=audit(root,index,"selected",[11,21,10])
            self.assertEqual(result["pages_examined"],2)
            self.assertEqual(result["placements_examined"],3)
            self.assertEqual(result["bounds_pass"],2)
            self.assertEqual([h["z_m"] for h in result["floor_candidates"]],[8,6,2])
            self.assertEqual([h["page_id"] for h in result["floor_candidates"]],[a,b,b])
            self.assertLess(result["floor_candidates"][0]["normal_z"],0)
            self.assertEqual(result["page_stats"][b]["floor_candidates"],2)
            self.assertEqual(audit(root,index,"selected",[900,900,10])["triangle_hit_count"],0)
            with self.assertRaises(ValueError):audit(root,index,"unknown",[11,21,10])

    def test_rotated_scaled_floor_world_distance_and_normal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ("pages","meshes"):(root/name).mkdir()
            mid="m00001";pid="c9800p0001"
            (root/"meshes"/(mid+".json")).write_text(json.dumps(dict(id=mid,positions=[0,0,0,4,0,0,0,4,0],indices=[0,1,2])))
            angle=math.pi/6
            row=dict(mesh=mid,position_m=[0,0,2],rotation_xyzw=[math.sin(angle/2),0,0,math.cos(angle/2)],scale=[2,3,4])
            (root/"pages"/(pid+".json")).write_text(json.dumps(dict(placements=[row])))
            index=dict(facilities=[dict(id="f",page_ids=[pid])],pages={pid:dict(placements=1)},meshes={mid:dict(vertices=3,indices=3,mesh_path="tilted floor")})
            hit=audit(root,index,"f",[1,1,10])["floor_candidates"][0]
            self.assertAlmostEqual(hit["z_m"],2+math.tan(angle))
            self.assertAlmostEqual(hit["distance_m"],8-math.tan(angle))
            self.assertAlmostEqual(hit["normal_z"],math.cos(angle))
