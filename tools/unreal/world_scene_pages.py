"""Build bounded, reusable geometry pages for a provisional world preview.

All primary candidate placements that pass composition and geometry validation
are paged. Overview uses a subset of actual source meshes, not proxy geometry.
No runtime variant selection or streaming-level registration is inferred.
"""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import heapq
import json
import math
from pathlib import Path
import re

MAX_JSON=16*1024*1024
MAX_VERTICES=500000
MAX_INDICES=3000000
MAX_MESHES=128
MAX_PLACEMENTS=20000
MAX_DRAW_TRIANGLES=8000000

def require(ok,msg):
    if not ok:raise ValueError(msg)

def encode(obj):
    return json.dumps(obj,separators=(",",":"),allow_nan=False).encode()

def load(path):
    return json.loads(path.read_bytes())

def filename(name,pattern):
    require(isinstance(name,str) and re.fullmatch(pattern,name),"Invalid indexed filename")
    return name

def write(path,obj):
    with path.open("xb") as f:f.write(encode(obj))

class Page:
    def __init__(self):
        self.ids=set();self.rows=[]
        self.vertices=self.indices=self.draw=self.bytes=0
    def add(self,row,meta):
        ident=row["mesh"];new=ident not in self.ids
        size=len(encode(row))+2+(meta["bytes"]+2 if new else 0)
        v=meta["vertices"] if new else 0
        i=meta["indices"] if new else 0
        if (len(self.ids)+new>MAX_MESHES or len(self.rows)>=MAX_PLACEMENTS or
            self.vertices+v>MAX_VERTICES or self.indices+i>MAX_INDICES or
            self.draw+meta["indices"]//3>MAX_DRAW_TRIANGLES or
            self.bytes+size>MAX_JSON-4096):return False
        self.ids.add(ident);self.rows.append(row)
        self.vertices+=v;self.indices+=i;self.draw+=meta["indices"]//3;self.bytes+=size
        return True
    def data(self):
        return dict(meshes=sorted(self.ids),placements=self.rows)

def build(scene_path,local_dir,library_dir,output):
    # Imports only needed by the offline builder, not the standalone HTTP viewer.
    from tools.unreal.assembly_local import compose,unit,vec
    from tools.unreal.environment_glb import make_preview,vector
    scene=load(scene_path);local=load(local_dir/"index.json");lib=load(library_dir/"index.json")
    require(scene["schema"]=="ai3d.world-scene-candidate-index.v1" and
            local["schema"]=="ai3d.world-assembly-local-batch.v1" and
            lib["schema"]=="ai3d.world-preview-mesh-library.v1" and
            local["engine"]==lib["engine"],"Invalid source indexes")
    require(set(local["mesh_paths"])=={r["mesh_path"] for r in lib["records"]},"Library identity mismatch")
    output.mkdir()
    (output/"meshes").mkdir();(output/"pages").mkdir()
    metas={};by_path={};errors=Counter()
    for n,r in enumerate(lib["records"],1):
        path=r["mesh_path"]
        require(path not in by_path,"Duplicate mesh reference")
        by_path[path]=None
        if r["status"]!="exported":continue
        try:
            name=filename(r["file"],r"mesh_\d+\.glb")
            d=make_preview(library_dir/name,"ai3d-unreal",position=[0,0,0])
            m=d["meshes"][0];ident=f"m{n:05}";m["id"]=ident
            raw=encode(m);v=len(m["positions"])//3;i=len(m["indices"])
            require(v<=MAX_VERTICES and i<=MAX_INDICES and len(raw)<MAX_JSON-4096,"Mesh exceeds page budget")
            lo,hi=d["local_bounds_m"]
            span=math.dist(lo,hi)
            with (output/"meshes"/(ident+".json")).open("xb") as f:f.write(raw)
            metas[ident]=dict(vertices=v,indices=i,bytes=len(raw),span_m=span,mesh_path=path)
            by_path[path]=ident
        except (ValueError,KeyError,TypeError,OSError) as e:
            errors["mesh_conversion_failed"]+=1
            print(f"Mesh conversion unavailable: {path}: {e}")
    package_rows={r["package"]:r for r in local["packages"]}
    require(len(package_rows)==len(local["packages"]),"Duplicate local package")
    @lru_cache(maxsize=8)
    def package(path,name):
        filename(name,r"local_\d+\.json")
        require(package_rows[path]["file"]==name,"Local package identity mismatch")
        d=load(local_dir/name)
        require(d["schema"]=="ai3d.assembly-local-preview.v1" and d["package"]==path,"Local report mismatch")
        return d["placements"]
    pages={};cells=[];overview_candidates=[];totals=Counter()
    def save(page,ident):
        write(output/"pages"/(ident+".json"),page.data())
        pages[ident]=dict(placements=len(page.rows),meshes=len(page.ids),draw_triangles=page.draw)
        return ident
    for number,cell in enumerate(scene["cells"],1):
        groups=defaultdict(list);counts=Counter()
        for root in cell["roots"]:
            d=scene["definitions"].get(root["definition"],{})
            t=vec(root["position_m"],3);q=unit(root["rotation_xyzw"]);s=vec(root["scale"],3)
            for dep in d.get("packages",[]):
                if not dep["primary_candidate"] or not dep["local_file"]:continue
                rows=package(dep["package"],dep["local_file"])
                require(len(rows)==dep["placements"],"Local placement count mismatch")
                for p in rows:
                    counts["candidate_placements"]+=1
                    ident=by_path.get(p["mesh_path"])
                    if ident is None:
                        counts["unavailable_mesh_placements"]+=1;continue
                    try:
                        pos,rot,scale=compose((t,q,s),(vec(p["position_m"],3),unit(p["rotation_xyzw"]),vec(p["scale"],3)))
                        require(vector(pos,3) and vector(rot,4) and vector(scale,3) and
                                all(0<v<=1000 for v in scale),"Unsupported transform")
                        row=dict(mesh=ident,position_m=pos,rotation_xyzw=rot,scale=scale)
                        groups[ident].append(row)
                    except (ValueError,KeyError,TypeError) as e:
                        counts["unresolved_transform_placements"]+=1
                        errors[str(e)]+=1
        def importance(row):
            return metas[row["mesh"]]["span_m"]*max(row["scale"])
        # Keep only a small selection for the global overview. Every accepted
        # placement is still written to a detail page.
        candidates=heapq.nlargest(64,(p for rows in groups.values() for p in rows),key=importance)
        page=Page();ids=[]
        for ident,rows in sorted(groups.items(),key=lambda kv:-max(map(importance,kv[1]))):
            meta=metas[ident]
            for row in rows:
                if not page.add(row,meta):
                    if page.rows:
                        ids.append(save(page,f"c{number:04}p{len(ids)+1:04}"));page=Page()
                    if not page.add(row,meta):
                        counts["page_budget_omissions"]+=1;continue
                counts["paged_placements"]+=1
        if page.rows:ids.append(save(page,f"c{number:04}p{len(ids)+1:04}"))
        if ids:overview_candidates.append((number,candidates))
        totals.update(counts)
        cells.append(dict(x=cell["x"],y=cell["y"],pages=ids,summary=dict(counts)))
        print(f"[{number}/{len(scene['cells'])}] cell ({cell['x']},{cell['y']}): {len(ids)} pages; {counts['paged_placements']} placements")
    overview=Page();represented=set()
    # Round-robin largest source formations across cells rather than filling
    # the entire overview budget with one dense settlement.
    for rank in range(64):
        for number,rows in overview_candidates:
            if rank<len(rows):
                row=rows[rank]
                if overview.add(row,metas[row["mesh"]]):represented.add(number)
    if overview.rows:save(overview,"overview")
    summary=dict(totals,converted_meshes=len(metas),detail_pages=sum(len(c["pages"]) for c in cells),
                 indexed_cells=len(cells),cells_with_geometry=sum(bool(c["pages"]) for c in cells),
                 overview_placements=len(overview.rows),overview_cells=len(represented),
                 errors=dict(errors),placement_resolved=False,runtime_activation_resolved=False)
    # Keep all page and mesh paths derived from internally generated IDs.
    index=dict(schema="ai3d.world-preview-pages.v1",summary=summary,cells=cells,pages=pages,
               meshes=metas,overview="overview" if overview.rows else None)
    write(output/"index.json",index)
    print(json.dumps(summary,indent=2))
    return index

class ScenePages:
    def __init__(self,directory):
        self.directory=Path(directory)
        self.index=load(self.directory/"index.json")
        require(self.index["schema"]=="ai3d.world-preview-pages.v1","Invalid world page index")
    def info(self):
        result={k:self.index[k] for k in ("schema","summary","cells","pages","overview","facilities") if k in self.index}
        result["mesh_references"]={k:v["mesh_path"] for k,v in self.index["meshes"].items()}
        return result
    def page(self,ident):
        filename(ident,r"(?:overview|c\d{4}p\d{4})")
        require(ident in self.index["pages"],"Unknown world page")
        page=load(self.directory/"pages"/(ident+".json"))
        require(len(page["meshes"])<=MAX_MESHES and len(page["placements"])<=MAX_PLACEMENTS,"Page budget exceeded")
        require(len(set(page["meshes"]))==len(page["meshes"]),"Duplicate mesh")
        meshes=[]
        for m in page["meshes"]:
            filename(m,r"m\d{5}")
            require(m in self.index["meshes"],"Unknown mesh")
            path=self.directory/"meshes"/(m+".json")
            require(path.stat().st_size<=MAX_JSON,"Oversized mesh")
            meshes.append(load(path))
        require(sum(len(m["positions"])//3 for m in meshes)<=MAX_VERTICES and
                sum(len(m["indices"]) for m in meshes)<=MAX_INDICES,"Geometry budget exceeded")
        counts={m["id"]:len(m["indices"])//3 for m in meshes}
        require(sum(counts[p["mesh"]] for p in page["placements"])<=MAX_DRAW_TRIANGLES,"Draw budget exceeded")
        result=dict(schema="ai3d.environment-preview.v1",coordinate_space="viewer_grid_m_z_up",
                    placement_status="provisional_world_page",placement_resolved=False,
                    meshes=meshes,placements=page["placements"])
        raw=encode(result);require(len(raw)<=MAX_JSON,"Page JSON budget exceeded")
        return raw

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("scene","local","library","output"):p.add_argument(name,type=Path)
    p.add_argument("--provisional",required=True,action="store_true")
    p.add_argument("--authorized",required=True,action="store_true")
    a=p.parse_args();build(a.scene,a.local,a.library,a.output)

if __name__=="__main__":main()
