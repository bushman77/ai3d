"""Small, project-independent front end for AI3D pipelines and asset inspection."""

import argparse
import json
from pathlib import Path
import sys

from ai3d.export.validation import readable_glb


def main(argv: list[str] | None = None) -> int:
    """Dispatch CLI commands without importing heavyweight inference dependencies."""
    args = list(sys.argv[1:] if argv is None else argv)
    root = argparse.ArgumentParser(
        prog="ai3d",
        description="AI3D: local 3D assets, character cards, and Blender previews",
    )
    root.add_argument(
        "command", nargs="?",
        choices=("make", "install-ship", "install-industrial", "generate", "inspect", "validate-blender", "character", "architecture", "eqemu"),
        help="make (guided: views -> model -> rig -> SunRacer), install-ship / install-industrial (Studio preview -> game), generate (pipeline), "
             "inspect / validate GLBs, character (legacy), architecture (static modules), eqemu (zone tools)",
    )
    if not args or args[0] in ("-h", "--help"):
        root.print_help()
        return 0

    if args[0] == "eqemu":
        from ai3d.export.eqemu.cli import main as eqemu

        return eqemu(args[1:])

    if args[0] == "architecture":
        from ai3d.architecture.cli import main as architecture

        return architecture(args[1:])

    if args[0] == "install-ship":
        from ai3d.ship_install import main as install_ship

        return install_ship(args[1:])

    if args[0] == "install-industrial":
        from ai3d.industrial_install import main as install_industrial
        return install_industrial(args[1:])

    if args[0] == "make":
        from ai3d.make import main as make

        return make(args[1:])

    if args[0] == "character":
        from legacy.characters.cli import main as character

        return character(args[1:])

    if args[0] == "generate":
        from pipelines.image_to_3d import main as generate

        generate(args[1:], prog="ai3d generate")
        return 0

    if args[0] == "validate-blender":
        from ai3d.blender_validation import parse_and_validate

        parse_and_validate(args[1:])
        return 0

    if args[0] == "inspect":
        parser = argparse.ArgumentParser(
            prog="ai3d inspect",
            description="Inspect a binary glTF 2.0 (.glb) file without Blender",
        )
        parser.add_argument("file", type=Path, help="Existing GLB asset")
        parser.add_argument(
            "--require-texture", action="store_true",
            help="Require UVs, base-color texture reference and an image",
        )
        options = parser.parse_args(args[1:])
        result = readable_glb(options.file.expanduser().resolve(), options.require_texture)
        print(json.dumps(result, indent=2))
        return 0

    root.parse_args(args)
    return 2
