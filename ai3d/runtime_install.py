"""Local game asset installation helpers; no Git or publishing side effects."""
from pathlib import Path
import os
import re
import hashlib
import json
import shlex
import shutil
import tempfile


def resolve_game_dir(checkout: Path) -> Path:
    """Locate static game assets on current or legacy SunRacer checkouts."""
    checkout = checkout.expanduser()
    for app in ("spacenova_web", "sunracer_web"):
        directory = checkout / "apps" / app / "priv/static/images/game"
        if directory.is_dir():
            return directory
    raise RuntimeError(f"SunRacer game asset folder not found under {checkout}")


def copy_asset(source: Path, target: Path, *, max_bytes: int | None = None) -> float:
    """Copy atomically, optionally rejecting oversize assets before installation."""
    if not re.fullmatch(r"[a-z0-9_]+\.glb", target.name):
        raise RuntimeError(f"Invalid GLB filename: {target.name}")
    if not source.is_file():
        raise RuntimeError(f"GLB not found: {source}")
    size = source.stat().st_size
    if max_bytes is not None and size > max_bytes:
        raise RuntimeError(f"GLB is {size:,} bytes; exceeds {max_bytes:,}-byte install limit. "
                           "Reduce texture or component complexity and export again.")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".asset-", suffix=".tmp", dir=target.parent)
    os.close(fd)
    temporary = Path(name)
    try:
        shutil.copy2(source, temporary)
        size = temporary.stat().st_size
        if max_bytes is not None and size > max_bytes:
            raise RuntimeError(f"GLB exceeds {max_bytes:,}-byte install limit")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return size / 1e6


def git_add_hint(checkout: Path, target: Path) -> str:
    return (f"    cd {shlex.quote(str(checkout.expanduser()))}\n"
            f"    git add {shlex.quote(target.relative_to(checkout.expanduser()).as_posix())}")


# OPT-006C: identity for an installed asset, so the game checkout can verify
# what it holds and a byte-identical reinstall can be skipped.
RECEIPT = ".ai3d-install.json"
RECEIPT_SCHEMA = "ai3d.install_receipt.v1"


def digest(path: Path) -> str:
    """SHA-256 of a file, read in chunks so large assets do not load whole."""
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def read_receipt(directory: Path) -> dict:
    path = directory / RECEIPT
    if not path.is_file():
        return {"schema": RECEIPT_SCHEMA, "assets": {}}
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema": RECEIPT_SCHEMA, "assets": {}}
    if not isinstance(record, dict) or record.get("schema") != RECEIPT_SCHEMA:
        return {"schema": RECEIPT_SCHEMA, "assets": {}}
    assets = record.get("assets")
    return {"schema": RECEIPT_SCHEMA, "assets": assets if isinstance(assets, dict) else {}}


def write_receipt(directory: Path, name: str, entry: dict) -> Path:
    """Record one asset's identity atomically, leaving other entries intact."""
    record = read_receipt(directory)
    record["assets"][name] = entry
    path = directory / RECEIPT
    directory.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".receipt-", suffix=".tmp", dir=directory)
    os.close(fd)
    temp_path = Path(temporary)
    try:
        temp_path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)
    return path
