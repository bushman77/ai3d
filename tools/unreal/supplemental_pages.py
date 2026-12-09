"""Page every remaining composed nonprimary visual/unclassified assembly.

Preserve existing world/landscape/facility pages. No invented transforms, no
runtime variant selection, no duplicate paging of existing assembly links.
"""
import argparse
from collections import Counter,defaultdict
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
from .assembly_local import compose,unit,vec
from .environment_glb import vector
from .world_scene_pages import Page,load,write,filename,require
from .local_world_probe import digest

VEGETATION=re.compile(r"foliage|vegetation",re.I)
def eligible(dep):
    return not dep["primary_candidate"] and bool(dep["local_file"]) and dep["placements"]>0 and bool(set(dep["roles"]) & {"visual","unclassified","base"}) and not set(dep["roles"]) & {"collision","lod"}

def build(scene_path,local_dir,world_dir,output):
    scene=load(scene_path);local=load(local_dir/"index.json");index=load(world_dir/"index.json")
    require(scene["schema"]=="ai3d.world-scene-candidate-index.v1" and local["schema"]=="ai3d.world-assembly-local-batch.v1" and index["schema"]=="ai3d.world-preview-pages.v1","invalid source schema")
    require(not any(p.get("supplemental") for p in index["pages"].values()),"use world library before supplemental build")
    report=load(world_dir/"candidate_report.json")
    require(report["schema"]=="ai3d.underground-candidate-pages.v1","invalid candidate report")
    existing={(r["actor"],r["package"]) for r in report["records"] if r["page_ids"] and not r.get("block_landscape")}
    local_by={r["package"]:r for r in local["packages"]}
    require(len(local_by)==len(local["packages"]),"duplicate local package")
    meshes=index["meshes"];by_path={m["mesh_path"]:i for i,m in meshes.items() if not m.get("block_landscape")}
    require(set(by_path)<=set(local["mesh_paths"]),"mesh identity mismatch")
    cells={(c["x"],c["y"]):c for c in index["cells"]}
    counts=Counter();records=[];seen=set();next_page=1
    output.mkdir();(output/"pages").mkdir();(output/"meshes").mkdir()
    for ident in index["pages"]:
        filename(ident,r"(?:overview|c\d{4}p\d{4})")
        os.link(world_dir/"pages"/(ident+".json"),output/"pages"/(ident+".json"))
    for ident in meshes:
        filename(ident,r"m\d{5}")
        os.link(world_dir/"meshes"/(ident+".json"),output/"meshes"/(ident+".json"))
    for name in ("facility_report.json","block_landscape_report.json"):
        if (world_dir/name).exists():os.link(world_dir/name,output/name)
    @lru_cache(maxsize=8)
    def read_local(path,name):
        require(local_by[path]["file"]==name,"local identity mismatch")
        data=load(local_dir/filename(name,r"local_\d+\.json"))
        require(data["schema"]=="ai3d.assembly-local-preview.v1" and data["package"]==path,"local report mismatch")
        return data["placements"]
    for number,cell in enumerate(scene["cells"],1):
        key=(cell["x"],cell["y"])
        if key not in cells:
            cells[key]=dict(x=key[0],y=key[1],pages=[],summary={});index["cells"].append(cells[key])
        for root in cell["roots"]:
            rt=(vec(root["position_m"],3),unit(root["rotation_xyzw"]),vec(root["scale"],3))
            for dep in scene["definitions"].get(root["definition"],{}).get("packages",[]):
                path=dep["package"];pair=(root["actor"],path)
                require(pair not in seen,"duplicate root/package association");seen.add(pair)
                if not eligible(dep):
                    if not dep["primary_candidate"] and dep["placements"]>0:counts["excluded_nonvisual_or_missing_report_placements"]+=dep["placements"]
                    continue
                if pair in existing:
                    counts["already_paged_links"]+=1;counts["already_paged_source_placements"]+=dep["placements"];continue
                ps=read_local(path,dep["local_file"]);require(len(ps)==dep["placements"],"placement count mismatch")
                ids=[];c=Counter(source_placements=len(ps));bins=defaultdict(list)
                kind="vegetation" if VEGETATION.search(Path(path).stem) else "assembly"
                for p in ps:
                    mid=by_path.get(p["mesh_path"])
                    if mid is None:c["missing_mesh"]+=1;continue
                    try:
                        pos,rot,scale=compose(rt,(vec(p["position_m"],3),unit(p["rotation_xyzw"]),vec(p["scale"],3)))
                        require(vector(pos,3) and vector(rot,4) and vector(scale,3) and all(0<v<=1000 for v in scale),"invalid transform")
                    except (ValueError,KeyError,TypeError):
                        c["transform_rejected"]+=1;continue
                    # Spatial subdivision reduces unrelated geometry crowding.
                    b=tuple(math.floor(v/256) for v in pos[:2])
                    bins[b].append(dict(mesh=mid,position_m=pos,rotation_xyzw=rot,scale=scale))
                def save(page):
                    nonlocal next_page
                    # Reserved range, expanding across page-id prefixes if necessary.
                    while True:
                        prefix=9900+(next_page-1)//9999
                        require(prefix<9998,"supplemental page ID range exhausted")
                        ident=f"c{prefix:04}p{(next_page-1)%9999+1:04}";next_page+=1
                        if ident not in index["pages"]:break
                    write(output/"pages"/(ident+".json"),page.data())
                    index["pages"][ident]=dict(placements=len(page.rows),meshes=len(page.ids),draw_triangles=page.draw,
                        candidate=True,supplemental=True,supplemental_kind=kind,label="Additional: "+Path(path).stem)
                    cells[key]["pages"].append(ident);ids.append(ident)
                for b,rows in sorted(bins.items()):
                    page=Page()
                    for row in sorted(rows,key=lambda r:r["mesh"]):
                        if not page.add(row,meshes[row["mesh"]]):
                            if page.rows:save(page);page=Page()
                            if not page.add(row,meshes[row["mesh"]]):c["page_budget_omission"]+=1;continue
                        c["paged_placements"]+=1
                    if page.rows:save(page)
                require(c["source_placements"]==sum(c[k] for k in ("missing_mesh","transform_rejected","page_budget_omission","paged_placements")),"placement accounting mismatch")
                counts.update(c);counts["supplemental_links"]+=1;counts["supplemental_pages"]+=len(ids)
                counts[kind+"_placements"]+=c["paged_placements"]
                records.append(dict(actor=root["actor"],definition=root["definition"],package=path,root_cell=list(key),
                    root_position_m=root["position_m"],page_ids=ids,counts=dict(c),supplemental=True,activation_resolved=False))
        print(f"[{number}/{len(scene['cells'])}] additional pages {counts['supplemental_pages']}; placements {counts['paged_placements']}",flush=True)
    index["summary"]["supplemental_candidates"]=dict(counts)
    report["records"].extend(records)
    write(output/"candidate_report.json",report);write(output/"index.json",index)
    write(output/"supplemental_report.json",dict(schema="ai3d.supplemental-pages.v1",summary=dict(counts),records=records,activation_resolved=False))
    return dict(counts)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("scene","local","world-pages","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--base-poi",type=Path);p.add_argument("--output-poi",type=Path)
    p.add_argument("--authorized",required=True,action="store_true")
    a=p.parse_args();require(not a.output.exists(),"output exists")
    require(bool(a.base_poi)==bool(a.output_poi),"both POI paths required")
    poi=None
    if a.base_poi:
        require(not a.output_poi.exists(),"POI output exists")
        poi=load(a.base_poi)
        require(poi["schema"]=="ai3d.world-poi-candidates.v1" and poi["page_index_sha256"]==digest(a.world_pages/"index.json"),"POI index mismatch")
    counts=build(a.scene,a.local,a.world_pages,a.output)
    if poi is not None:
        # All existing facility/POI pages were preserved byte-for-byte.
        poi["page_index_sha256"]=digest(a.output/"index.json");write(a.output_poi,poi)
    print(json.dumps(counts,indent=2))
if __name__=="__main__":main()
