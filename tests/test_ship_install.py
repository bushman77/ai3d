import json
from pathlib import Path
import struct
import tempfile
import unittest

from ai3d.cli import main as cli
from ai3d.runtime_install import resolve_game_dir
from ai3d.ship_install import install_ship, SHIP_MAX_BYTES


def glb():
    doc = {
        "asset": {"version": "2.0"},
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                       "min": [0, 0, 0], "max": [1, 1, 0]}],
        "buffers": [{"byteLength": 36}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36}],
        "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0,
    }
    raw = json.dumps(doc).encode()
    raw += b" " * (-len(raw) % 4)
    binary = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    return (struct.pack("<4sII", b"glTF", 2, 28 + len(raw) + len(binary))
            + struct.pack("<I4s", len(raw), b"JSON") + raw
            + struct.pack("<I4s", len(binary), b"BIN\x00") + binary)


class ShipInstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.checkout = self.root / "SpaceNova"
        self.game = self.checkout / "apps/spacenova_web/priv/static/images/game"
        (self.game / "station").mkdir(parents=True)
        self.design = self.root / "scout.json"
        self.preview = self.root / "scout.preview.glb"
        self.write_design()
        self.preview.write_bytes(glb())

    def write_design(self, runtime_id="spacenova"):
        self.design.write_text(json.dumps({"schema": "ai3d.spacecraft_design.v1",
                                          "id": "scout", "runtime_id": runtime_id}))

    def test_installs_runtime_id_and_prints_registration(self):
        messages = []
        result = install_ship(self.design, self.checkout, say=messages.append)
        self.assertEqual(result, self.game / "ship/spacenova.glb")
        self.assertEqual(result.read_bytes(), self.preview.read_bytes())
        self.assertTrue(any("git add apps/spacenova_web/" in m for m in messages))
        self.assertTrue(any('/images/game/ship/spacenova.glb' in m for m in messages))

    def test_cli_dispatch(self):
        self.assertEqual(cli(["install-ship", str(self.design), "--sunracer", str(self.checkout)]), 0)
        self.assertTrue((self.game / "ship/spacenova.glb").is_file())

    def test_invalid_names_never_install(self):
        for name in ("../bad", "UPPER", "bad-name", "ship.glb", "", "x/y"):
            self.write_design(name)
            with self.assertRaises(RuntimeError):
                install_ship(self.design, self.checkout)
        self.assertFalse((self.game / "ship").exists())

    def test_oversize_and_corrupt_preview_leave_existing_asset_unchanged(self):
        target = install_ship(self.design, self.checkout)
        original = target.read_bytes()
        with self.preview.open("wb") as stream:
            stream.truncate(SHIP_MAX_BYTES + 1)
        with self.assertRaisesRegex(RuntimeError, "install limit"):
            install_ship(self.design, self.checkout)
        self.preview.write_bytes(b"not a glb")
        with self.assertRaises(RuntimeError):
            install_ship(self.design, self.checkout)
        self.assertEqual(target.read_bytes(), original)

    def test_missing_preview(self):
        self.preview.unlink()
        with self.assertRaisesRegex(RuntimeError, "No saved preview"):
            install_ship(self.design, self.checkout)

    def test_resolves_legacy_and_current_checkout(self):
        legacy = self.checkout / "apps/sunracer_web/priv/static/images/game"
        (legacy / "station").mkdir(parents=True)
        self.assertEqual(resolve_game_dir(self.checkout), self.game)
        self.game.rename(self.game.with_name("game-disabled"))
        self.assertEqual(resolve_game_dir(self.checkout), legacy)
        self.assertEqual(install_ship(self.design, self.checkout), legacy / "ship/spacenova.glb")


if __name__ == "__main__":
    unittest.main()
