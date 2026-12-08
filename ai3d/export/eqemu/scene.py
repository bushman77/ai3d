"""Host-side Blender export adapter; no bpy dependency here."""
import json
import math
from pathlib import Path
import subprocess

from ai3d.blender.commands import blender_command
from .generate import checkerboard, zone_name


def export_scene(folder, scene, zone, blender="blender", scale=2.0, mode="checkerboard"):
    zone_name(zone)
    if mode not in {"checkerboard", "diffuse"}:
        raise ValueError("Unknown material mode")
    if not math.isfinite(scale) or not 0 < scale <= 10000:
        raise ValueError("Scale must be positive and finite, at most 10000")
    scene = Path(scene).expanduser().resolve()
    if scene.suffix.lower() != ".blend" or not scene.is_file():
        raise ValueError("Supply an existing .blend scene")
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    command = blender_command(str(Path(blender).expanduser()), "eqemu_export.py",
                              [scene, folder, zone, str(scale), mode])
    command.insert(1, "--disable-autoexec")
    result = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=180)
    log = result.stdout + "\n" + result.stderr
    if result.returncode:
        raise RuntimeError("Blender export failed:\n" + log[-6000:])
    (folder.parent / "blender.log").write_text(log, encoding="utf-8")
    report = json.loads((folder / "geometry.json").read_text())
    if report["triangles"] <= 0 or not (folder / f"{zone}.obj").is_file():
        raise ValueError("Empty Blender export")
    if mode == "checkerboard":
        (folder / f"{zone}.mtl").write_text("newmtl terrain\nKd 1.0 1.0 1.0\nmap_Kd terrain.png\n", encoding="ascii")
        (folder / f"{zone}_material.txt").write_text("m terrain 65536 Opaque_MaxCB1.fx\n", encoding="ascii")
        (folder / "terrain.png").write_bytes(checkerboard())
    return folder, report
