"""Studio orchestration of the existing character pipeline, without GPU imports."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from ai3d.studio_model_hub import read_registry
from ai3d.studio_resources import apply_stage_limits, ResourceBlocked, scope_usage
from pipelines.image_to_3d import STAGES, main as generate

CHECKPOINTS = {"reference", "views", "shape", "paint", "game", "rig", "report"}
MODES = ("manual", "guided", "automatic")
STATE = ".studio-job.json"
ANGLES = ("front", "left", "back", "right")
VIEW_GATES = {"views": ANGLES, "texture-views": ANGLES}
REVIEW_ACTIONS = ("continue", "approve", "front", "left", "back", "right")

def review_plan(completed, mode, old, action):
    """Return stages, approvals, retry arguments, and any pending gate."""
    stages = selected_stages(completed, mode)
    approvals = [s for s in old.get("review_approved", []) if s in completed and s in VIEW_GATES]
    boundary = completed[-1] if completed else None
    gate = boundary if boundary in VIEW_GATES and boundary not in approvals else None
    if action == "approve":
        if not gate or old.get("phase") != "view_review":
            raise ValueError("No current turnaround review to approve")
        approvals.append(gate)
        gate = None
    elif action != "continue":
        if not gate or old.get("phase") != "view_review" or action not in VIEW_GATES[gate]:
            raise ValueError("Only a view in the current unapproved turnaround may be regenerated")
        if gate == "views" and action == "front":
            # All three profiles depend on this image. Change the seed once,
            # then let their input fingerprints invalidate the dependent views.
            completed.clear()
            return ["reference", "views"], [], ["--redo-view", "front"], None
        completed.pop()
        return [gate], approvals, ["--redo-view" if gate == "views" else "--redo-hd-view", action], None
    if gate:
        return [], approvals, [], gate
    # Every execution mode stops at a turnaround gate.
    for i, stage in enumerate(stages):
        if stage in VIEW_GATES:
            stages = stages[:i+1]
            break
    return stages, approvals, [], None


def selected_stages(completed, mode):
    if mode not in MODES or list(completed) != list(STAGES[:len(completed)]):
        raise ValueError("Invalid generation mode or completed stage sequence")
    remaining = list(STAGES[len(completed):])
    if mode == "manual":
        return remaining[:1]
    if mode == "guided":
        for i, stage in enumerate(remaining):
            if stage in CHECKPOINTS:
                return remaining[:i + 1]
    return remaining

def validate_png(path):
    with path.open("rb") as image:
        if image.read(8) != b"\x89PNG\r\n\x1a\n":
            raise RuntimeError("Invalid PNG output: " + path.name)
        image.seek(-12, os.SEEK_END)
        if image.read(12) != b"\x00\x00\x00\x00IEND\xaeB\x60\x82":
            raise RuntimeError("Incomplete PNG output: " + path.name)

def validate_turnaround(home, stage):
    names = (["01_reference.png", "01_view_left.png", "01_view_back.png", "01_view_right.png"]
             if stage == "views" else
             ["01_hd_front.png", "01_hd_left.png", "01_hd_back.png", "01_hd_right.png"])
    seen = {}
    for filename in names:
        path = home / filename
        validate_png(path)
        # Exact file duplicates are a cheap sanity check, not a semantic
        # orientation classifier. Human inspection is still mandatory.
        with path.open("rb") as image:
            hasher = hashlib.sha256()
            for chunk in iter(lambda: image.read(1024 * 1024), b""):
                hasher.update(chunk)
            digest = hasher.hexdigest()
        if digest in seen:
            raise RuntimeError(f"Exact duplicate views: {seen[digest]} and {filename}; regenerate one.")
        seen[digest] = filename

def check_studio_views(cfg):
    # The CLI also supports intentional single-view builds. Studio promises
    # a four-view character and must not silently discard approved inputs.
    if (not cfg["views"]["enabled"] or sorted(cfg["views"]["angles"]) != sorted(ANGLES[1:])
            or cfg["shape"]["model"] not in ("auto", "mv", "mv-turbo")
            or not cfg["texture_views"]["enabled"] or not cfg["texture_views"]["upscale"]
            or not cfg["retopo"]["enabled"]):
        raise RuntimeError("Studio needs left, back and right views, a multi-view shape model, "
                           "HD texture views and game mesh baking. Check config/default.json.")


def cutout_problems(home, hd=False):
    """Check the actual subject masks, not the uncropped image canvas."""
    problems = []
    for angle in ANGLES:
        stem = ("02_hd_cutout_" + angle if hd else
                "02_cutout" if angle == "front" else "02_cutout_" + angle)
        try:
            validate_png(home / (stem + ".png"))
            info = json.loads((home / (stem + ".json")).read_text(encoding="utf-8"))
            if info["bbox"] is None:
                problems.append(f"{angle} has no visible subject")
                continue
            x0, y0, x1, y1 = info["bbox"]
            w, h = info["size"]
            if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
                problems.append(f"{angle} has an invalid outline")
                continue
            edges = [key for key, hit in (("top", y0 <= 1), ("bottom", y1 >= h-1),
                     ("left", x0 <= 1), ("right", x1 >= w-1)) if hit]
            if edges:
                problems.append(f"{angle} touches the {' and '.join(edges)} edge")
        except (OSError, RuntimeError, ValueError, TypeError, KeyError):
            problems.append(f"{angle} has a missing or unreadable cutout")
    return problems


def projection_problems(home):
    """A successful bake can still have rejected an entire view."""
    stats = json.loads((home / "stats" / "game.json").read_text(encoding="utf-8"))
    records = {v["view"]: v for v in stats["projected_views"]}
    issues = []
    for angle in ANGLES:
        view = records.get(angle)
        if not view or view.get("skipped") or not view.get("vertices_seen"):
            issues.append(f"{angle} was not projected onto the mesh")
    return issues


QA_REPORT = "character-qa-report.json"
# Which stage produces which asset the gate inspects.
GATE_ASSETS = {"game": "06_game.glb", "rig": "07_rigged.glb"}


def quality_gate(home, stage, cfg, mode, log=print):
    """Inspect a stage's own output before anything downstream consumes it.

    Returns (blocking, note). ``blocking`` is the list of check ids that stop
    the run; an empty list lets it continue. The report is written beside the
    assets either way, so an absent gate is never mistaken for a pass.

    Everything here is imported lazily: the Studio control process must stay
    free of array code until there is something to measure.
    """
    settings = cfg.get("quality", {})
    asset = home / GATE_ASSETS[stage]
    if not settings.get("enabled", True):
        return [], "Quality gate disabled in config."
    if not asset.is_file():
        # Absent evidence is not a pass.
        return [f"{stage}.output_missing"], f"{asset.name} was not produced."

    from ai3d.character_qa.api import inspect_character, repair_character

    report = inspect_character(asset, kind=f"gate-{stage}")
    report.write(home / QA_REPORT)
    watched = set(settings.get("block_on", []))
    blocking = [c.id for c in report.checks if c.blocking and c.id in watched]
    noted = [c.id for c in report.checks if c.blocking and c.id not in watched]
    note = report.verdict()
    if noted:
        log(f"[AI3D QA] {stage}: recorded without blocking: {', '.join(noted)}",
            flush=True)
    if not blocking:
        return [], note

    log(f"[AI3D QA] {stage} gate failed: {', '.join(blocking)}", flush=True)
    if not (settings.get("auto_repair", True) and mode == "automatic"):
        return blocking, note

    # Automatic mode may attempt a bounded repair. The attempt is published as
    # its own revision first, so the original stage output always survives and
    # a failed attempt leaves nothing half-written behind.
    attempt = repair_character(
        asset, {"max_repair_attempts": settings.get("max_repair_attempts", 3)})
    if not attempt.get("applied"):
        return blocking, "; ".join(attempt.get("limitations", [])) or note
    after = attempt["after"]
    still = [c.id for c in after.checks if c.blocking and c.id in watched]
    if still:
        log(f"[AI3D QA] repair left {', '.join(still)} unresolved; keeping the "
            f"original and the attempt at {attempt['published']}", flush=True)
        return still, f"Repair attempt retained at {attempt['published']}."
    import shutil

    published = Path(attempt["published"]) / asset.name
    keep = asset.with_name(asset.stem + ".pre-repair" + asset.suffix)
    if not keep.exists():
        asset.replace(keep)
    else:
        asset.unlink()
    shutil.copy2(published, asset)
    after.write(home / QA_REPORT)
    log(f"[AI3D QA] {stage} repaired automatically; the pre-repair asset is "
        f"{keep.name} and the attempt is at {attempt['published']}", flush=True)
    return [], f"Repaired automatically; original kept as {keep.name}."


def write_json(path, data):
    fd, name = tempfile.mkstemp(prefix=".job-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, indent=2)
            out.write("\n")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)

def pipeline_args(root, design, runtimes):
    g = design["generation"]
    args = ["--name", design["name"], "--prompt-file",
            str(root / "outputs" / design["name"] / "prompt.txt"), "--resume",
            "--seed", str(g["seed"]), "--preview-mode", g["preview_mode"],
            "--preview-interval", str(g["preview_interval"])]
    def setting(key, value):
        args.extend(["--set", key + "=" + json.dumps(value)])
    for key in ("width", "height", "steps", "cfg_scale"):
        setting("reference." + key, g[key])
    for key, value in (("sd_cli", runtimes.get("sd")), ("blender", runtimes.get("blender")),
                       ("hunyuan_python", runtimes.get("hunyuan")), ("paint_python", runtimes.get("paint"))):
        if value:
            setting("paths." + key, value)
    for key, value in read_registry(root).get("pipeline_locations", {}).items():
        mapping = {"image-diffusion": "reference.diffusion_model", "image-encoder": "reference.llm",
                   "image-vae": "reference.vae", "edit-diffusion": "views.diffusion_model",
                   "edit-projector": "views.llm_vision"}
        if key in mapping:
            setting(mapping[key], value)
    return args

def run_job(root, name, mode, unit, runtimes, performance, review_action="continue"):
    import fcntl
    from ai3d.output import run_directory
    home = run_directory(name, root / "outputs")
    if home.is_symlink() or not home.is_dir():
        raise RuntimeError("Character design directory is missing or linked")
    state_path = home / STATE
    lock_path = root / "outputs" / ".studio" / "generation.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another Studio generation job owns this workspace")
        design = json.loads((home / "character_design.json").read_text(encoding="utf-8"))
        old = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        completed = list(old.get("completed", []))
        stages, approvals, retry_args, gate = review_plan(completed, mode, old, review_action)
        if not stages and not gate:
            raise RuntimeError("All stages already completed")
        if not old and any((home / file).exists() for file in
                           ("01_reference.png", "03_shape.glb", "05_painted.glb", "06_game.glb", "07_rigged.glb")):
            raise RuntimeError("Existing generated assets have no Studio checkpoint; use a new character design")
        # A positive UI approval is only valid when all required files still
        # have complete PNG framing. Runner fingerprint checks guard reuse.
        if review_action == "approve":
            try:
                validate_turnaround(home, completed[-1])
                if completed[-1] == "texture-views":
                    issues = cutout_problems(home, hd=True)
                    if issues:
                        raise RuntimeError(" · ".join(issues) + ". Regenerate the affected HD view.")
            except (OSError, RuntimeError) as exc:
                # Retain the review and reject approval without marking the
                # checkpoint failed or overwriting any of its images.
                old.update(unit=unit, mode=mode, phase="view_review", message=str(exc), updated=int(time.time()))
                write_json(state_path, old)
                return
        state = {"name": name, "mode": mode, "unit": unit, "completed": completed, "review_approved": approvals}
        def update(phase, stage, message):
            state.update(phase=phase, stage=stage, message=message, updated=int(time.time()))
            write_json(state_path, state)
        if gate:
            update("view_review", gate, "Inspect every final view for matching head/body orientation and identity. Approve or regenerate an incorrect view.")
            return
        update("running", stages[0], "Preparing pipeline")
        try:
            args = pipeline_args(root, design, runtimes)
            prompt = design["positive_prompt"].strip() + "\n\nNegative prompt:\n" + design["negative_prompt"].strip() + "\n"
            prompt_path = home / "prompt.txt"
            if not prompt_path.is_file() or prompt_path.read_text(encoding="utf-8") != prompt:
                prompt_path.write_text(prompt, encoding="utf-8")
            from pipelines.image_to_3d import arguments, settings, Plan
            parsed = arguments(args)
            cfg = settings(parsed)
            check_studio_views(cfg)
            plan = Plan(parsed, cfg)
            if any(stage in stages for stage in ("reference","views","texture-views")):
                probe = subprocess.run([str(plan.sd_cli), "--help"], cwd=plan.sd_cli.parent,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, errors="replace", timeout=20)
                if "--diffusion-model" not in probe.stdout or "--backend" not in probe.stdout:
                    raise RuntimeError("Configured sd-cli does not advertise required Qwen options")
                if design["generation"]["preview_mode"] != "none" and not all(
                    flag in probe.stdout for flag in ("--preview-path","--preview-interval","--preview")):
                    args[args.index("--preview-mode")+1] = "none"
                    print("WARNING: Installed sd-cli lacks preview options; final image only.", flush=True)
            os.environ["AI3D_STUDIO_MANAGED_SCOPE"] = "1"
            def return_to_views(stage, problems):
                del completed[STAGES.index(stage)+1:]
                approvals[:] = [approved for approved in approvals if approved != stage]
                update("view_review", stage, " · ".join(problems) +
                       ". Regenerate the affected view and check the full set again.")
            for stage in stages:
                state.pop("resources", None)
                update("running", stage, "Checking live resources for " + stage)
                budget = apply_stage_limits(unit, stage, performance)
                state["resources"] = budget
                print("[STUDIO RESOURCES] " + json.dumps(budget), flush=True)
                update("running", stage, "Executing " + stage)
                os.environ["AI3D_STUDIO_PROTECTED_STAGES"] = ",".join(completed)
                pattern = {"reference":"01_reference.preview.png","views":"01_view_*.preview.png",
                           "texture-views":"01_hd_*.preview.png"}.get(stage)
                if pattern:
                    for path in home.glob(pattern):
                        path.unlink(missing_ok=True)
                print("[STUDIO STAGE] " + stage, flush=True)
                generate([*args, *retry_args, "--stop-after", stage])
                retry_args = []
                # The existing runner checks nonempty artifacts. Verify the
                # fixed image outputs have PNG framing before recording success.
                expected = {"reference": ["01_reference.png"],
                            "views": ["01_view_left.png", "01_view_back.png", "01_view_right.png"],
                            "texture-views": ["01_hd_front.png", "01_hd_left.png", "01_hd_back.png", "01_hd_right.png"]}
                for filename in expected.get(stage, []):
                    validate_png(home / filename)
                if stage == "cutout":
                    issues = cutout_problems(home)
                    if issues:
                        return_to_views("views", issues)
                        return
                if stage == "game":
                    issues = projection_problems(home)
                    if issues:
                        return_to_views("texture-views", issues)
                        return
                if stage in GATE_ASSETS:
                    blocking, note = quality_gate(home, stage, cfg, mode)
                    state["quality"] = {"stage": stage, "verdict": note,
                                        "blocking": blocking, "report": QA_REPORT}
                    if blocking:
                        # The stage is deliberately left incomplete so a resume
                        # rebuilds it rather than carrying a known-bad asset
                        # downstream. A hard failure must never reach "report"
                        # and become a game-ready result.
                        update("failed", stage,
                               "Quality gate failed: " + ", ".join(blocking) +
                               f". See {QA_REPORT}, or use Inspect and Repair "
                               f"character in Studio.")
                        return
                completed.append(stage)
                budget["scope_usage"] = scope_usage()
                update("running", stage, "Stage completed")
            if len(completed) == len(STAGES):
                update("completed", completed[-1], "All pipeline stages completed")
            elif completed[-1] in VIEW_GATES and completed[-1] not in approvals:
                update("view_review", completed[-1], "Inspect every final view for matching head/body orientation and identity. Approve or regenerate an incorrect view.")
            elif mode == "guided" and completed[-1] in CHECKPOINTS:
                update("awaiting_review", completed[-1], "Review output, then approve and continue")
            else:
                update("paused", completed[-1], "Stage completed; ready for next stage")
        except ResourceBlocked as exc:
            update("resource_blocked", state["stage"], str(exc))
            print("[STUDIO RESOURCE BLOCK] " + str(exc), flush=True)
        except Exception as exc:
            update("failed", state["stage"], str(exc))
            raise
        finally:
            os.environ.pop("AI3D_STUDIO_PROTECTED_STAGES", None)
            os.environ.pop("AI3D_STUDIO_MANAGED_SCOPE", None)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--mode", choices=MODES, required=True)
    parser.add_argument("--unit", required=True)
    parser.add_argument("--runtimes", required=True)
    parser.add_argument("--performance", required=True)
    parser.add_argument("--review-action", choices=REVIEW_ACTIONS, default="continue")
    a = parser.parse_args()
    run_job(Path.cwd(), a.name, a.mode, a.unit, json.loads(a.runtimes), json.loads(a.performance), a.review_action)

if __name__ == "__main__":
    main()
