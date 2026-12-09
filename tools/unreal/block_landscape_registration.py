"""Plan provisional block landscape registration from authorized local audit reports.

No texture export, geometry alteration or activation inference.
"""
import argparse
import base64
from collections import Counter
import json
import math
from pathlib import Path
from .assembly_local import vec,unit,rotator,compose
from .underground_audit import transform_bounds

def require(ok,msg):
    if not ok:raise ValueError(msg)

def value(row,key,default=None):
    p=row.get(key)
    if p is None:return default
    require(p["decoded"],"undecoded_"+key)
    return p["value"]

def transform(row,root=False):
    require(row.get("template") is None,"template_requires_review")
    require(all(value(row,k,False) is False for k in ("absolute_location","absolute_rotation","absolute_scale")),"absolute_transform")
    if root:require(value(row,"attach_parent") is None,"attached_landscape_root")
    t=vec(value(row,"relative_location_cm",[0,0,0]),3)
    q=rotator(value(row,"relative_rotation_deg",dict(pitch=0,yaw=0,roll=0)))
    s=vec(value(row,"relative_scale",[1,1,1]),3)
    require(min(s)>0,"nonpositive_scale")
    return ([v/100 for v in t] if root else t,q,[v/100 for v in s] if root else s)

def actor_offsets(metadata):
    """Read actual serialized landscape actor section origins by exact root."""
    require(metadata["schema"]=="ai3d.unreal-landscape-package-inspection.v1","invalid metadata")
    out={}
    for level in metadata["levels"]:
        for actor in level["records"]:
            if "root_component" not in actor:continue
            root=value(actor,"root_component")
            if not root or not root.get("path"):continue
            offset=actor.get("landscape_section_offset")
            # Absent is distinct from explicitly serialized zero.
            if offset is None:continue
            require(root["path"] not in out,"duplicate landscape root")
            out[root["path"]]=dict(package=level["package"],actor=actor["path"],property=offset)
    return out

def relative_sections(level,offsets):
    """Accept a uniform section-origin difference, not arbitrary per-component moves."""
    groups={}
    checks={c["component"]:c for c in level["section_checks"]}
    for c in level["components"]:
        check=checks[c["component"]]
        groups.setdefault(check.get("root"),[]).append((c,check))
    allowed={}
    for root,rows in groups.items():
        if not any(c["section_status"] in ("missing_nonzero_translation","section_translation_mismatch") for _,c in rows):continue
        try:
            require(root is not None,"root missing")
            deltas=set();positions=set();explicit=0
            for c,check in rows:
                require(check["section_status"] in ("serialized_translation_matches_section","provisional_zero_translation","missing_nonzero_translation","section_translation_mismatch"),"unrelated section error")
                ct=transform(c["transform"])
                require(value(c["transform"],"attach_parent")["path"]==root,"attachment mismatch")
                q=check["component_quads"];x,y=check["section_x"],check["section_y"]
                require(q>0 and x%q==0 and y%q==0 and ct[0][2]==0 and ct[2]==[1,1,1] and math.hypot(*ct[1][:3])<1e-7,"invalid section geometry")
                actual=tuple(ct[0][:2]);require(all(v==round(v) for v in actual),"nonintegral translation")
                require(actual not in positions,"duplicate component position");positions.add(actual)
                deltas.add((x-actual[0],y-actual[1]))
                if check["serialized_location"] is not None:
                    require(check["serialized_location"]==ct[0],"translation replay mismatch");explicit+=1
                else:require(c["transform"].get("relative_location_cm") is None and ct[0]==[0,0,0],"invalid omitted default")
            require(len(deltas)==1,"inconsistent root offset")
            delta=list(next(iter(deltas)));require(delta!=[0,0],"zero offset")
            record=offsets.get(root)
            if record is not None:
                require(record["package"]==level["package"] and record["property"]["decoded"] and record["property"]["value"]==delta,"serialized actor section offset mismatch")
                evidence="serialized_actor_section_offset"
            else:
                # This opt-in path preserves the actual root-relative positions,
                # including omitted default zero, and never invents translations.
                evidence="consistent_explicit_root_relative" if explicit else "omitted_zero_root_relative_candidate"
            for c,check in rows:
                allowed[c["component"]]=dict(section_origin_offset=delta,evidence=evidence)
        except (ValueError,KeyError,TypeError):
            continue
    return allowed

def template(level,masks,offsets=None):
    roots={r["path"]:r for r in level["roots"]}
    checks={r["component"]:r for r in level["section_checks"]}
    require(len(checks)==len(level["components"])==level["expected_components"],"incomplete_components")
    require(not level["errors"],"audit_errors")
    require(not any(e["mismatches"] for e in level["neighbor_edge_checks"]),"height_seam_mismatch")
    result=[];issues=[]
    relative=relative_sections(level,offsets) if offsets is not None else {}
    for c in level["components"]:
        ident=c["component"]
        try:
            check=checks[ident]
            recovery=relative.get(ident)
            require(recovery is not None or check["section_status"] in ("serialized_translation_matches_section","provisional_zero_translation"),check["section_status"])
            r=roots[check["root"]]
            rt=transform(r,True)
            ct=transform(c["transform"])
            require(value(c["transform"],"attach_parent")["path"]==check["root"],"attachment_mismatch")
            delta=recovery["section_origin_offset"] if recovery else [0,0]
            require(ct[0]==[check["section_x"]-delta[0],check["section_y"]-delta[1],0] and ct[2]==[1,1,1] and math.hypot(*ct[1][:3])<1e-7,"component_transform_requires_review")
            a=c["sample_audit"];require(a["status"]=="decoded","height_not_decoded")
            n=a["logical_side"];require(n==check["component_quads"]+1,"topology_mismatch")
            m=masks.get(ident)
            require(c["visibility_name_candidates"] in (0,1),"ambiguous_visibility")
            require(bool(m)==bool(c["visibility_name_candidates"]),"mask_inventory_mismatch")
            if m:
                require(m["width"]==m["height"]==n,"mask_dimensions")
                raw=base64.b64decode(m["values_base64"],validate=True)
                require(len(raw)==n*n,"mask_length")
            box=([ct[0][0],ct[0][1],a["min_local_height"]],[ct[0][0]+n-1,ct[0][1]+n-1,a["max_local_height"]])
            local=transform_bounds(box,rt)
            result.append(dict(component=ident,section_xy=ct[0][:2],logical_side=n,root_transform=rt,
                bounds_m=local,mask_candidate=bool(m),section_status=check["section_status"]))
            if recovery:result[-1]["root_relative_recovery"]=recovery
        except (ValueError,KeyError,TypeError) as e:issues.append(dict(component=ident,issue=str(e)))
    # Keep incomplete templates isolated, rather than introducing known holes.
    return dict(package=level["package"],components=result,issues=issues,complete=not issues)

def distance_xy(box,focus):
    return math.hypot(*(max(box[0][i]-focus[i],0,focus[i]-box[1][i]) for i in range(2)))

def plan(audit,visibility,scene,focus,radius,offsets=None):
    require(audit["schema"]=="ai3d.block-heightmap-audit.v1" and audit["summary"]["height_data_decoded"],"invalid_height_audit")
    require(visibility["schema"]=="ai3d.block-visibility-component-candidates.v1" and visibility["summary"]["component_rectangles_resolved"] and visibility["engine"]==audit["engine"],"invalid_mask_audit")
    require(scene["schema"]=="ai3d.world-scene-candidate-index.v1","invalid_scene")
    masks={}
    for level in visibility["levels"]:
        for c in level["components"]:
            m=c["local_mask"];require(m["status"]=="decoded_component_candidate" and c["component"] not in masks,"invalid_mask")
            masks[c["component"]]=m
    require(len(masks)==visibility["summary"]["decoded_component_masks"],"mask_count_mismatch")
    expected={c["component"] for l in audit["levels"] for c in l["components"] if c["visibility_name_candidates"]}
    require(expected==set(masks),"mask_identity_mismatch")
    templates={l["package"]:template(l,masks,offsets) for l in audit["levels"]}
    require(len(templates)==len(audit["levels"]),"duplicate_package")
    counts=Counter();placements=[];near=[];linked=set()
    for cell in scene["cells"]:
        for root in cell["roots"]:
            deps=scene["definitions"].get(root["definition"],{}).get("packages",[])
            for dep in deps:
                package=dep["package"]
                if package not in templates:continue
                linked.add(package)
                t=templates[package]
                role="primary_candidate" if dep["primary_candidate"] else "other_candidate"
                row=dict(actor=root["actor"],definition=root["definition"],package=package,roles=dep["roles"],classification=role,
                         root_position_m=root["position_m"],root_rotation_xyzw=root["rotation_xyzw"],root_scale=root["scale"])
                counts[role+"_links"]+=1
                if not t["complete"]:
                    counts["incomplete_template_links"]+=1
                    placements.append(dict(row,status="template_review_required"))
                    continue
                try:
                    tr=(vec(root["position_m"],3),unit(root["rotation_xyzw"]),vec(root["scale"],3))
                    require(min(tr[2])>0,"invalid_block_scale")
                    boxes=[transform_bounds(c["bounds_m"],tr) for c in t["components"]]
                    box=([min(b[0][i] for b in boxes) for i in range(3)],[max(b[1][i] for b in boxes) for i in range(3)])
                    d=distance_xy(box,focus)
                    row.update(status="provisional_bounds",bounds_m=box,component_count=len(boxes),distance_xy_m=d)
                    counts[role+"_components"]+=len(boxes)
                    if d<=radius:near.append(row)
                    placements.append(row)
                except (ValueError,KeyError,TypeError) as e:
                    counts["block_transform_review"]+=1
                    placements.append(dict(row,status="block_transform_review",issue=str(e)))
    counts["root_relative_recovered_components"]=sum("root_relative_recovery" in c for t in templates.values() if t["complete"] for c in t["components"])
    counts["root_relative_recovered_templates"]=sum(any("root_relative_recovery" in c for c in t["components"]) for t in templates.values() if t["complete"])
    counts.update(templates=len(templates),complete_templates=sum(t["complete"] for t in templates.values()),unlinked_templates=len(set(templates)-linked),nearby_links=len(near))
    return dict(schema="ai3d.block-landscape-registration-plan.v1",summary=dict(counts),focus_xy_m=focus,radius_m=radius,
                placement_resolved=False,runtime_activation_resolved=False,templates=list(templates.values()),
                root_relative_offsets=offsets,
                placements=placements,nearby=sorted(near,key=lambda r:r["distance_xy_m"]),
                unlinked_templates=sorted(set(templates)-linked),
                caveats=["Conservative AABBs; not actual surface intersection. Block root transforms are provisional.",
                         "All nonprimary dependencies remain separate; no variant activation is inferred.",
                         "Incomplete templates withheld. Masks are decoded candidates; no threshold or world orientation validated."])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("audit","visibility","scene","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--focus",nargs=2,type=float,required=True)
    p.add_argument("--radius",type=float,default=512)
    p.add_argument("--metadata",type=Path,help="Original landscape package metadata, for actor section offsets")
    p.add_argument("--root-relative-preview",action="store_true",help="Opt in to coherent root-relative section origin candidates")
    p.add_argument("--authorized",action="store_true",required=True)
    a=p.parse_args();require(not a.output.exists(),"output_exists");require(all(math.isfinite(v) for v in a.focus) and 0<a.radius<=10000,"invalid_focus")
    audit,visibility,scene=(json.loads(f.read_text()) for f in (a.audit,a.visibility,a.scene))
    offsets=None
    if a.root_relative_preview:
        require(a.metadata is not None,"root-relative preview requires original metadata")
        metadata=json.loads(a.metadata.read_text());require(metadata["engine"]==audit["engine"],"metadata engine mismatch")
        offsets=actor_offsets(metadata)
    d=plan(audit,visibility,scene,a.focus,a.radius,offsets)
    with a.output.open("x") as f:json.dump(d,f,separators=(",",":"),allow_nan=False)
    print(json.dumps(d["summary"],indent=2))
    print("\n=== NEARBY LANDSCAPE CANDIDATES ===")
    for r in d["nearby"]:
        print(r["classification"],Path(r["package"]).name,r["component_count"],"components", "bounds",[[round(v,2) for v in b] for b in r["bounds_m"]])

if __name__=="__main__":main()
