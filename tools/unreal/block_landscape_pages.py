"""Build a focused, opt-in landscape preview in a copy of the world-page library.

Source sample values are unchanged. Coarse mask omission is conservative and
preview-only. Existing geometry, facilities and overview are retained.
"""
import argparse
import base64
from collections import Counter
import json
import math
import os
from pathlib import Path
import struct

from .assembly_local import rotate,unit,vec
from .block_landscape_registration import template
from .world_scene_pages import Page,load,write,filename,require,encode

def geometry(row,raw,mask,step):
    n=row["logical_side"]
    require(2<=n<=256 and len(raw)==2*n*n and (mask is None or len(mask)==n*n),"sample dimensions")
    require(type(step) is int and 1<=step<=16,"invalid step")
    heights=struct.unpack("<"+"H"*(n*n),raw)
    axis=list(range(0,n-1,step))+[n-1]
    t,q,s=row["root_transform"];sx,sy=row["section_xy"]
    vertices=[]
    for y in axis:
        for x in axis:
            v=[(sx+x)*s[0],(sy+y)*s[1],(heights[y*n+x]-32768)/128*s[2]]
            vertices.extend(a+b for a,b in zip(t,rotate(q,v)))
    indices=[];omitted=0;w=len(axis)
    for j in range(w-1):
        for i in range(w-1):
            # Conservative preview: any masked native sample in the coarse
            # quad omits it; no bridging over known opening candidates.
            if mask is not None and any(max(mask[y*n+axis[i]:y*n+axis[i+1]+1])>=128 for y in range(axis[j],axis[j+1]+1)):
                omitted+=1;continue
            a=j*w+i;b=a+1;c=a+w;d=c+1
            indices.extend((a,b,c,b,d,c))
    return vertices,indices,omitted

def coverage_inventory(registration,selected,all_primary):
    """Account for every linked instance, including withheld variants."""
    placements=registration["placements"]
    def key(p):return (p["actor"],p["package"])
    chosen={key(p) for p in selected}
    require(len(chosen)==len(selected) and len({key(p) for p in placements})==len(placements),"duplicate landscape instance")
    eligible=[p for p in placements if p["classification"]=="primary_candidate" and p["status"]=="provisional_bounds"]
    if all_primary:require(chosen=={key(p) for p in eligible},"incomplete primary selection")
    require(chosen<={key(p) for p in eligible},"unexpected selection")
    withheld=[dict(actor=p["actor"],package=p["package"],classification=p["classification"],status=p["status"],
        component_count=p.get("component_count"),reason=("outside_focus" if p["status"]=="provisional_bounds" and p["classification"]=="primary_candidate" else "nonprimary_variant" if p["status"]=="provisional_bounds" else p["status"]))
        for p in placements if key(p) not in chosen]
    return dict(linked_instances=len(placements),eligible_primary_instances=len(eligible),
        eligible_primary_components=sum(p["component_count"] for p in eligible),
        selected_instances=len(selected),selected_components=sum(p["component_count"] for p in selected),
        withheld_instances=len(withheld),withheld_reasons=dict(Counter(p["reason"] for p in withheld)),withheld=withheld)

def build(samples_path,visibility_path,registration_path,world_dir,output,step,all_primary=False):
    a=load(samples_path);v=load(visibility_path);r=load(registration_path)
    require(a["schema"]=="ai3d.block-heightmap-audit.v1" and a["samples_included"] and a["summary"]["height_data_decoded"],"invalid sample report")
    require(v["schema"]=="ai3d.block-visibility-component-candidates.v1" and v["summary"]["component_rectangles_resolved"] and a["engine"]==v["engine"],"invalid visibility report")
    require(r["schema"]=="ai3d.block-landscape-registration-plan.v1","invalid registration")
    masks={c["component"]:c["local_mask"] for l in v["levels"] for c in l["components"]}
    planned={t["package"]:t for t in r["templates"]}
    levels={l["package"]:l for l in a["levels"]}
    require(set(levels)==set(planned),"template inventory changed")
    selected=[p for p in (r["placements"] if all_primary else r["nearby"]) if p["classification"]=="primary_candidate" and p["status"]=="provisional_bounds"]
    require(bool(selected),"no primary landscape candidates")
    coverage=coverage_inventory(r,selected,all_primary)
    packages={p["package"] for p in selected}
    for k in packages:require(encode(template(levels[k],masks,r.get("root_relative_offsets")))==encode(planned[k]),"registration template changed: "+k)
    index=load(world_dir/"index.json")
    require(index["schema"]=="ai3d.world-preview-pages.v1","invalid page library")
    require(not any(p.get("block_landscape") for p in index["pages"].values()),"use original world pages, not a previous landscape preview")
    require(not output.exists(),"output exists")
    output.mkdir();(output/"pages").mkdir();(output/"meshes").mkdir()
    for ident in index["pages"]:
        filename(ident,r"(?:overview|c\d{4}p\d{4})")
        os.link(world_dir/"pages"/(ident+".json"),output/"pages"/(ident+".json"))
    for ident in index["meshes"]:
        filename(ident,r"m\d{5}")
        os.link(world_dir/"meshes"/(ident+".json"),output/"meshes"/(ident+".json"))
    if (world_dir/"facility_report.json").exists():
        os.link(world_dir/"facility_report.json",output/"facility_report.json")
    report=load(world_dir/"candidate_report.json") if (world_dir/"candidate_report.json").exists() else dict(schema="ai3d.underground-candidate-pages.v1",records=[],summary={})
    cells={(c["x"],c["y"]):c for c in index["cells"]}
    meshes=index["meshes"];ids={};counts=Counter();records=[]
    next_mesh=max((int(i[1:]) for i in meshes),default=0)+1
    next_page=1
    for k in sorted(packages):
        t=planned[k];by={c["component"]:c for c in levels[k]["components"]}
        for row in t["components"]:
            ident=row["component"];c=by[ident];audit=c["sample_audit"];n=row["logical_side"]
            raw=base64.b64decode(audit["samples_u16le_base64"],validate=True)
            require(len(raw)==2*n*n,"sample length")
            vals=struct.unpack("<"+"H"*(n*n),raw)
            require(min(vals)==audit["min_encoded"] and max(vals)==audit["max_encoded"],"sample range mismatch")
            mask=base64.b64decode(masks[ident]["values_base64"],validate=True) if ident in masks else None
            vertices,indices,omitted=geometry(row,raw,mask,step if n>32 else 1)
            counts["masked_preview_quads"]+=omitted
            if not indices:
                ids[ident]=None;counts["fully_masked_components"]+=1;continue
            require(next_mesh<=99999,"mesh id exhausted")
            mid=f"m{next_mesh:05}";next_mesh+=1
            m=dict(id=mid,positions=vertices,indices=indices,color=[.58,.65,.46])
            rawmesh=encode(m);(output/"meshes"/(mid+".json")).write_bytes(rawmesh)
            meshes[mid]=dict(vertices=len(vertices)//3,indices=len(indices),bytes=len(rawmesh),
                span_m=math.dist(*row["bounds_m"]),mesh_path=ident,block_landscape=True)
            ids[ident]=mid;counts["landscape_meshes"]+=1
    for number,p in enumerate(selected,1):
        if number%25==0 or number==len(selected):print(f"[{number}/{len(selected)}] landscape instances",flush=True)
        root=vec(p["root_position_m"],3);q=unit(p["root_rotation_xyzw"]);s=vec(p["root_scale"],3)
        require(all(0<x<=1000 for x in s),"invalid block scale")
        key=tuple(math.floor(x/1016) for x in root[:2])
        if key not in cells:
            cells[key]=dict(x=key[0],y=key[1],pages=[],summary={});index["cells"].append(cells[key])
        page=Page();page_ids=[]
        def save():
            nonlocal next_page
            while f"c9998p{next_page:04}" in index["pages"]:next_page+=1
            require(next_page<=9999,"landscape page ids exhausted")
            pid=f"c9998p{next_page:04}";next_page+=1
            write(output/"pages"/(pid+".json"),page.data())
            index["pages"][pid]=dict(placements=len(page.rows),meshes=len(page.ids),draw_triangles=page.draw,
                candidate=True,block_landscape=True,label="Block landscape: "+Path(p["package"]).stem)
            cells[key]["pages"].append(pid);page_ids.append(pid);counts["landscape_pages"]+=1
        for c in sorted(planned[p["package"]]["components"],key=lambda c:(math.floor(c["section_xy"][1]/(4*(c["logical_side"]-1))),math.floor(c["section_xy"][0]/(4*(c["logical_side"]-1))),c["section_xy"][1],c["section_xy"][0])):
            mid=ids[c["component"]]
            if mid is None:counts["fully_masked_placements"]+=1;continue
            row=dict(mesh=mid,position_m=root,rotation_xyzw=q,scale=s)
            if len(page.rows)>=24 or not page.add(row,meshes[mid]):
                require(bool(page.rows),"single landscape exceeds budget")
                save();page=Page();require(page.add(row,meshes[mid]),"single landscape exceeds budget")
            counts["landscape_placements"]+=1
        if page.rows:save()
        records.append(dict(actor=p["actor"],definition=p["definition"],package=p["package"],page_ids=page_ids,
            root_cell=list(key),activation_resolved=False,block_landscape=True))
    require(counts["landscape_placements"]+counts["fully_masked_placements"]==coverage["selected_components"],"component coverage mismatch")
    index["summary"]["block_landscape_preview"]=dict(counts,selected_instances=len(selected),sample_step=step,focus_only=not all_primary,
        coverage={k:v for k,v in coverage.items() if k!="withheld"})
    report["records"].extend(records)
    write(output/"candidate_report.json",report)
    write(output/"index.json",index)
    write(output/"block_landscape_report.json",dict(schema="ai3d.block-landscape-preview.v1",summary=index["summary"]["block_landscape_preview"],records=records,withheld=coverage["withheld"],
        caveats=["Provisional world registration and threshold 128; conservative any-sample quad omission.",
                 "Existing base terrain is not modified; overlapping surfaces may remain.",
                 "Coarse preview, not native-resolution or original physics."]))
    print(json.dumps(index["summary"]["block_landscape_preview"],indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("samples","visibility","registration","world-pages","output"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--step",type=int,default=3)
    p.add_argument("--all-primary",action="store_true")
    p.add_argument("--authorized",required=True,action="store_true")
    a=p.parse_args();require(1<=a.step<=16,"invalid step")
    build(a.samples,a.visibility,a.registration,a.world_pages,a.output,a.step,a.all_primary)
if __name__=="__main__":main()
