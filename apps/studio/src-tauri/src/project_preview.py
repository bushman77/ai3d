"""Bounded, read-only project preview generation using only Python stdlib.

These are sampled geometry/placement previews, not textured screenshots.
Never execute project scripts, follow external asset references or write files.
"""
import base64
import json
import math
import os
from pathlib import Path
import struct
import sys
import zlib

W, H = 480, 270
MAX_POINTS = 24000
MAX_FILE = 256 * 1024 * 1024

def require(ok, message):
    if not ok:
        raise ValueError(message)

def local(root, path):
    root = Path(root).resolve(strict=True)
    path = Path(path).resolve(strict=True)
    require(path.is_relative_to(root) and path.is_file(), "Asset outside project")
    return path

def read_json(root, path):
    path = local(root, path)
    require(path.stat().st_size <= 32 * 1024 * 1024, "JSON preview budget exceeded")
    return json.loads(path.read_text(encoding="utf-8"))

def vector(p):
    return len(p) == 3 and all(type(v) in (float, int) and math.isfinite(v) and abs(v) < 1e12 for v in p)

def sample_indices(n, limit):
    return range(0, n, max(1, (n + limit - 1) // limit))

def world(root):
    index = read_json(root, root / "index.json")
    require(index["schema"] == "ai3d.world-preview-pages.v1", "Unknown world index")
    name = index.get("overview")
    require(name == "overview" and name in index["pages"], "No world overview")
    data = read_json(root, root / "pages/overview.json")
    rows = data["placements"]
    points = [tuple(rows[i]["position_m"]) for i in sample_indices(len(rows), MAX_POINTS)]
    require(all(vector(p) for p in points), "Invalid world positions")
    return points

def mul(a, b):
    return [sum(a[k*4+r] * b[c*4+k] for k in range(4)) for c in range(4) for r in range(4)]

IDENTITY = [1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]

def transform(node):
    if "matrix" in node:
        m = node["matrix"]
        require(len(m) == 16 and all(math.isfinite(v) for v in m), "Invalid node matrix")
        return m
    x,y,z,w = node.get("rotation", [0,0,0,1])
    sx,sy,sz = node.get("scale", [1,1,1])
    tx,ty,tz = node.get("translation", [0,0,0])
    return [(1-2*(y*y+z*z))*sx,2*(x*y+w*z)*sx,2*(x*z-w*y)*sx,0,
            2*(x*y-w*z)*sy,(1-2*(x*x+z*z))*sy,2*(y*z+w*x)*sy,0,
            2*(x*z+w*y)*sz,2*(y*z-w*x)*sz,(1-2*(x*x+y*y))*sz,0,
            tx,ty,tz,1]

def glb(root, path):
    path = local(root, path)
    require(20 <= path.stat().st_size <= MAX_FILE, "GLB preview budget exceeded")
    with path.open("rb") as f:
        magic,version,size = struct.unpack("<4sII", f.read(12))
        require(magic == b"glTF" and version == 2 and size == path.stat().st_size, "Unsupported GLB")
        length,kind = struct.unpack("<I4s", f.read(8))
        require(kind == b"JSON" and 0 < length <= 16*1024*1024 and 20+length+8 <= size, "Invalid GLB JSON")
        meta = json.loads(f.read(length))
        nbin,kind = struct.unpack("<I4s", f.read(8))
        require(kind == b"BIN\0" and f.tell()+nbin <= size, "Missing GLB binary data")
        binary_start = f.tell()
        nodes = meta.get("nodes", [])
        scenes = meta.get("scenes", [])
        require(0 < len(nodes) <= 10000 and bool(scenes), "No bounded GLB scene")
        scene = scenes[meta.get("scene", 0)]
        work = [(i, IDENTITY, ()) for i in reversed(scene.get("nodes", []))]
        prims = []
        visits = 0
        while work:
            i,parent,ancestors = work.pop()
            visits += 1
            require(visits <= 10000 and len(ancestors) <= 64 and i not in ancestors and 0 <= i < len(nodes), "Invalid GLB hierarchy")
            node = nodes[i]
            m = mul(parent, transform(node))
            for child in reversed(node.get("children", [])):
                work.append((child,m,ancestors+(i,)))
            if "mesh" in node:
                for prim in meta["meshes"][node["mesh"]]["primitives"]:
                    if "POSITION" in prim.get("attributes", {}):
                        prims.append((prim["attributes"]["POSITION"],m))
                        require(len(prims) <= 4096,"Too many GLB primitives")
        points = []
        budget = max(1, MAX_POINTS // max(1,len(prims)))
        for accessor,m in prims:
            a = meta["accessors"][accessor]
            if a.get("type") != "VEC3" or a.get("componentType") != 5126 or "sparse" in a or "bufferView" not in a:
                continue
            b = meta["bufferViews"][a["bufferView"]]
            if b.get("buffer",0) != 0 or "EXT_meshopt_compression" in b.get("extensions",{}):
                continue
            start = b.get("byteOffset",0)+a.get("byteOffset",0)
            stride = b.get("byteStride",12)
            count = a["count"]
            require(12 <= stride <= 256 and count > 0 and 0 <= start and start+(count-1)*stride+12 <= nbin, "Invalid GLB position range")
            for j in sample_indices(count,budget):
                f.seek(binary_start+start+j*stride)
                x,y,z = struct.unpack("<3f", f.read(12))
                p = (m[0]*x+m[4]*y+m[8]*z+m[12], m[2]*x+m[6]*y+m[10]*z+m[14], m[1]*x+m[5]*y+m[9]*z+m[13])
                require(vector(p), "Invalid GLB position")
                points.append((p[0],-p[1],p[2])) # glTF Y-up -> right-handed Z-up
        return points

def representative(root):
    for name in ("building.glb","settlement.glb","07_rigged.glb","06_game.glb","05_painted.glb","03_shape.glb"):
        p=root/name
        if p.is_file():
            return local(root,p)
    # Only project-owned meshes; don't follow arbitrary manifest paths.
    files=[]
    seen=0
    for folder,dirs,names in os.walk(root,followlinks=False):
        seen+=len(dirs)+1
        require(seen<=4096,"Project directory scan budget exceeded")
        rel=Path(folder).relative_to(root)
        dirs[:]=sorted(d for d in dirs if not (Path(folder)/d).is_symlink()) if len(rel.parts)<4 else []
        for name in sorted(names):
            seen+=1
            require(seen<=4096,"Project file scan budget exceeded")
            p=Path(folder)/name
            if p.suffix.lower()==".glb" and not p.is_symlink():
                files.append(local(root,p))
    require(bool(files),"No project-owned GLB")
    return min(files,key=lambda p:(p.name not in ("building.glb","near.glb"),p.name=="infrastructure.glb",len(p.relative_to(root).parts),str(p)))

def crc(name):
    value=0
    for byte in name.encode("ascii")+b"\0":
        value ^= byte<<24
        for _ in range(8):
            value=((value<<1)^(0x04C11DB7 if value&0x80000000 else 0))&0xffffffff
    return value

def eqg(root):
    path=local(root,root/(root.name+".eqg"))
    require(16 <= path.stat().st_size <= MAX_FILE,"Archive preview budget exceeded")
    with path.open("rb") as f:
        offset,magic,version=struct.unpack("<I4sI",f.read(12))
        require(magic==b"PFS " and version==0x20000 and 12<=offset<=path.stat().st_size-4,"Unsupported archive")
        f.seek(offset)
        count,=struct.unpack("<I",f.read(4))
        require(0<count<=10000 and offset+4+count*12<=path.stat().st_size,"Invalid directory")
        wanted=crc(root.name+".ter")
        entries=[struct.unpack("<III",f.read(12)) for _ in range(count)]
        matches=[(start,size) for ident,start,size in entries if ident==wanted]
        require(len(matches)==1,"No matching terrain payload")
        start,size=matches[0]
        require(12<=start<offset and 24<=size<=MAX_FILE,"Invalid terrain entry")
        f.seek(start)
        raw=bytearray()
        while len(raw)<size:
            require(f.tell()+8<=offset,"Truncated terrain block")
            compressed,original=struct.unpack("<II",f.read(8))
            require(0<compressed<=min(offset-f.tell(),4*1024*1024) and 0<original<=min(size-len(raw),4*1024*1024),"Invalid terrain block")
            inflater=zlib.decompressobj()
            block=inflater.decompress(f.read(compressed),original+1)
            require(len(block)==original and inflater.eof and not inflater.unused_data,"Invalid compressed terrain")
            raw.extend(block)
    magic,ver,strings,mats,verts,tris=struct.unpack_from("<4s5I",raw)
    require(magic==b"EQGT" and ver==2 and mats==1 and verts>0 and tris>0,"Only native single-material EQGT v2 previews supported")
    pos=24+strings
    require(pos+16<=len(raw),"Invalid material offset")
    _,_,_,props=struct.unpack_from("<4I",raw,pos)
    pos+=16+12*props
    require(pos+verts*32+tris*20==len(raw),"Unsupported EQGT layout")
    points=[struct.unpack_from("<3f",raw,pos+32*i) for i in sample_indices(verts,MAX_POINTS)]
    require(all(vector(p) for p in points),"Invalid terrain positions")
    return points

def png(pixels):
    def chunk(kind,data):
        return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))
    raw=b"".join(b"\0"+pixels[y*W*3:(y+1)*W*3] for y in range(H))
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",W,H,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(raw,4))+chunk(b"IEND",b"")

def render(points,kind):
    require(0<len(points)<=MAX_POINTS,"No sampled geometry")
    # Actual world coordinates in plan view; an orthographic oblique view
    # for meshes/terrain. No invented terrain or textures.
    if kind=="world":
        projected=[(x,-y,z) for x,y,z in points]
        palette=(80,190,176)
    else:
        projected=[(.866*x-.5*y,-.25*x-.433*y-.866*z,.433*x+.75*y-.5*z) for x,y,z in points]
        palette=(185,190,212) if kind=="export" else (215,181,133)
    lo=[min(p[i] for p in projected) for i in range(3)]
    hi=[max(p[i] for p in projected) for i in range(3)]
    scale=min((W-48)/max(hi[0]-lo[0],1e-9),(H-48)/max(hi[1]-lo[1],1e-9))
    cx=(hi[0]+lo[0])/2;cy=(hi[1]+lo[1])/2
    pixels=bytearray((18,27,37))*(W*H)
    radius=2 if kind=="world" or len(points)<2000 else 1
    for x,y,z in sorted(projected,key=lambda p:p[2]):
        px=round((x-cx)*scale+W/2);py=round((y-cy)*scale+H/2)
        shade=.58+.42*(z-lo[2])/max(hi[2]-lo[2],1e-9)
        rgb=bytes(round(c*shade) for c in palette)
        for yy in range(max(0,py-radius),min(H,py+radius+1)):
            for xx in range(max(0,px-radius),min(W,px+radius+1)):
                at=(yy*W+xx)*3
                pixels[at:at+3]=rgb
    return png(pixels)

def layout_points(root,path,schema):
    data=read_json(root,path)
    require(data.get("schema")==schema,"Unknown architecture layout")
    rows=data["buildings"]
    require(0<len(rows)<=2000,"Layout preview budget exceeded")
    result=[]
    for row in rows:
        x0,y0,x1,y1=row["bounds_xy"]
        x,y,z=row["position"]
        require(vector((x0,y0,z)) and vector((x1,y1,z)) and x0<=x1 and y0<=y1,"Invalid building bounds")
        # Closed-pose AABB footprints from the actual layout report,
        # never synthesized building walls or inferred heights.
        for i in range(3):
            for j in range(3):
                result.append((x0+(x1-x0)*i/2,y0+(y1-y0)*j/2,z))
    return result

def geometry(root,kind):
    root=Path(root).resolve(strict=True)
    if kind=="world":points=world(root)
    elif kind=="export":points=eqg(root)
    elif kind=="architecture" and (root/"layout.json").is_file():
        points=layout_points(root,root/"layout.json","ai3d.settlement.layout.v1")
    elif kind=="architecture" and (root/"pack.json").is_file():
        points=layout_points(root,root/"pack.json","ai3d.settlement.game_pack.v1")
    elif kind in ("architecture","character"):points=glb(root,representative(root))
    else:raise ValueError("Unsupported project type")
    require(0<len(points)<=MAX_POINTS and all(vector(p) for p in points),"No valid sampled geometry")
    return points

def preview(root,kind):
    return "data:image/png;base64,"+base64.b64encode(render(geometry(root,kind),kind)).decode("ascii")

if __name__=="__main__":
    try:
        if sys.argv[3:]==["--geometry"]:
            print(json.dumps({"points":geometry(sys.argv[1],sys.argv[2])},separators=(",",":")))
        else:
            print(json.dumps({"image":preview(sys.argv[1],sys.argv[2])}))
    except Exception as exc:
        print(json.dumps({"error":str(exc)[:1000]}))
