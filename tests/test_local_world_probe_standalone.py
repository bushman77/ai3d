"""Exercise the standalone import path used by terrain_viewer.py."""
import subprocess
import sys
import unittest
from pathlib import Path


class StandaloneProbeTests(unittest.TestCase):
    def test_isolated_probe_standalone_import(self):
        directory = Path(__file__).resolve().parents[1] / "tools" / "unreal"
        result = subprocess.run(
            [sys.executable, "-c",
             "from pathlib import Path; "
             "from local_world_probe import isolated_diagnostics; "
             "r = isolated_diagnostics(Path('.'), "
             "{'facilities': [{'id': 'f', 'label': 'test', 'page_ids': []}]}, "
             "{'pages': {}}, 'f', [0, 0, 0]); "
             "assert r['total_pages'] == 0"],
            cwd=directory, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
