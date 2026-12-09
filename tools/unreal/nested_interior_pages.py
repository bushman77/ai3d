"""Append isolated geological interior candidates, never auto-stream variants."""
import argparse
from collections import Counter
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
from .assembly_local import compose, unit, vec
from .environment_glb import make_preview, vector
from .world_scene_pages import (Page, load, write, filename, require, encode,
                                MAX_JSON, MAX_VERTICES, MAX_INDICES)
from .local_world_probe import digest
from .nested_registration import eligible, transform

GEO=re.compile(r"CB_Ecolab_Geological_(\d+)\.")
def station_number(definition):
    m=GEO.search(definition)
    return m[1] if m else None

def geometry_layer(package, number):
    # Explicit narrow candidate policy. Do not mix gameplay/faction/LOD layers.
    stem=Path(package).stem
    return bool(re.fullmatch(r"SE_Ecolab_Geological_"+number+
                             r"(?:_Art(?:_\d+)?|_Cave_\d+|_Props(?:_\d+)?|_Foliage)?",stem,re.I))

def groups(reg):
    seen={}
    for row in reg["records"]:
        n=station_number(row["definition"])
        if not n:continue
        # Exact transform and definition identity only; no tolerance merging.
        key=(row["top_actor"],row["definition"],tuple(row["position_m"]),
             tuple(row["rotation_xyzw"]),tuple(row["scale"]))
        if key not in seen:
            seen[key]=dict(row,provenance=[row["chain"]],station=n)
        else:
            require(seen[key]["packages"]==row["packages"],"duplicate dependency mismatch")
            seen[key]["provenance"].append(row["chain"])
    return list(seen.values())

def reflect_mesh(mesh,signs):
    require(len(signs)==3 and all(v in (-1,1) for v in signs),"Invalid reflection")
    # Preview meshes contain local positions and triangle indices. Correct
    # winding for an odd reflection, while keeping the original mesh intact.
    result=dict(mesh,positions=[v*signs[i%3] for i,v in enumerate(mesh["positions"])],
                indices=list(mesh["indices"]))
    if math.prod(signs)<0:
        for i in range(0,len(result["indices"]),3):
            result["indices"][i+1],result["indices"][i+2]=result["indices"][i+2],result["indices"][i+1]
    return result

def build(registration,local_dir,library_dir,world_dir,output,extra_libraries=()):
    reg=load(registration);local=load(local_dir/"index.json");lib=load(library_dir/"index.json")
    index=load(world_dir/"index.json")
    require(reg["schema"]=="ai3d.nested-world-registration.v1" and
            local["schema"]=="ai3d.world-assembly-local-batch.v1" and
            lib["schema"]=="ai3d.world-preview-mesh-library.v1" and
            lib["engine"]==local["engine"] and lib["lod"]==0 and
            index["schema"]=="ai3d.world-preview-pages.v1","invalid indexes")
    require(not any(p.get("nested_interior") for p in index["pages"].values()),"use base world library")
    selected=groups(reg);require(selected,"no geological candidates")
    local_by={r["package"]:r for r in local["packages"]}
    require(len(local_by)==len(local["packages"]),"duplicate package")
    @lru_cache(maxsize=12)
    def placements(path,name):
        require(local_by[path]["file"]==name,"local file mismatch")
        d=load(local_dir/filename(name,r"local_\d+\.json"))
        require(d["schema"]=="ai3d.assembly-local-preview.v1" and d["package"]==path,"local identity mismatch")
        return d["placements"]
    def layers(row):
        return [p for p in row["packages"] if p["local_file"] and p["placements"] and
                eligible(p["roles"]) and geometry_layer(p["package"],row["station"])]
    wanted=set()
    for row in selected:
        for p in layers(row):
            ps=placements(p["package"],p["local_file"])
            require(len(ps)==p["placements"],"placement count mismatch")
            wanted.update(x["mesh_path"] for x in ps)
    require(wanted<=set(local["mesh_paths"]),"unknown mesh reference")
    meshes=index["meshes"];by_path={m["mesh_path"]:i for i,m in meshes.items() if not m.get("block_landscape")}
    records={}
    for directory in (library_dir,*extra_libraries):
        library=lib if directory==library_dir else load(directory/"index.json")
        require(library["schema"]==lib["schema"] and library["engine"]==lib["engine"] and library["lod"]==0,"Extra library mismatch")
        entries={r["mesh_path"]:r for r in library["records"]}
        require(len(entries)==len(library["records"]),"duplicate mesh export")
        for path,r in entries.items():
            if path not in records or records[path][0]["status"]!="exported":
                records[path]=(r,directory)
    output.mkdir();(output/"pages").mkdir();(output/"meshes").mkdir()
    for ident in index["pages"]:
        filename(ident,r"(?:overview|c\d{4}p\d{4})")
        os.link(world_dir/"pages"/(ident+".json"),output/"pages"/(ident+".json"))
    for ident in meshes:
        filename(ident,r"m\d{5}")
        os.link(world_dir/"meshes"/(ident+".json"),output/"meshes"/(ident+".json"))
    for name in ("candidate_report.json","facility_report.json","block_landscape_report.json","supplemental_report.json"):
        if (world_dir/name).exists():os.link(world_dir/name,output/name)
    totals=Counter();errors=[];next_mesh=max((int(i[1:]) for i in meshes),default=0)+1
    for path in sorted(wanted-set(by_path)):
        r,directory=records.get(path,(None,None))
        if not r or r["status"]!="exported":
            errors.append(dict(mesh_path=path,issue="missing_export"));continue
        try:
            d=make_preview(directory/filename(r["file"],r"mesh_\d+\.glb"),"ai3d-unreal",position=[0,0,0])
            require(len(d["meshes"])==1,"unexpected mesh count")
            m=d["meshes"][0];require(next_mesh<=99999,"mesh id exhausted")
            ident=f"m{next_mesh:05}";m["id"]=ident;raw=encode(m)
            v=len(m["positions"])//3;i=len(m["indices"])
            require(v<=MAX_VERTICES and i<=MAX_INDICES and len(raw)<MAX_JSON-4096,"mesh exceeds page budget")
            lo,hi=d["local_bounds_m"]
            with (output/"meshes"/(ident+".json")).open("xb") as f:f.write(raw)
            meshes[ident]=dict(vertices=v,indices=i,bytes=len(raw),span_m=math.dist(lo,hi),mesh_path=path)
            by_path[path]=ident;next_mesh+=1;totals["new_meshes"]+=1
        except (ValueError,KeyError,TypeError,OSError) as e:errors.append(dict(mesh_path=path,issue=str(e)))
    totals["required_meshes"]=len(wanted);totals["unavailable_meshes"]=len(wanted-set(by_path))
    variants={}
    def positive_placement(mid,s):
        nonlocal next_mesh
        signs=tuple(-1 if v<0 else 1 for v in s)
        if signs==(1,1,1):return mid,s
        require(local.get("mirrored_scale_enabled"),"Signed local composition not enabled")
        key=(mid,signs)
        if key not in variants:
            require(next_mesh<=99999,"mesh id exhausted")
            source=load(output/"meshes"/(mid+".json"))
            require(source["id"]==mid,"Source mesh identity mismatch")
            variant=reflect_mesh(source,signs)
            ident=f"m{next_mesh:05}";variant["id"]=ident
            raw=encode(variant)
            require(len(raw)<MAX_JSON-4096,"Reflected mesh exceeds page budget")
            with (output/"meshes"/(ident+".json")).open("xb") as f:f.write(raw)
            meshes[ident]=dict(meshes[mid],bytes=len(raw),reflection_source_mesh=mid,reflection_axes=list(signs))
            variants[key]=ident;next_mesh+=1
            totals["reflected_mesh_variants"]+=1
        return variants[key],[abs(v) for v in s]
    facilities=index.setdefault("facilities",[]);next_page=1;reports=[]
    for n,row in enumerate(selected,1):
        ident=f"nested_geo_{n:04}";require(not any(g["id"]==ident for g in facilities),"facility id exists")
        rt=transform(row);counts=Counter();ids=[];package_reports=[]
        # Art and cave before props and foliage for the existing viewer budget.
        deps=sorted(layers(row),key=lambda p:("_Foliage" in p["package"],"_Props" in p["package"],p["package"]))
        for dep in deps:
            c=Counter();part=[];page=Page()
            def save(page):
                nonlocal next_page
                while True:
                    prefix=9800+(next_page-1)//9999
                    require(prefix<9900,"nested page id exhausted")
                    pid=f"c{prefix:04}p{(next_page-1)%9999+1:04}";next_page+=1
                    if pid not in index["pages"]:break
                write(output/"pages"/(pid+".json"),page.data())
                index["pages"][pid]=dict(placements=len(page.rows),meshes=len(page.ids),
                    draw_triangles=page.draw,candidate=True,nested_interior=True,facility_id=ident,
                    label="Interior: "+Path(dep["package"]).stem)
                ids.append(pid);part.append(pid)
            for p in placements(dep["package"],dep["local_file"]):
                c["source_placements"]+=1;mid=by_path.get(p["mesh_path"])
                if mid is None:c["missing_mesh"]+=1;continue
                try:
                    t,q,s=compose(rt,(vec(p["position_m"],3),unit(p["rotation_xyzw"]),vec(p["scale"],3)))
                    require(vector(t,3) and vector(q,4) and vector(s,3) and all(0<abs(v)<=1000 for v in s),"unsupported transform")
                    mirrored=any(v<0 for v in s)
                    mid,s=positive_placement(mid,s)
                except (ValueError,TypeError,KeyError):c["transform_rejected"]+=1;continue
                item=dict(mesh=mid,position_m=t,rotation_xyzw=q,scale=s)
                if not page.add(item,meshes[mid]):
                    if page.rows:save(page);page=Page()
                    if not page.add(item,meshes[mid]):c["page_budget_omission"]+=1;continue
                c["paged_placements"]+=1
                if mirrored:c["mirrored_paged_placements"]+=1
            if page.rows:save(page)
            require(c["source_placements"]==sum(c[k] for k in ("missing_mesh","transform_rejected","page_budget_omission","paged_placements")),"placement accounting mismatch")
            counts.update(c);package_reports.append(dict(package=dep["package"],page_ids=part,counts=dict(c)))
        pos=row["position_m"]
        g=dict(id=ident,label=f"Nested Geological {row['station']} · ({pos[0]:.0f}, {pos[1]:.0f})",
            root_position_m=pos,actor=row["actor"],definition=row["definition"],page_ids=ids,
            packages=deps,activation_resolved=False,nested_interior=True)
        facilities.append(g)
        reports.append(dict(**g,top_actor=row["top_actor"],provenance=row["provenance"],counts=dict(counts),package_reports=package_reports))
        totals.update(counts);totals["isolated_facilities"]+=1;totals["interior_pages"]+=len(ids)
        print(g["label"],len(ids),"pages",counts["paged_placements"],"placements",flush=True)
    totals["duplicate_registrations_collapsed"]=sum(len(r["provenance"])-1 for r in selected)
    index["summary"]["nested_geological_candidates"]=dict(totals)
    write(output/"index.json",index)
    write(output/"nested_interior_report.json",dict(schema="ai3d.nested-interior-pages.v1",summary=dict(totals),
        records=reports,mesh_errors=errors,activation_resolved=False,placement_resolved=False))
    return dict(totals)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("registration","local","mesh-library","world-pages","output"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--extra-mesh-library",type=Path,action="append",default=[])
    p.add_argument("--base-poi",type=Path);p.add_argument("--output-poi",type=Path)
    p.add_argument("--authorized",required=True,action="store_true")
    a=p.parse_args();require(bool(a.base_poi)==bool(a.output_poi),"both POI paths required")
    poi=None
    if a.base_poi:
        require(not a.output_poi.exists(),"POI output exists")
        poi=load(a.base_poi)
        require(poi["schema"]=="ai3d.world-poi-candidates.v1" and poi["page_index_sha256"]==digest(a.world_pages/"index.json"),"POI mismatch")
    summary=build(a.registration,a.local,a.mesh_library,a.world_pages,a.output,a.extra_mesh_library)
    if poi is not None:
        poi["page_index_sha256"]=digest(a.output/"index.json");write(a.output_poi,poi)
    print(json.dumps(summary,indent=2))
if __name__=="__main__":main()
