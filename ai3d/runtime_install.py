"""Local game asset installation helpers; no Git or publishing side effects."""
from pathlib import Path
import os
import re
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
