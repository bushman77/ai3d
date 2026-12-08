"""Compare already inspected world packages with decoded native terrain coverage.

Package names and export classes identify candidates, not geographic extent.
LOD meshes may duplicate existing coverage. Never assign inferred coordinates.
"""
import argparse
from collections import Counter
import json
from pathlib import Path


def coverage(native, environment):
    if native.get("schema") != "ai3d.unreal-landscape-inspection.v1":
        raise ValueError("Expected native landscape inspection")
    if environment.get("schema") != "ai3d.unreal-environment-inspection.v1":
        raise ValueError("Expected environment inspection")
    if native.get("engine") != environment.get("engine"):
        raise ValueError("Engine mismatch")
    def key(path):
        return path.replace(chr(92), "/").strip("/").casefold()
    known = {key(r["package"]) for r in native["levels"]}
    candidates = []
    for r in environment["packages"]:
        path = r["package"]
        if key(path) in known:
            continue
        classes = r.get("export_types") or {}
        landscape = {k:v for k,v in classes.items() if "landscape" in k.casefold()}
        lower = key(path)
        vista = "vistatiles" in lower
        terrain_named = vista or "/tiles/" in lower or "terrain" in lower.rsplit("/",1)[-1]
        if not landscape and not terrain_named:
            continue
        native_components = classes.get("LandscapeComponent",0)
        meshes = r.get("mesh_components") or []
        candidates.append(dict(package=path, vista_named=vista,
            native_landscape_components=native_components,
            landscape_export_types=landscape, mesh_components=len(meshes),
            status=r.get("summary",{}).get("status"),
            category="native_candidate" if native_components else
                     "landscape_related" if landscape else
                     "mesh_candidate" if meshes else "name_only_candidate"))
    candidates.sort(key=lambda r:(r["category"],r["package"]))
    return dict(schema="ai3d.terrain-coverage-inventory.v1",
        original_grid=[native["width"],native["height"]],
        original_packages=len(known), extent_resolved=False,
        candidate_counts=dict(Counter(r["category"] for r in candidates)),
        vista_candidates=sum(r["vista_named"] for r in candidates),
        candidates=candidates)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("native",type=Path)
    p.add_argument("environment",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--paths",type=Path,required=True)
    p.add_argument("--authorized",action="store_true",required=True)
    a=p.parse_args()
    data=coverage(json.loads(a.native.read_text()),json.loads(a.environment.read_text()))
    if a.output.exists() or a.paths.exists() or a.output.resolve()==a.paths.resolve():
        raise ValueError("Expected distinct new outputs")
    with a.output.open("x") as f:
        json.dump(data,f,indent=2)
    with a.paths.open("x") as f:
        for r in data["candidates"]:
            if r["category"] in ("native_candidate","landscape_related") or r["vista_named"]:
                f.write(r["package"]+"\n")
    print(json.dumps({k:v for k,v in data.items() if k!="candidates"},indent=2))
    for r in data["candidates"]:
        print(r["category"],r["native_landscape_components"],r["mesh_components"],r["package"])


if __name__=="__main__":
    main()
