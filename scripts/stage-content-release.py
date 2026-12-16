#!/usr/bin/env python3
"""Stage an explicit SpaceNova v1 content package; never upload assets."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import struct
import sys

SCHEMA = "spacenova.content.v1"
CAPS = {"world": 256 * 1024 * 1024, "equipment": 16 * 1024 * 1024}
SUFFIX = {"world": ".eqg", "equipment": ".glb"}
TOTAL_CAP = 2 * 1024 * 1024 * 1024
TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
REPOSITORY = re.compile(r"https://github\.com/[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+")


def read_project(path):
    with path.open("rb") as f:
        raw = f.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("Project metadata too large")
    doc = json.loads(raw)
    if doc.get("schema") != "ai3d.project.v1":
        raise ValueError("Unsupported AI3D project manifest")
    settings = doc.get("publishing")
    if not isinstance(settings, dict):
        raise ValueError("Configure Publishing in the AI3D project first")
    provider = settings.get("provider")
    if provider not in ("local_directory", "github_releases"):
        raise ValueError("Unsupported project publishing provider")
    repository = settings.get("repository")
    if provider == "github_releases":
        if not isinstance(repository, str) or not REPOSITORY.fullmatch(repository):
            raise ValueError("Expected a plain GitHub repository URL")
        if repository.rsplit("/", 1)[-1].startswith("."):
            raise ValueError("Invalid repository name")
    elif repository is not None:
        raise ValueError("Local publishing must not have a repository")
    directory = settings.get("staging_directory")
    if not isinstance(directory, str) or not directory:
        raise ValueError("Missing staging directory")
    staging = Path(directory)
    if not staging.is_absolute() or ".." in staging.parts:
        raise ValueError("Choose an absolute staging directory without traversal")
    return staging


def source_size(kind, source):
    if source.suffix.lower() != SUFFIX[kind]:
        raise ValueError(f"Expected a {SUFFIX[kind]} file: {source}")
    info = source.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= CAPS[kind]:
        raise ValueError(f"Not a regular bounded {kind} file: {source}")
    return info.st_size


def stage_release(project, tag, world, equipment=()):
    """Create a new local package. A manifest is written only after all copies verify."""
    if not TAG.fullmatch(tag) or tag.endswith("."):
        raise ValueError("Use a simple release tag, e.g. content-v0.1.0")
    staging = read_project(Path(project))
    candidates = [("world", Path(world)), *[("equipment", Path(p)) for p in equipment]]
    if len(candidates) > 128:
        raise ValueError("Manifest allows at most 128 assets")
    sizes = [source_size(kind, source) for kind, source in candidates]
    if sum(sizes) > TOTAL_CAP:
        raise ValueError("Total content exceeds the v1 client limit")
    staging.mkdir(parents=True, exist_ok=True)
    dest = staging / tag
    # Never overwrite a prior release, including incomplete attempts.
    dest.mkdir(exist_ok=False)
    entries = []
    created = []
    seen = set()
    try:
        for (kind, source), expected_size in zip(candidates, sizes):
            scratch = dest / ".asset-copy"
            hash_value = hashlib.sha256()
            count = 0
            with scratch.open("xb") as out:
                created.append(scratch)
                with source.open("rb") as original:
                    while chunk := original.read(1024 * 1024):
                        count += len(chunk)
                        if count > expected_size:
                            raise ValueError(f"Source grew during staging: {source}")
                        out.write(chunk)
                        hash_value.update(chunk)
            if count != expected_size:
                raise ValueError(f"Source size changed during staging: {source}")
            with scratch.open("rb") as f:
                header = f.read(12)
                if kind == "equipment" and (
                    len(header) != 12 or header[:4] != b"glTF"
                    or struct.unpack("<II", header[4:])[0] != 2
                    or struct.unpack("<II", header[4:])[1] != count
                ):
                    raise ValueError(f"Invalid GLB v2 header: {source}")
                f.seek(0)
                if hashlib.file_digest(f, "sha256").hexdigest() != hash_value.hexdigest():
                    raise ValueError(f"Staged copy failed verification: {source}")
            sha = hash_value.hexdigest()
            if (kind, sha) in seen:
                raise ValueError(f"Duplicate content descriptor: {source}")
            seen.add((kind, sha))
            name = dest / f"{kind}-{sha}{SUFFIX[kind]}"
            scratch.rename(name)
            created[-1] = name
            entries.append({"kind": kind, "sha256": sha, "bytes": count})
        manifest = dest / "manifest.json"
        pending = dest / ".manifest-pending"
        with pending.open("x", encoding="utf-8") as f:
            created.append(pending)
            json.dump({"schema": SCHEMA, "assets": entries}, f, indent=2)
            f.write("\n")
        pending.rename(manifest)
        return dest
    except Exception:
        # Remove only files created by this invocation, never arbitrary contents.
        for path in reversed(created):
            path.unlink(missing_ok=True)
        dest.rmdir()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path, help="AI3D project.json")
    parser.add_argument("--tag", required=True, help="New release tag / staging folder")
    parser.add_argument("--world", required=True, type=Path, help="Commissioned EQG candidate")
    parser.add_argument("--equipment", action="append", type=Path, default=[], help="Explicit GLB (repeatable)")
    parser.add_argument("--json", action="store_true", help="Return structured package result")
    parser.add_argument("--confirm-rights", action="store_true", help="Confirm selected assets may be packaged for distribution")
    args = parser.parse_args()
    if not args.confirm_rights:
        parser.error("Review redistribution rights before preparing a release; --confirm-rights is required")
    try:
        dest = stage_release(args.project, args.tag, args.world, args.equipment)
    except (OSError, ValueError, TypeError) as exc:
        print(f"Staging failed: {exc}", file=sys.stderr)
        return 1
    if args.json:
        manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
        print(json.dumps({"directory": str(dest), "manifest": manifest}))
    else:
        print(f"Staged release: {dest}")
        print("Manifest: " + str(dest / "manifest.json"))
        print("No remote upload performed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
