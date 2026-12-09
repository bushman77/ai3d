"""Register nested block candidates through exact package references.

The outer world origin is applied only to the existing top-level roots.
Nested roots use assembly-local metres. Streaming transforms and activation
remain hypotheses, not verified runtime placement.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from .assembly_local import compose, vec, unit
from .world_block_preview import catalog
from .world_scene_index import require

def graph(local):
    require(local["schema"]=="ai3d.world-assembly-local-batch.v1","invalid local index")
    packages={r["package"]:r for r in local["packages"]}
    require(len(packages)==len(local["packages"]),"duplicate package")
    edges=defaultdict(lambda:defaultdict(set))
    for link in local["links"]:
        if link["status"]=="unique_index_match" and len(link["indexed_matches"])==1:
            path=link["indexed_matches"][0]
            require(path in packages,"missing linked package")
            edges[link["definition"]][path].add(link["role"])
    return {d:[dict(package=p,roles=sorted(roles),
                    placements=(packages[p].get("summary") or {}).get("placements",0),
                    local_file=packages[p].get("file")) for p,roles in sorted(items.items())]
            for d,items in edges.items()}

def transform(row):
    t,q,s=vec(row["position_m"],3),unit(row["rotation_xyzw"]),vec(row["scale"],3)
    require(all(0<v<=1000 for v in s),"unsupported scale")
    return t,q,s

def eligible(roles):
    return bool(set(roles)&{"base","visual","unclassified"}) and not bool(set(roles)&{"lod","collision"})

def register(scene, nested, local, max_depth=16, max_nodes=100000):
    require(scene["schema"]=="ai3d.world-scene-candidate-index.v1","invalid scene")
    require(nested["schema"]=="ai3d.world-block-root-preview.v1" and nested["terrain_origin_cm"]==[0,0,0],"nested roots must be local")
    children=defaultdict(list)
    seen=set()
    for r in nested["records"]:
        key=(r["package"],r["actor"])
        require(key not in seen,"duplicate nested actor");seen.add(key)
        children[r["package"]].append(r)
    edges=graph(local)
    counts=Counter(); rows=[]; issues=[]; reached=set()
    def issue(reason,chain,package,child=None):
        counts[reason]+=1
        issues.append(dict(reason=reason,chain=chain,package=package,actor=child))
    def walk(root,rt,links,chain,ancestors,depth,top):
        for dep in links:
            package=dep["package"]
            if not eligible(dep["roles"]):
                counts["excluded_role_links"]+=1;continue
            for child in children.get(package,[]):
                key=(package,child["actor"]);reached.add(key)
                if key in ancestors:
                    issue("cycle",chain,package,child["actor"]);continue
                if depth>max_depth:
                    issue("depth_limit",chain,package,child["actor"]);continue
                require(len(rows)+len(issues)<max_nodes,"nested registration budget exceeded")
                if child["status"]!="candidate_root":
                    issue("root_unresolved",chain,package,child["actor"]);continue
                try:
                    t,q,s=compose(rt,transform(child))
                    require(all(0<v<=1000 for v in s),"unsupported composed scale")
                except (ValueError,KeyError,TypeError) as exc:
                    issue(str(exc),chain,package,child["actor"]);continue
                new_chain=chain+[dict(package=package,actor=child["actor"])]
                definition=child["definition"]
                deps=edges.get(definition,[])
                row=dict(top_actor=top,chain=new_chain,depth=depth,actor=child["actor"],
                         parent_package=package,definition=definition,position_m=t,
                         rotation_xyzw=q,scale=s,packages=deps,
                         parent_roles=dep["roles"],placement_resolved=False,activation_resolved=False)
                rows.append(row);counts["registered_candidates"]+=1
                counts["eligible_local_placements"]+=sum(p["placements"] for p in deps if eligible(p["roles"]))
                if not deps:issue("definition_links_missing",new_chain,package,child["actor"])
                else:walk(child,(t,q,s),deps,new_chain,ancestors|{key},depth+1,top)
    for cell in scene["cells"]:
        for root in cell["roots"]:
            links=scene["definitions"].get(root["definition"],{}).get("packages",[])
            walk(root,transform(root),links,[],set(),1,root["actor"])
    counts["unreached_nested_actors"]=len(seen-reached)
    counts["unique_reached_nested_actors"]=len(reached)
    counts["max_registered_depth"]=max((r["depth"] for r in rows),default=0)
    return dict(schema="ai3d.nested-world-registration.v1",summary=dict(counts),
                coordinate_space=scene["coordinate_space"],terrain_origin_cm=scene["terrain_origin_cm"],
                placement_resolved=False,runtime_activation_resolved=False,
                caveats=["Identity level-streaming transform is a provisional assumption.",
                         "All eligible variant links remain candidates; no runtime selection.",
                         "Only nested actors in supplied inspection are traversed; additional levels may contain more."],
                records=rows,issues=issues)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("scene","blocks","root-sources","local","output"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--provisional",required=True,action="store_true")
    p.add_argument("--authorized",required=True,action="store_true")
    a=p.parse_args()
    load=lambda f:json.loads(f.read_text())
    nested=catalog(load(a.blocks),[0,0,0],load(a.root_sources))
    result=register(load(a.scene),nested,load(a.local/"index.json"))
    result["local_root_summary"]=nested["summary"]
    with a.output.open("x") as f:json.dump(result,f,indent=2,allow_nan=False)
    print(json.dumps({"local_roots":nested["summary"],"registration":result["summary"]},indent=2))
if __name__=="__main__":main()
