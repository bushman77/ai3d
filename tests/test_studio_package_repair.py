"""Offline policy tests for the cross-platform Studio package repair helper."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "apps/studio/src-tauri/src/package_repair.py"
spec = importlib.util.spec_from_file_location("studio_package_repair", path)
repair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repair)

def row(name="pymeshlab", version="1.0.0"):
    return {"metadata": {"name": name, "version": version},
            "download_info": {
                "url": "https://files.pythonhosted.org/packages/test.whl",
                "archive_info": {"hashes": {"sha256": "a" * 64}}}}

def report(*rows):
    return {"version": "1", "install": list(rows)}

class PackageRepairTests(unittest.TestCase):
    def test_accepts_hashed_wheel_and_missing_dependency(self):
        result = repair.checked_requirements(report(row(), row("numpy")), {}, "pymeshlab")
        self.assertEqual(result[0], "pymeshlab==1.0.0 --hash=sha256:" + "a" * 64)
        self.assertEqual(len(result), 2)

    def test_rejects_replacement_of_existing_package(self):
        with self.assertRaisesRegex(ValueError, "replace"):
            repair.checked_requirements(report(row(), row("numpy")), {"numpy": "0.9"}, "pymeshlab")

    def test_rejects_gpu_framework(self):
        with self.assertRaisesRegex(ValueError, "compute-compatible"):
            repair.checked_requirements(report(row(), row("torch")), {}, "pymeshlab")

    def test_rejects_nonwheel_untrusted_source_and_missing_hash(self):
        for url in ("https://files.pythonhosted.org/test.tar.gz", "https://example.com/test.whl"):
            r = row()
            r["download_info"]["url"] = url
            with self.assertRaises(ValueError):
                repair.checked_requirements(report(r), {}, "pymeshlab")
        r = row()
        r["download_info"]["archive_info"] = {}
        with self.assertRaises(ValueError):
            repair.checked_requirements(report(r), {}, "pymeshlab")

    def test_refuses_global_environment(self):
        with patch.object(repair.sys, "prefix", repair.sys.base_prefix):
            with self.assertRaisesRegex(ValueError, "virtual environment"):
                repair.repair("pymeshlab")

    def test_already_installed_does_not_invoke_pip(self):
        with patch.object(repair.sys, "prefix", str(Path("venv").absolute())), \
                patch.object(repair, "installed", return_value={"pymeshlab": "1.0"}), \
                patch.object(repair, "pip") as pip:
            result = repair.repair("pymeshlab")
            self.assertEqual(result["installed"], [])
            pip.assert_not_called()

if __name__ == "__main__":
    unittest.main()
