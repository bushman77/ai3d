"""Register resource point candidates in the provisional viewer frame.

Test the centimeter/package-local hypothesis against exact-package composed
mesh origins. Geometry-origin bounds are evidence, not proof of registration.
Keep all resource roles and activation uncertainty visible.
"""
import argparse
from collections import Counter,defaultdict
from pathlib import Path
import json
from .assembly_local import vec,unit,rotate
from .world_scene_pages import load,write,filename,require

def box(rows):
    if not rows:return None
    return [[min(p[i] for p in rows) for i in range(3)],
            [max(p[i] for p in rows) for i in range(3)]]

def inside(p,b,margin=25):
    return all(b[0][i]-margin<=p[i]<=b[1][i]+margin for i in (0,1))

def project(p,root):
    t=vec(root["position_m"],3);q=unit(root["rotation_xyzw"]);s=vec(root["scale"],3)
    require(min(s)>0,"nonpositive root scale")
    v=rotate(q,[a*b/100 for a,b in zip(vec(p,3),s)])
    return [a+b for a,b in zip(t,v)]

def points(record):
    require(record["status"]=="decoded","record not decoded")
    counts=Counter()
    rows=[]
    require(len(record["zones"])==record["zone_count"],"zone count mismatch")
    for zi,z in enumerate(record["zones"]):
        require(z["zone_index"]==zi and len(z["groups"])==z["group_count"],"zone identity/count mismatch")
        counts["zones"]+=1
        for g in z["groups"]:
            name=g["resource_name"];vec(g["center_native"],3)
            require(isinstance(name,str) and name and len(g["clusters"])==g["cluster_count"],"group count mismatch")
            counts["groups"]+=1
            for ci,c in enumerate(g["clusters"]):
                require(len(c["points"])==c["point_count"],"point count mismatch")
                counts["clusters"]+=1
                for pi,p in enumerate(c["points"]):
                    vec(p["location_native"],3);vec(p["rotation_xyzw"],4)
                    require(isinstance(p["point_type"],str),"invalid point type")
                    counts["points"]+=1
                    rows.append(dict(zone=zi,group=name,cluster=ci,point=pi,location_native=p["location_native"],point_type=p["point_type"]))
    for k in ("zones","groups","clusters","points"):
        require(counts[k]==record[k[:-1]+"_count"],"record count mismatch: "+k)
    return rows

def build(resource,scene,local_dir,poi=None,preview=False):
    require(resource["schema"]=="ai3d.resource-point-data.v1" and scene["schema"]=="ai3d.world-scene-candidate-index.v1","schema mismatch")
    require(not preview or poi is not None,"preview requires base POI catalog")
    local=load(local_dir/"index.json")
    require(local["schema"]=="ai3d.world-assembly-local-batch.v1","local schema mismatch")
    require(local["engine"]==resource["engine"],"engine mismatch")
    by={p["package"]:p for p in local["packages"]}
    uses=defaultdict(list);seen=set()
    for cell in scene["cells"]:
        for root in cell["roots"]:
            for dep in scene["definitions"].get(root["definition"],{}).get("packages",[]):
                key=(root["actor"],dep["package"])
                require(key not in seen,"duplicate root/package link");seen.add(key)
                uses[dep["package"]].append((root,dep))
    counts=Counter();resources=Counter();records=[];preview_rows=[]
    for package in resource["packages"]:
        path=package["package"]
        for rec in package["records"]:
            if rec["status"]!="decoded":
                counts["unresolved_objects"]+=1;continue
            rows=points(rec);counts["source_points"]+=len(rows);counts["decoded_objects"]+=1
            if not rows:continue
            native=[r["location_native"] for r in rows]
            b=None;entry=by.get(path,{})
            if entry.get("file"):
                detail=load(local_dir/filename(entry["file"],r"local_\d+\.json"))
                require(detail["schema"]=="ai3d.assembly-local-preview.v1" and detail["package"]==path,"package identity mismatch")
                b=box([vec(p["position_m"],3) for p in detail["placements"]])
            cm_inside=sum(inside([v/100 for v in p],b) for p in native) if b else None
            metre_inside=sum(inside(p,b) for p in native) if b else None
            if b:
                counts["points_with_geometry_origin_evidence"]+=len(rows)
                counts["centimeter_hypothesis_xy_inside"]+=cm_inside
                counts["metre_hypothesis_xy_inside"]+=metre_inside
            refs=uses.get(path,[])
            counts["source_points_without_link"]+=len(rows) if not refs else 0
            record=dict(package=path,object_path=rec["path"],points=len(rows),native_bounds=box(native),
                mesh_origin_bounds_m=b,xy_margin_m=25,centimeter_hypothesis_inside=cm_inside,
                metre_hypothesis_inside=metre_inside,links=[])
            # A cluster navigation target is an actual source point (first Core,
            # or first available point), never a synthesized spawn location.
            representatives={}
            for r in rows:
                k=(r["zone"],r["group"],r["cluster"])
                old=representatives.get(k)
                if old is None or old["point_type"]!="EResourcePointType::Core" and r["point_type"]=="EResourcePointType::Core":
                    representatives[k]=r
            for root,dep in refs:
                primary=bool(dep["primary_candidate"])
                counts["primary_candidate_points" if primary else "other_candidate_points"]+=len(rows)
                record["links"].append(dict(actor=root["actor"],definition=root["definition"],roles=dep["roles"],primary_candidate=primary,
                    root_position_m=root["position_m"],sample_position_m=project(native[0],root)))
                if not preview or not primary:continue
                for r in representatives.values():
                    pos=project(r["location_native"],root)
                    preview_rows.append(dict(id=f"rcluster{len(preview_rows)+1:07}",category="resource_point",label=r["group"]+" cluster candidate",
                        resource_name=r["group"],position_m=pos,package=path,definition=root["definition"],block_actor=root["actor"],
                        object_path=rec["path"],zone=r["zone"],cluster=r["cluster"],point=r["point"],point_type=r["point_type"],
                        evidence="unverified_package_local_centimeter_hypothesis",activation_resolved=False))
                    resources[r["group"]]+=1
            records.append(record)
    require(counts["source_points"]==resource["summary"]["decoded_points"],"total point count mismatch")
    require(counts["decoded_objects"]==resource["summary"]["complete_point_objects"],"object count mismatch")
    counts["preview_cluster_targets"]=len(preview_rows)
    report=dict(schema="ai3d.resource-registration-audit.v1",summary=dict(counts),records=records,
        placement_resolved=False,activation_resolved=False,preview_resource_counts=dict(resources),
        caveats=["XY comparison uses composed mesh origins and 25m margin, not physical mesh bounds or terrain collision.",
                 "Centimeter/package-local transform is a hypothesis, not an inferred correction.",
                 "Preview includes primary candidate links only and one actual point per nonempty cluster. No runtime spawn selection."])
    if preview:
        require(poi["schema"]=="ai3d.world-poi-candidates.v1","POI schema mismatch")
        require(not any(r["category"]=="resource_point" for r in poi["entries"]),"base POI already contains resource points")
        poi=dict(poi,entries=poi["entries"]+preview_rows,summary=dict(poi["summary"],resource_cluster_preview_targets=len(preview_rows)))
        poi["caveats"]=[*poi.get("caveats",[]),*report["caveats"]]
    return report,poi

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("resources","scene","local","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--base-poi",type=Path);p.add_argument("--preview-poi",type=Path)
    p.add_argument("--authorized",required=True,action="store_true")
    a=p.parse_args()
    require(bool(a.base_poi)==bool(a.preview_poi),"preview requires both POI paths")
    require(not a.output.exists() and (not a.preview_poi or not a.preview_poi.exists()),"output exists")
    report,poi=build(load(a.resources),load(a.scene),a.local,load(a.base_poi) if a.base_poi else None,bool(a.preview_poi))
    write(a.output,report)
    if a.preview_poi:write(a.preview_poi,poi)
    print(json.dumps(report["summary"],indent=2))
    print("Preview cluster counts:",json.dumps(report["preview_resource_counts"],indent=2))
if __name__=="__main__":main()
