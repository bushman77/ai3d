import struct
import tempfile
import unittest
from pathlib import Path

from ai3d.export.eqemu.archive import read_archive
from ai3d.export.eqemu.generate import generate_sources
from ai3d.export.eqemu.native import compile_native, geometry, VERTEX, TRIANGLE


class NativeCompilerTests(unittest.TestCase):
    def test_native_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src=generate_sources(root/"source","native_test",100,80)
            target=root/"native_test.eqg"
            report=compile_native(src,target,"native_test",expected_triangles=2,white_lighting=True)
            self.assertEqual(report["terrain"]["vertices"],6)
            self.assertEqual(report["terrain"]["triangles"],2)
            entries,*_=read_archive(target)
            ter=entries["native_test.ter"]
            _,v,s,m,nv,nt=struct.unpack_from("<4s5I",ter)
            self.assertEqual((v,m,nv,nt),(2,1,6,2))
            names=ter[24:24+s]
            self.assertEqual(names,b"terrain\0Opaque_MaxCB1.fx\0e_TextureDiffuse0\0terrain.png\0")
            start=24+s+28
            self.assertEqual(VERTEX.unpack_from(ter,start),(-50.,-40.,0.,0.,0.,1.,0.,0.))
            self.assertEqual(TRIANGLE.unpack_from(ter,start+6*32),(0,1,2,0,65536))
            self.assertEqual(TRIANGLE.unpack_from(ter,start+6*32+20),(3,4,5,0,65536))
            self.assertEqual(len(ter),start+6*32+2*20)
            zon=entries["native_test.zon"]
            self.assertEqual(struct.unpack_from("<I",zon,4)[0],2)
            self.assertEqual(zon[-28:],struct.pack("<I",6)+b"\xff"*24)
            with self.assertRaises(ValueError):
                compile_native(src,target,"native_test",expected_triangles=2)

    def test_reject_bad_face(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=generate_sources(Path(tmp)/"source","native_test")
            obj=src/"native_test.obj"
            obj.write_text(obj.read_text().replace("3/3/1","99/3/1"))
            with self.assertRaisesRegex(ValueError,"Invalid positive OBJ index"):
                geometry(obj,"native_test")

    def test_reject_wrong_triangle_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src=generate_sources(root/"source","native_test")
            target=root/"native_test.eqg"
            with self.assertRaisesRegex(ValueError,"triangle count differs"):
                compile_native(src,target,"native_test",expected_triangles=3)
            self.assertFalse(target.exists())
