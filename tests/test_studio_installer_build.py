"""Offline tests of exact-commit installer manifest verification."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

spec=importlib.util.spec_from_file_location("ai3d_build",Path(__file__).resolve().parents[1]/"scripts/ai3d-build.py")
build=importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

class InstallerManifestTests(unittest.TestCase):
    def test_exact_commit_and_integrity(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            file=folder/"ai3d-studio-windows-x64.exe"
            file.write_bytes(b"test installer")
            commit="a"*40
            build.write_manifest(folder,commit,"windows","0.1.0",{"npm":False,"cargo":False})
            self.assertEqual(build.verify(folder,commit,"windows")["version"],"0.1.0")
            with self.assertRaises(RuntimeError):
                build.verify(folder,"b"*40,"windows")
            with self.assertRaises(RuntimeError):
                build.verify(folder,commit,"linux")
            file.write_bytes(b"test tampered!")
            with self.assertRaises(RuntimeError):
                build.verify(folder,commit,"windows")

    def test_incomplete_linux_output(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            (folder/"ai3d-studio-linux-x64.deb").write_bytes(b"deb")
            with self.assertRaises(RuntimeError):
                build.write_manifest(folder,"a"*40,"linux","0.1.0",{})

    def test_stale_bundle_is_not_selected(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            (folder/"setup.exe").write_bytes(b"installer")
            self.assertEqual(build.one_file(folder,".exe").name,"setup.exe")
            (folder/"old.exe").write_bytes(b"old installer")
            with self.assertRaises(RuntimeError):
                build.one_file(folder,".exe")

if __name__=="__main__":
    unittest.main()
