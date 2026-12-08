import tempfile
import unittest
from pathlib import Path
from tools.unreal.world_scene_pages import Page,ScenePages,write

class WorldScenePagesTests(unittest.TestCase):
    def test_page_reuse_and_server(self):
        m=dict(id="m00001",positions=[0,0,0,1,0,0,0,1,0],indices=[0,1,2],color=[.7,.5,.3])
        row=dict(mesh="m00001",position_m=[1,2,3],rotation_xyzw=[0,0,0,1],scale=[1,1,1])
        meta=dict(vertices=3,indices=3,bytes=150)
        p=Page()
        self.assertTrue(p.add(row,meta))
        self.assertTrue(p.add(row,meta))
        self.assertEqual(p.vertices,3)
        self.assertEqual(p.draw,2)
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);(d/"meshes").mkdir();(d/"pages").mkdir()
            write(d/"meshes/m00001.json",m)
            write(d/"pages/overview.json",p.data())
            write(d/"index.json",dict(schema="ai3d.world-preview-pages.v1",pages={"overview":{}},meshes={"m00001":meta}))
            reader=ScenePages(d)
            import json
            result=json.loads(reader.page("overview"))
            self.assertEqual(len(result["meshes"]),1)
            self.assertEqual(len(result["placements"]),2)
            with self.assertRaises(ValueError):reader.page("../index")
    def test_draw_budget(self):
        p=Page();row=dict(mesh="m00001")
        meta=dict(vertices=300000,indices=1800000,bytes=100)
        for _ in range(13):self.assertTrue(p.add(row,meta))
        self.assertFalse(p.add(row,meta))
