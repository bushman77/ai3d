"""Convert AI3D static-interchange GLB into a local environment preview.

This first importer deliberately supports the validated AI3D single-mesh
interchange format, not arbitrary glTF scenes. No source placement inference.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

from ai3d.export.eqemu.grid_stream import read_glb, MAX_TILE_BYTES

MAX_JSON = 16 * 1024 * 1024

def require(ok, message):
    if not ok:
        raise ValueError(message)

def vector(value, size):
    return isinstance(value, (list, tuple)) and len(value)==size and all(
        type(v) in (int,float) and math.isfinite(v) and abs(v)<=1e7 for v in value)

def convert_points(points, triangles, axes):
    require(axes in ("ai3d-unreal","gltf"),"Explicit axis convention required")
    require(all(vector(p,3) for p in points),"Invalid source positions")
    # AI3D Unreal exporter swaps UE Y/Z (cm -> m). Undo that swap for
    # the viewer's source-grid X,Y,Z. Standard glTF uses right-handed Y-up.
    converted=[(x,z if axes=="ai3d-unreal" else -z,y) for x,y,z in points]
    indices=[i for a,b,c in triangles for i in ((a,c,b) if axes=="ai3d-unreal" else (a,b,c))]
    return converted,indices

def make_preview(path, axes, *, position=None, anchor=None, placements=None, yaw=0, scale=1):
    path=Path(path)
    require(path.is_file() and path.stat().st_size<=MAX_TILE_BYTES,"Missing or oversized GLB")
    raw=path.read_bytes()
    points,_,_,triangles=read_glb(raw)
    points,indices=convert_points(points,triangles,axes)
    lo=[min(p[i] for p in points) for i in range(3)]
    hi=[max(p[i] for p in points) for i in range(3)]
    require(sum(v is not None for v in (position,anchor,placements))==1,"Choose one placement mode")
    require(math.isfinite(scale) and 0<scale<=1000 and math.isfinite(yaw),"Invalid scale or yaw")
    if placements is not None:
        require(yaw==0 and scale==1,"Placement file provides its own rotations and scales")
        require(isinstance(placements,list) and 0<len(placements)<=20000,"Invalid placement list")
        rows=placements
        status="explicit_user_placements_unverified"
    else:
        if anchor is not None:
            require(isinstance(anchor,dict) and vector(anchor.get("grid_m"),2) and
                    vector([anchor.get("elevation_m")],1),"Invalid viewer sample")
            # Ground the lowest local vertex at a manually selected sample.
            position=[*anchor["grid_m"],anchor["elevation_m"]-lo[2]*scale]
            status="manual_grounded_preview_not_source_placement"
        else:
            status="explicit_user_placement_unverified"
        require(vector(position,3),"Invalid position")
        a=math.radians(yaw)/2
        rows=[dict(position_m=position,rotation_xyzw=[0,0,math.sin(a),math.cos(a)],scale=[scale]*3)]
    result=[]
    for row in rows:
        require(isinstance(row,dict),"Invalid placement record")
        p,r,s=(row.get(k) for k in ("position_m","rotation_xyzw","scale"))
        require(vector(p,3) and vector(r,4) and vector(s,3) and
                all(0<v<=1000 for v in s) and abs(math.hypot(*r)-1)<=1e-4,"Invalid explicit transform")
        result.append(dict(mesh="mesh0",position_m=p,rotation_xyzw=r,scale=s))
    return dict(schema="ai3d.environment-preview.v1",coordinate_space="viewer_grid_m_z_up",
                placement_status=status,source_sha256=hashlib.sha256(raw).hexdigest(),
                source_name=path.name,source_axes=axes,local_bounds_m=[lo,hi],
                meshes=[dict(id="mesh0",positions=[v for p in points for v in p],
                             indices=indices,color=[.70,.53,.34])],placements=result)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("glb")
    p.add_argument("output")
    p.add_argument("--axes",required=True,choices=["ai3d-unreal","gltf"])
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--position",nargs=3,type=float,metavar=("X","Y","Z"))
    group.add_argument("--anchor-sample",help="JSON from viewer /sample; manual preview, not original placement")
    group.add_argument("--placements",help="JSON list of explicit position_m, rotation_xyzw and scale records")
    p.add_argument("--yaw-deg",type=float,default=0)
    p.add_argument("--scale",type=float,default=1)
    p.add_argument("--authorized",required=True,action="store_true")
    a=p.parse_args()
    def load(path):
        if path is None:return None
        f=Path(path)
        require(f.stat().st_size<=MAX_JSON,"Placement input exceeds budget")
        return json.loads(f.read_text())
    data=make_preview(a.glb,a.axes,position=a.position,anchor=load(a.anchor_sample),
                      placements=load(a.placements),yaw=a.yaw_deg,scale=a.scale)
    raw=json.dumps(data,separators=(",",":"),allow_nan=False).encode()
    require(len(raw)<=MAX_JSON,"Preview exceeds viewer 16 MiB JSON budget; use a lower-detail authorized GLB")
    with open(a.output,"xb") as f:f.write(raw)
    print(json.dumps(dict(output=a.output,source=data["source_name"],
          vertices=len(data["meshes"][0]["positions"])//3,triangles=len(data["meshes"][0]["indices"])//3,
          placements=len(data["placements"]),local_bounds_m=data["local_bounds_m"],
          placement_status=data["placement_status"],first_position_m=data["placements"][0]["position_m"]),indent=2))

if __name__=="__main__":
    main()
