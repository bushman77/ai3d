"""Build a spatial index of provisional world-block roots and reusable candidate packages.

This is an index, not a runtime scene. All linked roles are kept distinct.
Root cells are a paging hint, not geometry bounds.
"""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path

def require(ok,msg):
    if not ok:raise ValueError(msg)

def plan(world,local,library,cell_m):
    require(world.get("schema")=="ai3d.world-block-root-preview.v1","Invalid world root catalog")
    require(local.get("schema")=="ai3d.world-assembly-local-batch.v1","Invalid local assembly index")
    require(library.get("schema")=="ai3d.world-preview-mesh-library.v1" and
            library.get("engine")==local.get("engine"),"Invalid mesh library")
    require(type(cell_m) in (int,float) and math.isfinite(cell_m) and 0<cell_m<=100000,"Invalid cell size")
    packages={r["package"]:r for r in local["packages"]}
    require(len(packages)==len(local["packages"]),"Duplicate package")
    mesh_records={r["mesh_path"]:r for r in library["records"]}
    require(len(mesh_records)==len(library["records"]) and set(mesh_records)==set(local["mesh_paths"]),"Mesh library identity mismatch")
    links=defaultdict(lambda:defaultdict(set))
    unresolved_links=Counter()
    for link in local["links"]:
        definition=link["definition"]
        matches=link["indexed_matches"]
        if link["status"]!="unique_index_match" or len(matches)!=1:
            unresolved_links[definition]+=1
            continue
        require(matches[0] in packages,"Missing linked package")
        links[definition][matches[0]].add(link["role"])
    definitions={}
    for definition,items in links.items():
        rows=[]
        for path,roles in sorted(items.items()):
            p=packages[path]
            count=(p.get("summary") or {}).get("placements",0)
            require(type(count) is int and count>=0,"Invalid placement count")
            # Only unambiguous base/visual roles qualify for the primary
            # candidate list. Unclassified or conflicting roles stay separate.
            primary=bool(roles) and roles <= {"base","visual"}
            rows.append(dict(package=path,roles=sorted(roles),status=p["status"],
                             local_file=p.get("file"),placements=count,
                             primary_candidate=primary))
        definitions[definition]=dict(packages=rows,unresolved_links=unresolved_links[definition],
            primary_candidate_placements=sum(r["placements"] for r in rows if r["primary_candidate"]),
            other_candidate_placements=sum(r["placements"] for r in rows if not r["primary_candidate"]))
    cells=defaultdict(list)
    omitted=[];seen=set()
    for row in world["records"]:
        require(row["actor"] not in seen,"Duplicate actor")
        seen.add(row["actor"])
        if row["status"]!="candidate_root":
            omitted.append(dict(actor=row["actor"],issue=row.get("issue","root_unavailable")))
            continue
        p=row["position_m"]
        require(len(p)==3 and all(type(v) in (int,float) and math.isfinite(v) for v in p),"Invalid root position")
        key=(math.floor(p[0]/cell_m),math.floor(p[1]/cell_m))
        d=definitions.get(row["definition"],{})
        cells[key].append(dict(row,primary_candidate_placements=d.get("primary_candidate_placements",0),
                               other_candidate_placements=d.get("other_candidate_placements",0)))
    cell_rows=[dict(x=x,y=y,roots=rows) for (x,y),rows in sorted(cells.items())]
    placed=[r for c in cell_rows for r in c["roots"]]
    summary=dict(standard_roots=len(seen),indexed_roots=len(placed),omitted_roots=len(omitted),
                 occupied_root_cells=len(cells),definitions_with_links=len(definitions),
                 roots_with_primary_geometry=sum(r["primary_candidate_placements"]>0 for r in placed),
                 roots_with_other_geometry=sum(r["other_candidate_placements"]>0 for r in placed),
                 primary_candidate_placements=sum(r["primary_candidate_placements"] for r in placed),
                 other_candidate_placements=sum(r["other_candidate_placements"] for r in placed),
                 exported_meshes=sum(r["status"]=="exported" for r in mesh_records.values()),
                 unavailable_meshes=sum(r["status"]!="exported" for r in mesh_records.values()),
                 unresolved_links=sum(unresolved_links.values()),placement_resolved=False,runtime_activation_resolved=False)
    return dict(schema="ai3d.world-scene-candidate-index.v1",cell_size_m=cell_m,
                coordinate_space="provisional_viewer_grid_m_z_up",terrain_origin_cm=world["terrain_origin_cm"],
                root_cell_semantics="root_paging_hint_not_geometry_bounds",
                placement_resolved=False,runtime_activation_resolved=False,summary=summary,
                definitions=definitions,cells=cell_rows,omitted_roots=omitted)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("world","local","library","output"):p.add_argument(name,type=Path)
    p.add_argument("--cell-m",type=float,default=1016)
    p.add_argument("--provisional",required=True,action="store_true")
    p.add_argument("--authorized",required=True,action="store_true")
    a=p.parse_args()
    data=plan(*(json.loads(f.read_text()) for f in (a.world,a.local,a.library)),a.cell_m)
    with a.output.open("x") as f:json.dump(data,f,indent=2,allow_nan=False)
    print(json.dumps(data["summary"],indent=2))

if __name__=="__main__":main()
