"""Compose candidate assembly packages in batch, keeping variants separate."""
import argparse
from collections import Counter
import json
import re
from pathlib import Path

from tools.unreal.assembly_local import resolve

def load(path):
    return json.loads(path.read_text())

def require(ok,msg):
    if not ok:raise ValueError(msg)

def report(directory,name,pattern):
    require(isinstance(name,str) and re.fullmatch(pattern,name),"Invalid report filename")
    return load(directory/name)

def index(directory,schema):
    d=load(directory/"index.json")
    require(d["schema"]==schema,"Index schema mismatch: "+str(directory))
    return d

def unique(rows):
    result={r["package"]:r for r in rows}
    require(len(result)==len(rows),"Duplicate package")
    return result

def run(assemblies,sources,instances,output,*,allow_mirrored=False):
    a=index(assemblies,"ai3d.unreal-assembly-batch.v1")
    s=index(sources,"ai3d.unreal-world-component-sources.v1")
    i=index(instances,"ai3d.unreal-world-instance-batch.v1")
    require(a["engine"]==s["engine"]==i["engine"],"Engine mismatch")
    by=unique(s["records"]);bi=unique(i["packages"])
    require(set(by)==set(bi)==set(unique(a["packages"])),"Package inventory mismatch")
    output.mkdir()
    rows=[];issues=Counter();paths=set();total=resolved=placements=0
    for n,entry in enumerate(a["packages"],1):
        path=entry["package"];source=by[path];inst=bi[path]
        row=dict(package=path,roles=entry["roles"],status="skipped",file=None)
        if source["status"]=="skipped_no_primary_candidate_geometry":
            rows.append(row);continue
        total+=entry["mesh_components"]
        try:
            require(source["status"] in ("read","review_required"),"component_source_unavailable")
            detail=report(assemblies,entry["file"],r"level_\d+\.json")
            sr=report(sources,source["file"],r"sources_\d+\.json")
            require(detail["package"]==sr["package"]==path and detail["roles"]==entry["roles"]==source["roles"],"Package identity mismatch")
            if inst["file"]:
                ir=report(instances,inst["file"],r"instances_\d+\.json")
            else:
                ir=dict(schema="ai3d.unreal-assembly-instance-inspection.v1",records=[])
            # Reuse proven single-package composition. This wrapper does NOT
            # promote candidate packages to active visual dependencies.
            dep=dict(detail,role="visual",indexed_matches=[path])
            result=resolve(dict(schema="ai3d.unreal-assembly-inspection.v1",dependencies=[dep]),
                           sr,ir,allow_static=True,allow_templates=True,allow_mirrored=allow_mirrored)
            summary=result["summary"]
            name=f"local_{n:04}.json"
            with (output/name).open("x") as f:
                json.dump(result,f,separators=(",",":"),allow_nan=False)
            resolved+=summary["resolved_components"];placements+=summary["placements"]
            issues.update(summary["issues"])
            paths.update(r["mesh_path"] for r in result["placements"])
            row.update(status="composed" if not summary["issues"] else "review_required",file=name,summary=summary)
        except (ValueError,KeyError,TypeError,OSError) as e:
            row.update(status="failed",error=str(e))
            issues["package_failed"]+=1
        rows.append(row)
        print(f"[{n}/{len(a['packages'])}] {row['status']}: {path}")
    summary=dict(packages=len(rows),composed_packages=sum(r["status"]=="composed" for r in rows),
                 review_packages=sum(r["status"] in ("review_required","failed") for r in rows),
                 skipped_packages=sum(r["status"]=="skipped" for r in rows),
                 components=total,resolved_components=resolved,placements=placements,
                 unique_meshes=len(paths),issues=dict(issues),placement_resolved=False)
    result=dict(schema="ai3d.world-assembly-local-batch.v1",engine=a["engine"],summary=summary,
                placement_resolved=False,runtime_activation_resolved=False,packages=rows,
                links=a["links"],mesh_paths=sorted(paths))
    if allow_mirrored:result["mirrored_scale_enabled"]=True
    with (output/"index.json").open("x") as f:json.dump(result,f,indent=2,allow_nan=False)
    print(json.dumps(summary,indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("assemblies","sources","instances","output"):p.add_argument(name,type=Path)
    p.add_argument("--allow-parser-defaults",required=True,action="store_true")
    p.add_argument("--authorized",required=True,action="store_true")
    p.add_argument("--allow-mirrored",action="store_true",help="Preserve signed nonzero scales in local reports; downstream consumers must support them")
    a=p.parse_args()
    run(a.assemblies,a.sources,a.instances,a.output,allow_mirrored=a.allow_mirrored)

if __name__=="__main__":main()
