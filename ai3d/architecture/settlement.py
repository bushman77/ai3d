"""Resolve reusable building instances and infrastructure into a local layout."""
import json
import math
from pathlib import Path
import re
import tempfile
import subprocess

from ai3d.blender.commands import blender_command
from ai3d.export.validation import readable_glb

from ai3d.architecture.assembly import require, vector, number, rotate
from ai3d.config import REPO_ROOT


def export_layout(layout, family, name, *, output_root=None, scene=False, blender="blender"):
    require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name),
            "Invalid settlement name")
    family = Path(family).expanduser().resolve()
    registry = json.loads((family / "family.json").read_text())
    doc = json.loads(Path(layout).expanduser().read_text())
    require(doc.get("schema") == "ai3d.settlement.v1", "Unknown settlement schema")
    require(registry.get("schema") == "ai3d.building.family.report.v1", "Unknown family report")
    types = {b["id"]: b for b in registry["buildings"]}
    seen, instances, boxes = set(), [], []
    for entry in doc["buildings"]:
        ident, kind = entry["id"], entry["building"]
        require(isinstance(ident, str) and ident not in seen and kind in types, "Unknown or duplicate building")
        seen.add(ident)
        pos = vector(entry["position"])
        yaw = entry.get("yaw_deg", 0)
        require(number(yaw), "Invalid yaw")
        asset = (family / types[kind]["file"]).resolve()
        require(asset.is_relative_to(family) and asset.is_file(), "Missing family GLB")
        report = json.loads((asset.parent / "report.json").read_text())
        low, high = vector(report["bounds_min_xyz"]), vector(report["bounds_max_xyz"])
        corners = [rotate([x,y,0],yaw) for x in (low[0],high[0]) for y in (low[1],high[1])]
        bounds = [min(p[0] for p in corners)+pos[0], min(p[1] for p in corners)+pos[1],
                  max(p[0] for p in corners)+pos[0], max(p[1] for p in corners)+pos[1]]
        for other, prev in boxes:
            require(bounds[0] >= prev[2] or bounds[2] <= prev[0] or
                    bounds[1] >= prev[3] or bounds[3] <= prev[1],
                    f"Conservative footprint overlap: {ident} and {other}")
        boxes.append((ident,bounds))
        instances.append({"id":ident,"building":kind,"position":pos,"yaw_deg":yaw,
                          "asset":str(asset),"bounds_xy":bounds})
    infrastructure = doc.get("infrastructure", [])
    require(isinstance(infrastructure,list), "Infrastructure must be a list")
    for item in infrastructure:
        require(item.get("kind") in ("road","path","landing_pad","utility","light"), "Unknown infrastructure kind")
        ident = item.get("id")
        require(isinstance(ident,str) and ident not in seen,"Duplicate or invalid infrastructure id")
        seen.add(ident)
        vector(item.get("position"))
        require(number(item.get("yaw_deg",0)), "Invalid infrastructure yaw")
        size = vector(item.get("size"))
        require(all(v>0 for v in size),"Infrastructure size must be positive")
    root = Path(output_root or REPO_ROOT / "outputs" / "architecture" / "settlements").expanduser().resolve()
    root.mkdir(parents=True,exist_ok=True)
    target = root / name
    require(not target.exists() and not target.is_symlink(),f"Output already exists: {target}")
    with tempfile.TemporaryDirectory(prefix=".settlement-",dir=root) as tmp:
        work = Path(tmp)/"layout"
        work.mkdir()
        (work/"layout.json").write_text(json.dumps({
            "schema":"ai3d.settlement.layout.v1","coordinate_system":"Blender XYZ Z-up metres",
            "buildings":instances,"infrastructure":infrastructure,
            "warnings":[("Preview scene and separate infrastructure GLB; no authoritative collision." if scene
                         else "Layout only; infrastructure geometry and collision not generated."),
                        "Building bounds check uses closed-pose AABBs, not swept door volumes."]},indent=2)+"\n")
        if scene:
            cmd = blender_command(blender, "architecture_settlement.py",
                                  [str(work / "layout.json"), str(work)])
            cmd.insert(1, "--disable-autoexec")
            subprocess.run(cmd, check=True)
            require((work / "settlement.blend").is_file(), "Missing settlement preview")
            report = json.loads((work / "scene_report.json").read_text())
            require(report["building_instances"] == len(instances), "Building count mismatch")
            if infrastructure:
                stats = readable_glb(work / "infrastructure.glb")
                require(stats["triangles"] == report["infrastructure_triangles"],
                        "Infrastructure triangle count changed during export")
                stats.pop("file")
                report["infrastructure_glb"] = stats
                (work / "scene_report.json").write_text(json.dumps(report, indent=2) + "\n")
        require(not target.exists() and not target.is_symlink(),f"Output already exists: {target}")
        work.rename(target)
    return target
