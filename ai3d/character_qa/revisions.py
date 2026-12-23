"""Publish a repaired character as a new numbered sibling revision.

Nothing is ever written over: the original run, a user-supplied GLB, the
source images and any earlier successful repair all stay exactly as they are.
Work is staged in a private directory next to the destination and published
with an atomic rename, so a crash mid-repair cannot leave a half-written
character that Studio would then open.

The directory naming follows the existing ``ai3d.repair_character`` convention
(``<name>_repaired``, ``<name>_repaired_2``, ...) so Studio's existing project
discovery finds a revision with no changes to it.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from ai3d.character_qa import REPORT_VERSION, VERSION
from ai3d.character_qa.glb import digest

PROVENANCE = ".studio-repair.json"
REPORT_FILE = "character-qa-report.json"
REVISION_LIMIT = 999


class RevisionError(RuntimeError):
    """A revision could not be published safely."""


def _resolved_inside(path, root):
    """True when ``path`` really lives under ``root`` after resolving links."""
    try:
        target = Path(path).resolve(strict=False)
        base = Path(root).resolve(strict=True)
    except OSError:
        return False
    return target == base or base in target.parents


def next_revision(home):
    """First unused ``<name>_repaired[_n]`` sibling directory."""
    home = Path(home)
    for i in range(1, REVISION_LIMIT + 1):
        suffix = "_repaired" + (f"_{i}" if i > 1 else "")
        candidate = home.with_name(home.name + suffix)
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
    raise RevisionError(
        f"No unused repair revision name is available beside {home.name}.")


def list_revisions(home):
    """Every published repair revision of one character, oldest first."""
    home = Path(home)
    parent = home.parent
    out = []
    if not parent.is_dir():
        return out
    for child in sorted(parent.iterdir()):
        if not child.is_dir() or child.is_symlink():
            continue
        if not child.name.startswith(home.name + "_repaired"):
            continue
        record = {"name": child.name, "path": str(child),
                  "modified": int(child.stat().st_mtime)}
        provenance = child / PROVENANCE
        if provenance.is_file():
            try:
                record["provenance"] = json.loads(
                    provenance.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                record["provenance_error"] = str(exc)
        out.append(record)
    out.sort(key=lambda r: r["name"])
    return out


class Staging:
    """A private directory that becomes a revision only once it validates."""

    def __init__(self, home):
        self.home = Path(home)
        self.parent = self.home.parent
        self.path = None
        self._tmp = None

    def __enter__(self):
        self.parent.mkdir(parents=True, exist_ok=True)
        self._tmp = tempfile.mkdtemp(prefix=".qa-stage-", dir=self.parent)
        self.path = Path(self._tmp)
        return self

    def __exit__(self, *exc):
        if self._tmp and Path(self._tmp).exists():
            shutil.rmtree(self._tmp, ignore_errors=True)
        return False

    def publish(self, destination, provenance):
        """Atomically move the staged directory into place."""
        destination = Path(destination)
        if destination.exists() or destination.is_symlink():
            raise RevisionError(f"{destination.name} already exists.")
        if not _resolved_inside(self.path, self.parent):
            raise RevisionError("Staging directory escaped the output folder.")
        payload = dict(provenance)
        payload.update({"repair_version": 1, "report_version": REPORT_VERSION,
                        "tool_version": VERSION, "published": int(time.time())})
        tmp_name = self.path / PROVENANCE
        tmp_name.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        # Flush the staged files before the rename makes them visible.
        for child in sorted(self.path.rglob("*")):
            if child.is_file():
                with child.open("rb") as handle:
                    os.fsync(handle.fileno())
        try:
            os.rename(self.path, destination)
        except OSError as exc:
            raise RevisionError(
                f"Could not publish {destination.name}: {exc}. "
                f"The original character is untouched.") from exc
        self._tmp = None
        self.path = destination
        return destination


def carry_forward(source_dir, staging, names):
    """Copy the unchanged companion assets a revision needs to open."""
    copied = []
    source_dir = Path(source_dir)
    for name in names:
        src = source_dir / name
        if not src.is_file() or src.is_symlink():
            continue
        shutil.copy2(src, Path(staging) / name)
        copied.append(name)
    return copied


def provenance_for(source_path, outputs, before, after, actions, config):
    """The record that proves a revision is a repair, not a fresh generation."""
    return {
        "kind": "repair",
        "source": {"path": str(source_path), "sha256": digest(source_path)},
        "outputs": {name: {"path": str(path), "sha256": digest(path)}
                    for name, path in outputs.items()},
        "before": before,
        "after": after,
        "actions": actions,
        "config": config,
        "generation_completed": False,
        "note": ("This directory is a repair revision. It did not complete a "
                 "fresh generation job and carries no Studio stage checkpoints."),
    }
