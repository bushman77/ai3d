"""Equipment concept and mesh worker, using the existing managed pipelines."""
import argparse
import json
import os
import subprocess
from pathlib import Path

from ai3d.studio_model_hub import catalogue, read_registry
from ai3d.studio_resources import apply_stage_limits
from ai3d.studio_character_job import validate_png
from ai3d.export.validation import readable_glb


def assigned_files(root, role, recipe_id):
    if read_registry(root).get("assignments", {}).get(role) != "recipe:" + recipe_id:
        raise RuntimeError(f"Set {recipe_id} as the default {role} recipe in Model Hub.")
    recipe = next(r for r in catalogue(root) if r["id"] == recipe_id)
    if not all(f["present"] for f in recipe["files"]):
        raise RuntimeError(f"Missing configured files for {recipe_id}. Check Model Hub.")
    return {f["component"]: str(Path(f["path"]).expanduser().resolve()) for f in recipe["files"]}


def build_args(root, work, stage, runtimes, generation):
    args = ["--name", "equipment", "--workdir", str(work), "--resume",
            "--no-views", "--no-rig", "--preview-mode", "none",
            "--seed", str(generation["seed"])]
    def setting(key, value):
        args.extend(["--set", key + "=" + json.dumps(value)])
    for key, value in (("sd_cli", runtimes.get("sd")), ("blender", runtimes.get("blender")),
                       ("hunyuan_python", runtimes.get("hunyuan"))):
        if value:
            setting("paths." + key, value)
    if stage == "reference":
        files = assigned_files(root, "image", "qwen-image")
        for key, component in (("diffusion_model", "image-diffusion"), ("llm", "image-encoder"),
                               ("vae", "image-vae")):
            setting("reference." + key, files[component])
        for key in ("width", "height", "steps", "cfg_scale"):
            setting("reference." + key, generation[key])
        args.extend(["--prompt-file", str(work / "prompt.txt")])
    elif stage == "mesh":
        files = assigned_files(root, "geometry", "hunyuan-mini")
        checkpoint = Path(files["hunyuan-mini-checkpoint"])
        model = checkpoint.parent.parent
        # Existing Hunyuan pipeline expects this exact local model hierarchy.
        if model.name != "Hunyuan3D-2mini" or checkpoint.parent.name != "hunyuan3d-dit-v2-mini":
            raise RuntimeError("Hunyuan3D-2mini must use its standard local model folder layout.")
        setting("paths.hunyuan_models", str(model.parent))
        setting("shape.model", "mini")
        setting("shape.low_vram", True)
        setting("paint_mesh.target_faces", 40000)
        args.extend(["--image", str(work / "input.png")])
    else:
        raise ValueError("Only reference and mesh use the reconstruction pipeline")
    return args


def texture_commands(work, plan):
    """Paint the existing reduced mesh; never invoke shape generation again."""
    from pipelines.image_to_3d import CUTOUT_SCRIPT
    from ai3d.textures.paint3d import build_texture_command
    cutout = work / "cutout.png"
    return [
        ("cutout", [str(plan.hy_python), str(CUTOUT_SCRIPT),
                    str(work / "input.png"), str(cutout), "auto"], plan.hunyuan),
        ("paint", build_texture_command(plan.paint_python, work / "input.glb",
                    cutout, work / "textured.glb", category="prop", quality="fast",
                    max_views=2, view_resolution=256, render_size=512,
                    texture_size=1024, bake_exp=6), plan.kit),
    ]


def paint_existing(work, unit, runtimes, performance):
    from ai3d.config import load_profile
    from pipelines.image_to_3d import Plan
    overrides = ["paths." + key + "=" + json.dumps(runtimes[role])
                 for key, role in (("hunyuan_python", "hunyuan"), ("paint_python", "paint"))
                 if runtimes.get(role)]
    plan = Plan(None, load_profile(overrides=overrides))
    readable_glb(work / "input.glb")
    validate_png(work / "input.png")
    for label, python in (("Cutout", plan.hy_python), ("Paint3D", plan.paint_python)):
        if not python.is_file():
            raise RuntimeError(f"{label} runtime missing: {python}. Configure it in Studio Settings.")
    env = os.environ.copy()
    env.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    for stage, command, cwd in texture_commands(work, plan):
        print("[EQUIPMENT STAGE] " + stage, flush=True)
        apply_stage_limits(unit, stage, performance)
        subprocess.run(command, cwd=cwd, env=env, check=True)
        if stage == "cutout":
            validate_png(work / "cutout.png")
    readable_glb(work / "textured.glb", need_texture=True)


def run(root, work, stage, unit, runtimes, performance, generation):
    import fcntl
    from pipelines.image_to_3d import main as generate
    lock_path = root / "outputs" / ".studio" / "generation.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another Studio generation job owns this workspace.")
        if stage == "texture":
            os.environ["AI3D_STUDIO_MANAGED_SCOPE"] = "1"
            try:
                paint_existing(work, unit, runtimes, performance)
            finally:
                os.environ.pop("AI3D_STUDIO_MANAGED_SCOPE", None)
            return
        args = build_args(root, work, stage, runtimes, generation)
        stages = ["reference"] if stage == "reference" else ["cutout", "shape", "paint-mesh"]
        os.environ["AI3D_STUDIO_MANAGED_SCOPE"] = "1"
        completed = []
        try:
            for step in stages:
                print("[EQUIPMENT STAGE] " + step, flush=True)
                apply_stage_limits(unit, step, performance)
                os.environ["AI3D_STUDIO_PROTECTED_STAGES"] = ",".join(completed)
                generate([*args, "--stop-after", step])
                completed.append(step)
            home = work / "equipment"
            if stage == "reference":
                validate_png(home / "01_reference.png")
            else:
                readable_glb(home / "04_paint_mesh.glb")
        finally:
            os.environ.pop("AI3D_STUDIO_MANAGED_SCOPE", None)
            os.environ.pop("AI3D_STUDIO_PROTECTED_STAGES", None)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--stage", choices=("reference", "mesh", "texture"), required=True)
    p.add_argument("--workdir", type=Path, required=True)
    p.add_argument("--unit", required=True)
    for name in ("runtimes", "performance", "generation"):
        p.add_argument("--" + name, required=True)
    a = p.parse_args()
    run(Path.cwd(), a.workdir, a.stage, a.unit, json.loads(a.runtimes),
        json.loads(a.performance), json.loads(a.generation))


if __name__ == "__main__":
    main()
