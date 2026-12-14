import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from ai3d import studio_model_hub as hub

class ModelHubTests(unittest.TestCase):
    def test_reuse_pipeline_vlm_is_idempotent_and_preserves_reasoning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weight = root / "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf"
            projector = root / "Qwen2.5-VL-7B-Instruct-mmproj-BF16.gguf"
            weight.write_bytes(b"weights")
            projector.write_bytes(b"projector")
            data = {"schema":"ai3d.model-hub.v1", "models":[
                {"id":"server", "source":"server", "endpoint":"http://127.0.0.1:8080/v1", "model":str(weight)},
                {"id":"reason", "source":"local"}], "assignments":{"vision":"server","reasoning":"reason"}}
            recipes = [{"files":[{"component":"image-encoder","path":str(weight),"present":True},
                                 {"component":"edit-projector","path":str(projector),"present":True}]}]
            def classify(path):
                return {"architecture":"qwen2vl","roles":["vision"]} if path == weight else {"architecture":"clip","roles":[]}
            with patch.object(hub,"gguf_classification",side_effect=classify):
                hub.reuse_pipeline_vision(root,data,recipes)
                hub.reuse_pipeline_vision(root,data,recipes)
            self.assertEqual(len(data["models"]),3)
            self.assertEqual(data["assignments"]["reasoning"],"reason")
            self.assertEqual(data["assignments"]["vision"],data["models"][-1]["id"])
            self.assertEqual(hub.read_registry(root)["models"][-1]["projector"],str(projector))

    def test_search_works_with_legacy_and_current_hub_signatures(self):
        calls = []
        model = SimpleNamespace(id="owner/model", pipeline_tag="image-text-to-text", downloads=123)
        class Legacy:
            def list_models(self, *, search, limit, sort, direction, token):
                calls.append((search, limit, sort, direction, token))
                return iter([model])
        class Current:
            def list_models(self, *, search, limit, sort, token):
                calls.append((search, limit, sort, None, token))
                return iter([model])
        for api in (Legacy(), Current()):
            with patch.object(hub, "hub", return_value=(api, None)):
                self.assertEqual(hub.search(" vision ")[0]["repo"], "owner/model")
        self.assertEqual(calls, [("vision", 30, "downloads", -1, False),
                                 ("vision", 30, "downloads", None, False)])

    def test_pipeline_discovery_works_without_direction_parameter(self):
        class Current:
            def list_models(self, *, search, pipeline_tag, limit, sort, token):
                if (search, pipeline_tag, limit, sort, token) != ("GGUF", "image-text-to-text", 6, "downloads", False):
                    raise AssertionError("Discovery filters changed")
                return iter([SimpleNamespace(id="owner/vision-GGUF")])
            def model_info(self, repo, **kwargs):
                return SimpleNamespace(sha="a"*40, siblings=[], pipeline_tag="image-text-to-text", gated=False)
        with tempfile.TemporaryDirectory() as tmp, patch.object(hub, "hub", return_value=(Current(), None)), patch.object(hub, "catalogue", return_value=[]), patch.object(hub, "memory_budget", return_value={}), patch.object(hub, "screen_weight", return_value="unknown"):
            result = hub.discover_pipeline(Path(tmp), {"role":"vision", "hardware":{}, "performance":{}})
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["inspected"], 1)
        self.assertEqual(result["candidates"][0]["repo"], "owner/vision-GGUF")

    def test_search_does_not_swallow_unrelated_provider_errors(self):
        class Broken:
            def list_models(self, *, search, limit, sort, token):
                raise TypeError("unrelated provider error")
        with patch.object(hub, "hub", return_value=(Broken(), None)):
            with self.assertRaisesRegex(TypeError, "unrelated provider error"):
                hub.search("vision")

    def test_cross_platform_cache_roots_and_custom_directories(self):
        import os
        import struct
        def model(path):
            path.parent.mkdir(parents=True, exist_ok=True)
            key, val = b"general.architecture", b"qwen3"
            path.write_bytes(b"GGUF" + struct.pack("<IQQQ",3,1,1,len(key)) + key
                             + struct.pack("<IQ",8,len(val)) + val)
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp).resolve()
            root=base/"workspace"
            root.mkdir()
            home=base/"home"
            home.mkdir()
            extra=base/"Other drive models"
            model(extra/"extra.gguf")
            cache=base/"hf custom"/"hub"
            model(cache/"models--owner--model"/"snapshots"/"revision"/"hf.gguf")
            model(home/".lmstudio"/"models"/"vendor"/"lm.gguf")
            with patch.object(Path,"home",return_value=home), patch.dict(os.environ,
                    {"HF_HOME":str(cache.parent),"OLLAMA_MODELS":str(base/"empty-ollama")},clear=True), patch.object(hub,"catalogue",return_value=[]):
                hub.dispatch(root,{"action":"add_scan_directory","path":str(extra)})
                hub.dispatch(root,{"action":"add_scan_directory","path":str(extra)})
                self.assertEqual(hub.inventory(root)["scan_directories"],[str(extra)])
                result=hub.dispatch(root,{"action":"scan_local_gguf","register_detected":True})
                self.assertEqual(result["registered"],3)
                self.assertEqual({m["name"] for m in hub.inventory(root)["models"]},{"extra.gguf","hf.gguf","lm.gguf"})
                hub.dispatch(root,{"action":"remove_scan_directory","path":str(extra)})
                self.assertEqual(hub.inventory(root)["scan_directories"],[])
                self.assertEqual(len(hub.inventory(root)["models"]),3)
                self.assertTrue((extra/"extra.gguf").exists())
                with self.assertRaises(ValueError):
                    hub.dispatch(root,{"action":"add_scan_directory","path":str(home)})
                with self.assertRaises(ValueError):
                    hub.dispatch(root,{"action":"add_scan_directory","path":base.anchor})

    def test_hf_snapshot_alias_keeps_filename_and_blocks_external_link(self):
        import os
        import struct
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            cache=root/"cache"
            repo=cache/"models--org--model"
            blob=repo/"blobs"/"hash"
            blob.parent.mkdir(parents=True)
            key,val=b"general.architecture",b"qwen3"
            blob.write_bytes(b"GGUF"+struct.pack("<IQQQ",3,1,1,len(key))+key+struct.pack("<IQ",8,len(val))+val)
            snap=repo/"snapshots"/"revision"
            snap.mkdir(parents=True)
            alias=snap/"model.gguf"
            outside=root/"outside.gguf"
            outside.write_bytes(blob.read_bytes())
            try:
                alias.symlink_to(blob)
                (snap/"outside.gguf").symlink_to(outside)
            except (OSError,NotImplementedError):
                self.skipTest("Symbolic links unavailable on this host")
            with patch.object(Path,"home",return_value=root/"fake-home"),patch.dict(os.environ,
                    {"HF_HUB_CACHE":str(cache)},clear=True),patch.object(hub,"catalogue",return_value=[]):
                result=hub.dispatch(root,{"action":"scan_local_gguf","register_detected":True})
                self.assertEqual(result["registered"],1)
                model=hub.inventory(root)["models"][0]
                self.assertEqual(model["path"],str(alias))
                self.assertEqual(model["roles"],["reasoning"])
                self.assertEqual(hub.dispatch(root,{"action":"scan_local_gguf","register_detected":True})["registered"],0)

    def test_offline_ollama_manifest_inventory_checks_blob_sizes(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            store=Path(tmp).resolve()
            manifest=store/"manifests"/"registry.ollama.ai"/"library"/"qwen"/"latest"
            manifest.parent.mkdir(parents=True)
            blobs=store/"blobs"
            blobs.mkdir()
            digest="sha256:"+"a"*64
            blob=blobs/digest.replace(":","-")
            blob.write_bytes(b"test")
            layer={"digest":digest,"size":4}
            manifest.write_text(json.dumps({"config":layer,"layers":[layer]}),encoding="utf-8")
            with patch.dict(os.environ,{"OLLAMA_MODELS":str(store)},clear=True):
                rows,warnings=hub.ollama_manifest_inventory()
                self.assertFalse(warnings)
                self.assertEqual(rows[0]["name"],"registry.ollama.ai/library/qwen:latest")
                self.assertTrue(rows[0]["files_present"])
                blob.unlink()
                self.assertFalse(hub.ollama_manifest_inventory()[0][0]["files_present"])


    def test_gguf_metadata_classification_and_multirole_defaults(self):
        import struct
        def gguf(path, architecture, pooling=None, endian="<"):
            def string(s):
                b=s.encode()
                return struct.pack(endian+"Q",len(b))+b
            fields=[string("general.architecture")+struct.pack(endian+"I",8)+string(architecture)]
            if pooling is not None:
                fields.append(string(architecture+".pooling_type")+struct.pack(endian+"II",4,pooling))
            path.write_bytes(b"GGUF"+struct.pack(endian+"IQQ",3,1,len(fields))+b"".join(fields))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            models=root/"models"
            models.mkdir()
            gguf(models/"arbitrary.gguf","qwen3")
            gguf(models/"multimodal.gguf","qwen3vl",endian=">")
            gguf(models/"embedding.gguf","qwen3",3)
            gguf(models/"rerank.gguf","qwen3",4)
            gguf(models/"unknown.gguf","unknown")
            gguf(models/"auxiliary.gguf","clip")
            (models/"broken.gguf").write_bytes(b"GGUF"+struct.pack("<IQQ",3,1,1))
            with patch.object(Path,"home",return_value=root/"fake-home"), patch.object(hub,"catalogue",return_value=[]):
                result=hub.dispatch(root,{"action":"scan_local_gguf","register_detected":True})
                self.assertEqual(result["registered"],3)
                inv=hub.inventory(root)
                self.assertEqual(inv["assignments"],{})
                by_name={m["name"]:m for m in inv["models"]}
                self.assertEqual(by_name["arbitrary.gguf"]["roles"],["reasoning"])
                self.assertEqual(by_name["embedding.gguf"]["roles"],["embedding"])
                m=by_name["multimodal.gguf"]
                self.assertEqual(m["roles"],["reasoning","vision"])
                self.assertTrue(m["classification"]["requires_projector"])
                hub.assign(root,{"role":"reasoning","id":m["id"]})
                hub.assign(root,{"role":"vision","id":m["id"]})
                self.assertEqual(hub.inventory(root)["assignments"],{"reasoning":m["id"],"vision":m["id"]})
                self.assertEqual(hub.dispatch(root,{"action":"scan_local_gguf","register_detected":True})["registered"],0)
                self.assertEqual(len(hub.inventory(root)["models"]),3)

    def test_provider_multirole_registration_preserves_identity_and_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            req=dict(source="server",name="Multimodal",model="model",endpoint="http://127.0.0.1:8080")
            a=hub.register(root,dict(req,role="reasoning",make_default=True))
            b=hub.register(root,dict(req,role="vision",roles=["reasoning","vision"],make_default=True))
            self.assertEqual(a["id"],b["id"])
            self.assertEqual(len(hub.inventory(root)["models"]),1)
            self.assertEqual(set(b["roles"]),{"reasoning","vision"})
            self.assertEqual(hub.inventory(root)["assignments"],{"reasoning":a["id"],"vision":a["id"]})


    def test_pipeline_recipe_defaults_share_role_assignments(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            recipes = [
                {"id":"mini","role":"geometry","files":[{"present":True}]},
                {"id":"mv","role":"geometry","files":[{"present":True}]},
                {"id":"image","role":"image","files":[{"present":True},{"present":True}]},
                {"id":"incomplete","role":"image_edit","files":[{"present":True},{"present":False}]},
                {"id":"paint","role":"texture","files":[]},
            ]
            with patch.object(hub, "catalogue", return_value=recipes):
                hub.assign(root, dict(role="geometry", id="recipe:mini"))
                hub.assign(root, dict(role="image", id="recipe:image"))
                hub.assign(root, dict(role="geometry", id="recipe:mv"))
                self.assertEqual(hub.inventory(root)["assignments"],
                                 {"geometry":"recipe:mv", "image":"recipe:image"})
                for role, ident in (("image_edit","recipe:incomplete"), ("texture","recipe:paint"),
                                    ("geometry","recipe:image"), ("geometry","recipe:unknown")):
                    with self.assertRaises(ValueError):
                        hub.assign(root, dict(role=role, id=ident))
                hub.assign(root, dict(role="geometry", id=""))
                self.assertEqual(hub.inventory(root)["assignments"], {"image":"recipe:image"})


    def test_register_as_default_is_persistent_and_role_specific(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weights = root / "model.gguf"
            weights.write_bytes(b"GGUF")
            llm = hub.register(root, dict(source="local", name="Planner", role="reasoning",
                                         path=str(weights), make_default=True))
            req = dict(source="server", name="Vision", role="vision",
                       endpoint="http://127.0.0.1:8080/v1", model="vision-model")
            vlm = hub.register(root, req)
            self.assertEqual(hub.inventory(root)["assignments"], {"reasoning":llm["id"]})
            self.assertEqual(hub.register(root, dict(req, make_default=True))["id"], vlm["id"])
            self.assertEqual(hub.inventory(root)["assignments"], {"reasoning":llm["id"], "vision":vlm["id"]})
            self.assertEqual(len(hub.read_registry(root)["models"]), 2)
            with self.assertRaises(ValueError):
                hub.register(root, dict(req, make_default="false"))
            hub.assign(root, dict(role="reasoning", id=""))
            self.assertEqual(hub.inventory(root)["assignments"], {"vision":vlm["id"]})

    def test_local_gguf_scan_excludes_registered_and_pipeline_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            models = root / "models"
            models.mkdir()
            for name in ("qwen.gguf", "mmproj.gguf", "split-00001-of-00002.gguf",
                         "registered.gguf", "pipeline.gguf", "qwen-image-edit.gguf"):
                (models / name).write_bytes(b"GGUF" + (3).to_bytes(4,"little") + (1).to_bytes(8,"little") + (0).to_bytes(8,"little"))
            (models / "ggml-vocab-llama.gguf").write_bytes(b"GGUF" + (3).to_bytes(4,"little") + bytes(16))
            (models / "invalid.gguf").write_bytes(b"not a gguf")
            hub.register(root, dict(source="local", name="Registered", role="reasoning",
                                    path=str(models / "registered.gguf")))
            with patch.object(Path, "home", return_value=root / "fake-home"), patch.object(
                    hub, "catalogue", return_value=[{"files":[{"path":str(models / "pipeline.gguf")}]}]):
                result = hub.dispatch(root, {"action":"scan_local_gguf"})
            self.assertEqual({c["name"]:c["kind"] for c in result["candidates"]},
                             {"qwen.gguf":"unclassified", "mmproj.gguf":"companion",
                              "split-00001-of-00002.gguf":"shard", "qwen-image-edit.gguf":"possible_diffusion"})
            self.assertEqual(len(hub.read_registry(root)["models"]), 1)

    def test_provider_registration_deduplicates_without_local_weights(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            req = dict(action="register", source="server", name="qwen3:14b",
                       model="qwen3:14b", endpoint="http://127.0.0.1:11434/v1",
                       role="reasoning")
            first = hub.dispatch(root, req)
            second = hub.dispatch(root, req)
            self.assertEqual(first["id"], second["id"])
            self.assertEqual(len(hub.read_registry(root)["models"]), 1)
            self.assertNotIn("path", first)
            hub.dispatch(root, dict(action="assign", role="reasoning", id=first["id"]))
            self.assertEqual(hub.inventory(root)["assignments"]["reasoning"], first["id"])
            with self.assertRaises(ValueError):
                hub.dispatch(root, dict(req, role="geometry"))

    def test_catalogue_does_not_modify_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"config").mkdir()
            # The shipped config can refer to ~/models, where a developer
            # may have an actual reusable Qwen VLM pair. Keep this empty
            # catalogue fixture independent of installed host weights.
            config = json.loads(Path("config/default.json").read_text(encoding="utf-8"))
            for key in ("qwen_model_dir", "qwen_edit_model_dir", "hunyuan_models"):
                config["paths"][key] = str(root / "fixture-models" / key)
            (root/"config/default.json").write_text(json.dumps(config), encoding="utf-8")
            data = hub.inventory(root)
            self.assertEqual(len(data["catalogue"]), 5)
            self.assertFalse(any(f["present"] for recipe in data["catalogue"] for f in recipe["files"]))
            self.assertFalse(hub.registry_path(root).exists())

    def test_pipeline_location_override_shared_and_persistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"config").mkdir()
            config = root/"config/default.json"
            original = Path("config/default.json").read_text(encoding="utf-8")
            config.write_text(original, encoding="utf-8")
            alternate = root/"different model directory"
            alternate.mkdir()
            model = alternate/"encoder.gguf"
            model.write_bytes(b"test")
            hub.dispatch(root, dict(action="set_component_location",
                component="image-encoder", path=str(model)))
            recipes = hub.inventory(root)["catalogue"]
            shared = [f for r in recipes for f in r["files"] if f["component"]=="image-encoder"]
            self.assertEqual(len(shared), 2)
            for f in shared:
                self.assertEqual(f["path"], str(model))
                self.assertTrue(f["overridden"])
                self.assertTrue(f["present"])
            self.assertEqual(config.read_text(encoding="utf-8"), original)
            model.unlink()
            self.assertFalse(next(f for f in hub.catalogue(root)[0]["files"]
                                  if f["component"]=="image-encoder")["present"])
            hub.set_component_location(root, dict(component="image-encoder", path=""))
            f = next(f for f in hub.catalogue(root)[0]["files"] if f["component"]=="image-encoder")
            self.assertFalse(f["overridden"])
            self.assertEqual(f["path"], f["default_path"])

    def test_pipeline_location_rejects_invalid_or_empty_weights(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wrong = root/"model.gguf"
            wrong.write_bytes(b"test")
            empty = root/"empty.safetensors"
            empty.touch()
            for component, path in [
                ("unknown", str(wrong)),
                ("image-vae", str(wrong)),
                ("image-vae", str(empty)),
                ("image-diffusion", str(root/"missing.gguf")),
                ("image-diffusion", "relative.gguf"),
            ]:
                with self.assertRaises(ValueError):
                    hub.set_component_location(root, dict(component=component, path=path))
            self.assertFalse(hub.registry_path(root).exists())

    def test_inventory_without_workspace_helper_or_catalogue(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            helper = Path(hub.__file__).read_text(encoding="utf-8")
            # Match Studio's short bootstrap and stdin transport. The full
            # helper exceeds Windows CreateProcess' command-line limit.
            bootstrap = 'import io,json,sys; payload=json.load(sys.stdin); sys.stdin=io.StringIO(json.dumps(payload["request"])); exec(compile(payload["source"], "<embedded model hub>", "exec"), {"__name__":"__main__"})'
            result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", bootstrap],
                cwd=root, input=json.dumps(dict(source=helper, request=dict(action="inventory"))),
                text=True, capture_output=True, check=True, timeout=15)
            data = json.loads(result.stdout)
            self.assertEqual(data["catalogue"], [])
            self.assertIn("Pipeline catalogue unavailable", data["catalogue_warning"])
            self.assertEqual(data["models"], [])
            self.assertFalse(hub.registry_path(root).exists())

    def test_embedded_resource_helper_transport_without_workspace(self):
        import subprocess
        import sys
        from ai3d import studio_resources
        helper = Path(studio_resources.__file__).read_text(encoding="utf-8") + "\n" + Path(hub.__file__).read_text(encoding="utf-8")
        bootstrap = 'import io,json,sys; payload=json.load(sys.stdin); sys.stdin=io.StringIO(json.dumps(payload["request"])); exec(compile(payload["source"], "<embedded model hub>", "exec"), {"__name__":"__main__"})'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Check the same isolated stdin transport used by native Studio.
            result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", bootstrap],
                cwd=root, input=json.dumps(dict(source=helper, request=dict(action="inventory"))),
                text=True, capture_output=True, check=True, timeout=15)
            self.assertEqual(json.loads(result.stdout)["models"], [])
            # Exercise the embedded shared policy without a network request.
            source = helper + '\nprint(json.dumps(memory_budget({"total_ram_bytes": 15*GIB, "available_ram_bytes": 10*GIB}, {"system_ram_reserve_gib": 2})))\n'
            result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", bootstrap],
                cwd=root, input=json.dumps(dict(source=source, request=dict(action="inventory"))),
                text=True, capture_output=True, check=True, timeout=15)
            budget = json.loads(result.stdout.splitlines()[-1])
            self.assertEqual(budget["ram_bytes"], 8 * 1024**3)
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
            root=Path(tmp); path=root/"models"/"cached.gguf"
            rev="a"*40
            info=SimpleNamespace(sha=rev,siblings=[SimpleNamespace(rfilename="model.gguf",size=3)])
            req=dict(repo="owner/model",filename="model.gguf",revision=rev,bytes=3,confirmed=True)
            from unittest.mock import Mock
            api=Mock();api.model_info.return_value=info
            def write_weight(**kwargs):
                self.assertTrue(path.parent.is_dir())
                path.write_bytes(b"abc")
                return str(path)
            fetch=Mock(side_effect=write_weight)
            with patch.object(hub,"hub",return_value=(api,fetch)), patch.object(hub,"check_download_space") as check:
                with self.assertRaises(ValueError):
                    hub.download(root, dict(req,confirmed=False))
                with self.assertRaises(ValueError):
                    hub.download(root, dict(req,bytes=4))
                self.assertFalse(path.parent.exists())
                self.assertEqual(hub.inventory(root)["default_download_directory"],str(path.parent.resolve()))
                self.assertFalse(path.parent.exists())
                m=hub.download(root,req)
                self.assertEqual(fetch.call_args.kwargs["cache_dir"],str(path.parent.resolve()))
                self.assertEqual(m["revision"],rev)
                self.assertEqual(fetch.call_args.kwargs["revision"],rev)
                self.assertEqual(hub.download(root,req)["id"],m["id"])
                self.assertEqual(fetch.call_count,1)
                check.assert_called_once_with("owner/model","model.gguf",rev,3,2.0,path.parent.resolve())
                hub.declare(root,dict(id=m["id"],role="reasoning"))
                hub.assign(root,dict(role="reasoning",id=m["id"]))
                self.assertEqual(hub.read_registry(root)["assignments"]["reasoning"],m["id"])

    def test_cache_reserve_blocks_download_and_preserves_cached_files(self):
        import sys
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"new-cache").mkdir()
            cached=root/"new-cache"/"model.gguf"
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

    def test_selected_download_cache_and_reserve(self):
        import sys
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            destination=root/"selected cache"
            destination.mkdir()
            default=root/"default cache"
            default.mkdir()
            fake=SimpleNamespace(constants=SimpleNamespace(HF_HUB_CACHE=str(default)),
                                 try_to_load_from_cache=Mock(return_value=None))
            rev="a"*40
            info=SimpleNamespace(sha=rev,siblings=[SimpleNamespace(rfilename="model.gguf",size=3)])
            req=dict(repo="owner/model",filename="model.gguf",revision=rev,bytes=3,confirmed=True)
            api=Mock()
            api.model_info.return_value=info
            model=destination/"model.gguf"
            model.write_bytes(b"abc")
            fetch=Mock(return_value=str(model))
            hub.set_download_directory(root,dict(path=str(destination)))
            self.assertEqual(hub.read_registry(root)["download_directory"],str(destination.resolve()))
            with patch.dict(sys.modules,{"huggingface_hub":fake}), patch.object(hub,"hub",return_value=(api,fetch)), patch.object(hub.shutil,"disk_usage",return_value=SimpleNamespace(free=2)) as usage:
                with self.assertRaisesRegex(ValueError,"Insufficient free space"):
                    hub.download(root,dict(req,minimum_free_gib=0))
                fetch.assert_not_called()
                usage.assert_called_once_with(destination.resolve())
                usage.return_value=SimpleNamespace(free=3*1024**3)
                result=hub.download(root,req)
                self.assertEqual(fetch.call_args.kwargs["cache_dir"],str(destination.resolve()))
                self.assertEqual(result["path"],str(model))
            hub.set_download_directory(root,dict(path=""))
            self.assertEqual(hub.read_registry(root)["download_directory"],"")
            self.assertEqual(hub.inventory(root)["default_download_directory"],str((root/"models").resolve()))
            self.assertTrue(model.exists())
            self.assertFalse((root/"models").exists())

    def test_invalid_repository_and_path(self):
        for repo in ("../model","https://huggingface.co/a/b","a/b/c"):
            with self.assertRaises(ValueError):hub.repository(repo)
        for path in ("../model.gguf","/model.gguf","a//b.gguf","script.py","a\\b.gguf"):
            with self.assertRaises(ValueError):hub.filename(path)

if __name__=="__main__":
    unittest.main()
