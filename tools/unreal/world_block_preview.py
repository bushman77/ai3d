"""Index standard world blocks and reuse an authorized assembly preview at their recorded roots.

Explicit hypothesis: serialized block roots are in the same coordinate frame
as the primary landscape, and assembly level streaming transform is identity.
Neither hypothesis establishes verified world placement or active variants.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

from tools.unreal.assembly_local import compose, rotator, unit, vec
from tools.unreal.environment_glb import MAX_JSON, require

def prop(row,key,default,allow_default):
    p=row.get(key)
    if p is None:
        if not allow_default:raise ValueError("missing_"+key)
        return default
    if not p.get("decoded"):raise ValueError("undecoded_"+key)
    return p.get("value")

def root_transform(block,origin_cm,source=None):
    actor=block["actor"]
    root=block.get("root_component_record") or {}
    ref=prop(actor,"root_component",None,False)
    if not ref or ref.get("path")!=root.get("path") or root.get("outer")!=actor["path"]:
        raise ValueError("root_identity_mismatch")
    # Defaults in this diagnostic are a declared hypothesis and permitted
    # only when the report has no template reference.
    defaults=root.get("template") is None
    if source is not None:
        require(source["path"]==root["path"] and source["outer"]==actor["path"],"root_source_identity_mismatch")
        chain=source["source_chain"]
        require(source["template_status"]=="template_chain_ended" and chain and
                chain[0]["path"]==root["path"] and chain[0]["template"]==root.get("template"),
                "root_template_chain_unresolved")
        fields=source["first_serialized_properties"]
        parser=source.get("parser_fields") or {}
        # Use first serialized properties, never an undecoded override.
        # A fully traversed chain plus the parser's standard default is
        # sufficient only for this explicitly provisional preview.
        mapping={"relative_location_cm":("RelativeLocation","translation_cm",[0,0,0]),
                 "relative_rotation_deg":("RelativeRotation","rotation_deg",dict(pitch=0,yaw=0,roll=0)),
                 "relative_scale":("RelativeScale3D","scale",[1,1,1]),
                 "attach_parent":("AttachParent","attach_parent",None),
                 "absolute_location":("bAbsoluteLocation",None,False),
                 "absolute_rotation":("bAbsoluteRotation",None,False),
                 "absolute_scale":("bAbsoluteScale",None,False)}
        root=dict(root)
        for key,(name,pk,default) in mapping.items():
            if name in fields:
                value=fields[name]["property"]
                require(value.get("decoded"),"undecoded_"+name)
                if root.get(key) is not None:
                    old=prop(root,key,None,False)
                    new=value.get("value")
                    if key=="attach_parent" and old is not None and new is not None:
                        require(old.get("path")==new.get("path") and old.get("index")==new.get("index"),"root_source_mismatch_"+name)
                    else:
                        require(old==new,"root_source_mismatch_"+name)
                root[key]=value
            else:
                require(root.get(key) is None,"root_source_missing_"+name)
                if pk is not None:
                    require(pk in parser and parser[pk]==default,"parser_default_mismatch_"+name)
                root[key]={"decoded":True,"value":default}
        socket=fields.get("AttachSocketName")
        if socket is not None:
            p=socket["property"]
            require(p.get("decoded") and p.get("value") in (None,"","None"),"root_socket_requires_review")
        defaults=False
    if prop(root,"attach_parent",None,defaults) is not None:
        raise ValueError("attached_block_root")
    for key in ("absolute_location","absolute_rotation","absolute_scale"):
        if prop(root,key,False,defaults) is not False:
            raise ValueError("absolute_flag_requires_review")
    p=vec(prop(root,"relative_location_cm",None,False),3)
    r=prop(root,"relative_rotation_deg",dict(pitch=0,yaw=0,roll=0),defaults)
    s=vec(prop(root,"relative_scale",[1,1,1],defaults),3)
    if min(s)<=0 or max(s)>1000:raise ValueError("unsupported_root_scale")
    t=[(a-b)/100 for a,b in zip(p,origin_cm)]
    return t,rotator(r),s

def definition(block):
    return (block["actor"].get("block_property_probes",{}).get("m_TerrainBlockAsset",{})
            .get("interpretations",{}).get("object_reference") or {}).get("path")

def catalog(blocks,origin_cm,sources=None):
    require(blocks.get("schema")=="ai3d.unreal-content-block-inspection.v1","Invalid block report")
    rows=[];issues=Counter();counts=Counter();seen=set()
    source_map={}
    if sources is not None:
        require(sources.get("schema")=="ai3d.unreal-world-root-sources.v1","Invalid root sources report")
        source_map={(r["package"],r["actor"]):r["root"] for r in sources["records"]}
        require(len(source_map)==len(sources["records"]),"Duplicate root source")
    for package in blocks["packages"]:
        for block in package["blocks"]:
            if block["kind"]!="standard":continue
            actor=block["actor"]["path"]
            require(actor not in seen,"Duplicate block actor path")
            seen.add(actor)
            path=definition(block)
            counts[path or "<unresolved>"]+=1
            row=dict(actor=actor,definition=path,package=package["package"],placement_resolved=False)
            try:
                if not path:raise ValueError("definition_unresolved")
                if package["summary"]["status"]!="serialized_metadata_read":raise ValueError("package_incomplete")
                source=source_map.get((package["package"],actor))
                if sources is not None and source is None:raise ValueError("root_source_unavailable")
                t,q,s=root_transform(block,origin_cm,source)
                row.update(status="candidate_root",position_m=t,rotation_xyzw=q,scale=s)
            except (ValueError,KeyError,TypeError) as exc:
                row.update(status="review_required",issue=str(exc))
                issues[str(exc)]+=1
            rows.append(row)
    return dict(schema="ai3d.world-block-root-preview.v1",terrain_origin_cm=origin_cm,
                placement_resolved=False,summary=dict(standard_blocks=len(rows),definitions=len(counts),
                candidate_roots=sum(r["status"]=="candidate_root" for r in rows),issues=dict(issues)),
                definition_counts=dict(counts),records=rows)

def render(index,assembly,preview):
    require(assembly.get("schema")=="ai3d.unreal-assembly-inspection.v1","Invalid assembly report")
    require(preview.get("schema")=="ai3d.environment-preview.v1" and
            preview.get("placement_status")=="provisional_assembly_local_manual_origin_not_world" and
            preview.get("manual_origin_m")==[0,0,0],"Expected unshifted assembly-local preview")
    deps=[d for d in assembly["dependencies"] if d["role"]=="visual" and
          d["indexed_matches"]==[preview["source_package"]] and d["status"]=="serialized_metadata_read"]
    require(len(deps)==1,"Visual package identity mismatch")
    target=assembly["definition"]
    matches=[r for r in index["records"] if r["definition"]==target]
    require(matches,"No matching world blocks")
    require(preview["placements"],"No assembly placements")
    result=[];blocks=[];issues=Counter()
    for row in matches:
        if row["status"]!="candidate_root":
            issues[row["issue"]]+=1;continue
        try:
            root=(row["position_m"],row["rotation_xyzw"],row["scale"])
            batch=[]
            for p in preview["placements"]:
                t,q,s=compose(root,(vec(p["position_m"],3),unit(p["rotation_xyzw"]),vec(p["scale"],3)))
                require(all(0<v<=1000 for v in s),"Unsupported composed scale")
                batch.append(dict(mesh=p["mesh"],position_m=t,rotation_xyzw=q,scale=s))
            result.extend(batch)
            blocks.append(row)
        except (ValueError,KeyError,TypeError) as exc:issues[str(exc)]+=1
    require(0<len(result)<=20000,"No renderable placements or viewer placement budget exceeded")
    return dict(schema="ai3d.environment-preview.v1",coordinate_space="viewer_grid_m_z_up",
                placement_status="provisional_block_root_placement_streaming_unverified",
                placement_resolved=False,definition=target,terrain_origin_cm=index["terrain_origin_cm"],
                source_package=preview["source_package"],meshes=preview["meshes"],placements=result,
                sources=preview.get("sources",[]),blocks=blocks,
                summary=dict(matching_blocks=len(matches),rendered_blocks=len(blocks),
                             unique_meshes=len(preview["meshes"]),placements=len(result),
                             unresolved_blocks=len(matches)-len(blocks),issues=dict(issues)))

def write(path,data,limit=None):
    raw=json.dumps(data,allow_nan=False,separators=(",",":")).encode()
    require(limit is None or len(raw)<=limit,"Viewer JSON budget exceeded")
    with path.open("xb") as f:f.write(raw)
    print(json.dumps(data["summary"],indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("catalog")
    a.add_argument("blocks",type=Path);a.add_argument("output",type=Path)
    a.add_argument("--terrain-origin-cm",type=float,nargs=3,required=True)
    a.add_argument("--root-sources",type=Path)
    b=sub.add_parser("render")
    for key in ("catalog","assembly","preview","output"):b.add_argument(key,type=Path)
    for parser in (a,b):
        parser.add_argument("--authorized",required=True,action="store_true")
        parser.add_argument("--provisional",required=True,action="store_true")
    args=p.parse_args()
    load=lambda f:json.loads(f.read_text())
    if args.command=="catalog":
        write(args.output,catalog(load(args.blocks),vec(args.terrain_origin_cm,3),load(args.root_sources) if args.root_sources else None))
    else:
        write(args.output,render(load(args.catalog),load(args.assembly),load(args.preview)),MAX_JSON)

if __name__=="__main__":main()
