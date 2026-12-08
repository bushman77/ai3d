import json
from pathlib import Path
import struct
import tempfile
import unittest

from ai3d.export.eqemu.archive import read_archive
from ai3d.export.eqemu.grid_stream import convert_grid
from ai3d.export.eqemu.native import VERTEX, TRIANGLE


def make_tile(path, z=0):
    attrs=[[(0,z,0),(1,z,0),(1,z,1),(0,z,1)],[(0,1,0)]*4,
           [(0,0),(1,0),(1,1),(0,1)],[(0,2,1,0,3,2)]]
    payload=bytearray()
    views=[]; accessors=[]
    for rows,fmt,typ,component,count in zip(attrs,("<3f","<3f","<2f","<6I"),
                                          ("VEC3","VEC3","VEC2","SCALAR"),
                                          (5126,5126,5126,5125),(4,4,4,6)):
        data=b"".join(struct.pack(fmt,*row) for row in rows)
        views.append({"buffer":0,"byteOffset":len(payload),"byteLength":len(data)})
        accessors.append({"bufferView":len(views)-1,"type":typ,"componentType":component,"count":count})
        payload.extend(data)
    doc={"asset":{"version":"2.0"},"scene":0,"scenes":[{"nodes":[0]}],"nodes":[{"mesh":0}],
         "meshes":[{"primitives":[{"attributes":{"POSITION":0,"NORMAL":1,"TEXCOORD_0":2},"indices":3,"mode":4}]}],
         "buffers":[{"byteLength":len(payload)}],"bufferViews":views,"accessors":accessors}
    raw=json.dumps(doc).encode()
    raw+=b" "*(-len(raw)%4)
    path.write_bytes(struct.pack("<4sII",b"glTF",2,28+len(raw)+len(payload))+
                     struct.pack("<I4s",len(raw),b"JSON")+raw+
                     struct.pack("<I4s",len(payload),b"BIN\0")+payload)


def manifest(root,z=0):
    rows=[]
    for x in range(2):
        name=f"tile_{x}.glb"
        make_tile(root/name,z if x else 0)
        rows.append(dict(x=x,y=0,file=name,translation_m=[x,0,0],rotation_deg=[0,0,0],scale=[1,1,1]))
    path=root/"manifest.json"
    path.write_text(json.dumps(dict(schema="ai3d.terrain-grid.v1",coordinate_space="blender_z_up_m",
                                    width=2,height=1,tile_size_m=1,origin_m=[0,0],tolerance_m=.001,tiles=rows)))
    return path


class GridStreamTests(unittest.TestCase):
    def test_indexed_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=manifest(root)
            r=convert_grid(path,root/"out","gridtest",root/"work",white=True)
            self.assertEqual((r["vertices"],r["triangles"],r["adjacent_boundaries"]),(8,4,1))
            data,*_=read_archive(root/"out/gridtest/gridtest.eqg")
            ter=data["gridtest.ter"]
            _,_,size,_,nv,nt=struct.unpack_from("<4s5I",ter)
            start=24+size+28
            self.assertEqual(VERTEX.unpack_from(ter,start),(0,0,0,0,0,1,0,1))
            self.assertEqual(TRIANGLE.unpack_from(ter,start+nv*32+2*20),(4,6,5,0,65536))
            self.assertEqual(len(ter),start+nv*32+nt*20)
            self.assertEqual(data["gridtest.zon"][-36:],struct.pack("<I",8)+b"\xff"*32)
            r2=convert_grid(path,root/"out","gridtest2",root/"work")
            self.assertEqual(r2["reused_tiles"],2)

    def test_reject_seam(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with self.assertRaisesRegex(ValueError,"elevation mismatch"):
                convert_grid(manifest(root,z=.1),root/"out","gridtest",root/"work")
            self.assertFalse((root/"out/gridtest").exists())

    def test_checkpoint_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=manifest(root)
            convert_grid(path,root/"out","gridtest",root/"work")
            checkpoint=next((root/"work").glob("0_0_*/vertices.bin"))
            checkpoint.write_bytes(b"x"*checkpoint.stat().st_size)
            with self.assertRaisesRegex(ValueError,"Checkpoint corrupt"):
                convert_grid(path,root/"out","gridtest2",root/"work")
