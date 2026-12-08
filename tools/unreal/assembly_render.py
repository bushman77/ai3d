"""Join an authorized local mesh library to provisional assembly placements."""
import argparse
from collections import defaultdict
import json
import re
from pathlib import Path

from tools.unreal.environment_glb import make_preview, require, vector, MAX_JSON

def build(assembly, library, directory, origin, allow_partial=False):
    require(assembly.get("schema")=="ai3d.assembly-local-preview.v1","Invalid assembly report")
    require(library.get("schema")=="ai3d.assembly-preview-mesh-library.v1","Invalid mesh library")
    require(assembly["package"]==library["source_package"],"Assembly/library package mismatch")
    require(vector(origin,3),"Invalid manual origin")
    groups=defaultdict(list)
    for row in assembly["placements"]:
        groups[row["mesh_path"]].append(row)
    require(0<len(groups)<=128 and len(assembly["placements"])<=20000,"Placement budget exceeded")
    records=library["records"]
    by_path={r["mesh_path"]:r for r in records}
    require(len(by_path)==len(records) and set(by_path)==set(groups),"Mesh library identity mismatch")
    meshes=[];placements=[];sources=[];missing=[]
    vertices=indices=0
    for path,rows in sorted(groups.items()):
        entry=by_path[path]
        if entry["status"]!="exported":
            missing.append(dict(mesh_path=path,placements=len(rows),reason=entry.get("error")))
            continue
        name=entry["file"]
        require(re.fullmatch(r"mesh_\d+\.glb",name) is not None,"Invalid library filename")
        explicit=[dict(position_m=[a+b for a,b in zip(row["position_m"],origin)],
                       rotation_xyzw=row["rotation_xyzw"],scale=row["scale"]) for row in rows]
        data=make_preview(directory/name,"ai3d-unreal",placements=explicit)
        mesh=data["meshes"][0]
        mesh["id"]="mesh"+str(len(meshes))
        vertices+=len(mesh["positions"])//3
        indices+=len(mesh["indices"])
        require(vertices<=500000 and indices<=3000000,"Viewer geometry budget exceeded; select an explicit lower-detail LOD or smaller assembly")
        meshes.append(mesh)
        placements.extend(dict(row,mesh=mesh["id"]) for row in data["placements"])
        sources.append(dict(mesh=mesh["id"],mesh_path=path,sha256=data["source_sha256"]))
    require(allow_partial or not missing,"Mesh library incomplete; inspect index or explicitly permit partial preview")
    require(meshes and placements,"No renderable geometry")
    summary=dict(unique_meshes=len(meshes),vertices=vertices,triangles=indices//3,
                 rendered_placements=len(placements),omitted_placements=sum(r["placements"] for r in missing))
    return dict(schema="ai3d.environment-preview.v1",coordinate_space="viewer_grid_m_z_up",
                placement_status="provisional_assembly_local_manual_origin_not_world",
                source_package=assembly["package"],manual_origin_m=origin,lod=library["lod"],
                placement_resolved=False,meshes=meshes,placements=placements,sources=sources,
                missing_meshes=missing,summary=summary)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("assembly",type=Path)
    p.add_argument("library",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--origin",type=float,nargs=3,required=True)
    p.add_argument("--allow-partial",action="store_true")
    p.add_argument("--authorized",action="store_true",required=True)
    a=p.parse_args()
    result=build(json.loads(a.assembly.read_text()),json.loads((a.library/"index.json").read_text()),
                 a.library,a.origin,a.allow_partial)
    raw=json.dumps(result,allow_nan=False,separators=(",",":")).encode()
    require(len(raw)<=MAX_JSON,"Preview exceeds viewer JSON budget; select an explicit lower-detail LOD")
    with a.output.open("xb") as f:f.write(raw)
    print(json.dumps(result["summary"],indent=2))
    print("Assembly-local preview, manual origin, not world placement")

if __name__=="__main__":main()
