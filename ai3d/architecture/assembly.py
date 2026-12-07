"""Validate and resolve static building blueprints before invoking Blender."""
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile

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
    resolved = {}
    for p in parts:
        require(isinstance(p, dict), "Each part must be an object")
        ident = p.get("id")
        require(isinstance(ident, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", ident)
                and ident not in resolved, f"Invalid or duplicate part id: {ident}")
        kind = p.get("kind")
        require(kind in ("module", "box"), f"Unknown part kind: {kind}")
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
            size = vector(p.get("size"))
            require(all(v > 0 for v in size), f"Box size must be positive: {ident}")
            color = vector(p.get("color", [0.25, 0.28, 0.31, 1]), 4)
            require(all(0 <= v <= 1 for v in color), "Color values must be 0–1")
            out.update(size=size, color=color, triangles=12)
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
        resolved[ident] = out
    return {"schema": "ai3d.building.plan.v1", "coordinate_system": "Blender XYZ, Z up, meters",
            "parts": list(resolved.values()),
            "expected_triangles": sum(p["triangles"] for p in resolved.values())}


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
        require(stats["triangles"] == resolved["expected_triangles"],
                "Triangle count changed during building export")
        require((work / "building.blend").is_file(), "Missing building.blend")
        report = json.loads((work / "report.json").read_text())
        stats.pop("file")
        report["glb"] = stats
        (work / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        require(not target.exists() and not target.is_symlink(), f"Output already exists: {target}")
        work.rename(target)
    return target
