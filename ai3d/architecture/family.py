"""Batch build named architectural families, with preflight and atomic publication."""
import json
from pathlib import Path
import re
import tempfile

from ai3d.architecture.assembly import assemble, plan, require
from ai3d.config import REPO_ROOT


def family_entries(family):
    path = Path(family).expanduser().resolve()
    doc = json.loads(path.read_text())
    require(isinstance(doc, dict) and doc.get("schema") == "ai3d.building.family.v1",
            "Expected ai3d.building.family.v1")
    entries = doc.get("buildings")
    require(isinstance(entries, list) and 0 < len(entries) <= 100, "Supply 1–100 buildings")
    seen = set()
    result = []
    for entry in entries:
        require(isinstance(entry, dict), "Building entry must be an object")
        ident, filename = entry.get("id"), entry.get("blueprint")
        require(isinstance(ident, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", ident)
                and ident not in seen, f"Invalid or duplicate building id: {ident}")
        require(isinstance(filename, str), "Blueprint must be a relative JSON path")
        rel = Path(filename)
        blueprint = (path.parent / rel).resolve()
        require(not rel.is_absolute() and blueprint.is_relative_to(path.parent)
                and blueprint.suffix == ".json" and blueprint.is_file(),
                f"Invalid blueprint: {filename}")
        seen.add(ident)
        result.append((ident, blueprint))
    return result


def family_plan(family, kit):
    result = []
    for ident, blueprint in family_entries(family):
        resolved = plan(blueprint, kit)
        result.append({"id": ident, "blueprint": blueprint.name,
                       "parts": len(resolved["parts"]),
                       "known_triangles": sum(p["triangles"] or 0 for p in resolved["parts"]),
                       "text_parts": sum(p["triangles"] is None for p in resolved["parts"])})
    return result


def build_family(family, kit, name, *, blender="blender", output_root=None):
    require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name),
            "Invalid family name")
    entries = family_entries(family)
    # Preflight every blueprint before Blender is launched.
    family_plan(family, kit)
    root = Path(output_root or REPO_ROOT / "outputs" / "architecture" / "families").expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / name
    require(not target.exists() and not target.is_symlink(), f"Output already exists: {target}")
    with tempfile.TemporaryDirectory(prefix=".family-", dir=root) as tmp:
        work = Path(tmp) / "family"
        work.mkdir()
        summary = []
        for ident, blueprint in entries:
            built = assemble(blueprint, kit, ident, blender=blender, output_root=work)
            report = json.loads((built / "report.json").read_text())
            summary.append({"id": ident, "file": f"{ident}/building.glb",
                            "dimensions_xyz": report["dimensions_xyz"],
                            "triangles": report["triangles"], "bytes": report["glb"]["bytes"]})
        (work / "family.json").write_text(json.dumps({
            "schema": "ai3d.building.family.report.v1", "buildings": summary}, indent=2) + "\n")
        require(not target.exists() and not target.is_symlink(), f"Output already exists: {target}")
        work.rename(target)
    return target
