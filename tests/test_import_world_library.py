import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.unreal.import_world_library import import_world
from tools.unreal.terrain_viewer import Terrain
from tools.unreal.world_scene_pages import ScenePages


class AtlasImportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.src = self.root / "My Hills"
        self.src.mkdir()
        self.manifest = self.src / "atlases.json"
        self.out = self.root / "outputs/unreal/atlas-My-Hills"
        self.grid = dict(schema="ai3d.heightfield-atlas-grid.v1", width=2, height=1,
                         components_per_axis=1, subsection_quads=3, sample_spacing_m=2,
                         height_unit_m=128, tiles=[])
        for x in range(2):
            name = f"{x}.bgra"
            self.grid["tiles"].append(dict(x=x, y=0, file=name))
            (self.src / name).write_bytes(b"".join(
                bytes([0, x*3+i+j, 128, 255]) for j in range(4) for i in range(4)))
        self.write_grid()

    def write_grid(self):
        self.manifest.write_text(json.dumps(self.grid))

    def test_isolated_cli_then_viewer(self):
        script = Path(__file__).resolve().parents[1] / "tools/unreal/import_world_library.py"
        result = subprocess.check_output([sys.executable, "-I", str(script),
                                          str(self.root), str(self.manifest)])
        self.assertEqual(json.loads(result), dict(name=self.out.name, tiles=2, pages=0, mismatches=0))
        self.assertEqual(json.loads(self.manifest.read_text()), self.grid)
        self.assertTrue((self.out / "preview.png").read_bytes().startswith(b"\x89PNG"))
        self.src.rename(self.root / "offline")
        profile = json.loads((self.out / "studio-viewer.json").read_text())
        terrain = Terrain(self.root / profile["manifest"], self.root / profile["audit"])
        self.assertEqual(terrain.mesh((1, 0), 1)["heights"][-1], 32777)
        self.assertEqual(terrain.info["seams"][0]["stats"]["exact"], 4)
        self.assertEqual(ScenePages(self.out).info()["cells"], [])

    def test_sparse_offsets_report_mismatch_without_changing_heights(self):
        self.grid.update(schema="ai3d.heightfield-atlas-sparse-grid.v1", min_x=-1, min_y=0)
        for row in self.grid["tiles"]:
            row["x"] -= 1
        self.grid["tiles"][0]["z_offset_m"] = 12
        self.write_grid()
        self.assertEqual(import_world(self.root, self.manifest)["mismatches"], 1)
        terrain = Terrain(self.out / "atlases.json", self.out / "audit.json")
        self.assertEqual(terrain.z_offset((-1, 0)), 12)
        self.assertEqual(terrain.field((-1, 0))[0], 32768)

    def test_scene_and_duplicate(self):
        (self.src / "pages").mkdir()
        (self.src / "pages/overview.json").write_text('{"meshes":[],"placements":[]}')
        (self.src / "index.json").write_text(json.dumps(dict(
            schema="ai3d.world-preview-pages.v1", cells=[], summary={}, overview="overview",
            meshes={}, pages={"overview": {}})))
        (self.src / "unrelated.txt").write_text("do not import")
        self.assertEqual(import_world(self.root, self.manifest)["pages"], 1)
        self.assertFalse((self.out / "unrelated.txt").exists())
        with self.assertRaisesRegex(ValueError, "already exists"):
            import_world(self.root, self.manifest)
        self.assertEqual(json.loads(ScenePages(self.out).page("overview"))["placements"], [])

    def test_invalid_inputs_leave_no_world(self):
        for change in [dict(file="../0.bgra"), dict(x=0), dict(x=5)]:
            with self.subTest(change=change):
                self.grid["tiles"][1] = dict(dict(file="1.bgra", x=1, y=0), **change)
                self.write_grid()
                with self.assertRaises(ValueError):
                    import_world(self.root, self.manifest)
                self.assertFalse(self.out.exists())
                self.assertEqual(list(self.out.parent.parent.glob(".import-*")), [])

    def test_missing_scene_page_rolls_back(self):
        (self.src / "index.json").write_text(json.dumps(dict(
            schema="ai3d.world-preview-pages.v1", cells=[], summary={}, meshes={},
            pages={"c0001p0001": {}})))
        with self.assertRaises(ValueError):
            import_world(self.root, self.manifest)
        self.assertFalse(self.out.exists())

    def test_truncated_tile(self):
        (self.src / "1.bgra").write_bytes(b"x")
        with self.assertRaises(ValueError):
            import_world(self.root, self.manifest)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
