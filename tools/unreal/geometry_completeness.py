"""Read-only completeness audit for existing authorized candidate reports.

Replay the unchanged local resolver, record component-level failures, inventory
unavailable meshes and geometry-like classes outside the mesh candidate list.
Root proximity is not a spatial geometry intersection.
"""
import argparse
from collections import Counter,defaultdict
import json
import math
from pathlib import Path
import re

from .assembly_local import resolve
from .assembly_local_batch import index,report,unique,require

# Dune in a namespace is not itself evidence of geological geometry.
GEO=re.compile(r"cliff|rock|boulder|hoodoo|mountain|terrain|landscape|graben|ground|sandstone|mesa|canyon|geolog|(?:^|_)dune(?:_|$)",re.I)
CUSTOM=re.compile(r"mesh|landscape|terrain|geometry|heightfield|spline|brush|model|nanite|procedural",re.I)

def geological(path):
    return bool(path and GEO.search(Path(path).name))

def near_roots(scene,xy,radius):
    roots=defaultdict(list)
    for cell in scene["cells"]:
        for r in cell["roots"]:
            d=math.dist(r["position_m"][:2],xy)
            if d<=radius:
                for p in scene["definitions"].get(r["definition"],{}).get("packages",[]):
                    roots[p["package"]].append(dict(actor=r["actor"],definition=r["definition"],
                        root_position_m=r["position_m"],distance_xy_m=d))
    return roots

def audit(a_dir,s_dir,i_dir,l_dir,lib_dir,scene_path,xy,radius):
    a=index(a_dir,"ai3d.unreal-assembly-batch.v1")
    s=index(s_dir,"ai3d.unreal-world-component-sources.v1")
    i=index(i_dir,"ai3d.unreal-world-instance-batch.v1")
    l=index(l_dir,"ai3d.world-assembly-local-batch.v1")
    lib=index(lib_dir,"ai3d.world-preview-mesh-library.v1")
    scene=json.loads(scene_path.read_text())
    require(len({d["engine"] for d in (a,s,i,l,lib)})==1,"Engine mismatch")
    require(scene["schema"]=="ai3d.world-scene-candidate-index.v1","Scene schema mismatch")
    sr,ir,lr=unique(s["records"]),unique(i["packages"]),unique(l["packages"])
    require(set(sr)==set(ir)==set(lr)==set(unique(a["packages"])),"Package inventory mismatch")
    librows={r["mesh_path"]:r for r in lib["records"]}
    require(len(librows)==len(lib["records"]) and set(librows)==set(l["mesh_paths"]),"Mesh library mismatch")
    roots=near_roots(scene,xy,radius)
    failed=[];unavailable=[];custom=Counter();custom_examples=defaultdict(list);package_errors=[]
    issues=Counter();local_issues=Counter();geo_issues=Counter();roles=Counter();mesh_uses=Counter();local_mesh_uses=Counter()
    replayed=0;skipped=0;components=0;resolved=0
    for n,e in enumerate(a["packages"],1):
        path=e["package"];source=sr[path];instance=ir[path];prior=lr[path]
        try:
            detail=report(a_dir,e["file"],r"level_\d+\.json")
            require(detail["package"]==path,"Assembly identity mismatch")
            rows=detail["level_report"]["records"]
            bypath={r["path"]:r for r in rows}
            # These are leads only: class/property metadata is not proof of render geometry.
            for r in rows:
                cls=r["class"];rt=r.get("runtime_type","")
                if "static_mesh" not in r and (CUSTOM.search(cls) or CUSTOM.search(rt)):
                    k=(cls,rt)
                    custom[k]+=1
                    if len(custom_examples[k])<4:
                        custom_examples[k].append(dict(package=path,component=r["path"],property_names=r.get("property_names",[])))
            if source["status"]=="skipped_no_primary_candidate_geometry":
                skipped+=1;continue
            if not prior.get("file"):
                package_errors.append(dict(package=path,issue="previous_local_report_unavailable",status=prior["status"],roles=e["roles"],nearby_roots=roots.get(path,[])))
                continue
            sources=report(s_dir,source["file"],r"sources_\d+\.json")
            instances=report(i_dir,instance["file"],r"instances_\d+\.json") if instance["file"] else dict(schema="ai3d.unreal-assembly-instance-inspection.v1",records=[])
            require(sources["package"]==path,"Source identity mismatch")
            dep=dict(detail,role="visual",indexed_matches=[path])
            result=resolve(dict(schema="ai3d.unreal-assembly-inspection.v1",dependencies=[dep]),sources,instances,allow_static=True,allow_templates=True,diagnostics=True)
            require(result["summary"]==prior["summary"],"Replay differs from original local summary")
            replayed+=1;components+=result["summary"]["components"];resolved+=result["summary"]["resolved_components"]
            bysource={r["path"]:r for r in sources["records"]}
            for f in result["failures"]:
                r=bypath.get(f["component_path"],{});source_row=bysource.get(f["component_path"],{})
                g=geological(f["mesh_path"]) or geological(path)
                issues[f["issue"]]+=1
                if path in roots:local_issues[f["issue"]]+=1
                if g:geo_issues[f["issue"]]+=1
                roles[",".join(e["roles"])]+=1
                failed.append(dict(f,package=path,roles=e["roles"],geological_name_candidate=g,
                    class_name=r.get("class"),runtime_type=r.get("runtime_type"),mesh_kind=r.get("mesh_kind"),
                    static_mesh=r.get("static_mesh"),property_names=r.get("property_names",[]),
                    template_status=source_row.get("template_status"),parser_fields=source_row.get("parser_fields"),
                    serialized_fields=source_row.get("first_serialized_properties"),nearby_root_count=len(roots.get(path,[]))))
            for p in result["placements"]:
                ref=p["mesh_path"];mesh_uses[ref]+=1
                if path in roots:local_mesh_uses[ref]+=1
        except (ValueError,KeyError,TypeError,OSError) as exc:
            package_errors.append(dict(package=path,issue=str(exc),roles=e["roles"],nearby_roots=roots.get(path,[])))
        finally:
            if n%100==0 or n==len(a["packages"]):print(f"[{n}/{len(a['packages'])}] replayed {replayed}; component failures {len(failed)}",flush=True)
    for ref,r in librows.items():
        if r["status"]!="exported":
            unavailable.append(dict(mesh_path=ref,error=r.get("error"),geological_name_candidate=geological(ref),
                local_template_placements=mesh_uses[ref],nearby_template_placements=local_mesh_uses[ref]))
    unavailable.sort(key=lambda r:(-r["nearby_template_placements"],not r["geological_name_candidate"],-r["local_template_placements"]))
    failed.sort(key=lambda r:(not bool(r["nearby_root_count"]),not r["geological_name_candidate"],r["issue"],r["package"]))
    summary=dict(replayed_packages=replayed,skipped_packages=skipped,package_errors=len(package_errors),
        replayed_components=components,replayed_resolved_components=resolved,component_failures=len(failed),
        issues=dict(issues),nearby_root_package_issues=dict(local_issues),geological_name_issues=dict(geo_issues),
        failure_roles=dict(roles),unavailable_meshes=len(unavailable),
        unavailable_geological_names=sum(r["geological_name_candidate"] for r in unavailable),
        unavailable_mesh_errors=dict(Counter(r["error"] or "unspecified" for r in unavailable)),
        nearby_root_packages=len(roots),unclassified_geometry_like_exports=sum(custom.values()))
    return dict(schema="ai3d.geometry-completeness-audit.v1",summary=summary,focus_xy_m=xy,radius_m=radius,
        caveats=["Root distance is a paging hint, not actual geometry overlap.",
        "Geological names and geometry-like export classes are leads only; some are nonvisual or optional.",
        "Mesh use counts refer to local package templates, not world instance multiplicity.",
        "No transform acceptance, activation, source geometry or terrain modification."],
        nearby_root_packages=[dict(package=k,roots=v) for k,v in roots.items()],
        unavailable_meshes=unavailable,component_failures=failed,package_errors=package_errors,
        geometry_like_exports=[dict(class_name=k[0],runtime_type=k[1],count=v,examples=custom_examples[k]) for k,v in custom.most_common()])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("assemblies","sources","instances","local","mesh-library","scene","output"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--focus",nargs=2,type=float,required=True)
    p.add_argument("--radius",type=float,default=1536)
    p.add_argument("--authorized",action="store_true",required=True)
    a=p.parse_args()
    require(not a.output.exists(),"Output already exists")
    require(all(math.isfinite(v) for v in a.focus) and 0<a.radius<=10000,"Invalid focus")
    d=audit(a.assemblies,a.sources,a.instances,a.local,a.mesh_library,a.scene,a.focus,a.radius)
    with a.output.open("x") as f:json.dump(d,f,separators=(",",":"),allow_nan=False)
    print(json.dumps(d["summary"],indent=2))
if __name__=="__main__":main()
