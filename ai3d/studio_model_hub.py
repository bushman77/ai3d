"""Read-only discovery and explicit Hugging Face downloads for AI3D Studio.

No model code is imported or executed. The registry is local to the checkout,
and assignments are preferences, not a change to the existing CLI pipeline.
"""
import json
from inspect import signature
import os
from pathlib import Path, PurePosixPath
import re
import math
import shutil
import sys
import tempfile
from urllib.parse import urlsplit
import uuid

ROLES = ("reasoning", "vision", "image", "image_edit", "geometry", "texture", "embedding")
ALLOWED_SUFFIXES = {".gguf", ".safetensors", ".json", ".txt", ".model", ".bin", ".ckpt"}
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
REVISION = re.compile(r"[a-f0-9]{40}\Z")
ENDPOINT = "https://huggingface.co"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def repository(value):
    require(isinstance(value, str) and len(value) <= 200 and REPO.fullmatch(value)
            and ".." not in value and "--" not in value, "Invalid Hugging Face model repository")
    return value

def filename(value):
    require(isinstance(value, str) and 0 < len(value) <= 512 and "\\" not in value
            and not any(ord(c) < 32 for c in value), "Invalid model filename")
    p = PurePosixPath(value)
    require(not p.is_absolute() and all(x not in ("", ".", "..") for x in value.split("/"))
            and p.suffix.lower() in ALLOWED_SUFFIXES, "Choose a supported weights/config file")
    return value

def registry_path(root):
    return root / "outputs" / ".studio" / "model_hub.json"

def read_registry(root):
    path = registry_path(root)
    if not path.exists():
        return {"schema": "ai3d.model-hub.v1", "models": [], "assignments": {}}
    data = json.loads(path.read_text())
    require(data.get("schema") == "ai3d.model-hub.v1"
            and isinstance(data.get("models"), list)
            and isinstance(data.get("assignments"), dict), "Invalid local model registry")
    return data

def save_registry(root, data):
    path = registry_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="model_hub.", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as out:
            json.dump(data, out, indent=2)
            out.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def resolve(root, value):
    p = Path(value).expanduser()
    return p if p.is_absolute() else root / p

def file_status(path):
    try:
        return {"path": str(path), "present": path.is_file() and path.stat().st_size > 0,
                "bytes": path.stat().st_size if path.is_file() else None}
    except OSError:
        return {"path": str(path), "present": False, "bytes": None}

# Stable component IDs, independent of recipe order and filenames.
# The encoder and VAE are shared by image generation and image editing.
COMPONENTS = {
    "image-diffusion": ("Image diffusion weights", ".gguf"),
    "image-encoder": ("Shared language encoder", ".gguf"),
    "image-vae": ("Shared VAE", ".safetensors"),
    "edit-diffusion": ("Image editing diffusion weights", ".gguf"),
    "edit-projector": ("Vision projector (mmproj)", ".gguf"),
    "hunyuan-mini-checkpoint": ("Hunyuan3D-2mini checkpoint", ".safetensors"),
    "hunyuan-mv-checkpoint": ("Hunyuan3D-2mv checkpoint", ".safetensors"),
}

def component_status(component, default, overrides):
    label, suffix = COMPONENTS[component]
    override = overrides.get(component)
    require(override is None or isinstance(override, str), "Invalid saved model location")
    status = file_status(Path(override) if override else default)
    return dict(status, component=component, label=label, suffix=suffix,
                default_path=str(default), overridden=bool(override))

def set_component_location(root, req):
    component = req.get("component")
    require(isinstance(component, str) and component in COMPONENTS, "Unknown pipeline model component")
    value = req.get("path")
    require(isinstance(value, str) and len(value) <= 4096, "Invalid model path")
    value = value.strip()
    data = read_registry(root)
    overrides = data.setdefault("pipeline_locations", {})
    require(isinstance(overrides, dict), "Invalid saved pipeline locations")
    if not value:
        overrides.pop(component, None)
    else:
        path = Path(value).expanduser()
        require(path.is_absolute(), "Choose an absolute model file path")
        require(path.suffix.lower() == COMPONENTS[component][1],
                f"Choose a {COMPONENTS[component][1]} file for this component")
        require(file_status(path)["present"], "Choose an existing, nonempty model file")
        overrides[component] = str(path)
    save_registry(root, data)
    return {"component": component, "path": overrides.get(component)}

def catalogue(root):
    cfg = json.loads((root / "config/default.json").read_text(encoding="utf-8"))
    p, r, v = cfg["paths"], cfg["reference"], cfg["views"]
    q, e, h = (resolve(root, p[k]) for k in ("qwen_model_dir", "qwen_edit_model_dir", "hunyuan_models"))
    common = [("image-encoder", q / r["llm"]), ("image-vae", q / r["vae"])]
    overrides = read_registry(root).get("pipeline_locations", {})
    require(isinstance(overrides, dict), "Invalid saved pipeline locations")
    recipes = [
        ("qwen-image", "Qwen Image 2512", "image", "stable-diffusion.cpp", "unsloth/Qwen-Image-2512-GGUF",
         [("image-diffusion", q / r["diffusion_model"]), *common], "Reference model, language encoder and VAE must match the pipeline."),
        ("qwen-edit", "Qwen Image Edit 2509", "image_edit", "stable-diffusion.cpp", "QuantStack/Qwen-Image-Edit-2509-GGUF",
         [("edit-diffusion", e / v["diffusion_model"]), ("edit-projector", e / v["llm_vision"]), *common], "Requires compatible vision projector, encoder and VAE."),
        ("hunyuan-mini", "Hunyuan3D-2mini", "geometry", "Hunyuan3D", "tencent/Hunyuan3D-2mini",
         [("hunyuan-mini-checkpoint", h / "Hunyuan3D-2mini/hunyuan3d-dit-v2-mini/model.fp16.safetensors")], "Checkpoint probe only; additional configuration required."),
        ("hunyuan-mv", "Hunyuan3D-2mv", "geometry", "Hunyuan3D", "tencent/Hunyuan3D-2mv",
         [("hunyuan-mv-checkpoint", h / "Hunyuan3D-2mv/hunyuan3d-dit-v2-mv/model.fp16.safetensors")], "Checkpoint probe only; multi-view configuration required."),
        ("paint3d", "Hunyuan3D-Paint 2.1", "texture", "AiGameKit / Paint3D", "tencent/Hunyuan3D-2.1",
         [], "Weights managed by the existing Paint3D runtime; cache completeness not checked."),
    ]
    return [dict(id=i, name=n, role=role, backend=b, repo=repo,
                 files=[component_status(component, f, overrides) for component,f in files], note=note)
            for i,n,role,b,repo,files,note in recipes]

def hub():
    try:
        from huggingface_hub import HfApi, hf_hub_download
    except ImportError as exc:
        raise RuntimeError("Install the Studio Model Hub environment using apps/studio/README.md.") from exc
    return HfApi(endpoint=ENDPOINT), hf_hub_download

def list_popular_models(api, **filters):
    """Use the installed SDK's supported signature, without version pinning."""
    kwargs = dict(sort="downloads", token=False, **filters)
    # Older SDKs accept direction=-1; newer SDKs removed it and sort descending.
    if "direction" in signature(api.list_models).parameters:
        kwargs["direction"] = -1
    return api.list_models(**kwargs)


def search(query):
    require(isinstance(query, str) and 0 < len(query.strip()) <= 200, "Enter a model search term")
    api, _ = hub()
    return [dict(repo=m.id, task=m.pipeline_tag or "", downloads=m.downloads or 0)
            for m in list_popular_models(api, search=query.strip(), limit=30)]

def inspect(repo):
    repo = repository(repo)
    api, _ = hub()
    info = api.model_info(repo, files_metadata=True, timeout=20)
    require(info.sha and REVISION.fullmatch(info.sha), "Hub did not return a pinned commit")
    files = []
    for f in info.siblings or []:
        try:
            name = filename(f.rfilename)
        except ValueError:
            continue
        if f.size is not None and f.size > 0:
            files.append(dict(name=name, bytes=f.size))
    card = info.card_data
    license_id = getattr(card, "license", None) if card else None
    return dict(repo=repo, revision=info.sha, license=str(license_id or "Not declared"),
                gated=bool(info.gated), files=files[:2000], truncated=len(files)>2000)


# Discovery is intentionally a bounded weight-size screening pass, not a
# model compatibility or peak-memory estimator. All hardware values come
# from the native snapshot and saved performance settings.
GIB = 1024 ** 3
DISCOVERY = {
    "image": ("text-to-image", "GGUF"),
    "image_edit": ("image-to-image", "GGUF"),
    "geometry": ("image-to-3d", None),
    "texture": (None, "Paint3D"),
    "reasoning": ("text-generation", "GGUF"),
    "vision": ("image-text-to-text", "GGUF"),
    "embedding": ("feature-extraction", "GGUF"),
}

def memory_budget(hardware, performance):
    # Native Studio embeds the trusted resource policy. Imported CLI modules
    # resolve it normally; isolated inventory needs no repository imports.
    calculate = globals().get("memory_envelope")
    if calculate is None:
        from ai3d.studio_resources import memory_envelope as calculate
    envelope = calculate(hardware, performance, screening=True)
    # Weight screening has a separate allowance for activation/runtime overhead.
    usable = lambda n: max(0, min(int(n * .75), n - GIB))
    return dict(envelope, gpu_weight_budget=usable(envelope["vram_bytes"]),
                cpu_weight_budget=usable(envelope["ram_bytes"]),
                allow_cpu_offload=performance.get("allow_cpu_offload") is True,
                captured_at_unix_ms=hardware.get("captured_at_unix_ms"))


def screen_weight(n, budget):
    if type(n) is not int or n <= 0:
        return "unknown"
    if n <= budget["gpu_weight_budget"]:
        return "gpu_candidate" if budget["free_vram_measured"] else "capacity_candidate"
    if budget["allow_cpu_offload"] and n <= budget["gpu_weight_budget"] + budget["cpu_weight_budget"]:
        return "offload_candidate"
    return "oversize"

def weight_candidates(files, role, recipe=None):
    # Exact recipe primary checkpoint if available; no guess that all
    # safetensors shards, adapters, VAEs or projectors are interchangeable.
    primary = recipe["files"][0] if recipe and recipe["files"] else None
    def primary_match(f):
        if not primary:
            return False
        default = Path(primary["default_path"]).name
        return PurePosixPath(f["name"]).name == default
    exact = [f for f in files if primary_match(f)]
    if role in ("image", "image_edit", "reasoning", "vision", "embedding"):
        weights = []
        for f in files:
            name = PurePosixPath(f["name"]).name.lower()
            if not name.endswith(".gguf") or re.search(r"\d{5}-of-\d{5}", name):
                continue
            if any(x in name for x in ("mmproj", "projector", "vae", "encoder", "lora", "adapter", "controlnet")):
                continue
            weights.append(f)
        return sorted(weights, key=lambda f: (f["bytes"], f["name"]))
    # For 3D/texture multi-file models, unknown is safer than treating the
    # smallest auxiliary tensor file as a complete model.
    if len(exact) == 1:
        return exact
    return []

def discover_pipeline(root, req):
    role = req.get("role")
    require(role in DISCOVERY, "Unknown pipeline model category")
    budget = memory_budget(req["hardware"], req["performance"])
    api, _ = hub()
    try:
        recipes = [r for r in catalogue(root) if r["role"] == role]
    except (OSError, ValueError, KeyError, TypeError):
        recipes = []
    known = {r["repo"]: r for r in recipes}
    tag, term = DISCOVERY[role]
    kwargs = dict(limit=6)
    if tag: kwargs["pipeline_tag"] = tag
    if term: kwargs["search"] = term
    # Include existing recipe families even when publisher tags are absent.
    repos = list(known)
    errors = []
    try:
        for model in list_popular_models(api, **kwargs):
            if model.id not in repos:
                repos.append(model.id)
    except Exception as exc:
        errors.append("Category search: " + str(exc)[:250])
    results = []
    for repo in repos[:8]:
        try:
            info = api.model_info(repository(repo), files_metadata=True, timeout=12, token=False)
            require(info.sha and REVISION.fullmatch(info.sha), "Missing pinned revision")
            files = []
            for f in info.siblings or []:
                try:
                    name = filename(f.rfilename)
                except ValueError:
                    continue
                if type(f.size) is int and f.size > 0:
                    files.append(dict(name=name, bytes=f.size))
            recipe = known.get(repo)
            weights = weight_candidates(files, role, recipe)
            # Display a few variants, retaining both the smallest and the
            # largest passing the weight screen, rather than downloading.
            if weights:
                fits = [f for f in weights if screen_weight(f["bytes"], budget) != "oversize"]
                picks = [weights[0]]
                if fits and fits[-1] not in picks: picks.append(fits[-1])
                if weights[-1] not in picks: picks.append(weights[-1])
                if recipe and recipe["files"]:
                    default = Path(recipe["files"][0]["default_path"]).name
                    exact = next((f for f in weights if PurePosixPath(f["name"]).name == default), None)
                    if exact and exact not in picks: picks.append(exact)
            else:
                picks = [None]
            for f in picks:
                component = None
                if f and recipe and recipe["files"] and PurePosixPath(f["name"]).name == Path(recipe["files"][0]["default_path"]).name:
                    component = recipe["files"][0]["component"]
                results.append(dict(repo=repo, revision=info.sha, task=info.pipeline_tag or "",
                                    filename=f["name"] if f else None, bytes=f["bytes"] if f else None,
                                    fit=screen_weight(f["bytes"] if f else None, budget),
                                    recipe=recipe["name"] if recipe else None, component=component,
                                    gated=bool(info.gated)))
        except Exception as exc:
            errors.append(repo + ": " + str(exc)[:250])
    return dict(role=role, budget=budget, candidates=results, errors=errors,
                inspected=len(repos[:8]), note="Weight-size screen only. Companion files, model architecture, runtime/backend support, activations, resolution and offload compatibility are not validated.")


def cache_destination(value):
    if value:
        require(isinstance(value, str) and len(value) <= 4096, "Invalid cache directory")
        path = Path(value).expanduser()
        require(path.is_absolute() and path.is_dir(), "Choose an existing absolute cache directory")
    else:
        from huggingface_hub import constants
        path = Path(constants.HF_HUB_CACHE).expanduser()
    path = path.resolve()
    require(path != path.parent, "Choose a cache subdirectory rather than a drive root")
    return path

def default_download_directory(root):
    return (root / "models").resolve()

def set_download_directory(root, req):
    value = req.get("path", "")
    require(isinstance(value, str), "Invalid cache directory")
    data = read_registry(root)
    data["download_directory"] = str(cache_destination(value)) if value else ""
    save_registry(root, data)
    return {"download_directory": data["download_directory"]}

def check_download_space(repo, name, revision, size, reserve_gib, destination=None):
    """Use the SDK's effective cache destination, not repository disk capacity."""
    from huggingface_hub import try_to_load_from_cache
    require(isinstance(reserve_gib, (int, float)) and not isinstance(reserve_gib, bool)
            and math.isfinite(reserve_gib) and 0 <= reserve_gib <= 65536,
            "Invalid minimum free storage reserve")
    destination = cache_destination(str(destination)) if destination is not None else cache_destination("")
    cached = try_to_load_from_cache(repo, name, revision=revision, cache_dir=str(destination))
    if (isinstance(cached, str) and Path(cached).resolve().is_relative_to(destination)
            and file_status(Path(cached))["bytes"] == size):
        return
    existing = destination
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    free = shutil.disk_usage(existing).free
    # Conservative: require a full file plus reserve even for partial downloads.
    required = size + math.ceil(reserve_gib * 1024**3)
    require(free >= required,
            f"Insufficient free space for {destination}: {free / 1024**3:.2f} GiB available, "
            f"{required / 1024**3:.2f} GiB required including reserve. No download started.")

def download(root, request):
    repo = repository(request["repo"])
    name = filename(request["filename"])
    rev = request["revision"]
    require(isinstance(rev, str) and REVISION.fullmatch(rev), "Inspect the repository first")
    require(request.get("confirmed") is True, "Explicit download confirmation required")
    chosen = request.get("destination", read_registry(root).get("download_directory", ""))
    require(isinstance(chosen, str), "Invalid cache directory")
    destination = cache_destination(chosen) if chosen else default_download_directory(root)
    api, fetch = hub()
    info = api.model_info(repo, revision=rev, files_metadata=True, timeout=20)
    require(info.sha == rev, "Repository revision mismatch")
    match = next((f for f in info.siblings or [] if f.rfilename == name), None)
    require(match is not None and match.size is not None and match.size > 0, "File not found or size unavailable")
    require(request.get("bytes") == match.size, "File size changed; inspect again")
    data = read_registry(root)
    existing = next((m for m in data["models"] if m.get("repo")==repo and m.get("revision")==rev
                     and m.get("filename")==name), None)
    if existing and file_status(Path(existing["path"]))["bytes"] == match.size and (
            Path(existing["path"]).resolve().is_relative_to(destination)):
        return existing
    if not chosen:
        destination.mkdir(parents=True, exist_ok=True)
    destination = cache_destination(str(destination))
    reserve = request.get("minimum_free_gib", 2.0)
    check_download_space(repo, name, rev, match.size, reserve, destination)
    path = Path(fetch(repo_id=repo, filename=name, revision=rev, endpoint=ENDPOINT,
                      cache_dir=str(destination)))
    require(path.resolve().is_relative_to(destination), "Download returned a path outside selected cache")
    require(path.is_file() and path.stat().st_size == match.size, "Downloaded file size mismatch")
    record = dict(id=existing["id"] if existing else uuid.uuid4().hex,
                  name=name, repo=repo, revision=rev, filename=name, path=str(path),
                  source="huggingface", role=existing.get("role") if existing else None,
                  roles=model_roles(existing) if existing else [],
                  backend=existing.get("backend") if existing else None)
    data = read_registry(root)
    data["models"] = [m for m in data["models"] if m["id"] != record["id"]] + [record]
    save_registry(root, data)
    return record

# GGUF v2/v3 metadata only: no tensor loading, runtime imports or model code.
# Bounds protect the GUI from malformed lengths and oversized tokenizer arrays.
def gguf_classification(path):
    import struct
    info = {"roles": [], "architecture": None, "evidence": "Unrecognized GGUF metadata",
            "requires_projector": False}
    try:
        with Path(path).open("rb") as f:
            limit = min(os.fstat(f.fileno()).st_size, 64 * 1024 * 1024)
            def read(n):
                if n < 0 or f.tell() + n > limit:
                    raise ValueError("GGUF metadata limit")
                b = f.read(n)
                if len(b) != n:
                    raise ValueError("Truncated GGUF")
                return b
            def skip(n):
                if n < 0 or f.tell() + n > limit:
                    raise ValueError("GGUF metadata limit")
                f.seek(n, 1)
            if read(4) != b"GGUF":
                return info
            raw = read(4)
            endian = "<" if int.from_bytes(raw, "little") in (2, 3) else ">"
            if struct.unpack(endian+"I", raw)[0] not in (2, 3):
                return info
            def num(fmt):
                return struct.unpack(endian+fmt, read(struct.calcsize(fmt)))[0]
            def string(keep=False):
                n = num("Q")
                if keep:
                    if n > 16384:
                        skip(n)
                        return None
                    return read(n).decode("utf-8", errors="replace")
                skip(n)
                return None
            tensors, count = num("Q"), num("Q")
            if tensors == 0 or count > 16384:
                return info
            scalar = {0:"B", 1:"b", 2:"H", 3:"h", 4:"I", 5:"i", 6:"f",
                      7:"?", 10:"Q", 11:"q", 12:"d"}
            budget = 1000000
            def value(t, keep=False, depth=0):
                nonlocal budget
                budget -= 1
                if budget < 0 or depth > 4:
                    raise ValueError("GGUF array limit")
                if t in scalar:
                    if keep:
                        return num(scalar[t])
                    skip(struct.calcsize(scalar[t]))
                elif t == 8:
                    return string(keep)
                elif t == 9:
                    elem, n = num("I"), num("Q")
                    if elem in scalar:
                        skip(n * struct.calcsize(scalar[elem]))
                    else:
                        if n > budget:
                            raise ValueError("GGUF array limit")
                        for _ in range(n):
                            value(elem, False, depth+1)
                else:
                    raise ValueError("Unknown GGUF metadata type")
            meta = {}
            for _ in range(count):
                key, t = string(True), num("I")
                keep = bool(key and (key in ("general.architecture", "general.type", "general.name",
                    "general.size_label", "general.finetune") or key.endswith(".pooling_type")))
                val = value(t, keep)
                if keep:
                    meta[key] = val
        arch = meta.get("general.architecture")
        if not isinstance(arch, str):
            return info
        arch = arch.lower()
        info.update(architecture=arch, evidence="GGUF general.architecture: "+arch)
        if meta.get("general.type") in ("adapter", "mmproj") or arch in ("clip", "mmproj"):
            info["evidence"] += " · auxiliary weights"
            return info
        pooling = meta.get(arch+".pooling_type")
        # Rank pooling is not a general embedding capability.
        if pooling in (1, 2, 3):
            info["roles"] = ["embedding"]
            info["evidence"] += " · embedding pooling metadata"
        elif arch in ("bert", "nomic-bert", "nomic-bert-moe", "jina-bert-v2", "llama-embed", "qwen3-embedding"):
            # Encoder-only architectures may also be rerankers; don't guess.
            info["evidence"] += " · encoder; task requires confirmation"
        elif arch in ("qwen2vl", "qwen3vl", "qwen3vlmoe"):
            info["roles"] = ["reasoning", "vision"]
            info["requires_projector"] = True
            info["evidence"] += " · multimodal architecture; matching projector and vision test required"
        elif arch in ("llama", "qwen2", "qwen3", "qwen3moe", "qwen35", "qwen35moe",
                      "mistral", "mistral3", "gemma", "gemma2", "gemma3", "phi2", "phi3",
                      "phi4", "deepseek", "deepseek2", "falcon", "gpt2", "gptneox",
                      "starcoder", "starcoder2", "command-r", "cohere2"):
            if pooling not in (4,):
                info["roles"] = ["reasoning"]
                info["evidence"] += " · language architecture"
        return info
    except (OSError, ValueError, struct.error, OverflowError):
        info["evidence"] = "GGUF metadata could not be classified safely"
        return info

def model_roles(model):
    declared = model.get("roles", [])
    return list(dict.fromkeys(r for r in [model.get("role"), *declared] if r in ROLES))

def classify_record(model):
    path = model.get("path")
    if path and Path(path).suffix.lower() == ".gguf" and file_status(Path(path))["present"]:
        model["classification"] = gguf_classification(path)
    roles = model_roles(model)
    detected = (model.get("classification") or {}).get("roles", [])
    model["roles"] = list(dict.fromkeys(roles + detected))
    model["declared_roles"] = roles
    return model

def import_detected_weights(root, scan):
    data = read_registry(root)
    existing = {Path(m["path"]).resolve() for m in data["models"] if m.get("path")}
    added = 0
    for candidate in scan["candidates"]:
        detected = (candidate.get("classification") or {}).get("roles", [])
        if candidate["kind"] != "unclassified" or not detected or Path(candidate["path"]).resolve() in existing:
            continue
        # Re-inspect at registration rather than trusting arbitrary UI declarations.
        path = Path(candidate["path"])
        info = gguf_classification(path)
        if not info["roles"]:
            continue
        data["models"].append(dict(id=uuid.uuid4().hex, name=candidate["name"][:160],
            role=None, roles=[], source="local", path=str(path), backend="llama.cpp"))
        existing.add(path.resolve())
        added += 1
    if added:
        save_registry(root, data)
    scan["registered"] = added
    return scan

def register(root, req):
    name = str(req.get("name", "")).strip()
    role = req.get("role")
    require(0 < len(name) <= 160 and role in ROLES, "Enter a name and model capability")
    source = req.get("source")
    make_default = req.get("make_default", False)
    require(isinstance(make_default, bool), "Invalid default model selection")
    declared = req.get("roles", [])
    require(isinstance(declared, list) and all(r in ROLES for r in declared), "Invalid model capabilities")
    record = dict(id=uuid.uuid4().hex, name=name, role=role, roles=list(dict.fromkeys([role, *declared])), source=source)
    if source == "local":
        path = resolve(root, req.get("path", ""))
        # Preserve an explicitly selected HF snapshot alias instead of the extensionless blob name.
        path = path.parent.resolve() / path.name
        require(path.suffix.lower() in (".gguf", ".safetensors") and file_status(path)["present"],
                "Choose an existing, nonempty GGUF or safetensors weight file")
        record.update(path=str(path), backend=req.get("backend") or "Unspecified")
        if req.get("projector"):
            projector = resolve(root, req["projector"]).resolve()
            require(projector.suffix.lower()==".gguf" and file_status(projector)["present"], "Invalid vision projector")
            record["projector"] = str(projector)
    elif source == "server":
        require(all(r in ("reasoning", "vision", "embedding") for r in record["roles"]), "Server profiles support language, vision and embedding roles")
        endpoint = str(req.get("endpoint", "")).strip()
        url = urlsplit(endpoint)
        require(url.scheme in ("http","https") and url.hostname and not url.username and not url.password
                and not url.query and not url.fragment and len(endpoint)<=500, "Enter an HTTP(S) base URL without credentials")
        model = str(req.get("model", "")).strip()
        require(0 < len(model)<=200, "Enter the server model identifier")
        record.update(endpoint=endpoint, model=model, backend="OpenAI-compatible API")
    else:
        raise ValueError("Unknown registration source")
    data = read_registry(root)
    existing = next((m for m in data["models"] if m.get("source")==source and (
        (source=="server" and m.get("endpoint")==record.get("endpoint") and m.get("model")==record.get("model"))
        or (source=="local" and m.get("path") and Path(m["path"]).resolve()==Path(record["path"]).resolve() and m.get("projector")==record.get("projector")))), None)
    if existing is not None:
        existing["roles"] = list(dict.fromkeys(model_roles(existing)+record["roles"]))
        if make_default:
            data["assignments"][role] = existing["id"]
        save_registry(root, data)
        return classify_record(existing)
    data["models"].append(record)
    if make_default:
        data["assignments"][role] = record["id"]
    save_registry(root, data)
    return classify_record(record)

def assign(root, req):
    role, ident = req.get("role"), req.get("id")
    require(role in ROLES, "Unknown model capability")
    data = read_registry(root)
    if not ident:
        data["assignments"].pop(role, None)
    else:
        require(isinstance(ident, str), "Invalid model identifier")
        if ident.startswith("recipe:"):
            recipe = next((r for r in catalogue(root) if "recipe:" + r["id"] == ident), None)
            require(recipe is not None and recipe["role"] == role, "Choose a matching pipeline recipe")
            require(bool(recipe["files"]) and all(f["present"] for f in recipe["files"]),
                    "All configured recipe files must be found before selecting this default")
        else:
            item = next((m for m in data["models"] if m["id"] == ident), None)
            require(item is not None and role in classify_record(item.copy())["roles"], "Register a matching capability first")
            require(not item.get("path") or file_status(Path(item["path"]))["present"],
                    "Model weight file is missing")
        data["assignments"][role] = ident
    save_registry(root, data)
    return data["assignments"]

def declare(root, req):
    role = req.get("role")
    require(role in ROLES, "Unknown model capability")
    data = read_registry(root)
    item = next((m for m in data["models"] if m["id"]==req.get("id")), None)
    require(item is not None and item["source"] in ("huggingface", "local"), "Choose a local model")
    require(Path(item["path"]).suffix.lower() in (".gguf", ".safetensors"), "A configuration file is not a model")
    item["roles"] = list(dict.fromkeys(model_roles(item)+[role]))
    if not item.get("role"):
        item["role"] = role
    save_registry(root, data)
    return item

def model_scan_roots(root, data):
    """Known model directories only; no drive-wide or application-tree scan."""
    home = Path.home()
    roots = [root / "models", home / "models", home / "llama.cpp" / "models",
             home / ".lmstudio" / "models", home / ".cache" / "lm-studio" / "models"]
    if data.get("download_directory"):
        roots.insert(0, resolve(root, data["download_directory"]))
    roots[0:0] = [Path(p) for p in data.get("scan_directories", [])]
    for key in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE"):
        if os.environ.get(key):
            roots.append(Path(os.environ[key]).expanduser())
    if os.environ.get("HF_HOME"):
        roots.append(Path(os.environ["HF_HOME"]).expanduser() / "hub")
    if os.environ.get("XDG_CACHE_HOME"):
        roots.append(Path(os.environ["XDG_CACHE_HOME"]).expanduser() / "huggingface" / "hub")
    roots.append(home / ".cache" / "huggingface" / "hub")
    return roots

def change_scan_directory(root, req):
    value = req.get("path")
    require(isinstance(value, str) and 0 < len(value) <= 4096, "Choose a model directory")
    path = Path(value).expanduser()
    require(path.is_absolute(), "Choose an absolute model directory")
    path = path.resolve()
    require(path != Path.home().resolve() and path != Path(path.anchor), "Choose a model subdirectory rather than a home or drive root")
    data = read_registry(root)
    dirs = data.get("scan_directories", [])
    require(isinstance(dirs, list) and len(dirs) <= 32, "Invalid model directory list")
    if req["action"] == "add_scan_directory":
        require(path.is_dir(), "Choose an existing model directory")
        if not any(Path(p) == path for p in dirs):
            require(len(dirs) < 32, "Maximum 32 extra model directories")
            dirs.append(str(path))
    else:
        dirs = [p for p in dirs if Path(p) != path]
    data["scan_directories"] = dirs
    save_registry(root, data)
    return dirs

def cache_weight_target(logical, source):
    # Preserve GGUF aliases pointing at their own HF repository's blob store.
    try:
        target = logical.resolve(strict=True)
        if not target.is_relative_to(source) or not target.is_file():
            return None
        if logical.is_symlink():
            parts = logical.relative_to(source).parts
            for i in range(len(parts)-3):
                if parts[i].startswith("models--") and parts[i+1] == "snapshots":
                    blobs = source.joinpath(*parts[:i+1], "blobs")
                    if target.parent == blobs:
                        return target
            return None
        return target
    except (OSError, ValueError, RuntimeError):
        return None

def ollama_manifest_inventory():
    """Read local manifests without starting Ollama or parsing arbitrary blobs."""
    store = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models").expanduser()
    rows, warnings = [], []
    try:
        store = store.resolve()
        manifests = store / "manifests"
        if not manifests.is_dir():
            return rows, warnings
        if manifests.resolve() != manifests:
            return rows, ["Linked Ollama manifest directory not scanned."]
        stack = [(manifests, 0)]
        entries = 0
        while stack:
            folder, depth = stack.pop()
            with os.scandir(folder) as items:
                for item in items:
                    entries += 1
                    if entries > 5000 or len(rows) >= 500:
                        return rows, warnings + ["Ollama manifest scan limit reached; results incomplete."]
                    if item.is_symlink():
                        continue
                    p = Path(item.path)
                    if p.resolve() != p:
                        continue
                    if item.is_dir(follow_symlinks=False):
                        if depth < 8:
                            stack.append((p, depth+1))
                        continue
                    if not item.is_file(follow_symlinks=False) or item.stat().st_size > 1024*1024:
                        continue
                    try:
                        manifest = json.loads(p.read_text(encoding="utf-8"))
                        layers = manifest.get("layers", [])
                        if not isinstance(layers, list) or not layers or len(layers)>128:
                            continue
                        required = [manifest.get("config", {}), *layers]
                        present, total = True, 0
                        for layer in required:
                            digest = layer.get("digest", "")
                            n = layer.get("size")
                            if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest) or type(n) is not int or n < 0:
                                present = False
                                continue
                            blob = store / "blobs" / digest.replace(":", "-")
                            total += n
                            if blob.resolve() != blob or not blob.is_file() or blob.stat().st_size != n:
                                present = False
                        parts = p.relative_to(manifests).parts
                        name = "/".join(parts[:-1]) + ":" + parts[-1]
                        rows.append(dict(name=name, store=str(store), bytes=total, files_present=present))
                    except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
                        if len(warnings)<20:
                            warnings.append("Could not read Ollama manifest: " + str(p))
    except (OSError, RuntimeError, ValueError) as exc:
        warnings.append("Ollama storage: " + str(exc))
    return sorted(rows,key=lambda r:r["name"]), warnings

def scan_local_gguf(root):
    """Bounded offline discovery of GGUF files with nonzero declared tensor counts."""
    data = read_registry(root)
    roots = model_scan_roots(root, data)
    known = {Path(m["path"]).resolve() for m in data["models"] if m.get("path")}
    warnings = []
    try:
        known.update(Path(f["path"]).resolve() for r in catalogue(root) for f in r["files"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        warnings.append(f"Could not exclude configured pipeline components: {exc}")
    scanned, seen, candidates = [], set(), []
    managed, managed_warnings = ollama_manifest_inventory()
    warnings.extend(managed_warnings)
    def result(extra=None):
        return dict(roots=scanned, candidates=sorted(candidates,key=lambda c:c["path"].lower()),
                    warnings=warnings+([extra] if extra else []), managed_models=managed)
    directories = entries = 0
    for source in roots:
        try:
            if not source.is_absolute():
                warnings.append(f"Skipped non-absolute scan root: {source}")
                continue
            source = source.resolve()
            if source in seen or not source.is_dir():
                continue
            # Never walk an entire drive or home directory.
            if source == Path.home().resolve() or source == Path(source.anchor):
                warnings.append(f"Skipped broad scan root: {source}")
                continue
            seen.add(source)
            scanned.append(str(source))
            stack = [(source, 0)]
            while stack:
                folder, depth = stack.pop()
                directories += 1
                if directories > 4000:
                    return result("Directory scan limit reached; results incomplete.")
                try:
                    with os.scandir(folder) as items:
                        for item in items:
                            entries += 1
                            if entries > 50000 or len(candidates) >= 1000:
                                return result("Scan limit reached; results incomplete.")
                            p = Path(item.path)
                            if item.is_dir(follow_symlinks=False) and not item.is_symlink():
                                if depth < 12 and not item.name.startswith(".") and p.resolve() == p:
                                    stack.append((p, depth+1))
                                continue
                            if not item.name.lower().endswith(".gguf"):
                                continue
                            target = cache_weight_target(p, source)
                            if target is None or target in known:
                                continue
                            known.add(target)
                            try:
                                with p.open("rb") as handle:
                                    header = handle.read(24)
                                if len(header) != 24 or header[:4] != b"GGUF":
                                    continue
                                endian = "little" if int.from_bytes(header[4:8], "little") in (2, 3) else "big"
                                if int.from_bytes(header[4:8], endian) not in (2, 3):
                                    continue
                                tensors = int.from_bytes(header[8:16], endian)
                                if tensors == 0:
                                    continue
                                n = target.stat().st_size
                                lower = item.name.lower()
                                companion = any(k in lower for k in ("mmproj","projector","vae","encoder","lora","adapter","controlnet"))
                                diffusion = any(k in lower for k in ("qwen-image", "qwen_image", "stable-diffusion", "stable_diffusion", "flux.1", "flux1", "sdxl"))
                                shard = bool(re.search(r"\d{5}-of-\d{5}", lower))
                                info = gguf_classification(p) if not (companion or shard or diffusion) else None
                                if info and "auxiliary weights" in info["evidence"]:
                                    companion = True
                                candidates.append(dict(path=str(p), name=item.name, bytes=n,
                                                       kind="companion" if companion else "shard" if shard else "possible_diffusion" if diffusion else "unclassified",
                                                       classification=info))
                            except OSError as exc:
                                if len(warnings) < 30:
                                    warnings.append(f"{p}: {exc}")
                except OSError as exc:
                    if len(warnings) < 30:
                        warnings.append(f"{folder}: {exc}")
        except (OSError, RuntimeError, ValueError) as exc:
            if len(warnings) < 30:
                warnings.append(f"{source}: {exc}")
    return result()

def reuse_pipeline_vision(root, data, recipes):
    """Expose the configured Qwen VLM pair without copying or downloading weights."""
    parts = {f["component"]: f for r in recipes for f in r["files"]}
    encoder, projector = parts.get("image-encoder"), parts.get("edit-projector")
    if not encoder or not projector or not encoder["present"] or not projector["present"]:
        return
    weight, proj = Path(encoder["path"]), Path(projector["path"])
    # Only the known configured pair; do not guess compatibility for other models.
    if not (weight.name.lower().startswith("qwen2.5-vl-7b-instruct-")
            and proj.name.lower().startswith("qwen2.5-vl-7b-instruct-mmproj-")):
        return
    if "vision" not in gguf_classification(weight)["roles"] or gguf_classification(proj)["architecture"] not in ("clip", "mmproj"):
        return
    existing = next((m for m in data["models"] if m.get("source") == "local"
        and m.get("path") and m.get("projector")
        and Path(m["path"]).resolve() == weight.resolve()
        and Path(m["projector"]).resolve() == proj.resolve()), None)
    changed = False
    if existing is None:
        existing = dict(id=uuid.uuid4().hex, name="Qwen2.5-VL-7B-Instruct (shared pipeline weights)",
            role="vision", roles=["vision"], source="local", path=str(weight),
            projector=str(proj), backend="llama.cpp")
        data["models"].append(existing)
        changed = True
    # Preserve defaults except a loopback server vision alias for these exact weights.
    current = data["assignments"].get("vision")
    selected = next((m for m in data["models"] if m["id"] == current), None)
    if selected and selected.get("source") == "server":
        url = urlsplit(selected.get("endpoint", ""))
        model = Path(selected.get("model", ""))
        if (url.scheme == "http" and url.hostname == "127.0.0.1"
                and url.path.rstrip("/") == "/v1" and model.is_absolute()
                and model.resolve() == weight.resolve()):
            data["assignments"]["vision"] = existing["id"]
            changed = True
    if changed:
        save_registry(root, data)


def inventory(root):
    import importlib.util
    data = read_registry(root)
    try:
        recipes, warning = catalogue(root), None
        reuse_pipeline_vision(root, data, recipes)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        recipes, warning = [], f"Pipeline catalogue unavailable: {exc}. Existing models and Hub browsing remain available."
    for model in data["models"]:
        if model.get("path"):
            model["file"] = file_status(Path(model["path"]))
        classify_record(model)
    return dict(catalogue=recipes, catalogue_warning=warning, models=data["models"], assignments=data["assignments"],
                hub_available=importlib.util.find_spec("huggingface_hub") is not None,
                download_directory=data.get("download_directory", ""),
                scan_directories=data.get("scan_directories", []),
                default_download_directory=str(default_download_directory(root)))

def dispatch(root, req):
    action = req["action"]
    if action=="inventory": return inventory(root)
    if action=="scan_local_gguf":
        scan = scan_local_gguf(root)
        return import_detected_weights(root, scan) if req.get("register_detected") is True else scan
    if action in ("add_scan_directory", "remove_scan_directory"): return change_scan_directory(root, req)
    if action=="search": return search(req["query"])
    if action=="discover_pipeline": return discover_pipeline(root, req)
    if action=="inspect": return inspect(req["repo"])
    if action=="download": return download(root, req)
    if action=="set_download_directory": return set_download_directory(root, req)
    if action=="register": return register(root, req)
    if action=="assign": return assign(root, req)
    if action=="declare": return declare(root, req)
    if action=="set_component_location": return set_component_location(root, req)
    raise ValueError("Unknown Model Hub action")

if __name__=="__main__":
    try:
        request = json.load(sys.stdin)
        if request.get("action") == "download":
            # All downloads use a workspace or custom cache. Keep transfers on
            # that filesystem instead of a separate Xet cache.
            os.environ["HF_HUB_DISABLE_XET"] = "1"
        print(json.dumps(dispatch(Path.cwd(), request)))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
