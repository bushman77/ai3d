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
    options = parser.parse_args(argv)
    target = import_kit(options.source, options.name, blender=options.blender,
                        group_parent=options.group_parent, includes=options.include,
                        output_root=options.output_root)
    print(f"Architecture catalogue: {target}")
    print(f"Open in Blender: {target / 'catalogue.blend'}")
    print(f"Module inventory: {target / 'manifest.json'}")
    return 0
