import json
from pathlib import Path

atlas_dir = Path("/tmp/dune-dunes-low04-atlases-patched")
manifest = json.loads((atlas_dir / "atlases.json").read_text())
c = manifest["components_per_axis"]
q = manifest["subsection_quads"]
side = c * (q + 1)

corr = json.loads(Path("/tmp/dune-dunes-low04-preview/seam_corrections.json").read_text())["corrections"]

fix = {}
for r in corr:
    fix.setdefault((r["tile_x"], r["tile_y"]), {})[(r["local_x"], r["local_y"])] = r["corrected"]

tiles = {(t["x"], t["y"]): atlas_dir / t["file"] for t in manifest["tiles"]}

for key, changes in fix.items():
    path = tiles[key]
    raw = bytearray(path.read_bytes())
    n = 0
    for ay in range(side):
        gy = (ay // (q + 1)) * q + (ay % (q + 1))
        for ax in range(side):
            gx = (ax // (q + 1)) * q + (ax % (q + 1))
            v = changes.get((gx, gy))
            if v is None:
                continue
            i = (ay * side + ax) * 4
            raw[i + 1] = v & 0xFF
            raw[i + 2] = (v >> 8) & 0xFF
            n += 1
    path.write_bytes(raw)
    print(f"tile {key}: {len(changes)} field samples -> {n} atlas pixels")
