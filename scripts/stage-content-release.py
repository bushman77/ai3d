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
import os
import shutil
import subprocess
import tempfile

SCHEMA = "spacenova.content.v1"
CAPS = {"world": 256 * 1024 * 1024, "equipment": 16 * 1024 * 1024}
SUFFIX = {"world": ".eqg", "equipment": ".glb"}
TOTAL_CAP = 2 * 1024 * 1024 * 1024


def _sha256_stream(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()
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
                if _sha256_stream(f) != hash_value.hexdigest():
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


def release_tag(tag):
    if not TAG.fullmatch(tag) or tag.endswith("."):
        raise ValueError("Use a simple release tag, e.g. content-v0.1.0")


def file_hash(path, cap):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= cap:
        raise ValueError(f"Invalid package file: {path.name}")
    with path.open("rb") as f:
        digest = _sha256_stream(f)
    if path.stat().st_size != info.st_size:
        raise ValueError(f"Package file changed: {path.name}")
    return info.st_size, digest


def inspect_directory(directory):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Choose a completed release directory")
    manifest_path = directory / "manifest.json"
    size, digest = file_hash(manifest_path, 65536)
    raw = manifest_path.read_bytes()
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Manifest changed while reading")
    manifest = json.loads(raw)
    if not isinstance(manifest, dict) or set(manifest) != {"schema", "assets"} or manifest["schema"] != SCHEMA:
        raise ValueError("Unsupported manifest")
    entries = manifest["assets"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= 128:
        raise ValueError("Invalid asset count")
    names = {"manifest.json"}
    total = worlds = 0
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"kind", "sha256", "bytes"}:
            raise ValueError("Invalid asset descriptor")
        kind, sha, count = entry["kind"], entry["sha256"], entry["bytes"]
        if not isinstance(kind, str) or kind not in CAPS or not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{64}", sha):
            raise ValueError("Invalid content identity")
        if type(count) is not int or not 0 < count <= CAPS[kind]:
            raise ValueError("Invalid asset size")
        name = f"{kind}-{sha}{SUFFIX[kind]}"
        if name in names:
            raise ValueError("Duplicate asset")
        names.add(name)
        if file_hash(directory / name, CAPS[kind]) != (count, sha):
            raise ValueError(f"Package checksum mismatch: {name}")
        total += count
        worlds += kind == "world"
    if worlds != 1 or total > TOTAL_CAP or {p.name for p in directory.iterdir()} != names:
        raise ValueError("Incomplete package, unexpected files, or invalid world count")
    return {"directory": str(directory), "manifest": manifest, "manifest_sha256": digest}


def inspect_release(project, tag):
    release_tag(tag)
    return inspect_directory(read_project(Path(project)) / tag)


def gh_run(gh, args, cwd):
    env = dict(os.environ, GH_HOST="github.com", GH_PROMPT_DISABLED="1",
               GH_NO_UPDATE_NOTIFIER="1", GH_NO_EXTENSION_UPDATE_NOTIFIER="1",
               GH_FORCE_TTY="", NO_COLOR="1")
    result = subprocess.run([gh, *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", timeout=600)
    if result.returncode:
        raise ValueError(f"GitHub CLI {args[0]} failed: {result.stderr.strip()[:1200]}")
    return result.stdout


def publish_release(project, tag, expected_digest, runner=gh_run, executable=None, expected_repository=None):
    """Upload a new draft, verify a downloaded copy, then publish explicitly."""
    project = Path(project)
    local = inspect_release(project, tag)
    if local["manifest_sha256"] != expected_digest:
        raise ValueError("Package changed since review. Reopen and review it again.")
    settings = json.loads(project.read_text(encoding="utf-8"))["publishing"]
    if settings["provider"] != "github_releases":
        raise ValueError("Select GitHub Releases in project Publishing settings first")
    url = settings["repository"]
    if expected_repository is not None and url != expected_repository:
        raise ValueError("Publishing destination changed since confirmation. Review it again.")
    if not isinstance(url, str) or not REPOSITORY.fullmatch(url) or url.endswith(".git"):
        raise ValueError("Invalid GitHub repository URL")
    destination = url.removeprefix("https://")
    gh = executable or shutil.which("gh")
    if not gh:
        raise ValueError("GitHub CLI (gh) not found. Install it and run gh auth login --hostname github.com.")
    # Stage a private upload snapshot so later edits to the reviewed directory
    # cannot change what is uploaded. Verify the snapshot before any network write.
    with tempfile.TemporaryDirectory(prefix="ai3d-release-") as tmp:
        work = Path(tmp)
        upload = work / "upload"
        upload.mkdir()
        names = ["manifest.json"] + [
            f'{a["kind"]}-{a["sha256"]}{SUFFIX[a["kind"]]}' for a in local["manifest"]["assets"]
        ]
        for name in names:
            shutil.copyfile(Path(local["directory"]) / name, upload / name)
        snap = inspect_directory(upload)
        if snap["manifest_sha256"] != expected_digest:
            raise ValueError("Upload snapshot differs from reviewed package")
        def call(*args, cwd=work):
            return runner(gh, list(args), cwd)
        metadata = json.loads(call("repo", "view", destination, "--json", "nameWithOwner,visibility"))
        if metadata.get("visibility") != "PUBLIC" or ("github.com/" + metadata.get("nameWithOwner", "")).lower() != destination.lower():
            raise ValueError("Publishing requires the configured public GitHub repository")
        repo_args = ["--repo", destination]
        # Refuse existing releases (including drafts). Never clobber or delete.
        existing = json.loads(call("release", "list", *repo_args, "--limit", "1000", "--json", "tagName"))
        if any(r.get("tagName") == tag for r in existing):
            raise ValueError("Release tag already exists; inspect it on GitHub. No overwrite is allowed.")
        # gh release create rejects an already-existing release even if not in the listing.
        try:
            call("release", "create", tag, *repo_args, "--draft", "--title", tag,
                 "--notes", "AI3D verified SpaceNova content package.", *names, cwd=upload)
            def view():
                return json.loads(call("release", "view", tag, *repo_args, "--json", "isDraft,tagName,assets,url"))
            def check_remote(info, draft):
                if info.get("isDraft") is not draft or info.get("tagName") != tag:
                    raise ValueError("Unexpected remote release state")
                assets = info.get("assets", [])
                expected = {name: (upload / name).stat().st_size for name in names}
                actual = {a.get("name"): a.get("size") for a in assets}
                if len(assets) != len(expected) or actual != expected:
                    raise ValueError("Remote release assets do not match package")
            check_remote(view(), True)
            downloaded = work / "download"
            downloaded.mkdir()
            # Fetch only the expected safe filenames, not arbitrary remote paths.
            patterns = [part for name in names for part in ("--pattern", name)]
            call("release", "download", tag, *repo_args, "--dir", str(downloaded), *patterns)
            if inspect_directory(downloaded)["manifest_sha256"] != expected_digest:
                raise ValueError("Downloaded release differs from reviewed manifest")
            check_remote(view(), True)
            call("release", "edit", tag, *repo_args, "--draft=false", "--latest=false")
            final = view()
            check_remote(final, False)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise ValueError(f"Release operation not confirmed. Inspect {url}/releases before retrying; a draft or published release may exist. {exc}") from exc
    return {"tag": tag, "url": f"{url}/releases/tag/{tag}", "manifest_sha256": expected_digest}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path, help="AI3D project.json")
    parser.add_argument("--tag", required=True, help="New release tag / staging folder")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--inspect", action="store_true", help="Reopen a staged release and verify all bytes")
    mode.add_argument("--publish", action="store_true", help="Upload, verify and publish the reviewed release")
    parser.add_argument("--expected-digest", help="Reviewed manifest SHA-256")
    parser.add_argument("--expected-repository", help="Confirmed public repository URL")
    parser.add_argument("--world", type=Path, help="Commissioned EQG candidate")
    parser.add_argument("--equipment", action="append", type=Path, default=[], help="Explicit GLB (repeatable)")
    parser.add_argument("--json", action="store_true", help="Return structured package result")
    parser.add_argument("--confirm-rights", action="store_true", help="Confirm selected assets may be packaged for distribution")
    args = parser.parse_args()
    if not args.inspect and not args.confirm_rights:
        parser.error("Review redistribution rights first; --confirm-rights is required")
    if not args.inspect and not args.publish and args.world is None:
        parser.error("--world is required when preparing a release")
    try:
        if args.inspect:
            print(json.dumps(inspect_release(args.project, args.tag)))
            return 0
        if args.publish:
            if not args.expected_digest or not re.fullmatch("[0-9a-f]{64}", args.expected_digest):
                raise ValueError("Review a verified manifest before publishing")
            if not args.expected_repository:
                raise ValueError("Confirm the intended repository before publishing")
            print(json.dumps(publish_release(args.project, args.tag, args.expected_digest, expected_repository=args.expected_repository)))
            return 0
        dest = stage_release(args.project, args.tag, args.world, args.equipment)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        print(f"Staging failed: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(inspect_directory(dest)))
    else:
        print(f"Staged release: {dest}")
        print("Manifest: " + str(dest / "manifest.json"))
        print("No remote upload performed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
