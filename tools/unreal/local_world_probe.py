"""Index actual candidate placement bounds for local streaming and diagnosis.

No placement, terrain, activation or collision geometry is modified.
"""
import argparse
from collections import defaultdict, Counter
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re

BIN=128

def require(ok,msg):
    if not ok:raise ValueError(msg)
def load(path):
    return json.loads(path.read_bytes())
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def bin_range(lo,hi):
    return range(math.floor(lo/BIN),math.floor(hi/BIN)+1)

def coverage(box):
    lo,hi=box
    xs,ys=bin_range(lo[0],hi[0]),bin_range(lo[1],hi[1])
    # Huge formations get a conservative fallback box, not a truncated index.
    if len(xs)*len(ys)>256:return None
    return [(x,y) for x in xs for y in ys]

def build(directory):
    from .underground_audit import bounds,transform_bounds
    from .world_scene_pages import filename
    index=load(directory/"index.json")
    require(index["schema"]=="ai3d.world-preview-pages.v1","Invalid page library")
    @lru_cache(maxsize=None)
    def box(ident):
        filename(ident,r"m\d{5}")
        m=load(directory/"meshes"/(ident+".json"))
        require(m["id"]==ident and len(m["positions"])==3*index["meshes"][ident]["vertices"],"Mesh identity mismatch")
        return bounds(m["positions"])
    records={};bins=defaultdict(set);broad=[]
    # Index only world-cell detail pages, not overview duplicates or
    # facility-only copies of primary geometry.
    ids=sorted({i for c in index["cells"] for i in c["pages"] if i!="overview"})
    for number,ident in enumerate(ids,1):
        filename(ident,r"c\d{4}p\d{4}")
        p=load(directory/"pages"/(ident+".json"))
        require(len(p["placements"])==index["pages"][ident]["placements"],"Page count mismatch")
        lo=[math.inf]*3;hi=[-math.inf]*3;keys=set();wide=False
        for row in p["placements"]:
            a,b=transform_bounds(box(row["mesh"]),(row["position_m"],row["rotation_xyzw"],row["scale"]))
            require(all(math.isfinite(v) for v in a+b),"Non-finite bounds")
            lo=[min(x,y) for x,y in zip(lo,a)];hi=[max(x,y) for x,y in zip(hi,b)]
            if not wide:
                c=coverage((a,b))
                if c is None:wide=True;keys.clear()
                else:
                    keys.update(c)
                    if len(keys)>4096:wide=True;keys.clear()
        if not p["placements"]:continue
        records[ident]=dict(lo=lo,hi=hi,placements=len(p["placements"]))
        if wide:broad.append(ident)
        else:
            for k in keys:bins[k].add(ident)
        if number%20==0 or number==len(ids):print(f"[{number}/{len(ids)}] indexed {len(records)} detail pages",flush=True)
    return dict(schema="ai3d.local-page-spatial-index.v1",page_index_sha256=digest(directory/"index.json"),bin_m=BIN,
                pages=records,bins={f"{x},{y}":sorted(v) for (x,y),v in sorted(bins.items())},broad=broad,
                placement_resolved=False,runtime_activation_resolved=False)

def facility_bounds(directory,index):
    """Separate isolated-page bounds, never inserted into normal world bins.

    Group transformed instance AABBs by 8 m centre cells. This retains
    vertical locality even for pages spanning several floors.
    """
    from .underground_audit import bounds,transform_bounds
    from .world_scene_pages import filename
    @lru_cache(maxsize=None)
    def mesh_box(ident):
        filename(ident,r"m\d{5}")
        m=load(directory/"meshes"/(ident+".json"))
        require(m["id"]==ident and len(m["positions"])==3*index["meshes"][ident]["vertices"],"Mesh identity mismatch")
        return bounds(m["positions"])
    out={}
    for g in index.get("facilities",[]):
        if not g.get("nested_interior"):continue
        for ident in g["page_ids"]:
            require(ident not in out,"duplicate isolated page")
            filename(ident,r"c\d{4}p\d{4}")
            meta=index["pages"][ident]
            require(meta.get("nested_interior") and meta.get("facility_id")==g["id"],"facility page mismatch")
            p=load(directory/"pages"/(ident+".json"))
            require(len(p["placements"])==meta["placements"],"Page count mismatch")
            regions={}
            for row in p["placements"]:
                lo,hi=transform_bounds(mesh_box(row["mesh"]),(row["position_m"],row["rotation_xyzw"],row["scale"]))
                require(all(math.isfinite(v) for v in lo+hi),"Non-finite bounds")
                key=tuple(math.floor((a+b)/16) for a,b in zip(lo,hi))
                if key in regions:
                    a,b=regions[key];lo=[min(x,y) for x,y in zip(a,lo)];hi=[max(x,y) for x,y in zip(b,hi)]
                regions[key]=(lo,hi)
            require(regions,"empty facility page")
            lo=[min(a[i] for a,b in regions.values()) for i in range(3)]
            hi=[max(b[i] for a,b in regions.values()) for i in range(3)]
            out[ident]=dict(lo=lo,hi=hi,regions=[dict(lo=a,hi=b) for a,b in regions.values()])
    return out

def augment_facilities(directory,spatial):
    index=load(directory/"index.json")
    require(index["schema"]=="ai3d.world-preview-pages.v1","Invalid page library")
    require(spatial["schema"]=="ai3d.local-page-spatial-index.v1" and
            spatial["bin_m"]==BIN and spatial["page_index_sha256"]==digest(directory/"index.json"),"Spatial index mismatch")
    require(set(spatial["pages"])<=set(index["pages"]),"Unknown spatial page")
    result=dict(spatial,facility_pages=facility_bounds(directory,index))
    require(not set(result["facility_pages"])&set(spatial["pages"]),"isolated pages must not be world detail")
    return result

def distance(box,pos):
    return math.sqrt(sum(max(box["lo"][i]-pos[i],0,pos[i]-box["hi"][i])**2 for i in range(3)))

def nearby(index,pos,radius):
    ids=set(index["broad"])
    for x in bin_range(pos[0]-radius,pos[0]+radius):
        for y in bin_range(pos[1]-radius,pos[1]+radius):
            ids.update(index["bins"].get(f"{x},{y}",[]))
    return sorted((i for i in ids if distance(index["pages"][i],pos)<=radius),
                  key=lambda i:(distance(index["pages"][i],pos),i))

def column_pages(index,xy):
    """Conservative XY column query, independent of camera altitude."""
    ids=set(index["broad"])
    ids.update(index["bins"].get(f"{math.floor(xy[0]/BIN)},{math.floor(xy[1]/BIN)}",[]))
    return sorted(i for i in ids if all(index["pages"][i]["lo"][k]<=xy[k]<=index["pages"][i]["hi"][k] for k in (0,1)))

def isolated_diagnostics(directory,index,spatial,facility,pos):
    """Read only the selected facility; never alter its pages or activation."""
    if __package__:
        from .world_scene_pages import filename
    else:
        from world_scene_pages import filename
    g=next((g for g in index.get("facilities",[]) if g["id"]==facility),None)
    require(g is not None,"Unknown facility")
    boxes=spatial.get("facility_pages",{})
    rows=[];placements=defaultdict(list)
    for ident in g["page_ids"]:
        filename(ident,r"c\d{4}p\d{4}")
        meta=index["pages"][ident]
        b=boxes.get(ident) or spatial["pages"].get(ident)
        regions=b.get("regions",[b]) if b else []
        rows.append(dict(id=ident,label=meta.get("label",ident),placements=meta["placements"],
            distance_m=min((distance(r,pos) for r in regions),default=None),
            column_bounds_overlap=any(all(r["lo"][k]<=pos[k]<=r["hi"][k] for k in (0,1)) for r in regions),
            bounds_m={k:b[k] for k in ("lo","hi")} if b else None))
        page=load(directory/"pages"/(ident+".json"))
        require(len(page["placements"])==meta["placements"],"Page count mismatch")
        for n,r in enumerate(page["placements"]):
            q=tuple(r["rotation_xyzw"])
            # q and -q encode the same rotation; otherwise exact equality only.
            q=min(q,tuple(-v for v in q))
            key=(r["mesh"],tuple(r["position_m"]),q,tuple(r["scale"]))
            placements[key].append(dict(page_id=ident,placement_index=n))
    duplicates=[(k,refs) for k,refs in placements.items() if len(refs)>1]
    duplicates.sort(key=lambda item:math.dist(item[0][1],pos))
    examples=[dict(mesh_id=k[0],mesh_reference=index["meshes"][k[0]]["mesh_path"],
                  position_m=list(k[1]),distance_to_pivot_m=math.dist(k[1],pos),
                  occurrences=len(refs),references=refs[:20])
              for k,refs in duplicates[:30]]
    rows.sort(key=lambda r:(r["distance_m"] is None,r["distance_m"] or 0,r["id"]))
    return dict(id=facility,label=g["label"],pages=rows,total_pages=len(rows),
                exact_duplicate_groups=len(duplicates),
                redundant_exact_placements=sum(len(refs)-1 for k,refs in duplicates),
                duplicate_examples=examples,
                caveat="Bounds are conservative, not triangle intersections. Exact repeated transforms do not establish near-coplanar overlap or runtime activation.")

class LocalProbe:
    def __init__(self,spatial,scene,pages,terrain,masks):
        self.spatial=load(Path(spatial));self.scene=load(Path(scene));self.pages=pages;self.terrain=terrain;self.masks=masks
        require(self.spatial["schema"]=="ai3d.local-page-spatial-index.v1" and self.spatial["bin_m"]==BIN and
                self.spatial["page_index_sha256"]==digest(pages.directory/"index.json"),"Spatial index belongs to a different page library")
        require(self.scene["schema"]=="ai3d.world-scene-candidate-index.v1","Invalid scene")
        require(set(self.spatial["pages"])<=set(pages.index["pages"]),"Unknown spatial page")
        self.roots=[r for c in self.scene["cells"] for r in c["roots"]]
        p=pages.directory/"candidate_report.json"
        self.candidates=load(p)["records"] if p.exists() else []
        self.by_page={i:r for r in self.candidates for i in r["page_ids"]}
        self.page_cells={i:[c["x"],c["y"]] for c in pages.index["cells"] for i in c["pages"]}
    def probe(self,pos,radius,facility=None,floor_audit=False):
        require(len(pos)==3 and all(math.isfinite(v) and abs(v)<=1e6 for v in pos) and 10<=radius<=2000,"Invalid probe position or radius")
        t=self.terrain;span=(t.n-1)*t.spacing
        k=(math.floor(pos[0]/span),math.floor(pos[1]/span))
        surface=None
        if k in t.paths:
            x=min(t.n-1,max(0,round((pos[0]-k[0]*span)/t.spacing)))
            y=min(t.n-1,max(0,round((pos[1]-k[1]*span)/t.spacing)))
            surface=t.sample(k,x,y)
            surface["package"]=t.metadata.get(k,{}).get("package")
            surface["player_minus_native_m"]=pos[2]-surface["elevation_m"]
            surface["visibility_value"]=None
            if self.masks and k not in self.masks.errors:
                f=self.masks.fields.get(k)
                surface["visibility_value"]=f[y*t.n+x] if f is not None else 0
        ids=nearby(self.spatial,pos,radius)
        results=[]
        for i in ids:
            m=self.pages.index["pages"][i];r=self.by_page.get(i,{})
            results.append(dict(id=i,root_cell=self.page_cells.get(i),candidate=bool(m.get("candidate")),
                label=m.get("label",i),block_landscape=bool(m.get("block_landscape")),placements=m["placements"],draw_triangles=m["draw_triangles"],
                bounds_m=self.spatial["pages"][i],distance_m=distance(self.spatial["pages"][i],pos),
                package=r.get("package"),actor=r.get("actor")))
        column=[]
        for i in column_pages(self.spatial,pos[:2]):
            m=self.pages.index["pages"][i];r=self.by_page.get(i,{})
            column.append(dict(id=i,label=m.get("label",i),candidate=bool(m.get("candidate")),
                block_landscape=bool(m.get("block_landscape")),bounds_m=self.spatial["pages"][i],
                package=r.get("package"),actor=r.get("actor"),facility_id=m.get("facility_id")))
        # Root-distance inventory is separate from mesh-bounds associations.
        # It can identify unpaged packages but cannot establish their overlap.
        roots=[]
        for r in self.roots:
            d=math.hypot(r["position_m"][0]-pos[0],r["position_m"][1]-pos[1])
            if d>max(radius,1016):continue
            deps=self.scene["definitions"].get(r["definition"],{}).get("packages",[])
            roots.append(dict(actor=r["actor"],definition=r["definition"],position_m=r["position_m"],distance_xy_m=d,
                primary_placements=sum(p["placements"] for p in deps if p["primary_candidate"]),
                other_placements=sum(p["placements"] for p in deps if not p["primary_candidate"]),
                packages=[dict(package=p["package"],roles=p["roles"],status=p["status"],placements=p["placements"],local_report_available=bool(p["local_file"]),
                    primary_candidate=p["primary_candidate"],
                    candidate_page_ids=[i for c in self.candidates if c["actor"]==r["actor"] and c["package"]==p["package"] for i in c["page_ids"]]) for p in deps]))
        roots.sort(key=lambda r:r["distance_xy_m"])
        result=dict(schema="ai3d.local-world-probe.v1",position_m=pos,radius_m=radius,terrain=surface,
                    tile=list(k),page_candidates=results,column_page_candidates=column,root_inventory=roots[:12],nearby_root_count=len(roots),
                    caveats=["Conservative page/instance bounds, not exact intersections or runtime activation.",
                    "Root inventory is proximity only; packages without pages may be missing, excluded or nonvisual.",
                    "Column candidates are conservative page bounds at this XY, including deeper pages; not proof of triangle intersection.",
                             "Native mask sample uses provisional orientation and threshold. No geometry modified."])
        if facility:
            result["isolated_facility"]=isolated_diagnostics(self.pages.directory,self.pages.index,self.spatial,facility,pos)
        if floor_audit:
            require(facility,"Floor audit requires an isolated facility")
            if __package__:
                from .facility_floor_audit import audit
            else:
                from facility_floor_audit import audit
            result["facility_floor_audit"]=audit(self.pages.directory,self.pages.index,facility,pos)
        return result
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pages",type=Path);p.add_argument("output",type=Path)
    p.add_argument("--authorized",action="store_true",required=True)
    p.add_argument("--base-spatial",type=Path,help="Reuse matching world index and compute isolated facility bounds only")
    a=p.parse_args();require(not a.output.exists(),"Output already exists")
    d=augment_facilities(a.pages,load(a.base_spatial) if a.base_spatial else build(a.pages))
    with a.output.open("x") as f:json.dump(d,f,separators=(",",":"),allow_nan=False)
    print(json.dumps(dict(pages=len(d["pages"]),bins=len(d["bins"]),broad_pages=len(d["broad"]),facility_pages=len(d["facility_pages"])),indent=2))
if __name__=="__main__":main()
