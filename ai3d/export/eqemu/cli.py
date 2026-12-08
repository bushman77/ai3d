"""EQ zone commands; independent of Blender and inference for the first milestone."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zlib

from ai3d.config import REPO_ROOT
from .archive import inspect_archive
from .compiler import compile_zone
from .generate import generate_sources, zone_name


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ai3d eqemu")
    sub = parser.add_subparsers(dest="command", required=True)
    generate = sub.add_parser("generate", help="Generate an original checkerboard zone")
    generate.add_argument("--zone", required=True)
    generate.add_argument("--width", type=float, default=100, help="Width in EQ coordinate units")
    generate.add_argument("--length", type=float, default=100, help="Length in EQ coordinate units")
    generate.add_argument("--compiler", default=os.environ.get("AI3D_EQGZI", "~/opt/eqemu-tools/eqgzi"))
    generate.add_argument("--wine", default="wine")
    generate.add_argument("--source-only", action="store_true")
    generate.add_argument("--output-root", type=Path, default=REPO_ROOT / "outputs" / "eqemu")
    export = sub.add_parser("export", help="Export static Blender geometry and optional diffuse textures")
    export.add_argument("--scene", type=Path, required=True)
    export.add_argument("--zone", required=True)
    export.add_argument("--blender", default=os.environ.get("AI3D_BLENDER", "blender"))
    export.add_argument("--scale", type=float, default=2.0, help="EQ units per Blender unit (provisional)")
    mode = export.add_mutually_exclusive_group(required=True)
    mode.add_argument("--checkerboard", action="store_true", help="Replace scene materials for geometry testing")
    mode.add_argument("--materials", action="store_true", help="Translate diffuse materials; full PBR and transparency are unsupported")
    export.add_argument("--compiler", default=os.environ.get("AI3D_EQGZI", "~/opt/eqemu-tools/eqgzi"))
    export.add_argument("--wine", default="wine")
    export.add_argument("--source-only", action="store_true")
    export.add_argument("--output-root", type=Path, default=REPO_ROOT / "outputs" / "eqemu")
    grid = sub.add_parser("grid-export", help="Stream indexed AI3D terrain GLB tiles directly to EQG")
    grid.add_argument("--manifest", type=Path, required=True)
    grid.add_argument("--zone", required=True)
    grid.add_argument("--work-dir", type=Path, required=True, help="Persistent tile checkpoints")
    grid.add_argument("--output-root", type=Path, default=REPO_ROOT / "outputs" / "eqemu")
    grid.add_argument("--scale", type=float, default=2.0)
    grid.add_argument("--preview", action="store_true", help="Explicitly permit declared excluded tiles")
    grid.add_argument("--white-lighting", action="store_true")
    grid.add_argument("--authorized", action="store_true", required=True, help="Assert rights to convert input assets")
    light = sub.add_parser("light", help="Create a separate white vertex-lit EQ Sage preview archive")
    light.add_argument("archive", type=Path)
    light.add_argument("--zone", required=True)
    light.add_argument("--output", required=True, type=Path)
    for command in (generate, export):
        command.add_argument("--native-compiler", action="store_true", help="Write single-material checkerboard EQG directly without EQGZI/Wine")
        command.add_argument("--compiler-timeout", type=int, default=180, metavar="SECONDS", help="EQGZI timeout (1-86400 seconds; default 180)")
        command.add_argument("--white-lighting", action="store_true", help="Add EQGZ v2 white vertex lighting for EQ Sage preview")
    inspect = sub.add_parser("inspect", help="Validate and list PFS archive entries")
    inspect.add_argument("archive", type=Path)
    inspect.add_argument("--zone", help="Also require matching TER and ZON signatures")
    options = parser.parse_args(argv)
    try:
        if options.command == "grid-export":
            from .grid_stream import convert_grid
            report = convert_grid(options.manifest, options.output_root, options.zone, options.work_dir,
                                  scale=options.scale, preview=options.preview, white=options.white_lighting)
            print(json.dumps(report, indent=2))
            return 0
        if options.command == "light":
            from .lighting import white_light_archive
            print(json.dumps(white_light_archive(options.archive.expanduser(), options.output.expanduser(), zone_name(options.zone)), indent=2))
            return 0
        if options.command == "inspect":
            zone = zone_name(options.zone) if options.zone else None
            print(json.dumps(inspect_archive(options.archive.expanduser(), zone), indent=2))
            return 0
        if not 1 <= options.compiler_timeout <= 86400:
            raise ValueError("Compiler timeout must be 1 to 86400 seconds")
        if options.native_compiler and options.command == "export" and options.materials:
            raise ValueError("Native compiler supports checkerboard only")
        zone = zone_name(options.zone)
        root = options.output_root.expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        target = root / zone
        if target.exists() or target.is_symlink():
            raise ValueError("Output already exists: " + str(target))
        with tempfile.TemporaryDirectory(prefix=".eqemu-", dir=root) as temp:
            stage = Path(temp) / "zone"
            stage.mkdir()
            if options.command == "export":
                from .scene import export_scene
                source, report = export_scene(stage / "source", options.scene, zone,
                                              options.blender, options.scale,
                                              "diffuse" if options.materials else "checkerboard")
            else:
                source = generate_sources(stage / "source", zone, options.width, options.length)
                report = {"zone": zone, "width_eq_units": options.width,
                          "length_eq_units": options.length, "triangles": 2}
            report["status"] = "source_only"
            if not options.source_only:
                if options.native_compiler:
                    from .native import compile_native
                    info = compile_native(source, stage / f"{zone}.eqg", zone,
                                          expected_triangles=report["triangles"],
                                          white_lighting=options.white_lighting)
                else:
                    info = compile_zone(source, stage / f"{zone}.eqg", zone,
                                        options.compiler, options.wine,
                                        required_textures=report.get("textures", ["terrain.png"]),
                                        expected_triangles=report["triangles"],
                                        expected_materials=report.get("material_count", 1),
                                        white_lighting=options.white_lighting, timeout=options.compiler_timeout)
                info["archive"] = f"{zone}.eqg"
                report.update(status="archive_validated", archive=info)
            (stage / "report.json").write_text(json.dumps(report, indent=2) + "\n")
            if target.exists() or target.is_symlink():
                raise ValueError("Output already exists: " + str(target))
            stage.rename(target)
        print("EQEmulator zone output:", target)
        print(json.dumps(report, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, zlib.error) as exc:
        parser.exit(1, f"eqemu: {exc}\n")
