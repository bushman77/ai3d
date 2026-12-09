"""Find sampled floor surfaces near a point in one local facility library."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import re

from tools.unreal.facility_floor_audit import read_json, rotate, sub, cross

FLOOR=re.compile(r"floor|stairs|platform|walkway|plateau",re.I)

def world_point(v,q,s,t):
    return tuple(a+b for a,b in zip(rotate(q,[a*b for a,b in zip(v,s)]),t))

def grid_triangle(a,b,c,origin,step,n,radius,vertical):
    e,f=sub(b,a),sub(c,a)
    normal=cross(e,f);length=math.hypot(*normal)
    if not length or normal[2]/length<0.65:return
    # Project the nonvertical triangle onto XY; barycentrics give exact Z.
    det=normal[2]
    limits=[]
    for k in (0,1):
        lo=math.ceil((min(a[k],b[k],c[k])-origin[k]-1e-8)/step)
        hi=math.floor((max(a[k],b[k],c[k])-origin[k]+1e-8)/step)
        limits.append(range(max(-n,lo),min(n,hi)+1))
    for i in limits[0]:
        for j in limits[1]:
            if math.hypot(i,j)*step>radius+1e-8:continue
            x,y=origin[0]+i*step,origin[1]+j*step
            dx,dy=x-a[0],y-a[1]
            u=(dx*f[1]-dy*f[0])/det
            v=(e[0]*dy-e[1]*dx)/det
            if u< -1e-8 or v< -1e-8 or u+v>1+1e-8:continue
            z=a[2]+u*e[2]+v*f[2]
            if abs(z-origin[2])<=vertical:
                yield i,j,(x,y,z),normal[2]/length

def search(directory,index,facility,pos,radius=24,step=1,vertical=20):
    if len(pos)!=3 or not all(math.isfinite(v) and abs(v)<=1e6 for v in pos):
        raise ValueError("Invalid position")
    if not (1<=radius<=64 and 0.5<=step<=4 and 1<=vertical<=64):
        raise ValueError("Invalid search bounds")
    g=next((g for g in index["facilities"] if g["id"]==facility),None)
    if g is None:raise ValueError("Unknown facility")
    # Compare candidate eye positions to the original eye position.
    origin=(pos[0],pos[1],pos[2]-1.7)
    n=math.floor(radius/step)
    rows=defaultdict(list)
    for pid in dict.fromkeys(g["page_ids"]):
        page=read_json(directory,"pages",pid,r"c\d{4}p\d{4}")
        if len(page["placements"])!=index["pages"][pid]["placements"]:
            raise ValueError("Page count mismatch")
        for i,r in enumerate(page["placements"]):
            if FLOOR.search(index["meshes"][r["mesh"]]["mesh_path"]):
                rows[r["mesh"]].append((pid,i,r))
    best=[];tested=0;near=0
    for mid,instances in rows.items():
        m=read_json(directory,"meshes",mid,r"m\d{5}")
        meta=index["meshes"][mid];p=m["positions"];idx=m["indices"]
        if m["id"]!=mid or len(p)!=3*meta["vertices"] or len(idx)!=meta["indices"] or len(idx)%3 or not p or not all(math.isfinite(v) for v in p) or any(type(i) is not int or not 0<=i<len(p)//3 for i in idx):
            raise ValueError("Invalid mesh geometry")
        lo=[min(p[k::3]) for k in range(3)];hi=[max(p[k::3]) for k in range(3)]
        for pid,i,r in instances:
            tested+=1
            q,s,t=r["rotation_xyzw"],r["scale"],r["position_m"]
            if len(q)!=4 or len(s)!=3 or len(t)!=3 or not all(math.isfinite(v) for v in [*q,*s,*t]) or min(s)<=0 or abs(math.hypot(*q)-1)>1e-4:
                raise ValueError("Invalid placement transform")
            q=[v/math.hypot(*q) for v in q]
            corners=[world_point((x,y,z),q,s,t) for x in (lo[0],hi[0]) for y in (lo[1],hi[1]) for z in (lo[2],hi[2])]
            if any(min(v[k] for v in corners)>origin[k]+w or max(v[k] for v in corners)<origin[k]-w for k,w in enumerate((radius,radius,vertical))):continue
            near+=1
            vertices=[world_point(p[k:k+3],q,s,t) for k in range(0,len(p),3)]
            samples={}
            for j in range(0,len(idx),3):
                a,b,c=(vertices[k] for k in idx[j:j+3])
                for gx,gy,point,nz in grid_triangle(a,b,c,origin,step,n,radius,vertical):
                    # Deduplicate shared edges at millimetre resolution.
                    key=(gx,gy,round(point[2],3))
                    samples[key]=(point,nz,j//3)
            if not samples:continue
            point,nz,tri=min(samples.values(),key=lambda r:math.dist(r[0],origin))
            best.append(dict(page_id=pid,placement_index=i,mesh_id=mid,mesh_reference=meta["mesh_path"],
                surface_m=point,camera_m=[point[0],point[1],point[2]+1.7],
                distance_m=math.dist(point,origin),normal_z=nz,triangle_index=tri,
                sampled_surface_points=len(samples)))
    best.sort(key=lambda r:(r["distance_m"],r["page_id"],r["placement_index"]))
    return dict(facility_id=facility,position_m=pos,radius_m=radius,step_m=step,vertical_m=vertical,
        named_floor_placements=tested,nearby_bounds=near,candidate_placements=len(best),candidates=best[:20],
        caveat="Upward-facing triangles of floor-named meshes only, sampled grid; not proven walkable or clear of obstacles. No runtime activation or residency inferred.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pages",type=Path);p.add_argument("facility")
    p.add_argument("--position",nargs=3,type=float,required=True)
    p.add_argument("--radius",type=float,default=24)
    p.add_argument("--step",type=float,default=1)
    p.add_argument("--vertical",type=float,default=20)
    p.add_argument("--authorized",action="store_true",required=True)
    a=p.parse_args()
    index=json.loads((a.pages/"index.json").read_bytes())
    print(json.dumps(search(a.pages,index,a.facility,a.position,a.radius,a.step,a.vertical),indent=2,allow_nan=False))

if __name__=="__main__":main()
