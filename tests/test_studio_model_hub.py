import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from ai3d import studio_model_hub as hub

class ModelHubTests(unittest.TestCase):
    def test_catalogue_does_not_modify_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"config").mkdir()
            (root/"config/default.json").write_text(Path("config/default.json").read_text())
            data = hub.inventory(root)
            self.assertEqual(len(data["catalogue"]), 5)
            self.assertFalse(hub.registry_path(root).exists())

    def test_inventory_without_workspace_helper_or_catalogue(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            helper = Path(hub.__file__).read_text(encoding="utf-8")
            result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", helper],
                cwd=root, input=json.dumps({"action": "inventory"}), text=True,
                capture_output=True, check=True, timeout=15)
            data = json.loads(result.stdout)
            self.assertEqual(data["catalogue"], [])
            self.assertIn("Pipeline catalogue unavailable", data["catalogue_warning"])
            self.assertEqual(data["models"], [])
            self.assertFalse(hub.registry_path(root).exists())

    def test_local_and_server_registration_and_role_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weight = root/"model.gguf"
            weight.write_bytes(b"test")
            m = hub.register(root, dict(name="Test", role="reasoning", source="local", path=str(weight)))
            self.assertEqual(hub.assign(root, dict(role="reasoning", id=m["id"])), {"reasoning":m["id"]})
            with self.assertRaises(ValueError):
                hub.assign(root, dict(role="vision", id=m["id"]))
            s = hub.register(root, dict(name="Vision", role="vision", source="server",
                endpoint="http://127.0.0.1:8080/v1", model="test-vlm"))
            hub.assign(root, dict(role="vision", id=s["id"]))
            self.assertEqual(hub.read_registry(root)["assignments"]["vision"], s["id"])
            self.assertNotIn("reasoning", hub.assign(root, dict(role="reasoning", id="")))
            with self.assertRaises(ValueError):
                hub.register(root, dict(name="Invalid",role="vision",source="server",
                    endpoint="http://user:secret@localhost/v1",model="test"))

    def test_download_pins_revision_and_checks_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); path=root/"cached.gguf"; path.write_bytes(b"abc")
            rev="a"*40
            info=SimpleNamespace(sha=rev,siblings=[SimpleNamespace(rfilename="model.gguf",size=3)])
            req=dict(repo="owner/model",filename="model.gguf",revision=rev,bytes=3,confirmed=True)
            from unittest.mock import Mock
            api=Mock();api.model_info.return_value=info;fetch=Mock(return_value=str(path))
            with patch.object(hub,"hub",return_value=(api,fetch)), patch.object(hub,"check_download_space") as check:
                with self.assertRaises(ValueError):
                    hub.download(root, dict(req,confirmed=False))
                with self.assertRaises(ValueError):
                    hub.download(root, dict(req,bytes=4))
                m=hub.download(root,req)
                self.assertEqual(m["revision"],rev)
                self.assertEqual(fetch.call_args.kwargs["revision"],rev)
                self.assertEqual(hub.download(root,req)["id"],m["id"])
                self.assertEqual(fetch.call_count,1)
                check.assert_called_once_with("owner/model","model.gguf",rev,3,2.0)
                hub.declare(root,dict(id=m["id"],role="reasoning"))
                hub.assign(root,dict(role="reasoning",id=m["id"]))
                self.assertEqual(hub.read_registry(root)["assignments"]["reasoning"],m["id"])

    def test_cache_reserve_blocks_download_and_preserves_cached_files(self):
        import sys
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            cached=root/"model.gguf"
            cached.write_bytes(b"abc")
            lookup=Mock(return_value=None)
            fake=SimpleNamespace(constants=SimpleNamespace(HF_HUB_CACHE=str(root/"new-cache")),
                                 try_to_load_from_cache=lookup)
            with patch.dict(sys.modules, {"huggingface_hub":fake}), patch.object(
                    hub.shutil,"disk_usage",return_value=SimpleNamespace(free=1024)):
                with self.assertRaisesRegex(ValueError,"Insufficient free space"):
                    hub.check_download_space("owner/model","model.gguf","a"*40,3,2)
                hub.check_download_space("owner/model","model.gguf","a"*40,3,0)
                lookup.return_value=str(cached)
                hub.check_download_space("owner/model","model.gguf","a"*40,3,2)

    def test_invalid_repository_and_path(self):
        for repo in ("../model","https://huggingface.co/a/b","a/b/c"):
            with self.assertRaises(ValueError):hub.repository(repo)
        for path in ("../model.gguf","/model.gguf","a//b.gguf","script.py","a\\b.gguf"):
            with self.assertRaises(ValueError):hub.filename(path)

if __name__=="__main__":
    unittest.main()
