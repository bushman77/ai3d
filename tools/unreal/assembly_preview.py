"""Audit selected assembly metadata or display authorized local GLBs in a diagnostic gallery."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
from tools.unreal.environment_glb import make_preview, MAX_JSON, require


def audit(report):
    require(report.get("schema") == "ai3d.unreal-assembly-inspection.v1", "Expected assembly inspection v1")
    deps = [d for d in report["dependencies"] if d["role"] == "visual"]
    require(deps and all(d["status"] == "serialized_metadata_read" for d in deps), "Visual dependency reports incomplete")
    rows = [r for d in deps for r in d["mesh_hierarchy_audit"]]
    require(rows, "No visual components")
    refs = sorted({r["mesh_path"] for r in rows if r.get("mesh_path")})
    return dict(components=len(rows), unique_meshes=len(refs),
                missing_mesh_references=sum(not r.get("mesh_path") for r in rows),
                issues=dict(Counter(i for r in rows for i in r["issues"])),
                placement_resolved=False, mesh_paths=refs)


def gallery(paths, origin):
    paths = sorted(paths)
    require(0 < len(paths) <= 128, "Expected 1–128 authorized GLBs")
    meshes, boxes, names = [], [], []
    for path in paths:
        data = make_preview(path, "ai3d-unreal", position=[0, 0, 0])
        mesh = data["meshes"][0]
        mesh["id"] = "mesh" + str(len(meshes))
        meshes.append(mesh)
        boxes.append(data["local_bounds_m"])
        names.append(dict(mesh=mesh["id"], source=path.name, sha256=data["source_sha256"]))
    require(sum(len(m["positions"])//3 for m in meshes)<=500000 and
            sum(len(m["indices"]) for m in meshes)<=3000000, "Viewer geometry budget exceeded; split gallery")
    cols = math.ceil(math.sqrt(len(meshes)))
    stride = max(1, max(max(hi[0]-lo[0], hi[1]-lo[1]) for lo, hi in boxes)) + 10
    placements = []
    for i, (mesh, (lo, hi)) in enumerate(zip(meshes, boxes)):
        placements.append(dict(mesh=mesh["id"],
            position_m=[origin[0]+(i%cols)*stride-(lo[0]+hi[0])/2,
                        origin[1]+(i//cols)*stride-(lo[1]+hi[1])/2, origin[2]-lo[2]],
            rotation_xyzw=[0,0,0,1], scale=[1,1,1]))
    return dict(schema="ai3d.environment-preview.v1", coordinate_space="viewer_grid_m_z_up",
                placement_status="diagnostic_gallery_not_source_placement",
                meshes=meshes, placements=placements, sources=names)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    a = sub.add_parser("audit")
    a.add_argument("report", type=Path)
    a.add_argument("--paths", action="store_true")
    a.add_argument("--authorized", action="store_true", required=True)
    g = sub.add_parser("gallery")
    g.add_argument("directory", type=Path)
    g.add_argument("output", type=Path)
    g.add_argument("--origin", nargs=3, type=float, required=True)
    g.add_argument("--authorized", action="store_true", required=True)
    args = p.parse_args()
    if args.command == "audit":
        result = audit(json.loads(args.report.read_text()))
        if args.paths:
            require(not result["missing_mesh_references"], "Unresolved mesh references")
            print("\n".join(result["mesh_paths"]))
        else:
            print(json.dumps({k:v for k,v in result.items() if k!="mesh_paths"}, indent=2))
    else:
        require(all(math.isfinite(v) and abs(v)<=1e7 for v in args.origin), "Invalid origin")
        result = gallery(args.directory.glob("*.glb"), args.origin)
        raw = json.dumps(result, separators=(",", ":"), allow_nan=False).encode()
        require(len(raw)<=MAX_JSON, "Preview exceeds 16 MiB; split gallery")
        with args.output.open("xb") as f:
            f.write(raw)
        print(f"{len(result['meshes'])} unique meshes; diagnostic gallery, not source placement")


if __name__ == "__main__":
    main()
