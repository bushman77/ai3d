import json
import tempfile
import unittest
from pathlib import Path
from tools.unreal.nearby_floor_search import search,grid_triangle

class NearbyFloorTests(unittest.TestCase):
    def test_grid_exact_elevation_and_winding(self):
        a,b,c=(0,0,2),(4,0,2),(0,4,4)
        rows=list(grid_triangle(a,b,c,(0,0,2),1,4,4,4))
        hit=next(r for r in rows if r[:2]==(1,2))
        self.assertEqual(hit[2],(1,2,3))
        self.assertGreater(hit[3],0.65)
        self.assertFalse(list(grid_triangle(a,c,b,(0,0,2),1,4,4,4)))

    def test_search_finds_floor_beside_void_and_excludes_other_variant(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ("meshes","pages"):(root/name).mkdir()
            mid="m00001";a="c9800p0001";b="c9800p0002"
            (root/"meshes"/(mid+".json")).write_text(json.dumps(dict(id=mid,positions=[0,0,0,4,0,0,0,4,0],indices=[0,1,2])))
            for pid,x in ((a,3),(b,0)):
                (root/"pages"/(pid+".json")).write_text(json.dumps(dict(placements=[dict(mesh=mid,position_m=[x,0,5],rotation_xyzw=[0,0,0,1],scale=[2,1,1])])))
            index=dict(facilities=[dict(id="selected",page_ids=[a]),dict(id="other",page_ids=[b])],
                pages={a:dict(placements=1),b:dict(placements=1)},
                meshes={mid:dict(vertices=3,indices=3,mesh_path="Floor")})
            result=search(root,index,"selected",[0,0,6.7],radius=8,step=1,vertical=5)
            self.assertEqual(result["named_floor_placements"],1)
            hit=result["candidates"][0]
            self.assertEqual(hit["page_id"],a)
            self.assertEqual(hit["surface_m"],(3,0,5))
            self.assertEqual(hit["camera_m"],[3,0,6.7])
            self.assertAlmostEqual(hit["distance_m"],3)
            self.assertEqual(search(root,index,"selected",[0,0,6.7],radius=2)["candidate_placements"],0)
