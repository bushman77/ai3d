"""World locator for authorized local facility pages and resource actor metadata.

Positions are provisional in the same viewer frame. Never interpret actor names
as confirmed resource type, current availability, or a spawn guarantee.
"""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import json
import math
from pathlib import Path
import re

from .assembly_local import rotate,unit,vec
from .underground_audit import bounds,transform_bounds
from .world_scene_pages import load,write,filename,require
from .local_world_probe import digest

RESOURCE=re.compile(r"resource(?:node|field|spawn|deposit|point|volume|source|actor|marker)|harvest(?:able|node|spawn|point)|ore(?:node|deposit|spawn)|spice(?:field|node|spawn|deposit)|flour(?:sand|field)|mining(?:node|deposit)|(?:resource|harvest)[_ ]",re.I)
RESOURCE_PACKAGE=re.compile(r"(?:^|_)(?:resources?|resourcenodes?|resourcefields?|resourcespawns?|harvestables?)(?:_|$)",re.I)
SEED_PACKAGE=re.compile(r"(?:^|_)Resources_SaguaroSeeds(?:_|$)",re.I)
SYSTEM_CLASS=re.compile(r"resource|harvest|spawn|foliage|procedural|(?:^|_)pcg|spice|floursand",re.I)
EXCLUDE=re.compile(r"(?:^|_)(?:lod\d*|audio|lighting|vfx|fog|collision)(?:_|$)",re.I)

def prop(row,key,default=None):
    p=row.get(key)
    if p is None:return default
    require(p["decoded"],"undecoded_"+key)
    return p["value"]

def resource_actors(detail):
    rows=detail["level_report"]["records"];by={r["path"]:r for r in rows}
    require(len(by)==len(rows),"duplicate export path")
    found=[];unresolved=[];classes=Counter()
    named_package=bool(RESOURCE_PACKAGE.search(Path(detail["package"]).stem))
    for a in rows:
        if "root_component" not in a:continue
        kind=a["class"];name=str(a.get("name",""))
        if named_package:classes[kind]+=1
        marker=bool(RESOURCE.search(kind+" "+name))
        seed=kind=="StaticMeshActor" and bool(SEED_PACKAGE.search(Path(detail["package"]).stem))
        if not (marker or seed):continue
        row=dict(actor_path=a["path"],actor_class=kind,label=("Saguaro seed candidate: "+(name or kind) if seed else name or kind),package=detail["package"],
            resource_evidence="seed_named_package_static_mesh" if seed else "resource_actor_name",
            actor_property_names=a.get("property_names",[]))
        try:
            root=prop(a,"root_component")
            require(root and root.get("path"),"root_reference_missing")
            c=by[root["path"]]
            row["root_component_path"]=c["path"]
            row["root_property_names"]=c.get("property_names",[])
            # Keep the exact serialized asset identity rather than treating
            # every StaticMeshActor in a seed package as a verified seed.
            mesh=c.get("static_mesh")
            row["static_mesh_reference"]=mesh
            require(c.get("outer")==a["path"],"root_owner_mismatch")
            if seed:
                m=prop(c,"static_mesh")
                require(m and m.get("path"),"seed_mesh_reference_unresolved")
                row["mesh_path"]=m["path"]
            require(not a.get("template") and not c.get("template"),"template_inheritance_review")
            require(prop(c,"attach_parent") is None,"attached_actor_review")
            require(not any(prop(c,k,False) for k in ("absolute_location","absolute_rotation","absolute_scale")),"absolute_transform_review")
            require(c.get("relative_location_cm") is not None,"omitted_location_review")
            loc=vec(prop(c,"relative_location_cm"),3)
            found.append(dict(row,local_position_m=[v/100 for v in loc],evidence="serialized_actor_root_translation"))
        except (ValueError,KeyError,TypeError) as e:unresolved.append(dict(row,issue=str(e)))
    return found,unresolved,dict(classes)

def build(scene_path,assemblies,world_dir):
    scene=load(scene_path);a=load(assemblies/"index.json");w=load(world_dir/"index.json")
    require(scene["schema"]=="ai3d.world-scene-candidate-index.v1" and a["schema"]=="ai3d.unreal-assembly-batch.v1" and w["schema"]=="ai3d.world-preview-pages.v1","invalid source indexes")
    counts=Counter();entries=[];unresolved=[];resource_packages=[];system_packages=[];system_classes=Counter()
    def add(row):
        entries.append(dict(id=f"poi{len(entries)+1:06}",**row))
    @lru_cache(maxsize=512)
    def mesh_box(mid):
        filename(mid,r"m\d{5}")
        m=load(world_dir/"meshes"/(mid+".json"))
        require(m["id"]==mid and len(m["positions"])==3*w["meshes"][mid]["vertices"],"mesh identity mismatch")
        return bounds(m["positions"])
    @lru_cache(maxsize=256)
    def page_box(pid):
        filename(pid,r"c\d{4}p\d{4}")
        p=load(world_dir/"pages"/(pid+".json"))
        require(len(p["placements"])==w["pages"][pid]["placements"],"page count mismatch")
        boxes=[transform_bounds(mesh_box(r["mesh"]),(r["position_m"],r["rotation_xyzw"],r["scale"])) for r in p["placements"]]
        return union(boxes)
    for g in w.get("facilities",[]):
        boxes=[page_box(i) for i in g["page_ids"]]
        box=union([b for b in boxes if b is not None])
        pos=[(x+y)/2 for x,y in zip(*box)] if box else None
        add(dict(category="facility",label=g["label"],position_m=pos,bounds_m=box,root_position_m=g["root_position_m"],
            facility_id=g["id"],actor=g["actor"],definition=g["definition"],packages=g["packages"],page_ids=g["page_ids"],
            evidence="composed_geometry_bounds_center" if box else "unlocated_no_geometry",activation_resolved=False))
        counts["facility_groups"]+=1;counts["facilities_located"]+=bool(box)
    package_rows={p["package"]:p for p in a["packages"]}
    uses=defaultdict(list)
    for c in scene["cells"]:
        for root in c["roots"]:
            for dep in scene["definitions"].get(root["definition"],{}).get("packages",[]):
                if not EXCLUDE.search(Path(dep["package"]).stem) and set(dep["roles"]) & {"base","visual","unclassified"}:
                    uses[dep["package"]].append((root,dep))
    for i,(package,refs) in enumerate(sorted(uses.items()),1):
        try:
            entry=package_rows[package]
            detail=load(assemblies/filename(entry["file"],r"level_\d+\.json"))
            require(detail["schema"]=="ai3d.unreal-assembly-package.v1" and detail["package"]==package,"package identity mismatch")
            found,bad,classes=resource_actors(detail)
            level=detail["level_report"]
            exports=level.get("export_types",{})
            matches={k:v for k,v in exports.items() if SYSTEM_CLASS.search(k)}
            if matches:
                system_classes.update(matches)
                system_packages.append(dict(package=package,export_classes=matches,linked_instances=len(refs),status=detail["status"]))
            if classes or RESOURCE_PACKAGE.search(Path(package).stem):
                resource_packages.append(dict(package=package,actor_classes=classes,export_classes=exports,linked_instances=len(refs),status=detail["status"],located_templates=len(found),unresolved_templates=len(bad),
                    export_count=level.get("summary",{}).get("exports"),exports_loaded=level.get("summary",{}).get("exports_loaded")))
            for f in found+bad:counts["candidate_"+f["resource_evidence"]]+=1
            if bad:unresolved.extend(bad)
            counts["resource_actor_templates"]+=len(found);counts["unresolved_resource_actor_templates"]+=len(bad)
            for root,dep in refs:
                t=vec(root["position_m"],3);q=unit(root["rotation_xyzw"]);s=vec(root["scale"],3)
                for f in found:
                    p=rotate(q,[v*k for v,k in zip(f["local_position_m"],s)])
                    p=[a+b for a,b in zip(t,p)]
                    add(dict(f,category="resource_actor",position_m=p,block_actor=root["actor"],definition=root["definition"],
                        roles=dep["roles"],primary_candidate=dep["primary_candidate"],activation_resolved=False))
                    counts["resource_actor_instances"]+=1
            counts["packages_scanned"]+=1
        except (ValueError,KeyError,TypeError,OSError) as e:
            unresolved.append(dict(package=package,issue=str(e)));counts["package_scan_errors"]+=1
        if i%250==0 or i==len(uses):print(f"[{i}/{len(uses)}] resource metadata packages",flush=True)
    counts["resource_named_packages"]=len(resource_packages)
    counts["resource_system_export_packages"]=len(system_packages)
    counts["resource_system_export_classes"]=len(system_classes)
    return dict(schema="ai3d.world-poi-candidates.v1",page_index_sha256=digest(world_dir/"index.json"),summary=dict(counts),
        entries=entries,resource_packages=resource_packages,unresolved=unresolved,activation_resolved=False,
        resource_system_export_classes=dict(system_classes),resource_system_packages=system_packages,
        caveats=["Facility bounds centers are camera targets, not verified entrances.",
                 "Resource candidates are name-matched actor roots or static mesh actors in explicitly seed-named packages, not live spawns or verified resource types.",
                 "System export-class matches are broad discovery leads; foliage and generic spawners may be unrelated to harvestable resources.",
                 "No inference for absent location, attached actors, template inheritance or runtime procedural generation."])

def union(boxes):
    if not boxes:return None
    return [[min(b[0][i] for b in boxes) for i in range(3)],[max(b[1][i] for b in boxes) for i in range(3)]]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("scene","assemblies","world-pages","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--authorized",action="store_true",required=True)
    a=p.parse_args();require(not a.output.exists(),"output exists")
    d=build(a.scene,a.assemblies,a.world_pages);write(a.output,d)
    print(json.dumps(d["summary"],indent=2))
if __name__=="__main__":main()
