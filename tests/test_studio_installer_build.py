"""Offline tests of exact-commit installer manifest verification."""
import importlib.util
import tempfile
import unittest
import json
from unittest.mock import patch
from pathlib import Path

spec=importlib.util.spec_from_file_location("ai3d_build",Path(__file__).resolve().parents[1]/"scripts/ai3d-build.py")
build=importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

class InstallerDispatchTests(unittest.TestCase):
    def test_request_dispatches_main_without_git_push(self):
        sha="a"*40
        with patch.object(build,"clean_commit",return_value=sha), \
                patch.object(build,"git",side_effect=["main",sha]), \
                patch.object(build,"gh_ready"), \
                patch.object(build,"run") as run, \
                patch("builtins.input",return_value="BUILD"):
            build.request_windows()
        self.assertEqual([call.args for call in run.call_args_list], [
            ("git","fetch","origin","main"),
            ("gh","workflow","run","studio-installers.yml","--repo",build.REPO,
             "--ref","main","--raw-field",f"expected_sha={sha}")])

    def test_request_rejects_unsynchronized_main(self):
        with patch.object(build,"clean_commit",return_value="a"*40), \
                patch.object(build,"git",side_effect=["main","b"*40]), \
                patch.object(build,"gh_ready"), patch.object(build,"run") as run:
            with self.assertRaisesRegex(RuntimeError,"Synchronize"):
                build.request_windows()
        run.assert_called_once_with("git","fetch","origin","main")

    def test_cancel_does_not_dispatch(self):
        sha="a"*40
        with patch.object(build,"clean_commit",return_value=sha), \
                patch.object(build,"git",side_effect=["main",sha]), \
                patch.object(build,"gh_ready"), patch.object(build,"run") as run, \
                patch("builtins.input",return_value=""):
            build.request_windows()
        run.assert_called_once_with("git","fetch","origin","main")

    def test_runs_supports_dispatch_and_legacy_exact_commit(self):
        sha="a"*40
        def row(id,branch,event,commit=sha,workflow=build.WORKFLOW):
            return dict(databaseId=id,headSha=commit,headBranch=branch,
                        workflowName=workflow,event=event)
        data=[row(1,"main","workflow_dispatch"),
              row(2,"studio-build/windows/old","push"),
              row(3,"main","push"),
              row(4,"main","workflow_dispatch","b"*40),
              row(5,"main","workflow_dispatch",workflow="Unrelated")]
        with patch.object(build,"gh_ready"), \
                patch.object(build,"run",return_value=json.dumps(data)) as run:
            self.assertEqual([r["databaseId"] for r in build.runs(sha)],[1,2])
        self.assertIn("--workflow",run.call_args.args)
        self.assertEqual(run.call_args.args[-2:],("--commit",sha))

class InstallerTestMenuTests(unittest.TestCase):
    def test_menu_runs_spatial_and_resource_regressions(self):
        with patch.object(build, "npm_command", return_value="npm"), \
                patch.object(build, "git", return_value="apps/studio/package-lock.json"), \
                patch.object(build, "run") as run:
            build.tests()
        commands = [call.args for call in run.call_args_list]
        self.assertIn(("npm", "run", "test:spatial"), commands)
        self.assertLess(commands.index(("npm", "run", "build")),
                        commands.index(("npm", "run", "test:spatial")))

class InstallerManifestTests(unittest.TestCase):
    def test_pipeline_payload_allowlist(self):
        for name in ("ai3d/cli.py","config/default.json","tools/unreal/UnrealInterchange.csproj","pipelines/image_to_3d.py"):
            self.assertTrue(build.payload_allowed(name),name)
        for name in ("../secret.py","C:/foo.py","ai3d/../foo.py","models/model.gguf","outputs/world.json","AiGameKit/install.sh","tools/unreal/bin/output.json","config/.env","tools/secret.json","ai3d/image.png"):
            self.assertFalse(build.payload_allowed(name),name)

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
