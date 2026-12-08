"""Build isolated candidate sublevel pages alongside existing primary pages.

No candidate is automatically activated. Source geometry is reused by hardlink
(read-only by convention); new page and index files are written separately.
"""
import argparse
from collections import Counter
from functools import lru_cache
import json
import os
from pathlib import Path
import re

from .assembly_local import compose, unit, vec
from .environment_glb import vector
from .world_scene_pages import Page, load, write, filename, require

EXCLUDE=re.compile(r"foliage|lighting|audio|vfx|gameplay|contract|closed|lod",re.I)
STRUCTURAL=re.compile(r"cave|bottom_room|bottom_hull|mininggallery|entrance|interior|_int\.|_internal|ecolab029",re.I)

def select(report):
    require(report["schema"]=="ai3d.underground-opening-audit.v1","Invalid audit")
    rows=[r for r in report["records"] if r["group"]=="unclassified_underground"
          and not EXCLUDE.search(Path(r["package"]).name)
          and STRUCTURAL.search(Path(r["package"]).name)
          and r["counts"].get("overlapping_placements",0)>0]
    return sorted(rows,key=lambda r:(-r["counts"]["overlapping_placements"],r["actor"],r["package"]))

def field_context(report,field):
    """Follow the exact walker path, retaining siblings without large arrays."""
    parts=field.split(".")
    def unwrap(d):
        while d.get("status")=="struct":d=d["data"]
        return d
    def pick(fields,part):
        m=re.fullmatch(r"([^\[]+)\[(\d+)\](.*)",part)
        require(m is not None,"Unsupported field path")
        name,i,tail=m[1],int(m[2]),m[3]
        require(i<len(fields) and fields[i]["name"]==name,"Field identity mismatch")
        d=unwrap(fields[i]["data"])
        while tail:
            m=re.match(r"\[(\d+)\]",tail)
            require(m is not None and d.get("status")=="array","Expected array")
            d=unwrap(d["items"][int(m[1])]);tail=tail[m.end():]
        return d
    def compact(tag):
        d=unwrap(tag["data"])
        return dict(name=tag["name"],property_type=tag["property_type"],
                    data=d if d.get("status") not in ("array","struct_fields") else
                    dict(status=d["status"],count=d.get("count")))
    d=pick(report["properties"],parts[0]);context=[]
    for part in parts[1:]:
        require(d.get("status")=="struct_fields","Expected struct fields")
        fields=d["fields"]
        context.append(dict(field=part,siblings=[compact(t) for t in fields]))
        d=pick(fields,part)
    return dict(value=d,context=context)

def build(audit_path,scene_path,local_dir,definitions_dir,primary_dir,output,facilities=False):
    rows=select(load(audit_path));scene=load(scene_path)
    local=load(local_dir/"index.json");defs=load(definitions_dir/"index.json")
    index=load(primary_dir/"index.json")
    require(scene["schema"]=="ai3d.world-scene-candidate-index.v1" and
            local["schema"]=="ai3d.world-assembly-local-batch.v1" and
            defs["schema"]=="ai3d.unreal-block-definition-batch.v1" and
            index["schema"]=="ai3d.world-preview-pages.v1" and
            local["engine"]==defs["engine"],"Invalid input indexes")
    facility_groups=[]
    if facilities:
        from .facility_catalog import catalog
        facility_rows,facility_groups=catalog(scene,local)
        selected={(r["actor"],r["package"]):r for r in rows}
        for r in facility_rows:selected[r["actor"],r["package"]]=r
        rows=list(selected.values())
    facility_by={g["id"]:g for g in facility_groups}
    roots={r["actor"]:(c["x"],c["y"],r) for c in scene["cells"] for r in c["roots"]}
    cells={(c["x"],c["y"]):c for c in index["cells"]}
    local_by={r["package"]:r for r in local["packages"]}
    defs_by={r["asset_path"]:r for r in defs["records"]}
    meshes=index["meshes"];by_path={m["mesh_path"]:i for i,m in meshes.items()}
    require(len(by_path)==len(meshes),"Duplicate mesh paths")
    require(set(by_path)<=set(local["mesh_paths"]),"Mesh library identity mismatch")
    @lru_cache(maxsize=8)
    def definition(path):
        entry=defs_by[path];name=filename(entry["file"],r"definition_\d+\.json")
        d=load(definitions_dir/name)
        require(d["schema"]=="ai3d.unreal-block-definition-inspection.v1" and d["summary"]["asset_path"]==path,"Definition mismatch")
        return d
    @lru_cache(maxsize=8)
    def placements(path,name):
        filename(name,r"local_\d+\.json")
        require(local_by[path]["file"]==name,"Local identity mismatch")
        d=load(local_dir/name)
        require(d["schema"]=="ai3d.assembly-local-preview.v1" and d["package"]==path,"Package mismatch")
        return d["placements"]
    output.mkdir();(output/"pages").mkdir();(output/"meshes").mkdir()
    # Preserve the original primary overview/detail pages without rebuilding.
    for ident in index["pages"]:
        filename(ident,r"(?:overview|c\d{4}p\d{4})")
        os.link(primary_dir/"pages"/(ident+".json"),output/"pages"/(ident+".json"))
    for ident in meshes:
        filename(ident,r"m\d{5}")
        os.link(primary_dir/"meshes"/(ident+".json"),output/"meshes"/(ident+".json"))
    next_id=1;totals=Counter();records=[]
    for n,r in enumerate(rows,1):
        x,y,root=roots[r["actor"]]
        require(root["definition"]==r["definition"] and root["position_m"]==r["root_position_m"],"Root identity mismatch")
        dep=[p for p in scene["definitions"][r["definition"]]["packages"] if p["package"]==r["package"]]
        require(len(dep)==1 and dep[0]["primary_candidate"]==r.get("primary_candidate",False) and dep[0]["local_file"]==r["local_file"],"Dependency mismatch")
        dep=dep[0];d=definition(r["definition"]);contexts=[]
        for link in r["dependency_links"]:
            for field in link["fields"]:
                try:
                    ctx=field_context(d,field)
                    require(ctx["value"].get("path")==link["object_path"],"Reference identity mismatch")
                    contexts.append(dict(field=field,**ctx))
                except (KeyError,IndexError,TypeError,ValueError) as e:
                    contexts.append(dict(field=field,error=str(e)))
                    totals["dependency_context_errors"]+=1
        rt=(vec(root["position_m"],3),unit(root["rotation_xyzw"]),vec(root["scale"],3))
        ids=[];counts=Counter();page=Page()
        def save(page):
            nonlocal next_id
            while True:
                ident=f"c9999p{next_id:04}";next_id+=1
                require(next_id<=10000,"Candidate page budget exceeded")
                if ident not in index["pages"]:break
            write(output/"pages"/(ident+".json"),page.data())
            ids.append(ident)
            index["pages"][ident]=dict(placements=len(page.rows),meshes=len(page.ids),
                draw_triangles=page.draw,candidate=True,facility_id=r.get("facility_id"),
                label=f"Candidate {n}: {Path(r['package']).stem} (part {len(ids)})")
        if r["local_file"]:
            ps=placements(r["package"],r["local_file"])
            require(len(ps)==dep["placements"],"Placement count mismatch")
            for p in ps:
                counts["source_placements"]+=1
                ident=by_path.get(p["mesh_path"])
                if ident is None:counts["missing_mesh"]+=1;continue
                try:
                    pos,rot,scale=compose(rt,(vec(p["position_m"],3),unit(p["rotation_xyzw"]),vec(p["scale"],3)))
                    require(vector(pos,3) and vector(rot,4) and vector(scale,3) and all(0<v<=1000 for v in scale),"Invalid transform")
                except (ValueError,KeyError,TypeError):
                    counts["transform_rejected"]+=1;continue
                row=dict(mesh=ident,position_m=pos,rotation_xyzw=rot,scale=scale)
                if not page.add(row,meshes[ident]):
                    if page.rows:save(page);page=Page()
                    if not page.add(row,meshes[ident]):counts["page_budget_omission"]+=1;continue
                counts["paged_placements"]+=1
            if page.rows:save(page)
        if not r.get("primary_candidate",False):cells[x,y]["pages"].extend(ids)
        if r.get("facility_id"):facility_by[r["facility_id"]]["page_ids"].extend(ids)
        totals.update(counts)
        records.append(dict(number=n,actor=r["actor"],definition=r["definition"],package=r["package"],
            root_cell=[x,y],root_position_m=r["root_position_m"],page_ids=ids,counts=dict(counts),
            activation_resolved=False,dependency_contexts=contexts))
        print(f"[{n}/{len(rows)}] cell ({x},{y}) {Path(r['package']).name}: {len(ids)} pages, {counts['paged_placements']} placements",flush=True)
    summary=dict(associations=len(rows),candidate_pages=sum(len(r["page_ids"]) for r in records),**dict(totals))
    index["summary"]["underground_candidates"]=summary
    if facilities:
        index["facilities"]=facility_groups
        summary["facility_groups"]=len(facility_groups)
        summary["facility_groups_with_pages"]=sum(bool(g["page_ids"]) for g in facility_groups)
        write(output/"facility_report.json",dict(schema="ai3d.facility-candidates.v1",activation_resolved=False,groups=facility_groups))
    write(output/"index.json",index)
    write(output/"candidate_report.json",dict(schema="ai3d.underground-candidate-pages.v1",
        summary=summary,activation_resolved=False,placement_resolved=False,records=records))
    print(json.dumps(summary,indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("audit","scene","local","definitions","world-pages","output"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--provisional",required=True,action="store_true")
    p.add_argument("--authorized",required=True,action="store_true")
    p.add_argument("--facilities",action="store_true",help="Include named facility packages regardless of opening overlap")
    a=p.parse_args();build(a.audit,a.scene,a.local,a.definitions,a.world_pages,a.output,a.facilities)
if __name__=="__main__":main()
