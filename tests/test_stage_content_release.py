import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/stage-content-release.py"
spec = importlib.util.spec_from_file_location("stage_content_release", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ContentReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = self.root / "project.json"
        self.staging = self.root / "staging"
        self.project.write_text(json.dumps({
            "schema": "ai3d.project.v1", "id": "test-game",
            "publishing": {"provider": "github_releases",
                           "repository": "https://github.com/example/assets",
                           "staging_directory": str(self.staging)}
        }))
        self.world = self.root / "zone.eqg"
        self.world.write_bytes(b"synthetic world fixture")
        self.equipment = self.root / "model.glb"
        self.equipment.write_bytes(b"glTF" + struct.pack("<II", 2, 16) + b"test")

    def test_manifest_matches_staged_bytes_and_input_unchanged(self):
        folder = module.stage_release(self.project, "content-v1", self.world, [self.equipment])
        manifest = json.loads((folder / "manifest.json").read_text())
        self.assertEqual(manifest["schema"], "spacenova.content.v1")
        self.assertEqual(len(manifest["assets"]), 2)
        for entry, original in zip(manifest["assets"], [self.world, self.equipment]):
            raw = original.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            self.assertEqual(entry, {"kind": entry["kind"], "sha256": digest, "bytes": len(raw)})
            self.assertEqual((folder / f'{entry["kind"]}-{digest}{original.suffix}').read_bytes(), raw)
        with self.assertRaises(FileExistsError):
            module.stage_release(self.project, "content-v1", self.world)
        self.assertEqual(json.loads((folder / "manifest.json").read_text()), manifest)

    def test_duplicate_and_bad_glb_leave_no_package(self):
        with self.assertRaises(ValueError):
            module.stage_release(self.project, "duplicate", self.world, [self.equipment, self.equipment])
        self.assertFalse((self.staging / "duplicate").exists())
        self.equipment.write_bytes(b"invalid")
        with self.assertRaises(ValueError):
            module.stage_release(self.project, "invalid", self.world, [self.equipment])
        self.assertFalse((self.staging / "invalid").exists())

    def test_rejects_bad_tag_missing_configuration_and_wrong_extension(self):
        with self.assertRaises(ValueError):
            module.stage_release(self.project, "../escape", self.world)
        with self.assertRaises(ValueError):
            module.stage_release(self.project, "wrong-extension", self.equipment)
        self.project.write_text('{"schema":"ai3d.project.v1"}')
        with self.assertRaises(ValueError):
            module.stage_release(self.project, "no-settings", self.world)

    def test_cli_json_result_and_rights_gate(self):
        args = [sys.executable, str(SCRIPT), "--project", str(self.project), "--tag", "gui-v1",
                "--world", str(self.world), "--json"]
        blocked = subprocess.run(args, capture_output=True, text=True)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertFalse((self.staging / "gui-v1").exists())
        result = subprocess.run(args + ["--confirm-rights"], capture_output=True, text=True, check=True)
        payload = json.loads(result.stdout)
        self.assertEqual(Path(payload["directory"]), self.staging / "gui-v1")
        self.assertEqual(payload["manifest"], json.loads((self.staging / "gui-v1" / "manifest.json").read_text()))

    def test_inspect_rejects_corruption_and_unexpected_files(self):
        folder = module.stage_release(self.project, "inspect-v1", self.world, [self.equipment])
        result = module.inspect_release(self.project, "inspect-v1")
        self.assertEqual(result["manifest_sha256"], hashlib.sha256((folder / "manifest.json").read_bytes()).hexdigest())
        extra = folder / "secret.txt"
        extra.write_text("never upload")
        with self.assertRaises(ValueError):
            module.inspect_release(self.project, "inspect-v1")
        extra.unlink()
        asset = next(folder.glob("world-*.eqg"))
        asset.write_bytes(b"x" * asset.stat().st_size)
        with self.assertRaises(ValueError):
            module.inspect_release(self.project, "inspect-v1")

    def fake_github(self, corrupt=False, existing=False):
        state = {"draft": True, "assets": [], "upload": None, "calls": []}
        def run(gh, args, cwd):
            state["calls"].append(args[:2])
            op = tuple(args[:2])
            if op == ("repo", "view"):
                return json.dumps({"nameWithOwner":"example/assets","visibility":"PUBLIC"})
            if op == ("release", "list"):
                return json.dumps([{"tagName":"content-v1"}] if existing else [])
            if op == ("release", "create"):
                self.assertIn("--draft", args)
                state["upload"] = cwd
                state["assets"] = [{"name": p.name, "size": p.stat().st_size} for p in cwd.iterdir()]
                return ""
            if op == ("release", "view"):
                return json.dumps({"isDraft":state["draft"],"tagName":"content-v1","assets":state["assets"]})
            if op == ("release", "download"):
                dest = Path(args[args.index("--dir") + 1])
                for p in state["upload"].iterdir():
                    shutil.copyfile(p, dest / p.name)
                if corrupt:
                    target = next(dest.glob("world-*.eqg"))
                    target.write_bytes(b"x" * target.stat().st_size)
                return ""
            if op == ("release", "edit"):
                self.assertIn("--draft=false", args)
                state["draft"] = False
                return ""
            raise AssertionError(args)
        return run, state

    def test_publish_verifies_download_before_activation(self):
        module.stage_release(self.project, "content-v1", self.world, [self.equipment])
        digest = module.inspect_release(self.project, "content-v1")["manifest_sha256"]
        runner, state = self.fake_github()
        result = module.publish_release(self.project, "content-v1", digest, runner, "gh")
        self.assertFalse(state["draft"])
        self.assertEqual(result["url"], "https://github.com/example/assets/releases/tag/content-v1")
        self.assertLess(state["calls"].index(["release","download"]), state["calls"].index(["release","edit"]))

    def test_publish_rejects_corruption_existing_release_and_stale_review(self):
        module.stage_release(self.project, "content-v1", self.world)
        digest = module.inspect_release(self.project, "content-v1")["manifest_sha256"]
        for options in [{"corrupt":True}, {"existing":True}]:
            runner, state = self.fake_github(**options)
            with self.assertRaises(ValueError):
                module.publish_release(self.project, "content-v1", digest, runner, "gh")
            self.assertNotIn(["release","edit"], state["calls"])
            if options.get("existing"):
                self.assertNotIn(["release","create"], state["calls"])
        runner, state = self.fake_github()
        with self.assertRaises(ValueError):
            module.publish_release(self.project, "content-v1", "0"*64, runner, "gh")
        self.assertEqual(state["calls"], [])
        with self.assertRaises(ValueError):
            module.publish_release(self.project, "content-v1", digest, runner, "gh", expected_repository="https://github.com/example/other")
        self.assertEqual(state["calls"], [])

    def test_local_provider_can_stage_world_only(self):
        doc = json.loads(self.project.read_text())
        doc["publishing"]["provider"] = "local_directory"
        doc["publishing"]["repository"] = None
        self.project.write_text(json.dumps(doc))
        folder = module.stage_release(self.project, "local-v1", self.world)
        manifest = json.loads((folder / "manifest.json").read_text())
        self.assertEqual(len(manifest["assets"]), 1)


if __name__ == "__main__":
    unittest.main()
