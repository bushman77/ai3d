"""Loopback-only tests for Studio's existing terrain viewer launch protocol."""
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import unittest
import urllib.request

ROOT = Path(__file__).resolve().parents[1]

class StudioWorldLauncherTests(unittest.TestCase):
    def test_ephemeral_port_and_parent_pipe_lifetime(self):
        code = (
            "from types import SimpleNamespace\n"
            "from tools.unreal.terrain_viewer import serve\n"
            "serve(SimpleNamespace(info={'test': True}),0,studio_session=True)\n"
        )
        child = subprocess.Popen([sys.executable, "-u", "-c", code], cwd=ROOT,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        try:
            lines = queue.Queue()
            threading.Thread(target=lambda: lines.put(child.stdout.readline()), daemon=True).start()
            line = lines.get(timeout=15).strip()
            self.assertTrue(line.startswith("AI3D_STUDIO_READY "), line)
            port = int(line.split()[-1])
            self.assertGreaterEqual(port, 1024)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(f"http://127.0.0.1:{port}/info", timeout=5) as response:
                self.assertEqual(json.load(response), {"test": True})
                csp = response.headers["Content-Security-Policy"]
                self.assertIn("frame-ancestors tauri://localhost", csp)
                self.assertNotIn("frame-ancestors *", csp)
            child.stdin.close()
            self.assertEqual(child.wait(timeout=5), 0)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            if not child.stdin.closed:
                child.stdin.close()
            child.stdout.close()
            child.stderr.close()

if __name__ == "__main__":
    unittest.main()
