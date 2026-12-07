"""Validate and resolve static building blueprints before invoking Blender."""
import json
import math
from pathlib import Path
import re
import subprocess
import struct
import tempfile

from ai3d.architecture.details import expand
from ai3d.blender.commands import blender_command
from ai3d.config import REPO_ROOT
from ai3d.export.validation import readable_glb


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def vector(value, length=3):
    require(isinstance(value, list) and len(value) == length
            and all(number(v) for v in value), f"Expected {length} finite numbers: {value}")
    return value


def rotate(point, degrees):
    angle = math.radians(degrees % 360)
    c, s = math.cos(angle), math.sin(angle)
    x, y, z = point
    return [c*x - s*y, s*x + c*y, z]


def plan(blueprint, kit):
    """Resolve ordered placements, optionally aligning explicit local anchor points."""
    kit = Path(kit).expanduser().resolve()
    doc = json.loads(Path(blueprint).expanduser().read_text())
    manifest = json.loads((kit / "manifest.json").read_text())
    require(isinstance(doc, dict) and doc.get("schema") == "ai3d.building.v1",
            "Expected ai3d.building.v1 blueprint")
    require(manifest.get("schema") == "ai3d.architecture.v1", "Unknown kit manifest")
    modules = {m["id"]: m for m in manifest["modules"]}
    parts = doc.get("parts")
    require(isinstance(parts, list) and 0 < len(parts) <= 1000,
            "Supply 1–1000 building parts")
    parts = expand(parts)
    weathered = doc.get("weathered_native", False)
    require(type(weathered) is bool, "weathered_native must be boolean")
    require(len(parts) <= 1000, "Expanded blueprint exceeds 1000 parts")
    resolved = {}
    for p in parts:
        require(isinstance(p, dict), "Each part must be an object")
        ident = p.get("id")
        require(isinstance(ident, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", ident)
                and ident not in resolved, f"Invalid or duplicate part id: {ident}")
        kind = p.get("kind")
        require(kind in ("module", "box", "wedge", "cylinder", "text"), f"Unknown part kind: {kind}")
        yaw = p.get("yaw_deg", 0)
        require(number(yaw), f"Invalid yaw: {ident}")
        yaw %= 360
        out = {"id": ident, "kind": kind, "yaw_deg": yaw}
        if kind == "module":
            mid = p.get("module")
            require(isinstance(mid, str) and mid in modules, f"Unknown module: {mid}")
            entry = modules[mid]
            rel = Path(entry["file"])
            path = (kit / rel).resolve()
            require(rel.parent == Path("modules") and rel.suffix == ".glb"
                    and path.parent == (kit / "modules").resolve() and path.is_file(),
                    f"Invalid module file: {rel}")
            out.update(module=mid, file=str(path), triangles=entry["triangles"])
        else:
            color = vector(p.get("color", [0.25, 0.28, 0.31, 1]), 4)
            require(all(0 <= v <= 1 for v in color), "Color values must be 0–1")
            emission = p.get("emission", 0)
            require(number(emission) and 0 <= emission <= 10, "Emission must be 0–10")
            out.update(color=color, emission=emission)
            if kind == "cylinder":
                radius, height = p.get("radius"), p.get("height")
                require(number(radius) and radius > 0 and number(height) and height > 0,
                        f"Cylinder dimensions must be positive: {ident}")
                out.update(radius=radius, height=height, triangles=60)
            else:
                size = vector(p.get("size"), 2 if kind == "text" else 3)
                require(all(v > 0 for v in size), f"Size must be positive: {ident}")
                out["size"] = size
                if kind == "text":
                    label = p.get("text")
                    require(isinstance(label, str) and 1 <= len(label) <= 40
                            and label.isascii() and label.isprintable() and label.strip(),
                            "Text must contain 1–40 printable ASCII characters")
                    out.update(text=label, triangles=None)
                else:
                    out["triangles"] = 12 if kind == "box" else 8
        require(("position" in p) != ("attach" in p),
                f"Specify exactly one position or attach: {ident}")
        if "position" in p:
            pos = vector(p["position"])
        else:
            a = p["attach"]
            require(isinstance(a, dict), "attach must be an object")
            other = a.get("to")
            require(isinstance(other, str) and other in resolved,
                    f"Attachment target must be an earlier part: {other}")
            target = resolved[other]
            dest = rotate(vector(a.get("target_point")), target["yaw_deg"])
            local = rotate(vector(a.get("point")), yaw)
            pos = [target["position"][i] + dest[i] - local[i] for i in range(3)]
        require(all(number(v) for v in pos), f"Nonfinite position: {ident}")
        out["position"] = pos
        if "slide" in p:
            require(kind == "box", "Sliding doors must be native boxes")
            slide = p["slide"]
            require(isinstance(slide, dict), "slide must be an object")
            travel = vector(slide.get("travel"))
            seconds = slide.get("seconds", 1.5)
            group = slide.get("group")
            require(any(abs(v) > 0.001 for v in travel) and number(seconds)
                    and .1 <= seconds <= 10, "Invalid door travel or duration")
            require(isinstance(group, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", group),
                    "Door group must be a named identifier")
            out["slide"] = {"travel": rotate(travel, yaw), "seconds": seconds, "group": group}
        if "collision" in p:
            require(type(p["collision"]) is bool and kind in ("box", "wedge"),
                    "Collision candidates must be explicit boxes or wedges")
            out["collision"] = p["collision"]
        resolved[ident] = out
    return {"schema": "ai3d.building.plan.v1", "coordinate_system": "Blender XYZ, Z up, meters",
            "parts": list(resolved.values()), "weathered_native": weathered,
            "expected_triangles": (sum(p["triangles"] for p in resolved.values())
                                   if all(p["triangles"] is not None for p in resolved.values())
                                   else None)}


def verify_door_animations(path, parts):
    """Require a translation clip for every declared sliding leaf."""
    doors = [p for p in parts if "slide" in p]
    if not doors:
        return
    with Path(path).open("rb") as f:
        f.seek(12)
        size, _ = struct.unpack("<II", f.read(8))
        doc = json.loads(f.read(size))
    nodes = doc.get("nodes", [])
    clips = doc.get("animations", [])
    for door in doors:
        name = door["id"] + "_0"
        matches = [clip for clip in clips if clip.get("name") == door["id"] + "_open"
                   and any(channel["target"].get("path") == "translation"
                           and nodes[channel["target"]["node"]].get("name") == name
                           for channel in clip.get("channels", []))]
        require(len(matches) == 1, f"Missing unique translation clip for {name}")


def assemble(blueprint, kit, name, *, blender="blender", output_root=None):
    require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name),
            "Invalid building name")
    resolved = plan(blueprint, kit)
    root = Path(output_root or REPO_ROOT / "outputs" / "architecture" / "buildings").expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / name
    require(not target.exists() and not target.is_symlink(), f"Output already exists: {target}")
    with tempfile.TemporaryDirectory(prefix=".assembly-", dir=root) as tmp:
        work = Path(tmp) / "building"
        work.mkdir()
        planfile = work / "plan.json"
        planfile.write_text(json.dumps(resolved, indent=2) + "\n")
        cmd = blender_command(blender, "architecture_assemble.py", [str(planfile), str(work)])
        cmd.insert(1, "--disable-autoexec")
        subprocess.run(cmd, check=True)
        stats = readable_glb(work / "building.glb")
        verify_door_animations(work / "building.glb", resolved["parts"])
        require((work / "building.blend").is_file(), "Missing building.blend")
        report = json.loads((work / "report.json").read_text())
        counts = report["part_triangles"]
        require(set(counts) == {p["id"] for p in resolved["parts"]},
                "Missing or unexpected building parts")
        for p in resolved["parts"]:
            count = counts[p["id"]]
            require(type(count) is int and count > 0 and
                    (p["triangles"] is None or count == p["triangles"]),
                    f"Triangle count mismatch: {p['id']}")
        require(stats["triangles"] == sum(counts.values()) == report["triangles"],
                "Triangle count changed during building export")
        stats.pop("file")
        report["glb"] = stats
        (work / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        require(not target.exists() and not target.is_symlink(), f"Output already exists: {target}")
        work.rename(target)
    return target
