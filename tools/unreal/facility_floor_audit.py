"""Read-only vertical triangle audit of one isolated facility.

No renderer budget, source edits, or inferred collision surfaces.
"""
import json
import math
import re
from collections import defaultdict
from heapq import nsmallest

EPS=1e-8

def dot(a,b):
    return sum(x*y for x,y in zip(a,b))

def cross(a,b):
    return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])

def sub(a,b):
    return tuple(x-y for x,y in zip(a,b))

def rotate(q,v):
    u=cross(q[:3],v)
    w=cross(q[:3],u)
    return tuple(v[i]+2*(q[3]*u[i]+w[i]) for i in range(3))

def ray_box(o,d,lo,hi):
    near,far=0.0,math.inf
    for x,v,a,b in zip(o,d,lo,hi):
        if abs(v)<1e-15:
            if x<a-EPS or x>b+EPS:return False
            continue
        t1,t2=sorted(((a-EPS-x)/v,(b+EPS-x)/v))
        near,far=max(near,t1),min(far,t2)
        if near>far:return False
    return True

def triangle(o,d,a,b,c):
    e,f=sub(b,a),sub(c,a)
    p=cross(d,f);det=dot(e,p)
    if abs(det)<=1e-14*math.hypot(*e)*math.hypot(*p):return None
    v=sub(o,a);u=dot(v,p)/det
    if u<-EPS or u>1+EPS:return None
    q=cross(v,e);w=dot(d,q)/det
    if w<-EPS or u+w>1+EPS:return None
    t=dot(f,q)/det
    return (max(0,t),cross(e,f)) if t>=-EPS else None

def read_json(root,kind,ident,pattern):
    if not re.fullmatch(pattern,ident):raise ValueError("Invalid geometry ID")
    return json.loads((root/kind/(ident+".json")).read_bytes())

def audit(directory,index,facility,pos):
    if len(pos)!=3 or not all(math.isfinite(v) and abs(v)<=1e6 for v in pos):
        raise ValueError("Invalid audit position")
    g=next((g for g in index.get("facilities",[]) if g["id"]==facility),None)
    if g is None:raise ValueError("Unknown facility")
    rows=defaultdict(list);page_ids=list(dict.fromkeys(g["page_ids"]))
    for pid in page_ids:
        page=read_json(directory,"pages",pid,r"c\d{4}p\d{4}")
        if len(page["placements"])!=index["pages"][pid]["placements"]:
            raise ValueError("Page count mismatch")
        for i,r in enumerate(page["placements"]):rows[r["mesh"]].append((pid,i,r))
    hits=[];floor_hits=[];hit_count=0;floor_count=0;tested=0;bounds_pass=0
    page_stats={pid:dict(placements=0,bounds_pass=0,triangle_hits=0,floor_candidates=0) for pid in page_ids}
    # Process each unique mesh once; do not retain a whole facility of vertices.
    for mid,instances in rows.items():
        m=read_json(directory,"meshes",mid,r"m\d{5}")
        meta=index["meshes"][mid];p=m["positions"];idx=m["indices"]
        if m["id"]!=mid or len(p)!=3*meta["vertices"] or len(idx)!=meta["indices"] or len(idx)%3:
            raise ValueError("Mesh identity or count mismatch")
        if not p or not all(math.isfinite(v) for v in p) or any(type(i) is not int or not 0<=i<len(p)//3 for i in idx):
            raise ValueError("Invalid mesh geometry")
        lo=[min(p[i::3]) for i in range(3)];hi=[max(p[i::3]) for i in range(3)]
        for pid,i,r in instances:
            stat=page_stats[pid];stat["placements"]+=1;tested+=1
            q=r["rotation_xyzw"];s=r["scale"];t=r["position_m"]
            if len(q)!=4 or len(s)!=3 or len(t)!=3 or not all(math.isfinite(v) for v in [*q,*s,*t]) or min(s)<=0 or abs(math.hypot(*q)-1)>1e-4:
                raise ValueError("Invalid placement transform")
            q=[v/math.hypot(*q) for v in q];inv=[-q[0],-q[1],-q[2],q[3]]
            # Transform world downward ray into mesh space without normalizing:
            # its parameter remains a world-space distance in metres.
            o=tuple(v/k for v,k in zip(rotate(inv,sub(pos,t)),s))
            d=tuple(v/k for v,k in zip(rotate(inv,(0,0,-1)),s))
            if not ray_box(o,d,lo,hi):continue
            stat["bounds_pass"]+=1;bounds_pass+=1
            for j in range(0,len(idx),3):
                a,b,c=(p[3*k:3*k+3] for k in idx[j:j+3])
                h=triangle(o,d,a,b,c)
                if h is None:continue
                dist,n=h
                world_n=rotate(q,tuple(v/k for v,k in zip(n,s)))
                norm=math.hypot(*world_n)
                if norm==0:continue
                nz=world_n[2]/norm
                item=dict(page_id=pid,placement_index=i,mesh_id=mid,mesh_reference=meta["mesh_path"],
                          triangle_index=j//3,z_m=pos[2]-dist,distance_m=dist,normal_z=nz,
                          floor_candidate=abs(nz)>=0.65)
                hit_count+=1;stat["triangle_hits"]+=1;hits.append(item)
                if item["floor_candidate"]:
                    floor_count+=1;stat["floor_candidates"]+=1;floor_hits.append(item)
                # Bound result memory while retaining the closest hits of each class.
                if len(hits)>128:hits=nsmallest(64,hits,key=lambda h:h["distance_m"])
                if len(floor_hits)>128:floor_hits=nsmallest(64,floor_hits,key=lambda h:h["distance_m"])
    key=lambda h:(h["distance_m"],h["page_id"],h["placement_index"],h["triangle_index"])
    return dict(schema="ai3d.facility-floor-audit.v1",facility_id=facility,position_m=list(pos),
                pages_examined=len(page_ids),placements_examined=tested,bounds_pass=bounds_pass,
                triangle_hit_count=hit_count,floor_candidate_count=floor_count,
                hits=sorted(hits,key=key)[:64],floor_candidates=sorted(floor_hits,key=key)[:64],
                page_stats=page_stats,normal_threshold=0.65,
                caveat="All selected facility library pages, downward ray at one XY. Two-sided slope candidates are not proven walkable, may be props or ceilings, and do not establish runtime activation. No base terrain or unimported geometry tested.")
