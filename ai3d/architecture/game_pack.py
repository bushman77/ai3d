"""Prepare a portable, local settlement pack without changing source assets."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

from ai3d.architecture.assembly import require, verify_door_animations
from ai3d.blender.commands import blender_command
from ai3d.config import REPO_ROOT
from ai3d.export.validation import readable_glb


def glb_stats(path):
    stats = readable_glb(path)
    stats.pop("file")
    with Path(path).open("rb") as stream:
        stream.seek(12)
        size, kind = struct.unpack("<II", stream.read(8))
        require(kind == 0x4e4f534a, "Missing GLB JSON")
        doc = json.loads(stream.read(size))
    meshes = doc.get("meshes", [])
    # Count primitives per mesh instance, rather than unique mesh definitions.
    stats["draw_primitives"] = sum(len(meshes[n["mesh"]]["primitives"])
                                  for n in doc.get("nodes", []) if "mesh" in n)
    stats["mesh_nodes"] = sum("mesh" in n for n in doc.get("nodes", []))
    stats["animations"] = [a.get("name", "") for a in doc.get("animations", [])]
    require(not any("uri" in i for i in doc.get("images", [])),
            "GLB images must be embedded")
    require(not any("uri" in b for b in doc.get("buffers", [])),
            "GLB buffers must be embedded")
    stats["sha256"] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return stats


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value))


def build_pack(settlement, name, *, blender="blender", output_root=None):
    """Build validated near/far assets and preserve explicit collision metadata.

    No terrain fitting or installation. Near doors retain original node/clip names.
    Far models omit explicitly named minor equipment and furniture; closed doors
    remain visible. All output paths are relative to the pack.
    """
    require(valid_id(name), "Invalid pack name")
    settlement = Path(settlement).expanduser().resolve()
    layout = json.loads((settlement / "layout.json").read_text())
    require(layout.get("schema") == "ai3d.settlement.layout.v1", "Unknown layout schema")
    require((settlement / "infrastructure.glb").is_file(), "Generate settlement with --scene first")
    instances, sources = [], {}
    seen = set()
    for entry in layout["buildings"]:
        ident, kind = entry["id"], entry["building"]
        require(valid_id(ident) and ident not in seen and valid_id(kind), "Invalid building id")
        seen.add(ident)
        asset = Path(entry["asset"]).resolve()
        require(asset.name == "building.glb" and asset.is_file(), "Missing source building GLB")
        if kind in sources:
            require(sources[kind] == asset, "Building type refers to multiple assets")
        sources[kind] = asset
        instances.append({k: entry[k] for k in ("id", "building", "position", "yaw_deg", "bounds_xy")})
    require(sources, "Settlement has no buildings")
    root = Path(output_root or REPO_ROOT / "outputs" / "architecture" / "game_packs").expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / name
    require(not target.exists() and not target.is_symlink(), f"Output already exists: {target}")
    with tempfile.TemporaryDirectory(prefix=".game-pack-", dir=root) as tmp:
        work = Path(tmp) / "pack"
        work.mkdir()
        assets = {}
        for kind, source in sorted(sources.items()):
            folder = work / "buildings" / kind
            folder.mkdir(parents=True)
            plan = source.parent / "plan.json"
            blend = source.parent / "building.blend"
            interactions = source.parent / "interactions.json"
            require(plan.is_file() and blend.is_file() and interactions.is_file(),
                    f"Missing interactive building source files: {kind}")
            cmd = blender_command(blender, "architecture_game_pack.py",
                                  [str(blend), str(plan), str(folder)])
            cmd.insert(1, "--disable-autoexec")
            subprocess.run(cmd, check=True)
            original = glb_stats(source)
            near = glb_stats(folder / "near.glb")
            far = glb_stats(folder / "far.glb")
            parts = json.loads(plan.read_text())["parts"]
            verify_door_animations(folder / "near.glb", parts)
            require(near["triangles"] == original["triangles"],
                    f"Near geometry changed: {kind}")
            require(near["draw_primitives"] <= original["draw_primitives"],
                    f"Near primitive count increased: {kind}")
            require(far["triangles"] <= near["triangles"] and
                    far["draw_primitives"] <= near["draw_primitives"] and not far["animations"],
                    f"Invalid far geometry: {kind}")
            metadata = json.loads(interactions.read_text())
            require(metadata.get("schema") == "ai3d.interactions.v1", "Unknown interaction schema")
            shutil.copyfile(interactions, folder / "interactions.json")
            assets[kind] = {"near": f"buildings/{kind}/near.glb",
                            "far": f"buildings/{kind}/far.glb",
                            "interactions": f"buildings/{kind}/interactions.json",
                            "source_stats": original, "near_stats": near, "far_stats": far}
        shutil.copyfile(settlement / "infrastructure.glb", work / "infrastructure.glb")
        infra = glb_stats(work / "infrastructure.glb")
        manifest = {"schema": "ai3d.settlement.game_pack.v1",
                    "coordinate_system": "Blender XYZ Z-up metres; GLBs use glTF Y-up",
                    "placement_conversion": "Blender (x,y,z) -> Three.js (x,z,-y); yaw unchanged",
                    "buildings": instances, "assets": assets,
                    "infrastructure": {"file": "infrastructure.glb", "stats": infra,
                                       "descriptors": layout["infrastructure"]},
                    "suggested_lod_distance_m": 100,
                    "warnings": ["Far LOD is a closed-pose visual shell, not collision.",
                                 "Near door clips require game-controlled playback.",
                                 "Collision candidates are partial; do not use as server authority.",
                                 "Flat layout requires terrain and game-coordinate alignment.",
                                 "Licensed local assets: do not commit or publish standalone."]}
        (work / "pack.json").write_text(json.dumps(manifest, indent=2) + "\n")
        require(not target.exists() and not target.is_symlink(), f"Output already exists: {target}")
        work.rename(target)
    return target
