"""Import an AI3D atlas and optional co-located preview pages into Studio."""
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import tempfile

if __package__:
    from .terrain_viewer import Terrain, decode, edge_samples, image, require
    from .world_scene_pages import ScenePages, MAX_JSON
else:
    # Studio starts this helper under isolated Python with its two bundled modules.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from terrain_viewer import Terrain, decode, edge_samples, image, require
    from world_scene_pages import ScenePages, MAX_JSON


def read_file(path, limit):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= limit,
            f"Missing, linked or oversized input: {path.name}")
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    require(len(data) <= limit, f"Input changed: {path.name}")
    return data


def save(path, data):
    path.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")


def import_pages(src, stage):
    for folder in ("pages", "meshes"):
        (stage / folder).mkdir()
    index = src / "index.json"
    empty = dict(schema="ai3d.world-preview-pages.v1", summary={}, cells=[],
                 pages={}, meshes={}, overview=None)
    if not index.exists() and not index.is_symlink():
        save(stage / "index.json", empty)
        return 0
    data = json.loads(read_file(index, 32 << 20))
    require(data["schema"] == empty["schema"], "Unexpected scene index.json")
    require(isinstance(data["cells"], list) and isinstance(data["summary"], dict),
            "Invalid scene index")
    for folder, pattern in (("pages", r"overview|c[0-9]{4}p[0-9]{4}"),
                            ("meshes", r"m[0-9]{5}")):
        directory = src / folder
        require(isinstance(data[folder], dict), f"Invalid {folder} index")
        if data[folder]:
            require(directory.resolve() == directory, f"Linked {folder} directory")
        for key in data[folder]:
            require(re.fullmatch(pattern, key), f"Invalid {folder} identifier")
            name = key + ".json"
            raw = read_file(directory / name, MAX_JSON)
            json.loads(raw)
            (stage / folder / name).write_bytes(raw)
    require(not data.get("overview") or data["overview"] in data["pages"], "Missing overview")
    for cell in data["cells"]:
        require(all(key in data["pages"] for key in cell["pages"]), "Missing cell page")
    save(stage / "index.json", data)
    require((stage / "index.json").stat().st_size <= 32 << 20, "Scene index exceeds Studio budget")
    pages = ScenePages(stage)
    pages.info()
    for key in data["pages"]:
        pages.page(key)
    return len(data["pages"])


def stage_terrain(source, dest):
    m = json.loads(read_file(source, 2 << 20))
    require(m["schema"] in ("ai3d.heightfield-atlas-grid.v1",
                            "ai3d.heightfield-atlas-sparse-grid.v1"), "Select an AI3D atlas manifest")
    c, q = m["components_per_axis"], m["subsection_quads"]
    w, h = m["width"], m["height"]
    require(all(type(v) is int and v > 0 for v in (w, h, c, q)) and w*h <= 256
            and c <= 16 and q <= 255 and q & (q+1) == 0 and c*q <= 2048,
            "Unsupported atlas dimensions")
    unit, spacing = m["height_unit_m"], m["sample_spacing_m"]
    require(all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in (unit, spacing)),
            "Invalid terrain scale")
    require(isinstance(m["tiles"], list) and 0 < len(m["tiles"]) <= w*h, "Invalid tile count")
    n = c*q + 1
    size = (c*(q+1))**2 * 4
    stats, edges = [], {}
    for i, row in enumerate(m["tiles"]):
        key = row["x"], row["y"]
        require(all(type(v) is int for v in key) and key not in edges, "Invalid or duplicate tile")
        z = row.get("z_offset_m", 0)
        require(type(z) in (int, float) and abs(z) <= 1e6, "Invalid tile offset")
        name = row["file"]
        require(isinstance(name, str) and re.fullmatch(r'[^/\\:\x00]+\.bgra', name, re.I),
                "Tile must be a local .bgra filename")
        raw = read_file(source.parent / name, size)
        field = decode(raw, c, q)
        row["file"] = f"tile-{i:03d}.bgra"
        (dest / row["file"]).write_bytes(raw)
        stats.append(dict(x=key[0], y=key[1], z_offset_m=z,
                          source_sha256=hashlib.sha256(raw).hexdigest(),
                          min_m=(min(field)-32768)*unit/128+z,
                          max_m=(max(field)-32768)*unit/128+z, slopes={"largest": [], "status": "not audited"}))
        edges[key] = {side: [(v-32768)*unit/128+z for v in edge_samples(field, n, side)]
                      for side in ("west", "east", "north", "south")}
    seams = []
    tolerance = unit / 128
    for (x, y), sides in edges.items():
        for side, other, b in (("east", "west", (x+1, y)), ("south", "north", (x, y+1))):
            if b not in edges:
                continue
            delta = [abs(u-v) for u, v in zip(sides[side], edges[b][other])]
            seams.append(dict(a=[x, y], b=b, side=side,
                              stats=dict(samples=n, exact=delta.count(0), max_abs_m=max(delta),
                                         over_tolerance=sum(d > tolerance for d in delta))))
    count = sum(s["stats"]["over_tolerance"] > 0 for s in seams)
    audit = dict(schema="ai3d.heightfield-spatial-audit.v1", sample_spacing_m=spacing,
                 height_unit_m=unit, tiles=stats, seams=seams, seam_tolerance_m=tolerance,
                 summary=dict(large_mismatch_seams=count, suspect=[]),
                 suspect_orientations=[], suspect_edge_candidates=[])
    save(dest / "atlases.json", m)
    save(dest / "audit.json", audit)
    terrain = Terrain(dest / "atlases.json", dest / "audit.json")
    first = min(terrain.paths, key=lambda xy: (xy[1], xy[0]))
    (dest / "preview.png").write_bytes(image(terrain.field(first), n, min(n, 384),
        "elevation", unit, spacing, terrain.lo, terrain.hi, terrain.z_offset(first)))
    return len(stats), count


def import_world(root, source):
    root = Path(root).resolve(strict=True)
    source = Path(source)
    require(source.is_file() and source.suffix.lower() == ".json" and not source.is_symlink(), "Choose a regular atlas manifest")
    source = source.resolve()
    parent = root / "outputs" / "unreal"
    require(parent.resolve() == parent, "Linked output directories are unsupported")
    parent.mkdir(parents=True, exist_ok=True)
    label = re.sub("[^A-Za-z0-9_-]+", "-", source.parent.name)[:60].strip("-") or "terrain"
    dest = parent / ("atlas-" + label)
    require(not dest.exists() and not dest.is_symlink(), f"{dest.name} already exists")
    # Keep incomplete projects outside the Studio discovery directory.
    with tempfile.TemporaryDirectory(dir=parent.parent, prefix=".import-") as temp:
        stage = Path(temp) / "world"
        stage.mkdir()
        tiles, mismatches = stage_terrain(source, stage)
        pages = import_pages(source.parent, stage)
        rel = dest.relative_to(root).as_posix()
        save(stage / "studio-viewer.json", dict(manifest=rel+"/atlases.json", audit=rel+"/audit.json"))
        require(not dest.exists() and not dest.is_symlink(), "Destination now exists")
        stage.rename(dest)
    return dict(name=dest.name, tiles=tiles, pages=pages, mismatches=mismatches)


if __name__ == "__main__":
    try:
        print(json.dumps(import_world(*sys.argv[1:])))
    except Exception as exc:
        sys.exit(f"Atlas import failed: {exc}")
