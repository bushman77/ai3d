"""Official GitHub release metadata only. No downloads or execution."""
import json
import platform
import re
import sys
from urllib.request import Request, urlopen
from urllib.parse import urlsplit

PROVIDERS = {"llama": "ggml-org/llama.cpp", "sd": "leejet/stable-diffusion.cpp"}

def classify(name):
    n = name.lower()
    tokens = set(re.split(r"[^a-z0-9]+", n))
    os_name = "windows" if tokens & {"win", "win64", "windows", "win32"} else "linux" if tokens & {"linux", "ubuntu"} else "macos" if tokens & {"macos", "darwin", "osx"} else "unknown"
    arch = "x86_64" if tokens & {"x64", "amd64", "x86_64"} or "x86_64" in n else "aarch64" if tokens & {"arm64", "aarch64"} else "unknown"
    backend = "CUDA" if "cuda" in n or "cublas" in n else "Vulkan" if "vulkan" in n else "HIP" if tokens & {"hip", "rocm", "hipblas"} else "SYCL" if "sycl" in n else "CPU" if tokens & {"cpu", "avx", "avx2", "avx512"} else "unknown"
    return os_name, arch, backend

def candidate_assets(data, repo, os_name, arch):
    rows = []
    for a in data.get("assets", []):
        name = a.get("name", "")
        url = a.get("browser_download_url", "")
        if not isinstance(name, str) or not isinstance(url, str):
            continue
        if not name.lower().endswith((".zip", ".tar.gz", ".tgz", ".7z")):
            continue
        if any(x in name.lower() for x in ("source", "debug", "symbols")):
            continue
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc != "github.com" or not parsed.path.startswith("/" + repo + "/releases/download/"):
            continue
        target_os, target_arch, backend = classify(name)
        if target_os not in (os_name, "unknown") or target_arch not in (arch, "unknown"):
            continue
        size = a.get("size")
        if not isinstance(size, int) or size <= 0:
            continue
        rows.append(dict(name=name, url=url, bytes=size, digest=a.get("digest"),
                         os=target_os, architecture=target_arch, backend=backend,
                         platform_match=target_os == os_name and target_arch == arch))
    return sorted(rows, key=lambda r: (not r["platform_match"], r["name"]))

def discover(provider):
    repo = PROVIDERS[provider]
    os_name = platform.system().lower()
    arch = platform.machine().lower()
    arch = {"amd64":"x86_64", "arm64":"aarch64"}.get(arch, arch)
    req = Request("https://api.github.com/repos/" + repo + "/releases/latest",
                  headers={"Accept":"application/vnd.github+json","User-Agent":"AI3D-Studio"})
    with urlopen(req, timeout=15) as response:
        raw = response.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("Release metadata too large")
    data = json.loads(raw)
    return dict(repo=repo, tag=data["tag_name"], os=os_name, architecture=arch,
                assets=candidate_assets(data, repo, os_name, arch),
                note="Filename-based candidates only. Backend compatibility, companion libraries and publisher integrity must be verified before installation.")

if __name__ == "__main__":
    try:
        print(json.dumps(discover(sys.argv[1])))
    except Exception as exc:
        # The Rust command reads stdout only. Report actionable errors as JSON.
        print(json.dumps({"error":str(exc)[:600]}))
