import unittest
from pathlib import Path
from unittest.mock import patch
from tools.unreal.assembly_render import build

class AssemblyRenderTests(unittest.TestCase):
    def test_reuse_and_origin(self):
        row=dict(mesh_path="/Game/A.A",position_m=[1,2,3],rotation_xyzw=[0,0,0,1],scale=[1,1,1])
        assembly=dict(schema="ai3d.assembly-local-preview.v1",package="A",placements=[row,row])
        library=dict(schema="ai3d.assembly-preview-mesh-library.v1",source_package="A",lod=0,
                     records=[dict(mesh_path="/Game/A.A",status="exported",file="mesh_0001.glb")])
        def fixture(path,axes,placements):
            self.assertEqual(placements[0]["position_m"],[11,22,33])
            return dict(meshes=[dict(id="mesh0",positions=[0,0,0,1,0,0,0,1,0],indices=[0,1,2])],
                        placements=[dict(r,mesh="mesh0") for r in placements],source_sha256="fixture")
        with patch("tools.unreal.assembly_render.make_preview",side_effect=fixture) as mock:
            result=build(assembly,library,Path("."),[10,20,30])
            self.assertEqual(mock.call_count,1)
            self.assertEqual(result["summary"]["rendered_placements"],2)
            self.assertEqual(result["summary"]["unique_meshes"],1)
        library["records"][0]["status"]="unavailable"
        with self.assertRaises(ValueError):build(assembly,library,Path("."),[0,0,0])
