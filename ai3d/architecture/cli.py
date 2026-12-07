"""Host-side architecture commands; Blender is a separate process."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ai3d.blender.commands import blender_command
from ai3d.config import REPO_ROOT
from ai3d.export.validation import readable_glb


def import_kit(source, name, *, blender="blender", group_parent=False, includes=(),
               output_root=None):
    """Publish a complete local catalogue only after all exports validate."""
    source = Path(source).expanduser().resolve()
    if not source.is_file() or source.suffix.lower() not in {".gltf", ".glb"}:
        raise RuntimeError("Supply an existing .gltf or .glb file")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
        raise RuntimeError("Name must be 1–64 letters, digits, underscores or hyphens")
    root = Path(output_root or REPO_ROOT / "outputs" / "architecture").expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / name
    if target.exists() or target.is_symlink():
        raise RuntimeError(f"Output already exists: {target}; choose a new name")
    with tempfile.TemporaryDirectory(prefix=".architecture-", dir=root) as tmp:
        work = Path(tmp) / "kit"
        work.mkdir()
        args = [str(source), str(work)]
        if group_parent:
            args.append("--group-parent")
        for pattern in includes:
            args.extend(["--include", pattern])
        command = blender_command(blender, "architecture_import.py", args)
        command.insert(1, "--disable-autoexec")
        subprocess.run(command, check=True)
        manifest_path = work / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        if not manifest.get("modules") or not (work / "catalogue.blend").is_file():
            raise RuntimeError("Blender did not produce a complete catalogue")
        seen = set()
        for module in manifest["modules"]:
            relative = Path(module["file"])
            if (relative.parent != Path("modules") or relative.suffix != ".glb"
                    or relative in seen):
                raise RuntimeError(f"Invalid or duplicate module path: {relative}")
            seen.add(relative)
            stats = readable_glb(work / relative)
            if stats["triangles"] != module["triangles"]:
                raise RuntimeError(f"Triangle count changed exporting {module['id']}")
            stats.pop("file")
            module["glb"] = stats
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        if target.exists() or target.is_symlink():
            raise RuntimeError(f"Output already exists: {target}")
        work.rename(target)
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ai3d architecture")
    sub = parser.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import", help="Extract static GLB modules and a Blender catalogue")
    imp.add_argument("source", type=Path)
    imp.add_argument("--name", required=True)
    imp.add_argument("--blender", default=os.environ.get("AI3D_BLENDER", "blender"))
    imp.add_argument("--group-parent", action="store_true",
                     help="Combine direct mesh siblings under their immediate empty parent")
    imp.add_argument("--include", action="append", default=[],
                     help="Case-sensitive glob on source group names; repeat for alternatives")
    imp.add_argument("--output-root", type=Path, help="Override ignored local output directory")
    asm = sub.add_parser("assemble", help="Build a static GLB from a JSON blueprint")
    asm.add_argument("--blueprint", required=True, type=Path)
    asm.add_argument("--kit", required=True, type=Path, help="Imported kit directory")
    asm.add_argument("--name", required=True)
    asm.add_argument("--blender", default=os.environ.get("AI3D_BLENDER", "blender"))
    asm.add_argument("--output-root", type=Path)
    asm.add_argument("--dry-run", action="store_true")
    fam = sub.add_parser("family", help="Build a named collection of buildings")
    fam.add_argument("--family", required=True, type=Path)
    fam.add_argument("--kit", required=True, type=Path)
    fam.add_argument("--name", required=True)
    fam.add_argument("--blender", default=os.environ.get("AI3D_BLENDER", "blender"))
    fam.add_argument("--output-root", type=Path)
    fam.add_argument("--dry-run", action="store_true")
    st = sub.add_parser("settlement", help="Resolve a settlement layout from a built family")
    st.add_argument("--layout", required=True, type=Path)
    st.add_argument("--family", required=True, type=Path)
    st.add_argument("--name", required=True)
    st.add_argument("--output-root", type=Path)
    st.add_argument("--scene", action="store_true", help="Build full Blender preview and separate infrastructure GLB")
    st.add_argument("--blender", default=os.environ.get("AI3D_BLENDER", "blender"))
    pack = sub.add_parser("game-pack", help="Prepare optimized local settlement assets")
    pack.add_argument("--settlement", required=True, type=Path)
    pack.add_argument("--name", required=True)
    pack.add_argument("--blender", default=os.environ.get("AI3D_BLENDER", "blender"))
    pack.add_argument("--output-root", type=Path)
    options = parser.parse_args(argv)
    if options.command == "game-pack":
        from ai3d.architecture.game_pack import build_pack
        target = build_pack(options.settlement, options.name, blender=options.blender,
                            output_root=options.output_root)
        print(f"Local game pack: {target}")
        print(f"Manifest: {target / 'pack.json'}")
        return 0
    if options.command == "settlement":
        from ai3d.architecture.settlement import export_layout
        target = export_layout(options.layout, options.family, options.name,
                               output_root=options.output_root, scene=options.scene,
                               blender=options.blender)
        print(f"Settlement layout: {target}")
        if options.scene:
            print(f"Open in Blender: {target / 'settlement.blend'}")
        return 0
    if options.command == "family":
        from ai3d.architecture.family import build_family, family_plan
        if options.dry_run:
            print(json.dumps(family_plan(options.family, options.kit), indent=2))
            return 0
        target = build_family(options.family, options.kit, options.name,
                              blender=options.blender, output_root=options.output_root)
        print(f"Building family: {target}")
        print(f"Family report: {target / 'family.json'}")
        return 0
    if options.command == "assemble":
        from ai3d.architecture.assembly import assemble, plan
        if options.dry_run:
            print(json.dumps(plan(options.blueprint, options.kit), indent=2))
            return 0
        target = assemble(options.blueprint, options.kit, options.name,
                          blender=options.blender, output_root=options.output_root)
        print(f"Building: {target / 'building.glb'}")
        print(f"Open in Blender: {target / 'building.blend'}")
        print(f"Report: {target / 'report.json'}")
        return 0
    target = import_kit(options.source, options.name, blender=options.blender,
                        group_parent=options.group_parent, includes=options.include,
                        output_root=options.output_root)
    print(f"Architecture catalogue: {target}")
    print(f"Open in Blender: {target / 'catalogue.blend'}")
    print(f"Module inventory: {target / 'manifest.json'}")
    return 0
