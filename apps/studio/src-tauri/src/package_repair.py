"""Conservative wheel-only repair of an existing virtual environment.

Invoked with -I by Studio using the selected environment's interpreter.
Never upgrades an existing distribution or installs GPU framework packages.
"""
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()

def installed():
    return {canonical(d.metadata["Name"]): d.version
            for d in metadata.distributions() if d.metadata.get("Name")}

def checked_requirements(report, before, target):
    if report.get("version") != "1":
        raise ValueError("Unsupported pip installation report.")
    rows = report.get("install")
    if not isinstance(rows, list) or not rows or len(rows) > 50:
        raise ValueError("Empty or excessive wheel installation plan.")
    lines = []
    seen = set()
    for row in rows:
        meta = row["metadata"]
        name = canonical(meta["name"])
        version = meta["version"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) or not re.fullmatch(r"[A-Za-z0-9.+!-]+", version):
            raise ValueError("Invalid package metadata.")
        if name in before or name in seen:
            raise ValueError(f"Repair would replace or repeat {name}; no changes made.")
        if name.startswith(("torch", "nvidia-", "cuda", "triton", "rocm", "onnxruntime", "nvdiffrast", "intel-")):
            raise ValueError(f"{name} requires a separately selected compute-compatible installer.")
        info = row["download_info"]
        url = urlsplit(info["url"])
        digest = info.get("archive_info", {}).get("hashes", {}).get("sha256", "")
        if (url.scheme != "https" or url.netloc != "files.pythonhosted.org"
                or not url.path.lower().endswith(".whl") or not re.fullmatch("[a-f0-9]{64}", digest)):
            raise ValueError(f"No verified PyPI wheel hash for {name}.")
        lines.append(f"{name}=={version} --hash=sha256:{digest}")
        seen.add(name)
    if canonical(target) not in seen:
        raise ValueError("Requested package missing from installation plan.")
    return lines

def pip(args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PIP_")}
    env["PIP_CONFIG_FILE"] = os.devnull
    result = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", "-m", "pip",
         "--disable-pip-version-check", "--no-input", "--timeout", "20",
         "--retries", "1", *args],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", errors="replace", timeout=120,
    )
    if result.returncode:
        raise RuntimeError(result.stdout[-3500:] or f"pip exited {result.returncode}")
    return result.stdout

def repair(target):
    if sys.prefix == sys.base_prefix:
        raise ValueError("Choose a dedicated virtual environment; system Python is not modified.")
    before = installed()
    if canonical(target) in before:
        return {"message": f"{target} is already installed; nothing changed.", "installed": []}
    with tempfile.TemporaryDirectory(prefix="ai3d-repair-") as tmp:
        report = Path(tmp) / "plan.json"
        reqs = Path(tmp) / "wheels.txt"
        flags = ["--only-binary=:all:", "--index-url", "https://pypi.org/simple", "--no-cache-dir"]
        pip(["install", *flags, "--dry-run", "--report", str(report), target])
        if report.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("Installation report exceeds size limit.")
        lines = checked_requirements(json.loads(report.read_text(encoding="utf-8")), before, target)
        if installed() != before:
            raise ValueError("Environment changed during compatibility check; rescan before retrying.")
        reqs.write_text("\n".join(lines) + "\n", encoding="utf-8")
        pip(["install", *flags, "--no-deps", "--require-hashes", "-r", str(reqs)])
    after = installed()
    if any(after.get(name) != version for name, version in before.items()):
        raise RuntimeError("Existing package metadata changed unexpectedly; inspect environment before further repair.")
    if canonical(target) not in after:
        raise RuntimeError("Package metadata not detected after installation.")
    return {"message": f"Installed {target} {after[canonical(target)]}; existing distribution versions unchanged.",
            "installed": sorted(set(after) - set(before))}

if __name__ == "__main__":
    try:
        print(json.dumps(repair(sys.argv[1])))
    except Exception as exc:
        print(json.dumps({"error": str(exc)[-4000:]}))
