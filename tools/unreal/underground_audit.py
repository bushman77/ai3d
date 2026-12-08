"""Correlate authored landscape openings with provisional mesh placement bounds.

No activation, triangle intersection, collision equivalence or registration is
inferred. All inputs and derived reports remain local.
"""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import json
import math
from pathlib import Path
import re

from .assembly_local import compose, rotate, unit, vec
from .terrain_viewer import Terrain
from .visibility_preview import VisibilityPreview

BIN=16

def require(ok,msg):
    if not ok:raise ValueError(msg)

def load(p):
    return json.loads(p.read_text())

def category(path):
    name=Path(path).stem.lower()
    if re.search(r"cave|cavern|grotto|tunnel",name):return "cave_candidate"
    if re.search(r"mininggallery|mine_|mining_|shaft",name):return "mining_candidate"
    if re.search(r"bottom_hull|bottom_room|shipwreck|ship_wreck",name):return "wreck_candidate"
    if re.search(r"ecolab|researchstation|testingstation|deathpit|dungeon|laboratory",name):return "lab_or_pit_candidate"
    if re.search(r"entrance|_int(?:_|$)|_internal(?:_|$)|interior|underground",name):return "entrance_or_interior_candidate"
    if "graben" in name:return "graben_candidate"
    return None

def bounds(positions):
    require(len(positions)>=3 and len(positions)%3==0 and
            all(type(v) in (int,float) and math.isfinite(v) for v in positions),"Invalid mesh vertices")
    lo=[min(positions[i::3]) for i in range(3)]
    hi=[max(positions[i::3]) for i in range(3)]
    return lo,hi

def transform_bounds(box,transform):
    lo,hi=box;t,q,s=transform
    center=[(a+b)*v/2 for a,b,v in zip(lo,hi,s)]
    extent=[(b-a)*v/2 for a,b,v in zip(lo,hi,s)]
    rc=rotate(q,center)
    axes=[rotate(q,[extent[i] if i==j else 0 for i in range(3)]) for j in range(3)]
    e=[sum(abs(a[i]) for a in axes) for i in range(3)]
    return [t[i]+rc[i]-e[i] for i in range(3)],[t[i]+rc[i]+e[i] for i in range(3)]

class OpeningIndex:
    def __init__(self,fields,n=1017,spacing=1):
        require(n>=2 and spacing==1,"Expected one metre native samples")
        self.tile=n-1;self.side=math.ceil(self.tile/BIN)
        self.tiles={};self.total_bins=0
        for key,raw in fields.items():
            require(len(raw)==n*n,"Invalid mask field")
            data=raw.translate(bytes(int(v>=128) for v in range(256)))
            side=self.side;stride=side+1
            prefix=[0]*(stride*stride)
            for by in range(side):
                running=0
                for bx in range(side):
                    x0=bx*BIN;x1=min(self.tile,x0+BIN)
                    y0=by*BIN;y1=min(self.tile,y0+BIN)
                    hit=any(data.find(b"\x01",y*n+x0,y*n+x1+1)>=0 for y in range(y0,y1+1))
                    running+=hit
                    prefix[(by+1)*stride+bx+1]=prefix[by*stride+bx+1]+running
            self.tiles[key]=prefix;self.total_bins+=prefix[-1]
        self.min_x=min((k[0] for k in self.tiles),default=0)
        self.max_x=max((k[0] for k in self.tiles),default=-1)
        self.min_y=min((k[1] for k in self.tiles),default=0)
        self.max_y=max((k[1] for k in self.tiles),default=-1)
    def overlaps(self,box):
        lo,hi=box;t=self.tile;side=self.side;stride=side+1
        result={}
        for ty in range(max(self.min_y,math.floor(lo[1]/t)),min(self.max_y,math.floor(hi[1]/t))+1):
            for tx in range(max(self.min_x,math.floor(lo[0]/t)),min(self.max_x,math.floor(hi[0]/t))+1):
                p=self.tiles.get((tx,ty))
                if p is None:continue
                x0=max(0,min(side-1,math.floor((lo[0]-tx*t)/BIN)))
                x1=max(0,min(side-1,math.floor((hi[0]-tx*t)/BIN)))+1
                y0=max(0,min(side-1,math.floor((lo[1]-ty*t)/BIN)))
                y1=max(0,min(side-1,math.floor((hi[1]-ty*t)/BIN)))+1
                count=p[y1*stride+x1]-p[y0*stride+x1]-p[y1*stride+x0]+p[y0*stride+x0]
                if count:result[tx,ty]=count
        return result

def run(scene,local_dir,page_dir,visibility,terrain):
    require(scene["schema"]=="ai3d.world-scene-candidate-index.v1" and
            scene["cell_size_m"]==1016 and scene["coordinate_space"]=="provisional_viewer_grid_m_z_up","Unexpected scene index")
    local=load(local_dir/"index.json");pages=load(page_dir/"index.json")
    require(local["schema"]=="ai3d.world-assembly-local-batch.v1" and pages["schema"]=="ai3d.world-preview-pages.v1","Invalid geometry indexes")
    report=load(visibility)
    require(report["engine"]==local["engine"] and
            all(terrain.metadata[(l["x"],l["y"])]["package"]==l["package"] for l in report["levels"]),
            "Visibility source identity mismatch")
    masks=VisibilityPreview(visibility,terrain)
    require(not masks.errors,"Incomplete validated mask fields")
    openings=OpeningIndex(masks.fields,terrain.n,terrain.spacing)
    bypath={}
    for ident,meta in pages["meshes"].items():
        require(re.fullmatch(r"m\d{5}",ident) and meta["mesh_path"] not in bypath,"Invalid mesh identity")
        bypath[meta["mesh_path"]]=ident
    require(set(bypath)<=set(local["mesh_paths"]),"Mesh inventory mismatch")
    packages={p["package"]:p for p in local["packages"]}
    require(len(packages)==len(local["packages"]),"Duplicate local package")
    links=defaultdict(list)
    for l in local["links"]:
        if l["status"]=="unique_index_match" and len(l["indexed_matches"])==1:
            links[l["definition"],l["indexed_matches"][0]].append(dict(role=l["role"],fields=l["fields"],object_path=l["object_path"]))
    @lru_cache(maxsize=None)
    def mesh_bounds(ident):
        m=load(page_dir/"meshes"/(ident+".json"))
        require(m["id"]==ident and len(m["positions"])==3*pages["meshes"][ident]["vertices"],"Mesh identity or count mismatch")
        return bounds(m["positions"])
    @lru_cache(maxsize=8)
    def placement_rows(path,name):
        require(re.fullmatch(r"local_\d+\.json",name) and packages[path]["file"]==name,"Invalid local report identity")
        d=load(local_dir/name)
        require(d["schema"]=="ai3d.assembly-local-preview.v1" and d["package"]==path,"Invalid local report")
        return d["placements"]
    results=[];totals=defaultdict(Counter);tiles=defaultdict(Counter)
    for i,cell in enumerate(scene["cells"],1):
        for root in cell["roots"]:
            rt=(vec(root["position_m"],3),unit(root["rotation_xyzw"]),vec(root["scale"],3))
            for dep in scene["definitions"].get(root["definition"],{}).get("packages",[]):
                kind=category(dep["package"])
                group="primary" if dep["primary_candidate"] else "unclassified_underground"
                if group!="primary" and (not kind or set(dep["roles"])!={"unclassified"}):continue
                require(dep["package"] in packages,"Missing local package")
                counts=Counter(packages=1,candidate_placements=dep["placements"])
                hit_tiles=Counter();zlo=math.inf;zhi=-math.inf
                if dep["local_file"]:
                    rows=placement_rows(dep["package"],dep["local_file"])
                    require(len(rows)==dep["placements"],"Placement count mismatch")
                    for p in rows:
                        ident=bypath.get(p["mesh_path"])
                        if ident is None:counts["mesh_unavailable"]+=1;continue
                        try:
                            t=compose(rt,(vec(p["position_m"],3),unit(p["rotation_xyzw"]),vec(p["scale"],3)))
                            require(all(0<v<=1000 for v in t[2]),"Unsupported scale")
                            box=transform_bounds(mesh_bounds(ident),t)
                        except (ValueError,TypeError,KeyError,OSError):
                            counts["unresolved_bounds"]+=1;continue
                        counts["bounded_placements"]+=1
                        hit=openings.overlaps(box)
                        if hit:
                            counts["overlapping_placements"]+=1
                            for k in hit:hit_tiles[k]+=1;tiles[k][group]+=1
                            zlo=min(zlo,box[0][2]);zhi=max(zhi,box[1][2])
                else:counts["packages_without_local_report"]+=1
                totals[group].update(counts)
                if hit_tiles or (group!="primary" and not dep["local_file"]):
                    results.append(dict(group=group,category=kind,actor=root["actor"],definition=root["definition"],
                        root_position_m=root["position_m"],package=dep["package"],roles=dep["roles"],
                        local_file=dep["local_file"],dependency_links=links[root["definition"],dep["package"]],
                        counts=dict(counts),overlap_tiles=[dict(tile=list(k),placements=v) for k,v in sorted(hit_tiles.items())],
                        overlapping_aabb_z_range_m=[zlo,zhi] if hit_tiles else None))
        print(f"[{i}/{len(scene['cells'])}] root cell ({cell['x']},{cell['y']}); audit rows={len(results)}",flush=True)
    results.sort(key=lambda r:(r["group"],-r["counts"].get("overlapping_placements",0),r["package"]))
    summary=dict(groups={k:dict(v) for k,v in totals.items()},opening_tiles=len(openings.tiles),
                 occupied_mask_bins=openings.total_bins,report_rows=len(results),mask_edge_mismatches=masks.cross_edge_mismatches,
                 placement_resolved=False,runtime_activation_resolved=False)
    return dict(schema="ai3d.underground-opening-audit.v1",summary=summary,bin_m=BIN,threshold=128,
                caveats=["Conservative rotated mesh AABB overlaps occupied coarse mask bins; not triangle intersection.",
                         "Name-based candidates and primary geometry remain separate; dependency fields are not activation decisions.",
                         "Source row order, world registration, visibility threshold and collision semantics remain provisional.",
                         "Nonmatching names and unresolved meshes may contain other underground geometry."],
                tiles=[dict(tile=list(k),counts=dict(v)) for k,v in sorted(tiles.items())],records=results)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("scene","local","world-pages","visibility","manifest","audit","metadata","output"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--provisional",required=True,action="store_true")
    p.add_argument("--authorized",required=True,action="store_true")
    a=p.parse_args()
    require(not a.output.exists(),"Output already exists")
    terrain=Terrain(a.manifest,a.audit,a.metadata)
    d=run(load(a.scene),a.local,a.world_pages,a.visibility,terrain)
    with a.output.open("x") as f:json.dump(d,f,indent=2,allow_nan=False)
    print(json.dumps(d["summary"],indent=2))

if __name__=="__main__":main()
