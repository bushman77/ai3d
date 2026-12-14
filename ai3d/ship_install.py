"""Install a saved AI3D Studio spacecraft preview into a local game checkout."""
import argparse
import json
from pathlib import Path
import re

from ai3d.export.validation import readable_glb
from ai3d.runtime_install import (
    resolve_game_dir, copy_asset, git_add_hint, digest, read_receipt, write_receipt,
)

# Largest committed station character on SpaceNova main when this was added.
# Character generation still has its existing (advisory) 5 MB target.
SHIP_MAX_BYTES = 2_407_112
DESIGN_SCHEMA = "ai3d.spacecraft_design.v1"
MANIFEST_SCHEMA = "ai3d.spacecraft_runtime_manifest.v1"


def check_manifest(manifest_file: Path, source: Path, say) -> dict | None:
    """Bind the install to the artifact Studio actually validated.

    A manifest is enforced when present. It is not yet written by Studio (see
    docs/RUNTIME_MANIFEST.md), so its absence warns rather than blocks; that
    keeps the existing install path working while the guarantee is incomplete.
    """
    if not manifest_file.is_file():
        say("No runtime manifest beside this preview; installing without "
            "confirmed validation or staleness checking.")
        return None
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except ValueError as error:
        raise RuntimeError(f"Runtime manifest is not readable JSON: {error}")
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
        raise RuntimeError("Unrecognised runtime manifest schema; refusing to install.")
    recorded = manifest.get("glb_sha256")
    actual = digest(source)
    if recorded != actual:
        raise RuntimeError(
            "Preview does not match its manifest: the stored GLB has changed since "
            "validation. Regenerate the preview in Studio before installing.")
    spatial = (manifest.get("validation") or {}).get("spatial") or {}
    confirmed = spatial.get("confirmed")
    if isinstance(confirmed, int) and confirmed > 0:
        raise RuntimeError(
            f"Validated artifact carries {confirmed} confirmed interference finding(s). "
            "Resolve them in Studio before installing.")
    budget = manifest.get("runtime_budget") or {}
    state = (manifest.get("validation") or {}).get("runtime_budget")
    if budget.get("mode") == "strict" and state == "warnings":
        raise RuntimeError("Strict runtime budget was not satisfied by the validated "
                           "artifact; refusing to install.")
    if state == "not_configured":
        say("Runtime budget is not configured for this design; installed sizes are "
            "informational only.")
    return manifest


def install_ship(design_file: Path, checkout: Path, *, say=print) -> Path:
    design_file = design_file.expanduser()
    checkout = checkout.expanduser()
    design = json.loads(design_file.read_text(encoding="utf-8"))
    if (not isinstance(design, dict) or design.get("schema") != DESIGN_SCHEMA
            or design.get("id") != design_file.stem or design_file.suffix != ".json"):
        raise RuntimeError("Expected a saved Studio spacecraft design JSON")
    runtime_id = design.get("runtime_id")
    if not isinstance(runtime_id, str) or not re.fullmatch(r"[a-z0-9_]+", runtime_id):
        raise RuntimeError("Runtime ID must produce a filename matching [a-z0-9_]+.glb")
    source = design_file.with_suffix(".preview.glb")
    if not source.is_file():
        raise RuntimeError(f"No saved preview: {source}. Generate it in Studio first.")
    if source.stat().st_size > SHIP_MAX_BYTES:
        raise RuntimeError(f"Preview is {source.stat().st_size:,} bytes; exceeds "
                           f"{SHIP_MAX_BYTES:,}-byte install limit. Re-export smaller.")
    # Studio re-imports the GLB before saving; recheck its readable triangle
    # structure here as well, so an absent/corrupt preview is never installed.
    readable_glb(source)
    manifest = check_manifest(design_file.with_suffix(".manifest.json"), source, say)
    game = resolve_game_dir(checkout)
    target = game / "ship" / f"{runtime_id}.glb"
    checksum = digest(source)
    # A byte-identical asset is already installed; copying it again would only
    # churn the working tree and the game's own cache.
    if target.is_file() and digest(target) == checksum:
        say(f"{target} is already byte-identical; nothing copied.")
        size = target.stat().st_size / 1e6
    else:
        size = copy_asset(source, target, max_bytes=SHIP_MAX_BYTES)
        say(f"Installed {target} ({size:.2f} MB)")
    receipt = write_receipt(target.parent, target.name, {
        "runtime_id": runtime_id,
        "design_id": design.get("id"),
        "project_id": design.get("project_id"),
        "sha256": checksum,
        "bytes": source.stat().st_size,
        "manifest_revision": (manifest or {}).get("revision"),
        "manifest_glb_sha256": (manifest or {}).get("glb_sha256"),
        "validated": manifest is not None,
    })
    say(f"Recorded asset identity in {receipt}")
    say("To enable the visual, register this entry in SHIP_MODEL_ASSETS "
        "(assets/js/game/ship_model_assets.mjs):")
    say(f'    "{runtime_id}": "/images/game/ship/{runtime_id}.glb",')
    if runtime_id not in ("spacenova", "dart", "scow"):
        say("Note: the game currently supports spacenova, dart and scow only.")
    say("To stage the asset when ready:\n" + git_add_hint(checkout, target))
    say("No source files were edited and no Git commands were run.")
    return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="ai3d install-ship",
        description="Copy a saved Studio design's validated preview GLB to the game checkout.",
    )
    parser.add_argument("design", type=Path, help="Saved spacecraft design .json (preview beside it)")
    parser.add_argument("--sunracer", type=Path, default=Path("~/SunRacer"),
                        help="SpaceNova/SunRacer checkout (default: ~/SunRacer)")
    args = parser.parse_args(argv)
    try:
        install_ship(args.design, args.sunracer)
    except (OSError, RuntimeError, ValueError, TypeError) as error:
        print(f"ERROR: {error}")
        return 1
    return 0
