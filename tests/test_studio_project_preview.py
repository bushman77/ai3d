"""Test automatic previews without Blender, GPU drivers, or third-party assets."""
import base64
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

path = Path(__file__).resolve().parents[1] / "apps/studio/src-tauri/src/project_preview.py"
spec = importlib.util.spec_from_file_location("studio_project_preview", path)
preview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)

class ProjectPreviewTests(unittest.TestCase):
    def assert_preview(self, uri):
        self.assertTrue(uri.startswith("data:image/png;base64,"))
        data = base64.b64decode(uri.split(",", 1)[1])
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack_from(">II", data, 16), (480, 270))
        return data

    def test_world_uses_actual_overview_placements(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pages").mkdir()
            (root / "index.json").write_text(json.dumps({
                "schema": "ai3d.world-preview-pages.v1",
                "overview": "overview", "pages": {"overview": {}}
            }))
            page = root / "pages/overview.json"
            page.write_text(json.dumps({"placements": [
                {"position_m": [0, 0, 0]}, {"position_m": [10, 20, 5]},
                {"position_m": [30, 0, 0]}
            ]}))
            self.assertEqual(preview.geometry(root,"world"), [(0,0,0),(10,20,5),(30,0,0)])
            first = self.assert_preview(preview.preview(root, "world"))
            page.write_text(json.dumps({"placements": [
                {"position_m": [0, 0, 0]}, {"position_m": [10, 2, 5]},
                {"position_m": [30, 0, 0]}
            ]}))
            self.assertNotEqual(first, self.assert_preview(preview.preview(root, "world")))
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["index.json", "pages"])

    def test_layout_only_settlement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "layout.json").write_text(json.dumps({
                "schema": "ai3d.settlement.layout.v1",
                "buildings": [{"position": [1, 2, 3], "bounds_xy": [0, 0, 2, 4]}]
            }))
            self.assertEqual(len(preview.layout_points(root, root / "layout.json",
                "ai3d.settlement.layout.v1")), 9)
            self.assert_preview(preview.preview(root, "architecture"))

    def test_glb_scene_transforms(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            meta = {
                "asset": {"version": "2.0"}, "scene": 0,
                "scenes": [{"nodes": [0]}],
                "nodes": [{"translation": [10, 20, 30], "children": [1]},
                          {"mesh": 0}],
                "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
                "accessors": [{"bufferView": 0, "componentType": 5126,
                               "type": "VEC3", "count": 3}],
                "bufferViews": [{"buffer": 0, "byteLength": 36}],
                "buffers": [{"byteLength": 36}]
            }
            doc = json.dumps(meta).encode()
            doc += b" " * (-len(doc) % 4)
            vertices = struct.pack("<9f", 0,0,0, 1,0,0, 0,1,0)
            file = root / "building.glb"
            file.write_bytes(struct.pack("<4sII", b"glTF", 2, 28+len(doc)+len(vertices))
                + struct.pack("<I4s", len(doc), b"JSON")+doc
                + struct.pack("<I4s", len(vertices), b"BIN\0")+vertices)
            self.assertEqual(preview.glb(root,file), [(10,-30,20),(11,-30,20),(10,-30,21)])
            self.assert_preview(preview.preview(root, "architecture"))

    def test_eqg_native_terrain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/"fixture"
            root.mkdir()
            verts = b"".join(struct.pack("<8f",*p,0,0,1,0,0)
                             for p in [(0,0,0),(1,0,0),(0,1,0)])
            raw = (struct.pack("<4s5I", b"EQGT",2,0,1,3,1)
                   + struct.pack("<4I",0,0,0,0)+verts
                   + struct.pack("<3IiI",0,1,2,0,65536))
            compressed = zlib.compress(raw)
            offset = 20+len(compressed)
            (root/"fixture.eqg").write_bytes(
                struct.pack("<I4sI",offset,b"PFS ",0x20000)
                + struct.pack("<II",len(compressed),len(raw))+compressed
                + struct.pack("<IIII",1,preview.crc("fixture.ter"),12,len(raw)))
            self.assertEqual(preview.eqg(root), [(0,0,0),(1,0,0),(0,1,0)])
            self.assert_preview(preview.preview(root,"export"))

    def test_rejects_outside_asset(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            root = parent/"project"
            root.mkdir()
            outside = parent/"outside.glb"
            outside.write_bytes(b"test")
            with self.assertRaises(ValueError):
                preview.local(root, outside)

if __name__ == "__main__":
    unittest.main()
