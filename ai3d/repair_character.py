"""Repair a finished AI3D character without regenerating the shape or rig.

python3 -m ai3d.repair_character earth_shuttle_attendant_v1
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from ai3d.blender.commands import blender_command
from ai3d.export.validation import readable_glb
from ai3d.output import run_directory


def replace_colour(path, texture):
    """Replace the embedded albedo in an AI3D GLB, preserving every other buffer."""
    readable_glb(path, need_texture=True)
    data = path.read_bytes()
    size, = struct.unpack_from("<I", data, 12)
    doc = json.loads(data[20:20 + size])
    length, kind = struct.unpack_from("<I4s", data, 20 + size)
    binary = data[28 + size:]
    if (len(binary) != length or kind != b"BIN\0" or len(doc["buffers"]) != 1
            or len(doc["materials"]) != 1 or "uri" in doc["buffers"][0]):
        raise ValueError("Expected a single-material, embedded AI3D character")
    colour = doc["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]
    image = doc["images"][doc["textures"][colour["index"]]["source"]]
    view = doc["bufferViews"][image["bufferView"]]
    start = view.get("byteOffset", 0)
    stop = start + view["byteLength"]
    if not 0 <= start < stop <= length or start % 4:
        raise ValueError("Invalid texture range")
    # Keep the alignment of all subsequent views including keyframes.
    shift = (len(texture) - view["byteLength"] + 3) // 4 * 4
    for other in doc["bufferViews"]:
        if other is view:
            continue
        offset = other.get("byteOffset", 0)
        if offset >= stop:
            other["byteOffset"] = offset + shift
        elif offset + other["byteLength"] > start:
            raise ValueError("Overlapping GLB buffer views")
    payload = binary[:start] + texture.ljust(view["byteLength"] + shift, b"\0") + binary[stop:]
    doc["buffers"][0]["byteLength"] += shift
    image["mimeType"] = "image/png"
    view["byteLength"] = len(texture)
    raw = json.dumps(doc, separators=(",", ":")).encode()
    raw += b" " * (-len(raw) % 4)
    header = struct.pack("<4sIII4s", b"glTF", 2, 28 + len(raw) + len(payload), len(raw), b"JSON")
    return header + raw + struct.pack("<I4s", len(payload), kind) + payload


def repair(home, blender, source, profile=None):
    files = ["06_game.glb", "07_rigged.glb"]
    for name in ["05_painted.glb", *files]:
        readable_glb(home / name, need_texture=True)
    views = []
    if source != "paint":
        stem = "02_hd_cutout_front" if source == "hd" else "02_cutout"
        front = next((home / (stem + ext) for ext in (".png", ".webp")
                      if (home / (stem + ext)).is_file()), None)
        if not front:
            raise ValueError(f"Missing {stem}.png. Try --source original or --source paint.")
        views.append(front)
    if profile:
        if not views or not profile.is_file():
            raise ValueError("The profile needs an existing cutout and a front view.")
        views.append(profile.resolve())
    with tempfile.TemporaryDirectory(dir=home.parent, prefix=".repair-") as tmp:
        work = Path(tmp)
        png = work / "basecolor.png"
        subprocess.run(blender_command(blender, "repaint_head.py", [home, png, *views]), check=True)
        texture = png.read_bytes()
        for name in files:
            (work / name).write_bytes(replace_colour(home / name, texture))
            readable_glb(work / name, need_texture=True)
        for i in range(1, 1000):
            out = home.with_name(home.name + "_repaired" + (f"_{i}" if i > 1 else ""))
            try:
                out.mkdir()
            except FileExistsError:
                continue
            for name in files:
                (work / name).rename(out / name)
            return out
        raise RuntimeError("No free repair folder")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("name")
    p.add_argument("--output-root", type=Path)
    p.add_argument("--source", choices=("hd", "original", "paint"), default="hd")
    p.add_argument("--profile", type=Path,
                   help="Optional checked full-body cutout with nose pointing right. "
                        "Mirror its ears and sideburns onto both sides.")
    p.add_argument("--blender", default=os.environ.get("AI3D_BLENDER"))
    a = p.parse_args()
    blender = a.blender or shutil.which("blender") or next(
        (f for f in sorted((Path.home() / "opt").glob("blender-*/blender"), reverse=True)
         if os.access(f, os.X_OK)), None)
    if not blender:
        p.error("Pass --blender /path/to/blender")
    try:
        home = run_directory(a.name, a.output_root)
        out = repair(home, blender, a.source, a.profile)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        p.error(str(exc))
    print("Open in Studio:", out / "07_rigged.glb")


if __name__ == "__main__":
    main()
