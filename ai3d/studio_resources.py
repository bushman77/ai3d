"""Shared Studio memory policy. Screening estimates are not model-fit guarantees."""
import math
from pathlib import Path
import subprocess

GIB = 1024 ** 3
ENGINE_DEFAULTS = {"qwen": (10, 1), "hunyuan": (12, 4), "paint": (12, 8), "blender": (10, 4)}
STAGE_ENGINES = {"reference": "qwen", "views": "qwen", "cutout": "hunyuan",
                 "shape": "hunyuan", "paint-mesh": "blender", "paint": "paint",
                 "texture-views": "qwen", "game": "blender", "rig": "blender", "report": "blender"}

class ResourceBlocked(RuntimeError):
    """A resource guard prevented work from starting."""

def nonnegative(value):
    return value if type(value) is int and value >= 0 else 0

def cap_bytes(value, setting):
    if isinstance(setting, (int, float)) and not isinstance(setting, bool) and math.isfinite(setting) and setting >= 0:
        return min(value, int(setting * GIB))
    return value

def memory_envelope(hardware, performance, *, screening=False):
    total = nonnegative(hardware.get("total_ram_bytes"))
    available = min(total, nonnegative(hardware.get("available_ram_bytes")))
    clamp = performance.get("hardware_clamp", True)
    # Partial legacy discovery requests had no system reserve; saved policies do.
    reserve = int(performance.get("system_ram_reserve_gib", 0) * GIB)
    ram = max(0, available - reserve) if clamp else (available if screening else total)
    ram = cap_bytes(ram, performance.get("ram_budget_gib"))
    adapters = []
    for g in hardware.get("gpus", []):
        dedicated = nonnegative(g.get("dedicated_bytes"))
        free = g.get("free_dedicated_bytes")
        usable = min(dedicated, nonnegative(free)) if type(free) is int else dedicated
        adapters.append((cap_bytes(usable, performance.get("vram_budget_gib")), dedicated,
                         str(g.get("name", "")), type(free) is int))
    vram, dedicated, gpu, measured = max(adapters, default=(0, 0, "", False), key=lambda a: (a[0], a[1]))
    return dict(ram_bytes=ram, vram_bytes=vram, dedicated_bytes=dedicated, gpu=gpu,
                free_vram_measured=measured, available_ram_bytes=available,
                total_ram_bytes=total, reserve_bytes=reserve, clamp=bool(clamp))

def parse_meminfo(text):
    result = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and key in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
            result[key] = int(value.split()[0]) * 1024
    if not all(k in result for k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree")):
        raise ResourceBlocked("Live Linux memory counters are unavailable")
    return dict(total_ram_bytes=result["MemTotal"], available_ram_bytes=result["MemAvailable"],
                swap_bytes=result["SwapTotal"], free_swap_bytes=result["SwapFree"])

def parse_swaps(text):
    disk, zram = 0, 0
    for row in text.splitlines()[1:]:
        fields = row.split()
        if len(fields) != 5:
            raise ResourceBlocked("Unrecognized Linux swap inventory")
        path, _, size, used, _ = fields
        free = max(0, int(size) - int(used)) * 1024
        # Treat unknown devices conservatively as non-disk (not independent RAM).
        if Path(path).name.startswith("zram"):
            zram += free
        elif path.startswith("/dev/") or path.startswith("/"):
            disk += free
    return dict(disk_swap_free_bytes=disk, zram_free_bytes=zram)

def live_linux_memory():
    try:
        info = parse_meminfo(Path("/proc/meminfo").read_text(encoding="ascii"))
        info.update(parse_swaps(Path("/proc/swaps").read_text(encoding="ascii")))
        return info
    except (OSError, ValueError) as exc:
        raise ResourceBlocked("Could not read live memory/swap inventory: " + str(exc)) from exc

def live_nvidia_memory():
    """Refresh the same NVIDIA memory counters used by native inventory.
    The best single adapter is an estimate, not a claim about CUDA ordinals.
    """
    try:
        result = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free",
                                 "--format=csv,noheader,nounits"],
                                check=True, capture_output=True, text=True, timeout=5)
        gpus = []
        for row in result.stdout.splitlines():
            name, total, free = row.rsplit(",", 2)
            gpus.append(dict(name=name.strip(), dedicated_bytes=int(total.strip())*1024**2,
                             free_dedicated_bytes=int(free.strip())*1024**2))
        return gpus
    except (OSError, ValueError, subprocess.SubprocessError):
        return []

def stage_envelope(stage, hardware, performance):
    engine = STAGE_ENGINES[stage]
    default_ram, default_swap = ENGINE_DEFAULTS[engine]
    requested = performance.get("engine_resources", {}).get(engine, {})
    ram_request = requested.get("ram_gib", default_ram)
    swap_request = requested.get("swap_gib", default_swap)
    envelope = memory_envelope(hardware, performance)
    ram = cap_bytes(envelope["ram_bytes"], ram_request)
    # ZRAM consumes physical RAM. Allow a bounded portion of its nominal
    # free slots; do not add the whole advertised swap capacity to RAM.
    disk = nonnegative(hardware.get("disk_swap_free_bytes"))
    zram = nonnegative(hardware.get("zram_free_bytes"))
    swap = min(nonnegative(hardware.get("free_swap_bytes")), disk + min(zram, ram // 2))
    swap = cap_bytes(cap_bytes(swap, swap_request), performance.get("swap_budget_gib"))
    return dict(envelope, engine=engine, ram_bytes=ram, swap_bytes=swap,
                requested_ram_gib=ram_request, requested_swap_gib=swap_request,
                disk_swap_free_bytes=disk, zram_free_bytes=zram)

def scope_usage():
    """Current cgroup counters; peak is scope lifetime, not per-stage peak."""
    try:
        row = next(s for s in Path("/proc/self/cgroup").read_text().splitlines() if s.startswith("0::"))
        path = Path("/sys/fs/cgroup") / row[3:].lstrip("/")
        result = {}
        for name in ("memory.current", "memory.peak", "memory.swap.current"):
            try:
                result[name] = int((path / name).read_text().strip())
            except (OSError, ValueError):
                pass
        return result
    except (OSError, StopIteration):
        return {}

def apply_stage_limits(unit, stage, performance):
    hardware = live_linux_memory()
    if stage in ("reference", "views", "shape", "paint", "texture-views"):
        hardware["gpus"] = live_nvidia_memory()
    budget = stage_envelope(stage, hardware, performance)
    # Existing inference recipes rely on CPU offload. Refuse rather than
    # pretending a preference can disable their internal offload behavior.
    if stage in ("reference", "views", "shape", "paint", "texture-views") and not performance.get("allow_cpu_offload", True):
        raise ResourceBlocked("This pipeline recipe requires CPU offloading. Enable it in Performance or use another recipe.")
    if budget["ram_bytes"] < GIB:
        raise ResourceBlocked("Less than 1 GiB remains in the stage RAM budget after the resource clamp; free memory or adjust Performance.")
    usage = scope_usage()
    current = usage.get("memory.current", 0)
    # A previous stage can leave reclaimable file cache in the same scope.
    # Only exempt inactive file pages, never anonymous or active pages.
    try:
        row = next(s for s in Path("/proc/self/cgroup").read_text().splitlines() if s.startswith("0::"))
        stat = (Path("/sys/fs/cgroup") / row[3:].lstrip("/") / "memory.stat").read_text()
        inactive = next(int(s.split()[1]) for s in stat.splitlines() if s.startswith("inactive_file "))
    except (OSError, ValueError, StopIteration):
        inactive = 0
    if max(0, current - inactive) >= budget["ram_bytes"]:
        raise ResourceBlocked("New RAM limit is below current scope usage; free memory before resuming.")
    try:
        subprocess.run(["systemctl", "--user", "set-property", "--runtime", unit,
                        "MemoryMax=" + str(budget["ram_bytes"]),
                        "MemorySwapMax=" + str(budget["swap_bytes"])],
                       check=True, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ResourceBlocked("Could not apply stage resource limits: " + str(exc) +
                              " " + str(getattr(exc, "stderr", "") or "")) from exc
    budget["scope_usage"] = scope_usage()
    return budget
