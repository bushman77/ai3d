"""Append native landscape components to one explicitly selected nested facility."""
import argparse
import base64
import json
import math
import os
from pathlib import Path
import struct
from .block_landscape_registration import template
from .block_landscape_pages import geometry
from .nested_interior_pages import groups
from .nested_registration import transform, eligible
from .world_scene_pages import Page,load,write,filename,require,encode
from .local_world_probe import digest
from .underground_audit import transform_bounds

def build(samples,visibility,registration,world,output,facility_id,step=1):
    a,v,r=map(load,(samples,visibility,registration))
    require(a["schema"]=="ai3d.block-heightmap-audit.v1" and a["samples_included"] and a["summary"]["height_data_decoded"],"invalid samples")
    require(v["schema"]=="ai3d.block-visibility-component-candidates.v1" and v["summary"]["component_rectangles_resolved"] and v["engine"]==a["engine"],"invalid masks")
    require(r["schema"]=="ai3d.nested-world-registration.v1","invalid nested registration")
    require(1<=step<=16,"invalid step")
    index=load(world/"index.json")
    require(index["schema"]=="ai3d.world-preview-pages.v1","invalid library")
    g=next((g for g in index["facilities"] if g["id"]==facility_id and g.get("nested_interior")),None)
    require(g is not None,"unknown nested facility")
    require(not any(index["pages"][pid].get("nested_landscape") for pid in g["page_ids"]),"facility already has landscape")
    matches=[row for row in groups(r) if row["actor"]==g["actor"] and row["definition"]==g["definition"] and row["position_m"]==g["root_position_m"]]
    require(len(matches)==1,"facility registration identity ambiguous")
    row=matches[0];root,q,s=transform(row)
    deps={p["package"] for p in row["packages"] if eligible(p["roles"])}
    levels=a["levels"];require(len(levels)>0 and len({l["package"] for l in levels})==len(levels),"duplicate or empty levels")
    require(all(l["package"] in deps for l in levels),"sample package not linked to selected facility")
    masks={}
    for l in v["levels"]:
        for c in l["components"]:
            m=c["local_mask"];require(m["status"]=="decoded_component_candidate" and c["component"] not in masks,"invalid mask")
            masks[c["component"]]=m
    expected={c["component"] for l in levels for c in l["components"] if c["visibility_name_candidates"]}
    require(expected==set(masks) and len(masks)==v["summary"]["decoded_component_masks"],"mask identity mismatch")
    prepared=[];masked=0;omitted=0
    for l in levels:
        plan=template(l,masks);require(plan["complete"],"landscape template incomplete: "+json.dumps(plan["issues"]))
        by={c["component"]:c for c in l["components"]}
        for c in sorted(plan["components"],key=lambda c:(math.floor(c["section_xy"][1]/(4*(c["logical_side"]-1))),math.floor(c["section_xy"][0]/(4*(c["logical_side"]-1))),c["section_xy"][1],c["section_xy"][0])):
            ident=c["component"];audit=by[ident]["sample_audit"];n=c["logical_side"]
            raw=base64.b64decode(audit["samples_u16le_base64"],validate=True)
            require(len(raw)==2*n*n,"height sample length")
            values=struct.unpack("<"+"H"*(n*n),raw)
            require(min(values)==audit["min_encoded"] and max(values)==audit["max_encoded"],"height range mismatch")
            mask=base64.b64decode(masks[ident]["values_base64"],validate=True) if ident in masks else None
            vertices,indices,holes=geometry(c,raw,mask,step)
            omitted+=holes
            if not indices:masked+=1;continue
            prepared.append((l["package"],c,vertices,indices))
    require(prepared,"no landscape geometry")
    output.mkdir();(output/"pages").mkdir();(output/"meshes").mkdir()
    for kind,pattern in (("pages",r"(?:overview|c\d{4}p\d{4})"),("meshes",r"m\d{5}")):
        for ident in index[kind]:
            filename(ident,pattern);os.link(world/kind/(ident+".json"),output/kind/(ident+".json"))
    for path in world.glob("*_report.json"):os.link(path,output/path.name)
    meshes=index["meshes"];next_mesh=max(int(mid[1:]) for mid in meshes)+1
    next_page=1;page=Page();page_ids=[];records=[];boxes=[]
    def save():
        nonlocal next_page,page
        while f"c9799p{next_page:04}" in index["pages"]:next_page+=1
        require(next_page<=9999,"page IDs exhausted")
        pid=f"c9799p{next_page:04}";next_page+=1
        write(output/"pages"/(pid+".json"),page.data())
        index["pages"][pid]=dict(placements=len(page.rows),meshes=len(page.ids),draw_triangles=page.draw,candidate=True,nested_interior=True,nested_landscape=True,facility_id=facility_id,label="Interior: SE_Ecolab_Geological_"+row["station"]+"_Art")
        page_ids.append(pid);page=Page()
    for package,c,vertices,indices in prepared:
        require(next_mesh<=99999,"mesh IDs exhausted")
        mid=f"m{next_mesh:05}";next_mesh+=1
        m=dict(id=mid,positions=vertices,indices=indices,color=[.58,.65,.46])
        raw=encode(m);(output/"meshes"/(mid+".json")).write_bytes(raw)
        meshes[mid]=dict(vertices=len(vertices)//3,indices=len(indices),bytes=len(raw),span_m=math.dist(*c["bounds_m"]),mesh_path=c["component"],nested_landscape=True)
        placement=dict(mesh=mid,position_m=root,rotation_xyzw=q,scale=s)
        if len(page.rows)>=16 or not page.add(placement,meshes[mid]):
            require(page.rows,"single landscape component exceeds budget")
            save();require(page.add(placement,meshes[mid]),"single landscape component exceeds budget")
        records.append(dict(package=package,component=c["component"],mesh_id=mid,triangles=len(indices)//3))
        boxes.append(transform_bounds(c["bounds_m"],(root,q,s)))
    if page.rows:save()
    g["page_ids"].extend(page_ids)
    summary=dict(facility_id=facility_id,components=len(prepared),fully_masked_components=masked,omitted_quads=omitted,pages=len(page_ids),triangles=sum(r["triangles"] for r in records),sample_step=step,world_bounds_m=[ [min(b[0][i] for b in boxes) for i in range(3)],[max(b[1][i] for b in boxes) for i in range(3)] ])
    index["summary"]["nested_landscape_preview"]=summary
    write(output/"index.json",index)
    write(output/"nested_landscape_report.json",dict(summary=summary,records=records,page_ids=page_ids,placement_resolved=False,activation_resolved=False))
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("samples","visibility","registration","world-pages","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--facility",required=True);p.add_argument("--step",type=int,default=1)
    p.add_argument("--base-poi",type=Path);p.add_argument("--output-poi",type=Path)
    p.add_argument("--authorized",action="store_true",required=True)
    a=p.parse_args();require(bool(a.base_poi)==bool(a.output_poi),"both POI paths required")
    poi=None
    if a.base_poi:
        require(not a.output_poi.exists(),"POI output exists")
        poi=load(a.base_poi);require(poi["schema"]=="ai3d.world-poi-candidates.v1" and poi["page_index_sha256"]==digest(a.world_pages/"index.json"),"POI mismatch")
    summary=build(a.samples,a.visibility,a.registration,a.world_pages,a.output,a.facility,a.step)
    if poi is not None:
        poi["page_index_sha256"]=digest(a.output/"index.json");write(a.output_poi,poi)
    print(json.dumps(summary,indent=2))

if __name__=="__main__":main()
