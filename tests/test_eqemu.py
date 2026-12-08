import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

from ai3d.export.eqemu.archive import DIRECTORY_CRC, filename_crc, inspect_archive
from ai3d.export.eqemu.generate import generate_sources, checkerboard

REPO = Path(__file__).resolve().parents[1]


def fixture_archive(path):
    files = {"ai3d_test.ter": struct.pack("<4s5I", b"EQGT", 2, 0, 1, 4, 2),
             "terrain.png": checkerboard(),
             "ai3d_test.zon": b"EQGZ" + bytes(12)}
    directory = struct.pack("<I", len(files))
    for name in files:
        raw = name.encode("ascii") + b"\0"
        directory += struct.pack("<I", len(raw)) + raw
    data = bytearray(12)
    entries = []
    for crc, raw in [(filename_crc(n), v) for n, v in files.items()] + [(DIRECTORY_CRC, directory)]:
        entries.append((crc, len(data), len(raw)))
        comp = zlib.compress(raw)
        data.extend(struct.pack("<II", len(comp), len(raw)) + comp)
    offset = len(data)
    data.extend(struct.pack("<I", len(entries)))
    for entry in sorted(entries):
        data.extend(struct.pack("<III", *entry))
    struct.pack_into("<I4sI", data, 0, offset, b"PFS ", 0x20000)
    path.write_bytes(data)


class EQEmuTests(unittest.TestCase):
    def test_known_filename_crc(self):
        self.assertEqual(filename_crc("ai3d_test.ter"), 0x077bafd1)
        self.assertEqual(filename_crc("terrain.png"), 0x1ae39070)
        self.assertEqual(filename_crc("ai3d_test.zon"), 0xec3797d9)

    def test_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = generate_sources(Path(temp)/"source", "ai3d_test", 100, 80)
            obj = (folder/"ai3d_test.obj").read_text()
            self.assertIn("v -50.000000 -40.000000 0.000000", obj)
            self.assertEqual(sum(line.startswith("f ") for line in obj.splitlines()), 2)
            self.assertTrue((folder/"terrain.png").read_bytes().startswith(b"\x89PNG"))
            with self.assertRaises(ValueError):
                generate_sources(Path(temp)/"invalid", "../escape")
            with self.assertRaises(ValueError):
                generate_sources(Path(temp)/"invalid", "valid", float("nan"))

    def test_archive_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"ai3d_test.eqg"
            fixture_archive(path)
            report = inspect_archive(path, "ai3d_test", ("terrain.png",))
            self.assertEqual(report["directory_entries"], 4)
            self.assertEqual(len(report["files"]), 3)
            self.assertEqual(report["terrain"]["triangles"], 2)
            with self.assertRaises(ValueError):
                inspect_archive(path, "wrong")
            path.write_bytes(path.read_bytes()[:-5])
            with self.assertRaises(ValueError):
                inspect_archive(path)

    def test_cli_source_only_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            args = [sys.executable, "-m", "ai3d", "eqemu", "generate",
                    "--zone", "ai3d_test", "--source-only", "--output-root", temp]
            result = subprocess.run(args, cwd=REPO, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads((Path(temp)/"ai3d_test/report.json").read_text())
            self.assertEqual(report["status"], "source_only")
            again = subprocess.run(args, cwd=REPO, capture_output=True, text=True)
            self.assertNotEqual(again.returncode, 0)

    def test_compiler_timeout_diagnostics(self):
        from ai3d.export.eqemu.compiler import compile_zone
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            compiler = root / "compiler"
            compiler.mkdir()
            (compiler / "eqgzi.exe").touch()
            (compiler / "gui").mkdir()
            source = root / "source"
            source.mkdir()
            target = root / "ai3d_test.eqg"
            exc = subprocess.TimeoutExpired("wine", 900, output=b"import progress", stderr=b"diagnostic")
            with patch("ai3d.export.eqemu.compiler.subprocess.run", side_effect=exc) as run:
                with self.assertRaisesRegex(RuntimeError, "exceeded 900 seconds") as error:
                    compile_zone(source, target, "ai3d_test", compiler, timeout=900)
                self.assertIn("import progress", str(error.exception))
                self.assertIn("diagnostic", str(error.exception))
                self.assertEqual(run.call_args.kwargs["timeout"], 900)
            self.assertFalse(target.exists())
            with self.assertRaises(ValueError):
                compile_zone(source, target, "ai3d_test", compiler, timeout=0)
