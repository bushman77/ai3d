"""Pure command builder for guarded Qwen image reference generation.

This module does not load image models or import CUDA dependencies.
Defaults use the AI3D-local dependency path; this may be a real directory or a symlink.
"""

from pathlib import Path
import os

DEFAULT_SD_CLI = Path(__file__).resolve().parents[2] / "stable-diffusion.cpp/build/bin/sd-cli"
DEFAULT_MODEL_DIR = Path.home() / "models/Qwen-Image-2512"


def scope_prefix(ram_limit, swap_limit):
    if os.environ.get("AI3D_STUDIO_MANAGED_SCOPE") == "1":
        return []
    return ["systemd-run", "--user", "--scope", "-p", f"MemoryMax={ram_limit}",
            "-p", f"MemorySwapMax={swap_limit}"]


def build_qwen_command(
    sd_cli: Path, model_dir: Path, prompt: str, output: Path,
    *, width: int = 384, height: int = 576, steps: int = 12,
    ram_limit: str = "10G", swap_limit: str = "1G",
) -> list[str]:
    """Return the existing CUDA/systemd-limited sd-cli argument vector."""
    if min(width, height, steps) <= 0:
        raise ValueError("width, height and steps must be positive")
    sd_cli, model_dir = Path(sd_cli), Path(model_dir)
    return [
        *scope_prefix(ram_limit, swap_limit), str(sd_cli),
        "--diffusion-model", str(model_dir / "qwen-image-2512-Q3_K_M.gguf"),
        "--llm", str(model_dir / "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf"),
        "--vae", str(model_dir / "qwen_image_vae.safetensors"),
        "--backend", "cuda0", "--params-backend", "disk", "--max-vram", "-1",
        "--diffusion-fa", "--cfg-scale", "2.5", "--sampling-method", "euler",
        "--flow-shift", "3", "--steps", str(steps), "-t", "4",
        "-W", str(width), "-H", str(height),
        "--seed", "42", "-p", prompt, "-o", str(output),
    ]


def split_prompt(text: str) -> tuple[str, str]:
    """Split a prompt file into (prompt, negative prompt).

    Everything after a line starting with "Negative prompt" (markdown bold
    allowed, e.g. "**Negative prompt:**") is the negative prompt. Sending the
    negative list as part of the main prompt would make the model draw what
    it names ("no backpack" -> backpack).
    """
    lines = text.splitlines()
    for i, line in enumerate(lines):
        bare = line.strip().strip("*#_ ").lower()
        if bare.startswith("negative prompt"):
            after = line.split(":", 1)[1].strip().strip("*").strip() if ":" in line else ""
            negative = "\n".join([after, *lines[i + 1:]]).strip()
            return "\n".join(lines[:i]).strip(), negative
    return text.strip(), ""


# --------------------------------------------------------------------------
# Multi-view: side/back views of the SAME character from the front image.
# Match Blender turnaround convention: front camera at -Y, left at +X,
# right at -X. Left profile faces screen-left; right faces screen-right.
# Prompts express intent, not proof that a generated image obeys it.

VIEW_PROMPTS = {
    "left": (
        "A strict 90-degree orthographic profile of this exact same character, viewed "
        "from the character's anatomical LEFT side. The nose, chest, knees and toes "
        "point toward the LEFT EDGE of the image; the back and heels point toward the "
        "right edge. Show the left ear, left shoulder and outer left leg. The entire "
        "body faces screen-left, not just the head. No front or three-quarter view; "
        "do not mirror clothing details. Preserve the identical face, hairstyle, "
        "outfit, colours, body proportions and arm pose."
    ),
    "back": (
        "Strict orthographic rear view of this exact same character, seen from directly behind. "
        "The entire head, neck, torso, hips, knees and feet all face directly away from the camera. "
        "The head stays aligned with the spine and the body, never looking back over a shoulder. "
        "Show only the back of the head and hair, the nape of the neck, shoulder blades, "
        "back of the outfit, backs of the knees and heels. No face, eyes, nose, mouth, chest "
        "or toes are visible; both feet point away from the camera. Preserve the identical "
        "hairstyle, outfit, colours, proportions and arm pose as viewed from behind."
    ),
    "right": (
        "A strict 90-degree orthographic profile of this exact same character, viewed "
        "from the character's anatomical RIGHT side. The nose, chest, knees and toes "
        "point toward the RIGHT EDGE of the image; the back and heels point toward the "
        "left edge. Show the right ear, right shoulder and outer right leg. The entire "
        "body faces screen-right, not just the head. No front or three-quarter view; "
        "do not mirror clothing details. Preserve the identical face, hairstyle, "
        "outfit, colours, body proportions and arm pose."
    ),
}
VIEW_SUFFIX = (
    " Full body from the top of the head to the soles of the feet, centred, orthographic "
    "studio photograph of one figure on a plain light-gray background. Keep clear margins "
    "above the scalp and below both soles. Keep the same head-to-body ratio, shoulder "
    "width, elbow, wrist and knee heights, hand size, finger pose and clothing seams. "
    "Soft even lighting. A single view only, no panel layout, captions or extra figures."
)


UPSCALE_PROMPT = (
    "Recreate this exact image at a higher resolution with crisp, sharp detail. Keep the "
    "identical character, pose, framing, proportions, colours, lighting and background. "
    "Refine only visible details, including hand contours, fingers, hair and clothing seams. "
    "Keep both wrists, the crown and the soles in frame. Preserve the exact viewing angle and screen-facing direction of "
    "the source. Never rotate or horizontally flip the character. Do not add, remove or move anything."
)


HD_ORIENTATION = {
    "front": "Keep the head and torso facing directly toward the camera. Preserve eye alignment, mouth shape and facial identity.",
    "left": "Keep the whole body and head facing screen-left; the nose and toes point toward the left edge.",
    "back": "Keep the whole head and body facing away; show the nape, rear garment seams, hands in the original pose and both heels. No face or eyes.",
    "right": "Keep the whole body and head facing screen-right; the nose and toes point toward the right edge.",
}

def upscale_view_prompt(angle: str) -> str:
    return UPSCALE_PROMPT + " " + HD_ORIENTATION[angle]

def view_prompt(angle: str) -> str:
    if angle not in VIEW_PROMPTS:
        raise ValueError(f"Unknown view angle {angle!r}; choose from {sorted(VIEW_PROMPTS)}")
    return VIEW_PROMPTS[angle] + VIEW_SUFFIX


def build_qwen_edit_command(
    sd_cli: Path, *, diffusion_model: Path, llm: Path, llm_vision: Path, vae: Path,
    reference: Path, prompt: str, output: Path, size: int = 512, steps: int = 20,
    cfg_scale: float = 2.5, seed: int = 42, ram_limit: str = "10G", swap_limit: str = "1G",
    vae_tiling: bool = True, width: int | None = None, height: int | None = None,
) -> list[str]:
    """Qwen-Image-Edit (2509/2511) with the front image as reference (sd-cli -r).

    width/height default to size x size; pass the reference's aspect (see
    ai3d.image.size.edit_dims) or Qwen crops the figure to fit.

    vae_tiling: encode/decode images in tiles. Without it the VAE needs ~7.8 GB
    in one block at 1024 px, more than a 6 GB card has.
    """
    if min(size, steps) <= 0:
        raise ValueError("size and steps must be positive")
    return [
        *scope_prefix(ram_limit, swap_limit), str(sd_cli),
        "--diffusion-model", str(diffusion_model),
        "--llm", str(llm), "--llm_vision", str(llm_vision), "--vae", str(vae),
        "-r", str(reference),
        "--backend", "cuda0", "--params-backend", "disk", "--max-vram", "-1",
        "--diffusion-fa", *(["--vae-tiling"] if vae_tiling else []),
        "--cfg-scale", str(cfg_scale), "--sampling-method", "euler",
        "--flow-shift", "3", "--steps", str(steps), "-t", "4",
        "-W", str(width or size), "-H", str(height or size), "--seed", str(seed),
        "-p", prompt, "-o", str(output),
    ]
