#!/usr/bin/env python3
"""AI3D Studio installer build menu. Packages committed Studio source only."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REPO = "bushman77/ai3d"
BRANCH = "studio_integration"
WORKFLOW = "AI3D Studio installers"
OUT = ROOT / "dist/studio"
FILES = {
    "linux": {"ai3d-studio-linux-x64.deb", "ai3d-studio-linux-x64.AppImage"},
    "windows": {"ai3d-studio-windows-x64.exe"},
}

def require(name):
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"Install {name} first.")
    return path

def run(*args, cwd=ROOT, capture=False, env=None):
    argv = [str(a) for a in args]
    # npm is a trusted installed .cmd wrapper on Windows; do not pass
    # user-entered shell arguments to it.
    p = subprocess.run(argv, cwd=cwd, check=True, env=env,
                       stdout=subprocess.PIPE if capture else None,
                       text=True, encoding="utf-8", errors="replace")
    return p.stdout.strip() if capture else None

def git(*args):
    return run("git", *args, capture=True)

def current_commit():
    sha = git("rev-parse", "HEAD")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise RuntimeError("Cannot determine source commit.")
    return sha

def clean_commit():
    if git("status", "--porcelain", "--untracked-files=no"):
        raise RuntimeError("Commit or stash tracked changes before building.")
    return current_commit()

def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(1024*1024), b""):
            h.update(part)
    return h.hexdigest()

def write_manifest(folder, sha, target, version, locked):
    names = FILES[target]
    if any(not (folder/n).is_file() or (folder/n).stat().st_size == 0 for n in names):
        raise RuntimeError("Installer outputs incomplete.")
    manifest = {"schema":"ai3d.studio-installers.v1","commit":sha,
                "platform":target,"architecture":"x86_64","version":version,
                "tracked_lockfiles":locked,
                "files":{n:{"bytes":(folder/n).stat().st_size,"sha256":sha256(folder/n)}
                         for n in sorted(names)}}
    (folder/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")

def verify(folder, sha, target):
    m = json.loads((folder/"manifest.json").read_text(encoding="utf-8"))
    if (m.get("schema")!="ai3d.studio-installers.v1" or m.get("commit")!=sha
        or m.get("platform")!=target or m.get("architecture")!="x86_64"
        or set(m.get("files",{}))!=FILES[target]):
        raise RuntimeError("Artifact manifest does not match requested source/platform.")
    for name, entry in m["files"].items():
        p = folder/name
        if not p.is_file() or p.is_symlink() or p.stat().st_size<=0 or p.stat().st_size!=entry["bytes"] or sha256(p)!=entry["sha256"]:
            raise RuntimeError(f"Artifact checksum/size mismatch: {name}")
    return m

def native_target():
    name=platform.system().lower()
    if name not in FILES or platform.machine().lower() not in ("amd64","x86_64"):
        raise RuntimeError("Currently supports native Linux x64 and Windows x64 only.")
    return name

def npm_command():
    return require("npm.cmd" if os.name=="nt" else "npm")

def one_file(directory, suffix):
    files=[p for p in directory.glob("*"+suffix) if p.is_file() and p.stat().st_size>0]
    if len(files)!=1:
        raise RuntimeError(f"Expected exactly one {suffix} installer in {directory}; found {len(files)}.")
    return files[0]

def build_local(expected=None):
    target=native_target()
    if expected and target!=expected:
        raise RuntimeError(f"Native {expected} build requires that OS; use CI for cross-platform builds.")
    sha=clean_commit()
    require("cargo");require("rustc");npm=npm_command()
    destination=OUT/sha/f"local-{target}"
    if destination.exists():
        verify(destination,sha,target)
        print(f"Verified existing installer output: {destination}")
        return destination
    OUT.mkdir(parents=True,exist_ok=True)
    # Build only committed Studio sources, not models, caches, assets, or
    # untracked configuration in the developer's working checkout.
    with tempfile.TemporaryDirectory(prefix="ai3d-studio-") as tmp:
        work=Path(tmp)
        archive=work/"source.zip"
        run("git","archive","--format=zip",f"--output={archive}",sha,"apps/studio")
        with zipfile.ZipFile(archive) as z:
            z.extractall(work)
        studio=work/"apps/studio"
        cargo=studio/"src-tauri"
        config=json.loads((cargo/"tauri.conf.json").read_text(encoding="utf-8"))
        version=config["version"]
        locked={"npm":(studio/"package-lock.json").is_file(),"cargo":(cargo/"Cargo.lock").is_file()}
        if not all(locked.values()):
            print("WARNING: source lacks one or both tracked lockfiles. Build is not fully reproducible.")
        env=os.environ.copy()
        env["CARGO_TARGET_DIR"]=str(work/"target")
        env.pop("CARGO_BUILD_TARGET",None)
        run(npm,"ci" if locked["npm"] else "install",cwd=studio,env=env)
        run(npm,"run","build",cwd=studio,env=env)
        test_args=["cargo","test","--manifest-path",str(cargo/"Cargo.toml")]
        if locked["cargo"]:test_args.append("--locked")
        run(*test_args,cwd=studio,env=env)
        bundles="deb,appimage" if target=="linux" else "nsis"
        run(npm,"run","tauri","--","build","--bundles",bundles,cwd=studio,env=env)
        bundle=work/"target/release/bundle"
        specs=[("deb",".deb","ai3d-studio-linux-x64.deb"),("appimage",".AppImage","ai3d-studio-linux-x64.AppImage")] if target=="linux" else [("nsis",".exe","ai3d-studio-windows-x64.exe")]
        destination.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".staging-",dir=destination.parent) as stage:
            staged=Path(stage)/"installers";staged.mkdir()
            for sub,suffix,name in specs:
                shutil.copy2(one_file(bundle/sub,suffix),staged/name)
            write_manifest(staged,sha,target,version,locked)
            verify(staged,sha,target)
            staged.rename(destination)
    print(f"Installers and SHA-256 manifest: {destination}")
    return destination

def gh_ready():
    require("gh")
    run("gh","auth","status")

def request_windows():
    sha=clean_commit()
    if git("branch","--show-current")!=BRANCH:
        raise RuntimeError(f"Switch to {BRANCH} first.")
    gh_ready()
    run("git","fetch","origin",BRANCH)
    if git("rev-parse",f"origin/{BRANCH}")!=sha:
        raise RuntimeError("Synchronize your branch with origin before requesting CI.")
    print(f"Request native Windows x64 installer for {sha}.")
    # workflow_dispatch requires the workflow on the default branch. Keep
    # main untouched: a unique, explicit build-request ref triggers push CI.
    answer=input("Create a remote build-request branch? Type BUILD: ").strip()
    if answer!="BUILD":
        print("Cancelled.");return
    ref=f"studio-build/windows/{sha[:12]}-{uuid.uuid4().hex[:8]}"
    run("git","push","origin",f"{sha}:refs/heads/{ref}")
    print(f"Windows build requested via {ref}.")
    print(f"https://github.com/{REPO}/actions")
    print("Use Build status, then Download Windows installer.")

def runs():
    gh_ready()
    fields="databaseId,headSha,headBranch,workflowName,status,conclusion,createdAt"
    data=json.loads(run("gh","run","list","--repo",REPO,"--limit","100","--json",fields,capture=True))
    return [r for r in data if r.get("workflowName")==WORKFLOW
            and r.get("headBranch","").startswith("studio-build/windows/")]

def status():
    sha=current_commit()
    found=runs()
    if not found:
        print("No recent Studio Windows build requests found.");return
    for r in found[:15]:
        mark="current commit" if r["headSha"]==sha else "other commit"
        print(f'{r["databaseId"]}  {r["headSha"][:12]}  {r["status"]} {r.get("conclusion") or ""}  {mark}')

def download_windows():
    sha=current_commit()
    ready=next((r for r in runs() if r["headSha"]==sha and r["conclusion"]=="success"),None)
    if not ready:
        raise RuntimeError("No recent successful Windows build for this exact commit.")
    destination=OUT/sha/"ci-windows"
    if destination.exists():
        verify(destination,sha,"windows");print(f"Verified existing installer: {destination}");return
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".download-",dir=destination.parent) as temp:
        folder=Path(temp)/"installers";folder.mkdir()
        run("gh","run","download",str(ready["databaseId"]),"--repo",REPO,
            "--name",f"ai3d-studio-windows-x64-{sha}","--dir",str(folder))
        verify(folder,sha,"windows")
        folder.rename(destination)
    print(f"Verified Windows installer: {destination}")

def tests():
    run(sys.executable,"-m","unittest","discover","-s","tests","-p","test_studio*.py","-v")
    studio=ROOT/"apps/studio"
    run(npm_command(),"run","build",cwd=studio)
    run("cargo","test","--manifest-path",str(studio/"src-tauri/Cargo.toml"))

COMMANDS={
    "test":tests,"linux":lambda:build_local("linux"),"windows":request_windows,
    "download":download_windows,"status":status,"native":build_local,
}
def main():
    if len(sys.argv)>1:
        cmd=sys.argv[1]
        if cmd not in COMMANDS or len(sys.argv)!=2:
            print("Usage: python3 scripts/ai3d-build.py [test|linux|windows|download|status|native]")
            return 2
        COMMANDS[cmd]();return 0
    menu=[("Test Studio","test"),("Build Linux .deb + AppImage","linux"),
          ("Request Windows .exe build on GitHub","windows"),("Download Windows .exe for current commit","download"),
          ("Build status","status"),("Build installers on this native OS","native")]
    while True:
        print("\nAI3D Studio build manager")
        for i,(label,_) in enumerate(menu,1):print(f"  {i}) {label}")
        print("  0) Exit")
        try:choice=input("Choose: ").strip()
        except EOFError:return 0
        if choice=="0":return 0
        if choice not in [str(i) for i in range(1,len(menu)+1)]:continue
        try:COMMANDS[menu[int(choice)-1][1]]()
        except (RuntimeError, subprocess.CalledProcessError, OSError, ValueError) as exc:print(f"Error: {exc}",file=sys.stderr)

if __name__=="__main__":
    try:sys.exit(main())
    except (RuntimeError, subprocess.CalledProcessError, OSError, ValueError) as exc:
        print(f"Error: {exc}",file=sys.stderr);sys.exit(1)
