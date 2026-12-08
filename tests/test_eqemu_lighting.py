import struct
import tempfile
import unittest
from pathlib import Path

from ai3d.export.eqemu.archive import read_archive
from ai3d.export.eqemu.lighting import pack_archive, white_light_archive, white_zone


def zone_payload(version=1, models=1):
    strings = b"sample.ter\0sample\0"
    return (struct.pack("<4s6I", b"EQGZ", version, len(strings), models, 1, 0, 0)
            + strings + struct.pack("<I", 0)
            + struct.pack("<iI7f", 0, 11, 0, 0, 0, 0, 0, 0, 1))


class WhiteLightingTests(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp)/"src.eqg", Path(tmp)/"dst.eqg"
            original = {"sample.ter": struct.pack("<4s5I", b"EQGT", 2, 0, 1, 12, 4),
                        "sample.zon": zone_payload(), "data.png": b"\x89PNG\r\n\x1a\n" + b"x"*10000}
            src.write_bytes(pack_archive(original))
            before = src.read_bytes()
            result = white_light_archive(src, dst, "sample", ("data.png",))
            self.assertEqual(result["lighting"]["vertices"], 12)
            self.assertEqual(src.read_bytes(), before)
            new, _, _, _ = read_archive(dst)
            self.assertEqual(new["sample.ter"], original["sample.ter"])
            self.assertEqual(new["data.png"], original["data.png"])
            self.assertEqual(new["sample.zon"][4:8], struct.pack("<I", 2))
            self.assertEqual(new["sample.zon"][-52:], struct.pack("<I", 12)+b"\xff"*48)
            with self.assertRaises(ValueError):
                white_light_archive(src, dst, "sample")
            self.assertEqual(white_zone(new["sample.zon"], "sample", 12), new["sample.zon"])

    def test_unsupported(self):
        for raw in (zone_payload(models=2), zone_payload()[:-1], zone_payload()+b"x"):
            with self.assertRaises(ValueError):
                white_zone(raw, "sample", 12)
        with self.assertRaises(ValueError):
            white_zone(zone_payload(), "wrong", 12)
        with self.assertRaises(ValueError):
            white_zone(zone_payload(), "sample", 0)
        colored = white_zone(zone_payload(), "sample", 12)[:-1]+b"\x00"
        with self.assertRaises(ValueError):
            white_zone(colored, "sample", 12)
