"""Provisional assembly-local transform composition; not world registration."""
import argparse
import json
import math
from collections import Counter
from pathlib import Path

def vec(v,n):
    if not isinstance(v,list) or len(v)!=n or not all(type(x) in (int,float) and math.isfinite(x) for x in v):
        raise ValueError("invalid_vector")
    return v

def mul(a,b):
    x,y,z,w=a; X,Y,Z,W=b
    return [w*X+x*W+y*Z-z*Y,w*Y-x*Z+y*W+z*X,
            w*Z+x*Y-y*X+z*W,w*W-x*X-y*Y-z*Z]

def unit(q):
    q=vec(q,4)
    n=math.hypot(*q)
    if abs(n-1)>1e-4: raise ValueError("invalid_quaternion")
    return [v/n for v in q]

def rotator(r):
    p,y,r=(math.radians(r[k])/2 for k in ("pitch","yaw","roll"))
    sp,cp=math.sin(p),math.cos(p)
    sy,cy=math.sin(y),math.cos(y)
    sr,cr=math.sin(r),math.cos(r)
    return unit([cr*sp*sy-sr*cp*cy,-cr*sp*cy-sr*cp*sy,
                 cr*cp*sy-sr*sp*cy,cr*cp*cy+sr*sp*sy])

def rotate(q,v):
    return mul(mul(q,[*v,0]),[-q[0],-q[1],-q[2],q[3]])[:3]

def compose(parent,child):
    p,q,s=parent; t,r,u=child
    # Do not silently discard shear from nonuniform parent scaling.
    if max(s)-min(s)>1e-7 and math.hypot(*r[:3])>1e-7:
        raise ValueError("nonuniform_parent_rotation_requires_matrix")
    v=rotate(q,[a*b for a,b in zip(s,t)])
    return ([a+b for a,b in zip(p,v)],unit(mul(q,r)),[a*b for a,b in zip(s,u)])

def checked_scale(value,kind,allow_mirrored=False):
    s=vec(value,3)
    if any(v==0 for v in s):
        raise ValueError(("zero_" if allow_mirrored else "nonpositive_")+kind+"_scale")
    if not allow_mirrored and min(s)<0:
        raise ValueError("nonpositive_"+kind+"_scale")
    return s

def resolve(assembly,sources,instances,*,allow_static=False,allow_templates=False,diagnostics=False,allow_mirrored=False):
    if assembly.get("schema")!="ai3d.unreal-assembly-inspection.v1" or sources.get("schema")!="ai3d.unreal-component-transform-sources.v1" or instances.get("schema")!="ai3d.unreal-assembly-instance-inspection.v1":
        raise ValueError("input_schema_mismatch")
    deps=[d for d in assembly["dependencies"] if d["role"]=="visual" and d["indexed_matches"]==[sources["package"]]]
    if len(deps)!=1 or deps[0]["status"]!="serialized_metadata_read":
        raise ValueError("visual_dependency_identity_mismatch")
    dep=deps[0]
    rows=dep["level_report"]["records"]
    components={r["path"]:r for r in sources["records"]}
    if len(components)!=len(sources["records"]):raise ValueError("duplicate_component")
    roots={r["path"]:(r.get("root_component") or {}).get("value") or {} for r in rows if "root_component" in r}
    kinds={r["path"]:r.get("mesh_kind") for r in rows}
    buffers={r["component_path"]:r for r in instances["records"] if r.get("package")==sources["package"] and "component_path" in r}
    memo={}
    def component(path,seen):
        if path in memo:return memo[path]
        if path in seen or len(seen)>=64:raise ValueError("attachment_cycle_or_depth")
        row=components.get(path)
        if row is None:raise ValueError("attachment_parent_missing")
        if row["template_status"]!="template_chain_ended" or (len(row["source_chain"])!=1 and not allow_templates):
            raise ValueError("template_inheritance_requires_review")
        fields=row["first_serialized_properties"]
        parser=row.get("parser_fields") or {}
        def value(key,default):
            if key not in fields:return default
            prop=fields[key]["property"]
            if not prop.get("decoded"):raise ValueError("undecoded_"+key)
            return prop.get("value")
        defaults={"RelativeLocation":[0,0,0],"RelativeRotation":{"pitch":0,"yaw":0,"roll":0},"RelativeScale3D":[1,1,1]}
        local=[]
        for key,pk in (("RelativeLocation","translation_cm"),("RelativeRotation","rotation_deg"),("RelativeScale3D","scale")):
            v=value(key,defaults[key])
            inherited=fields.get(key,{}).get("depth",0)>0
            if parser.get(pk)!=v and not (allow_templates and inherited):raise ValueError("parser_value_mismatch_"+key)
            local.append(v)
        t,r,s=local
        s=checked_scale(s,"component",allow_mirrored)
        x=(vec(t,3),rotator(r),s)
        if any(value(k,False) is not False for k in ("bAbsoluteLocation","bAbsoluteRotation","bAbsoluteScale")):
            raise ValueError("absolute_attachment_requires_review")
        if value("AttachSocketName",None) not in (None,"None",""):raise ValueError("socket_attachment_requires_review")
        parent=value("AttachParent",None)
        if parser.get("attach_parent")!=parent:raise ValueError("parser_parent_mismatch")
        if parent is not None:
            if not parent.get("path"):raise ValueError("parent_reference_unresolved")
            x=compose(component(parent["path"],seen|{path}),x)
        elif roots.get(row.get("outer"),{}).get("path")!=path:
            raise ValueError("unattached_nonroot_component")
        memo[path]=x
        return x
    placements=[];issues=Counter();resolved=0;failures=[]
    for audit in dep["mesh_hierarchy_audit"]:
        path=audit["component_path"]
        try:
            buf=buffers.get(path)
            if not audit.get("mesh_path"):raise ValueError("mesh_reference_unresolved")
            x=component(path,set())
            if kinds.get(path) in ("ism","hism","foliage") or not allow_static:
                if buf is None or buf.get("status")!="decoded_local_instances":
                    raise ValueError("instance_buffer_unresolved")
                if buf["mesh_path"]!=audit["mesh_path"]:raise ValueError("mesh_identity_mismatch")
                items=buf["instances"];expected=buf["instance_count"]
            elif kinds.get(path) in ("static","static_mesh","static_mesh_candidate","smc") and buf is None:
                # Ordinary static mesh component has one mesh at its component transform.
                items=[dict(translation_cm=[0,0,0],rotation_xyzw=[0,0,0,1],scale=[1,1,1])]
                expected=1
            else:raise ValueError("unsupported_mesh_component_kind")
            batch=[]
            for i,r in enumerate(items):
                s=checked_scale(r["scale"],"instance",allow_mirrored)
                t,q,s=compose(x,(vec(r["translation_cm"],3),unit(r["rotation_xyzw"]),s))
                batch.append(dict(mesh_path=audit["mesh_path"],component_path=path,instance_index=i,
                                  position_m=[v/100 for v in t],rotation_xyzw=q,scale=s))
            if len(batch)!=expected:raise ValueError("instance_count_mismatch")
            placements.extend(batch);resolved+=1
        except (ValueError,KeyError,TypeError) as e:
            issues[str(e)]+=1
            if diagnostics:failures.append(dict(component_path=path,mesh_path=audit.get("mesh_path"),issue=str(e)))
    result=dict(schema="ai3d.assembly-local-preview.v1",package=sources["package"],
                placement_status="provisional_parser_defaults_assembly_local_not_world",
                placement_resolved=False,summary=dict(components=len(dep["mesh_hierarchy_audit"]),
                resolved_components=resolved,placements=len(placements),issues=dict(issues)),placements=placements)
    if allow_mirrored:result["mirrored_scale_enabled"]=True
    if diagnostics:result["failures"]=failures
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("assembly","sources","instances","output"):p.add_argument(name,type=Path)
    p.add_argument("--authorized",required=True,action="store_true")
    p.add_argument("--allow-parser-defaults",required=True,action="store_true")
    a=p.parse_args()
    d=resolve(*(json.loads(f.read_text()) for f in (a.assembly,a.sources,a.instances)))
    with a.output.open("x") as f:json.dump(d,f,allow_nan=False,separators=(",",":"))
    print(json.dumps(d["summary"],indent=2))

if __name__=="__main__":main()
