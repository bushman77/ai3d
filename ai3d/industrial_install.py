"""Stage a saved Territorial Claim GLB for SpaceNova's local render check."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import tempfile
import os

from ai3d.export.validation import readable_glb

MAX_BYTES = 2_407_112
CONVENTION = "metres; Y up; ground origin; front +Z"


def compact_design(raw: str) -> bytes:
    # Studio's Rust digest is over compact serde JSON in declaration order.
    # Preserve numeric/string token spellings rather than reserializing floats.
    return re.sub(r'"(?:\\.|[^"\\])*"|\s+', lambda m: m.group(0) if m.group(0).startswith('"') else "", raw).encode("utf-8")


def vector(value):
    return isinstance(value, list) and len(value) == 3 and all(
        type(v) in (int, float) and math.isfinite(v) for v in value)


def load_preview(design_path: Path):
    raw = design_path.read_text(encoding="utf-8")
    design = json.loads(raw)
    if (not isinstance(design, dict) or design.get("schema") != "ai3d.industrial_design.v1"
            or design.get("id") != design_path.stem or design.get("kind") != "territorial_claim"
            or design.get("runtime_id") != "territorial-claim"):
        raise RuntimeError("Expected the saved Territorial Claim design (runtime ID territorial-claim).")
    source = design_path.with_suffix(".preview.glb")
    manifest_path = design_path.with_suffix(".preview-manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema") != "ai3d.industrial_preview.v1":
        raise RuntimeError("Missing or invalid industrial preview manifest.")
    size = design.get("dimensions_m")
    anchor = design.get("interaction_m")
    radius = design.get("interaction_radius_m")
    if not vector(size) or not all(.5 <= x <= 30 for x in size) or not vector(anchor) or type(radius) not in (int,float) or not .25 <= radius <= 5:
        raise RuntimeError("Invalid industrial dimensions or interaction metadata.")
    w,h,l = size
    x,y,z = anchor
    if abs(x)>w/2 or not 0<=y<=h or not l/2+.1<=z<=l/2+5:
        raise RuntimeError("Interaction point outside supported front anchor region.")
    expected = {"design_id": design["id"], "project_id": design["project_id"],
                "runtime_id": design["runtime_id"], "facility_kind": design["kind"],
                "design_sha256": hashlib.sha256(compact_design(raw)).hexdigest(),
                "collision_size_m": size, "collision_center_m": [0,h/2,0],
                "interaction_m": anchor, "interaction_radius_m": radius,
                "coordinate_convention": CONVENTION}
    if any(manifest.get(k) != v for k,v in expected.items()) or manifest.get("commissioned") is not False:
        raise RuntimeError("Preview manifest does not match the current saved design. Regenerate in Studio.")
    if not 20 <= source.stat().st_size <= MAX_BYTES:
        raise RuntimeError("Industrial GLB exceeds the local preview size limit or is truncated.")
    readable_glb(source)
    data = source.read_bytes()
    if len(data)>MAX_BYTES or manifest.get("glb_bytes") != len(data) or manifest.get("glb_sha256") != hashlib.sha256(data).hexdigest():
        raise RuntimeError("GLB does not match its preview manifest. Regenerate in Studio.")
    n = struct.unpack_from("<I",data,12)[0]
    gltf = json.loads(data[20:20+n])
    if any("uri" in row for key in ("buffers","images") for row in gltf.get(key,[])):
        raise RuntimeError("Preview must be self-contained; external URIs are not supported.")
    return data, manifest


def atomic_write(path, data):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".industrial-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def install_industrial(design_path: Path, checkout: Path):
    checkout = checkout.expanduser().resolve()
    if not (checkout / "clients/tauri/scripts/stage-client.mjs").is_file():
        raise RuntimeError("Select the SpaceNova checkout.")
    data, manifest = load_preview(design_path.expanduser())
    dest = checkout / "tmp/industrial-preview"
    dest.mkdir(parents=True, exist_ok=True)
    atomic_write(dest / "territorial-claim.glb", data)
    atomic_write(dest / "territorial-claim.json", (json.dumps(manifest,indent=2)+"\n").encode())
    return dest


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ai3d install-industrial")
    parser.add_argument("design", type=Path)
    parser.add_argument("--spacenova", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        dest = install_industrial(args.design, args.spacenova)
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as error:
        print(f"ERROR: {error}")
        return 1
    print(f"Verified local Territorial Claim preview: {dest}")
    print("Local inspection only. No world placement, ownership, Git commit or publication.")
    return 0
