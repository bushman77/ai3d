"""Convert AI3D indexed terrain GLBs one section at a time, without Blender/OBJ.

Only the regular static terrain interchange emitted by tools/unreal/Glb.cs
is supported. Checkpoints are immutable, content-addressed tile outputs.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import time

from .archive import MAX_PAYLOAD, require
from .generate import checkerboard, zone_name
from .native import VERTEX, TRIANGLE, zone_payload
from .stream_pfs import digest, write_pfs
from tools.unreal.terrain_manifest import load_manifest, boundaries, compare

MAX_TILE_BYTES = 32 * 1024 * 1024
MAX_VERTICES = 300_000
MAX_TRIANGLES = 600_000
VERSION = 1


def peak_rss_mib():
    try:
        import resource
        rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(rss/(1024*1024 if sys.platform=="darwin" else 1024),2)
    except ImportError:
        return None


def read_glb(raw):
    require(20 <= len(raw) <= MAX_TILE_BYTES,"Unsupported tile GLB size")
    magic,version,length=struct.unpack_from("<4sII",raw)
    require((magic,version,length)==(b"glTF",2,len(raw)),"Invalid GLB header")
    n,kind=struct.unpack_from("<I4s",raw,12)
    end=20+n
    require(kind==b"JSON" and end+8<=len(raw),"Invalid GLB JSON chunk")
    d=json.loads(raw[20:end])
    n,kind=struct.unpack_from("<I4s",raw,end)
    require(kind==b"BIN\0" and end+8+n==len(raw),"Invalid GLB binary chunk")
    binary=memoryview(raw)[end+8:]
    require(d["asset"]["version"]=="2.0" and not d.get("extensionsRequired") and
            d.get("scene")==0 and d["scenes"]==[{"nodes":[0]}] and d["nodes"]==[{"mesh":0}] and
            len(d["meshes"])==1 and len(d["meshes"][0]["primitives"])==1 and
            len(d["buffers"])==1 and "uri" not in d["buffers"][0] and
            d["buffers"][0]["byteLength"]<=len(binary),"Unsupported GLB scene layout")
    p=d["meshes"][0]["primitives"][0]
    require(p.get("mode",4)==4 and not p.get("extensions") and not p.get("targets") and
            set(p["attributes"])=={"POSITION","NORMAL","TEXCOORD_0"},"Unsupported mesh attributes")
    def read(index,typ,component,fmt,limit):
        a=d["accessors"][index]
        require(a["type"]==typ and a["componentType"]==component and
                not a.get("normalized") and "sparse" not in a,"Unsupported accessor")
        count=a["count"]
        require(type(count) is int and 0<count<=limit,"Tile accessor exceeds budget")
        v=d["bufferViews"][a["bufferView"]]
        record=struct.Struct(fmt)
        start=v.get("byteOffset",0)+a.get("byteOffset",0)
        require(v["buffer"]==0 and v.get("byteStride",record.size)==record.size and
                start>=v.get("byteOffset",0)>=0 and
                start+count*record.size<=v.get("byteOffset",0)+v["byteLength"]<=len(binary),
                "Invalid accessor range")
        return list(record.iter_unpack(binary[start:start+count*record.size]))
    pos=read(p["attributes"]["POSITION"],"VEC3",5126,"<3f",MAX_VERTICES)
    norm=read(p["attributes"]["NORMAL"],"VEC3",5126,"<3f",MAX_VERTICES)
    uv=read(p["attributes"]["TEXCOORD_0"],"VEC2",5126,"<2f",MAX_VERTICES)
    ind=read(p["indices"],"SCALAR",5125,"<I",MAX_TRIANGLES*3)
    require(len(pos)==len(norm)==len(uv) and len(ind)%3==0,"Mismatched tile buffer counts")
    require(all(i[0]<len(pos) for i in ind),"Invalid tile index")
    tris=[(ind[i][0],ind[i+1][0],ind[i+2][0]) for i in range(0,len(ind),3)]
    require(all(len(set(t))==3 for t in tris),"Repeated triangle index")
    return pos,norm,uv,tris


def tile_checkpoint(work,key,t,scale,tol):
    path=t["file"]
    require(path.stat().st_size<=MAX_TILE_BYTES,"Tile exceeds 32 MiB GLB budget")
    raw=path.read_bytes()
    signature={"version":VERSION,"source_sha256":hashlib.sha256(raw).hexdigest(),
               "coordinate":list(key),"translation":list(t["translation"]),
               "rotation":list(t["rotation"]),"scale":list(t["scale"]),
               "bounds":list(t["bounds"]),"eq_scale":scale,"tolerance":tol}
    fingerprint=hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()
    dst=work/f"{key[0]}_{key[1]}_{fingerprint}"
    if dst.exists():
        info=json.loads((dst/"tile.json").read_text())
        require(info["signature"]==signature,"Checkpoint signature mismatch")
        for name,stride,count in (("vertices.bin",32,info["vertices"]),("triangles.bin",20,info["triangles"])):
            p=dst/name
            require(p.stat().st_size==stride*count and digest(p)==info["hashes"][name],
                    "Checkpoint corrupt; remove only this checkpoint and retry: "+str(dst))
        return dst,info,True
    require(t["rotation"]==(0,0,0) and t["scale"]==(1,1,1),
            "Direct grid supports translation only")
    pos,norm,uv,tris=read_glb(raw)
    del raw
    tx,ty,tz=t["translation"]
    # GLB (x,y,z) -> Blender (x,-z,y) -> EQ (-Y,X,Z).
    points=[(x+tx,-z+ty,y+tz) for x,y,z in pos]
    sides=boundaries(points,tris,t["bounds"],tol)
    with tempfile.TemporaryDirectory(prefix=".tile-",dir=work) as tmp:
        stage=Path(tmp)/"tile"
        stage.mkdir()
        with (stage/"vertices.bin").open("wb") as out:
            for (x,y,z),(nx,ny,nz),(u,v) in zip(points,norm,uv):
                require(all(math.isfinite(a) and abs(a)<=1e9 for a in (x,y,z,nx,ny,nz,u,v)),
                        "Nonfinite or excessive tile vertex")
                require(.99<=nx*nx+ny*ny+nz*nz<=1.01,"Invalid tile normal")
                out.write(VERTEX.pack(-y*scale,x*scale,z*scale,nz,nx,ny,u,1-v))
        with (stage/"triangles.bin").open("wb") as out:
            for a,b,c in tris:
                out.write(TRIANGLE.pack(a,b,c,0,65536))
        info={"signature":signature,"vertices":len(pos),"triangles":len(tris),"sides":sides,
              "hashes":{name:digest(stage/name) for name in ("vertices.bin","triangles.bin")}}
        (stage/"tile.json").write_text(json.dumps(info))
        stage.rename(dst)
    return dst,info,False


def terrain_header(nv,nt):
    strings=b"terrain\0Opaque_MaxCB1.fx\0e_TextureDiffuse0\0terrain.png\0"
    return (struct.pack("<4s5I",b"EQGT",2,len(strings),1,nv,nt)+strings+
            struct.pack("<4I",0,0,8,1)+struct.pack("<3I",strings.index(b"e_TextureDiffuse0"),2,strings.index(b"terrain.png")))


def convert_grid(manifest,output_root,zone,work,*,scale=2.0,preview=False,white=False):
    zone_name(zone)
    require(math.isfinite(scale) and 0<scale<=10000,"Invalid EQ scale")
    tiles,w,h,tol=load_manifest(manifest,allow_preview=preview)
    excluded={(x,y) for y in range(h) for x in range(w)}-set(tiles)
    root=Path(output_root).expanduser().resolve()
    root.mkdir(parents=True,exist_ok=True)
    target=root/zone
    require(not target.exists() and not target.is_symlink(),"Output already exists: "+str(target))
    work=Path(work).expanduser().resolve()
    require(work!=target and not work.is_relative_to(target),"Work directory must be outside final output")
    work.mkdir(parents=True,exist_ok=True)
    # Linux advisory lock released automatically on process exit.
    import fcntl
    with (work/".lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return _convert(tiles,w,h,tol,excluded,root,target,zone,work,scale,white)


def _convert(tiles,w,h,tol,excluded,root,target,zone,work,scale,white):
    started=time.monotonic()
    inventory={}
    nv=nt=reused=seams=0
    max_error=0.0
    for i,key in enumerate(sorted(tiles,key=lambda p:(p[1],p[0])),1):
        dst,info,cached=tile_checkpoint(work,key,tiles[key],scale,tol)
        x,y=key
        # Only this tile and one previous edge record are loaded for comparison.
        for neighbor,own,other in (((x-1,y),"west","east"),((x,y-1),"north","south")):
            if neighbor in inventory:
                previous=json.loads((inventory[neighbor][0]/"tile.json").read_text())
                max_error=max(max_error,compare(info["sides"][own],previous["sides"][other],tol))
                seams+=1
        inventory[key]=(dst,info["vertices"],info["triangles"])
        nv+=info["vertices"]
        nt+=info["triangles"]
        reused+=int(cached)
        print(f"[{i}/{len(tiles)}] tile {key}: {'reused' if cached else 'converted'}; "
              f"vertices={info['vertices']} triangles={info['triangles']} peak_rss_mib={peak_rss_mib()}",flush=True)
        del info
    require(seams==sum((x+1,y) in tiles for x,y in tiles)+sum((x,y+1) in tiles for x,y in tiles),
            "Missing adjacent boundary checks")
    require(nv<2**32 and nt<2**32 and nv*32+nt*20+(nv*4 if white else 0)+4096<=MAX_PAYLOAD,
            "Grid exceeds current single archive budget; partition output")
    with tempfile.TemporaryDirectory(prefix=".grid-",dir=root) as tmp:
        stage=Path(tmp)/"zone"
        stage.mkdir()
        ter=Path(tmp)/"terrain.bin"
        zon=Path(tmp)/"zone.bin"
        png=Path(tmp)/"terrain.png"
        with ter.open("wb") as out:
            out.write(terrain_header(nv,nt))
            for dst,_,_ in inventory.values():
                with (dst/"vertices.bin").open("rb") as src:
                    shutil.copyfileobj(src,out,length=65536)
            base=0
            for dst,vertices,triangles in inventory.values():
                with (dst/"triangles.bin").open("rb") as src:
                    for chunk in iter(lambda:src.read(20*4096),b""):
                        for a,b,c,material,flags in TRIANGLE.iter_unpack(chunk):
                            require(max(a,b,c)<vertices and material==0 and flags==65536,"Invalid checkpoint triangle")
                            out.write(TRIANGLE.pack(a+base,b+base,c+base,material,flags))
                base+=vertices
        raw=zone_payload(zone,nv,False)
        with zon.open("wb") as out:
            out.write(raw if not white else raw[:4]+struct.pack("<I",2)+raw[8:]+struct.pack("<I",nv))
            if white:
                remaining=nv*4
                while remaining:
                    n=min(8192,remaining)
                    out.write(b"\xff"*n)
                    remaining-=n
        png.write_bytes(checkerboard())
        archive=stage/(zone+".eqg")
        report=write_pfs(archive,{zone+".ter":ter,zone+".zon":zon,"terrain.png":png})
        report.update(status="partial_preview_validated" if excluded else "grid_archive_validated",
                      zone=zone,grid_width=w,grid_height=h,tiles=len(tiles),
                      excluded_tiles=[list(p) for p in sorted(excluded)],reused_tiles=reused,
                      vertices=nv,triangles=nt,adjacent_boundaries=seams,max_seam_error_m=max_error,
                      eq_scale=scale,white_lighting=white,peak_rss_mib=peak_rss_mib(),
                      elapsed_seconds=round(time.monotonic()-started,3),
                      compiler="indexed_grid_stream_v1",archive=archive.name,
                      caveats=["Only indexed static heightfield terrain; checkerboard material.",
                               "Source height validation precedes this stage; runtime collision and rendering unverified."])
        (stage/"report.json").write_text(json.dumps(report,indent=2)+"\n")
        require(not target.exists() and not target.is_symlink(),"Output already exists")
        stage.rename(target)
    return report
