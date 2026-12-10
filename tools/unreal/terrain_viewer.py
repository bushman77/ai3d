"""Local, read-only terrain diagnostics for authorized AI3D heightfield atlases."""
import argparse
from array import array
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import math
from pathlib import Path
import struct
import sys
from urllib.parse import parse_qs, urlsplit
import zlib

MAX_ATLAS = 64 * 1024 * 1024
THUMB = 128


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def decode(raw, c, q):
    """Unreal RG height in BGRA storage; verify all duplicated component edges."""
    side = c * (q + 1)
    n = c * q + 1
    require(len(raw) == side * side * 4, "Unexpected BGRA length")
    packed = bytearray(side * side * 2)
    packed[0::2], packed[1::2] = raw[1::4], raw[2::4]
    stored = array("H")
    stored.frombytes(packed)
    if sys.byteorder != "little":
        stored.byteswap()
    for k in range(1, c):
        a = k * (q + 1)
        require(stored[(a-1)*side:a*side] == stored[a*side:(a+1)*side],
                "Component Y duplicate mismatch")
        require(all(stored[y*side+a-1] == stored[y*side+a] for y in range(side)),
                "Component X duplicate mismatch")
    field = array("H")
    for y in range(n):
        cy = min(y // q, c - 1)
        row = (y + cy) * side
        for cx in range(c):
            start = row + cx * (q + 1)
            field.extend(stored[start:start + q + (cx == c-1)])
    require(len(field) == n*n, "Logical heightfield length mismatch")
    return field


def png_rgb(w, h, pixels):
    require(len(pixels) == w*h*3, "PNG geometry mismatch")
    def chunk(kind, data):
        return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))
    scan = bytearray()
    for y in range(h):
        scan.append(0)
        scan.extend(pixels[y*w*3:(y+1)*w*3])
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+
            chunk(b"IDAT",zlib.compress(scan,4))+chunk(b"IEND",b""))


def ramp(v, stops):
    v=max(0,min(1,v))*(len(stops)-1)
    k=min(int(v),len(stops)-2)
    f=v-k
    return tuple(round(a+(b-a)*f) for a,b in zip(stops[k],stops[k+1]))


ELEVATION=((21,37,72),(48,111,133),(116,153,104),(192,160,107),(246,236,210))
SLOPE=((26,53,67),(52,130,122),(220,180,67),(216,83,48),(255,232,231))


def image(field,n,size,mode,unit,spacing,lo,hi,z_offset=0):
    require(1<=size<=n and mode in ("elevation","slope"),"Invalid image request")
    pix=bytearray()
    if mode=="elevation":
        for y in range(size):
            sy=round(y*(n-1)/max(1,size-1))
            for x in range(size):
                sx=round(x*(n-1)/max(1,size-1))
                z=(field[sy*n+sx]-32768)*unit/128+z_offset
                pix.extend(ramp((z-lo)/max(hi-lo,1e-9),ELEVATION))
    else:
        # Max pooling, not sparse sampling: even a one-sample steep jump
        # remains visible in the overview. Check both incident endpoints.
        bins=array("H",[0])*(size*size)
        mapping=[min(size-1,i*size//n) for i in range(n)]
        for y in range(n):
            row=y*n
            br=mapping[y]*size
            for x in range(n):
                i=row+x
                v=field[i]
                if x+1<n:
                    d=abs(v-field[i+1])
                    a,b=br+mapping[x],br+mapping[x+1]
                    if d>bins[a]: bins[a]=d
                    if d>bins[b]: bins[b]=d
                if y+1<n:
                    d=abs(v-field[i+n])
                    a,b=br+mapping[x],mapping[y+1]*size+mapping[x]
                    if d>bins[a]: bins[a]=d
                    if d>bins[b]: bins[b]=d
        # Log scale: ratio 0..128, so the extreme jumps do not conceal
        # the moderate ones. Exact ratio is available in sample inspector.
        palette=[ramp(math.log1p(i*unit/(128*spacing))/math.log(129),SLOPE) for i in range(65536)]
        for v in bins:
            pix.extend(palette[v])
    return png_rgb(size,size,pix)


def mesh_samples(field,n,step):
    """Regular decimation with both true tile boundaries retained."""
    require(type(step) is int and 1<=step<=256,"Invalid mesh sample step")
    axis=list(range(0,n-1,step))+[n-1]
    require(len(axis)<=257,"3D mesh exceeds per-tile display budget")
    return axis,[field[y*n+x] for y in axis for x in axis]


def slope_preview(field,n,unit,spacing,threshold,radius_m,strength):
    """Inspect every native sample; compute localized display corrections.

    A square-window average is tapered by distance to a detected steep
    transition and to the tile perimeter. Exact boundary corrections are
    zero, so registration remains independent of this interior pass.
    """
    require(all(math.isfinite(v) for v in (threshold,radius_m,strength))
            and 0<threshold<=1000 and 0<radius_m<=500 and 0<=strength<=1,
            "Invalid slope preview settings")
    require(n>=2 and len(field)==n*n and unit>0 and spacing>0,"Invalid field")
    q=n-1
    radius=max(1,min(q,256,math.ceil(radius_m/spacing)))
    # Union of the exact sample axes used by all three 3D scopes/LODs.
    axis=sorted({q,*(i for target in (64,128,256)
                         for i in range(0,q,max(1,math.ceil(q/target))))})
    cutoff=threshold*spacing*128/unit
    marks=bytearray(n*n)
    steep=0
    max_rise=0
    for y in range(n):
        row=y*n
        for x in range(n):
            i=row+x
            v=field[i]
            if x<q:
                d=abs(v-field[i+1])
                max_rise=max(max_rise,d)
                if d>cutoff:
                    marks[i]=marks[i+1]=1
                    steep+=1
            if y<q:
                d=abs(v-field[i+n])
                max_rise=max(max_rise,d)
                if d>cutoff:
                    marks[i]=marks[i+n]=1
                    steep+=1
    result={"axis":axis,"native_samples":n*n,"native_neighbor_pairs":2*n*q,
            "steep_pairs":steep,"max_source_rise_run":max_rise*unit/(128*spacing),
            "radius_m":radius*spacing,"changed_display_samples":0,"max_correction_m":0,
            "deltas_m":[]}
    if not steep or not strength:
        return result
    # Summed-area tables bound memory to one native tile; no per-pixel
    # object allocation or whole-map heightfield storage.
    stride=n+1
    sums=array("Q",[0])*(stride*stride)
    mask=array("I",[0])*(stride*stride)
    for y in range(n):
        sh=sm=0
        row=y*n
        prev=y*stride
        curr=prev+stride
        for x in range(n):
            sh+=field[row+x]
            sm+=marks[row+x]
            sums[curr+x+1]=sums[prev+x+1]+sh
            mask[curr+x+1]=mask[prev+x+1]+sm

    def bounds(x,y,r):
        return max(0,x-r),max(0,y-r),min(n,x+r+1),min(n,y+r+1)

    def rect(table,b):
        a,c,d,e=b
        return table[e*stride+d]-table[c*stride+d]-table[e*stride+a]+table[c*stride+a]

    def smooth(t):
        t=max(0,min(1,t))
        return t*t*(3-2*t)

    deltas=[]
    for y in axis:
        for x in axis:
            perimeter=min(x,y,q-x,q-y)
            delta=0.0
            b=bounds(x,y,radius)
            if perimeter and rect(mask,b):
                # Find Chebyshev distance to the nearest steep sample.
                lo,hi=0,radius
                while lo<hi:
                    mid=(lo+hi)//2
                    if rect(mask,bounds(x,y,mid)): hi=mid
                    else: lo=mid+1
                if lo<radius:
                    a,c,d,e=b
                    avg=rect(sums,b)/((d-a)*(e-c))
                    delta=(avg-field[y*n+x])*unit/128*strength
                    delta*=smooth(1-lo/radius)*smooth(perimeter/radius)
            delta=round(delta,6)
            if delta:
                result["changed_display_samples"]+=1
                result["max_correction_m"]=max(result["max_correction_m"],abs(delta))
            deltas.append(delta)
    if result["changed_display_samples"]:
        result["deltas_m"]=deltas
    return result


def edge_samples(field,n,side):
    require(side in ("west","east","north","south"),"Unknown edge")
    if side=="west": return [field[i*n] for i in range(n)]
    if side=="east": return [field[i*n+n-1] for i in range(n)]
    if side=="north": return list(field[:n])
    return list(field[-n:])


class Terrain:
    def __init__(self, manifest, audit, metadata=None):
        path=Path(manifest).resolve()
        m=json.loads(path.read_text())
        self.sparse=m["schema"]=="ai3d.heightfield-atlas-sparse-grid.v1"
        require(self.sparse or m["schema"]=="ai3d.heightfield-atlas-grid.v1","Unsupported atlas manifest")
        self.min_x,self.min_y=(m["min_x"],m["min_y"]) if self.sparse else (0,0)
        require(type(self.min_x) is int and type(self.min_y) is int,"Invalid grid origin")
        self.w,self.h=m["width"],m["height"]
        self.c,self.q=m["components_per_axis"],m["subsection_quads"]
        self.unit,self.spacing=m["height_unit_m"],m["sample_spacing_m"]
        require(all(type(v) is int and v>0 for v in (self.w,self.h,self.c,self.q)) and
                self.w*self.h<=256 and self.c<=16 and self.q<=255 and (self.q & (self.q+1))==0,
                "Unsupported grid dimensions")
        require(all(math.isfinite(v) and v>0 for v in (self.unit,self.spacing)),"Invalid scale")
        self.n=self.c*self.q+1
        self.bytes=(self.c*(self.q+1))**2*4
        require(self.bytes<=MAX_ATLAS and self.n<=2049,"Tile exceeds viewer budget")
        self.paths={}
        self.z_offsets={}
        self.placement_status=m.get("placement_status","regular_root_grid")
        for row in m["tiles"]:
            k=(row["x"],row["y"])
            p=path.parent/row["file"]
            require(type(k[0]) is int and type(k[1]) is int and self.min_x<=k[0]<self.min_x+self.w and self.min_y<=k[1]<self.min_y+self.h
                    and k not in self.paths and p.parent==path.parent and not p.is_symlink()
                    and p.suffix.lower()==".bgra" and p.stat().st_size==self.bytes,"Invalid atlas row")
            z=row.get("z_offset_m",0)
            require(type(z) in (int,float) and math.isfinite(z) and abs(z)<=1e6 and (self.sparse or z==0),"Invalid tile elevation offset")
            self.paths[k]=p
            self.z_offsets[k]=z
        require(0<len(self.paths)<=self.w*self.h and (self.sparse or len(self.paths)==self.w*self.h),"Incomplete grid")
        a=json.loads(Path(audit).read_text())
        require(a["schema"]=="ai3d.heightfield-spatial-audit.v1" and a["sample_spacing_m"]==self.spacing
                and a["height_unit_m"]==self.unit,"Audit scale/schema mismatch")
        self.stats={(r["x"],r["y"]):r for r in a["tiles"]}
        require(len(a["tiles"])==len(self.paths) and self.stats.keys()==self.paths.keys(),
                "Audit tile inventory mismatch")
        require(all(r.get("z_offset_m",0)==self.z_offsets[k] for k,r in self.stats.items()),"Audit tile elevation offset mismatch")
        self.lo=min(r["min_m"] for r in self.stats.values())
        self.hi=max(r["max_m"] for r in self.stats.values())
        require(math.isfinite(self.lo) and math.isfinite(self.hi) and self.hi>=self.lo,"Invalid elevation range")
        self.metadata={}
        if metadata:
            meta=json.loads(Path(metadata).read_text())
            require(meta["schema"]=="ai3d.heightmap-metadata-audit.v1","Unsupported source metadata")
            for level in meta["levels"]:
                k=(level["x"],level["y"])
                require(k in self.paths and k not in self.metadata,"Source metadata coordinates mismatch")
                rows=level["components"]
                roots=level["roots"]
                self.metadata[k]={"package":level["package"],"component_count":len(rows),
                    "heightmap_references":sorted({r["heightmap"] for r in rows}),
                    "root_transforms":[{k:r.get(k) for k in ("path","relative_location_cm","relative_rotation_deg","relative_scale")} for r in roots],
                    "errors":level.get("errors",[])}
            require(self.metadata.keys()==self.paths.keys(),"Incomplete source metadata")
        self.info={"width":self.w,"height":self.h,"min_x":self.min_x,"min_y":self.min_y,"sparse_grid":self.sparse,"placement_status":self.placement_status,"samples":self.n,"spacing_m":self.spacing,
            "min_m":self.lo,"max_m":self.hi,"tolerance_m":a["seam_tolerance_m"],
            "summary":a["summary"],"seams":a["seams"],
            "orientations":a["suspect_orientations"],"candidates":a["suspect_edge_candidates"],
            "tiles":list(self.stats.values()),"metadata_available":bool(self.metadata)}
        self.cache=None

    def field(self,k):
        require(k in self.paths,"Unknown tile")
        if self.cache is None or self.cache[0]!=k:
            self.cache=None
            p=self.paths[k]
            require(not p.is_symlink() and p.stat().st_size==self.bytes,"Atlas changed")
            raw=p.read_bytes()
            require(hashlib.sha256(raw).hexdigest().upper()==self.stats[k]["source_sha256"].upper(),
                    "Atlas hash differs from audit; rerun spatial audit")
            self.cache=(k,decode(raw,self.c,self.q))
        return self.cache[1]

    def z_offset(self,k):
        return getattr(self,"z_offsets",{}).get(k,0)

    def mesh(self,k,step):
        axis,heights=mesh_samples(self.field(k),self.n,step)
        return {"tile":list(k),"axis":axis,"heights":heights,"height_unit_m":self.unit,
                "sample_spacing_m":self.spacing,"step":step,"z_offset_m":self.z_offset(k)}

    def slope(self,k,threshold,radius,strength):
        return slope_preview(self.field(k),self.n,self.unit,self.spacing,threshold,radius,strength)

    def profile(self,k,side):
        directions={"west":(-1,0,"east"),"east":(1,0,"west"),
                    "north":(0,-1,"south"),"south":(0,1,"north")}
        require(side in directions,"Unknown edge")
        dx,dy,other=directions[side]
        neighbor=(k[0]+dx,k[1]+dy)
        require(neighbor in self.paths,"No adjacent tile on this edge")
        # Copy only edge samples before loading the next tile.
        a=edge_samples(self.field(k),self.n,side)
        b=edge_samples(self.field(neighbor),self.n,other)
        factor=self.unit/128
        za,zb=self.z_offset(k),self.z_offset(neighbor)
        differences=[abs((x-y)*factor+za-zb) for x,y in zip(a,b)]
        return {"tile":list(k),"neighbor":list(neighbor),"side":side,
                "spacing_m":self.spacing,"a_m":[(v-32768)*factor+za for v in a],
                "b_m":[(v-32768)*factor+zb for v in b],
                "max_abs_m":max(differences),"mean_abs_m":sum(differences)/len(a)}

    def sample(self,k,x,y):
        require(0<=x<self.n and 0<=y<self.n,"Sample outside tile")
        f=self.field(k)
        v=f[y*self.n+x]
        offsets=[(dx,dy) for dx,dy in ((-1,0),(1,0),(0,-1),(0,1))
                 if 0<=x+dx<self.n and 0<=y+dy<self.n]
        return {"tile":list(k),"sample":[x,y],"grid_m":[(k[0]*(self.n-1)+x)*self.spacing,
                 (k[1]*(self.n-1)+y)*self.spacing],"encoded":v,"elevation_m":(v-32768)*self.unit/128+self.z_offset(k),
                "max_local_rise_run":max((abs(v-f[(y+dy)*self.n+x+dx])*self.unit/(128*self.spacing)
                                           for dx,dy in offsets),default=0)}


def serve(terrain,port,environment=None,world_pages=None,visibility=None,spatial_index=None,scene_index=None,poi_index=None,studio_session=False):
    masks=None
    if visibility is not None:
        if __package__:
            from .visibility_preview import VisibilityPreview
        else:
            from visibility_preview import VisibilityPreview
        masks=VisibilityPreview(visibility,terrain)
        terrain.info["visibility_preview"]=masks.info()
    pages=None
    if world_pages is not None:
        if __package__:
            from .world_scene_pages import ScenePages
        else:
            from world_scene_pages import ScenePages
        pages=ScenePages(world_pages)
    probe=None
    if spatial_index or scene_index:
        require(spatial_index and scene_index and pages,"Local probe requires spatial index, scene index and world pages")
        if __package__:
            from .local_world_probe import LocalProbe
        else:
            from local_world_probe import LocalProbe
        probe=LocalProbe(spatial_index,scene_index,pages,terrain,masks)
        terrain.info["local_probe"]=True
    poi=None
    if poi_index:
        import hashlib
        require(pages is not None,"POI index requires world pages")
        poi=json.loads(Path(poi_index).read_text())
        require(poi["schema"]=="ai3d.world-poi-candidates.v1" and poi["page_index_sha256"]==hashlib.sha256((pages.directory/"index.json").read_bytes()).hexdigest(),"POI index belongs to a different world library")
        terrain.info["poi_index"]=True
    environment_data=None
    if environment is not None:
        path=Path(environment)
        require(path.is_file() and path.stat().st_size<=16*1024*1024,"Environment JSON exceeds 16 MiB or is missing")
        environment_data=json.loads(path.read_text())
        require(isinstance(environment_data,dict) and environment_data.get("schema")=="ai3d.environment-preview.v1",
                "Invalid environment preview schema")
    html=Path(__file__).with_name("terrain_viewer.html").read_bytes()
    js=Path(__file__).with_name("terrain_viewer_3d.js").read_bytes()
    # The standalone browser version still disallows framing. Studio
    # permits only its own packaged/dev origins to embed the local viewer.
    ancestors = "tauri://localhost http://tauri.localhost https://tauri.localhost http://127.0.0.1:1420" if studio_session else "'none'"
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            # Local only; reject foreign Host headers (DNS rebinding).
            if self.headers.get("Host") not in (f"127.0.0.1:{port}",f"localhost:{port}"):
                self.send_error(403)
                return
            try:
                url=urlsplit(self.path)
                query=parse_qs(url.query)
                def one(name):
                    return query[name][0]
                def send(data,kind):
                    self.send_response(200)
                    self.send_header("Content-Type",kind)
                    self.send_header("Content-Length",str(len(data)))
                    self.send_header("Cache-Control","no-store")
                    self.send_header("X-Content-Type-Options","nosniff")
                    self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; object-src 'none'; frame-ancestors "+ancestors)
                    self.end_headers()
                    self.wfile.write(data)
                def send_json(obj):
                    send(json.dumps(obj).encode(),"application/json")
                if url.path=="/":
                    send(html,"text/html; charset=utf-8")
                elif url.path=="/terrain_viewer_3d.js":
                    send(js,"text/javascript; charset=utf-8")
                elif url.path=="/environment":
                    send_json(environment_data)
                elif url.path=="/world-pages":
                    send_json(pages.info() if pages else None)
                elif url.path=="/world-pois":
                    send_json({"summary":poi["summary"],"entries":poi["entries"]} if poi else None)
                elif url.path=="/page-spatial":
                    send_json(probe.spatial if probe else None)
                elif url.path=="/local-probe":
                    require(probe is not None,"No local probe index supplied")
                    send_json(probe.probe([float(one(k)) for k in ("x","y","z")],float(one("radius")),query.get("facility",[None])[0],floor_audit=query.get("floor",["0"])[0]=="1"))
                elif url.path=="/world-page":
                    require(pages is not None,"No world pages supplied")
                    send(pages.page(one("id")),"application/json")
                elif url.path=="/info":
                    send_json(terrain.info)
                elif url.path in ("/tile","/sample","/metadata","/mesh","/profile","/slope-preview"):
                    key=(int(one("x")),int(one("y")))
                    require(key in terrain.paths,"Unknown tile")
                    if url.path=="/tile":
                        size=terrain.n if one("resolution")=="native" else min(THUMB,terrain.n)
                        send(image(terrain.field(key),terrain.n,size,one("mode"),terrain.unit,
                                   terrain.spacing,terrain.lo,terrain.hi,terrain.z_offset(key)),"image/png")
                    elif url.path=="/mesh":
                        mesh=terrain.mesh(key,int(one("step")))
                        send_json(masks.apply(mesh) if masks else mesh)
                    elif url.path=="/slope-preview":
                        send_json(terrain.slope(key,float(one("threshold")),float(one("radius")),float(one("strength"))))
                    elif url.path=="/profile":
                        send_json(terrain.profile(key,one("side")))
                    elif url.path=="/sample":
                        send_json(terrain.sample(key,int(one("sx")),int(one("sy"))))
                    else:
                        send_json(terrain.metadata.get(key,{}))
                else:
                    self.send_error(404)
            except (BrokenPipeError,ConnectionResetError):
                pass
            except (ValueError,KeyError,OSError) as exc:
                self.send_error(400,str(exc))
        def log_message(self,*args):
            pass
    with HTTPServer(("127.0.0.1",port),Handler) as server:
        port=server.server_port
        if studio_session:
            # Studio owns the pipe. EOF ends this process even if Studio exits abruptly.
            import os
            import threading
            def parent_watch():
                sys.stdin.buffer.read()
                os._exit(0)
            threading.Thread(target=parent_watch,daemon=True).start()
            print(f"AI3D_STUDIO_READY {port}",flush=True)
        else:
            print(f"Terrain viewer: http://127.0.0.1:{port}/ (Ctrl-C to stop)",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",required=True)
    p.add_argument("--audit",required=True)
    p.add_argument("--metadata")
    p.add_argument("--visibility",help="Optional authorized component visibility candidate report")
    group=p.add_mutually_exclusive_group()
    group.add_argument("--environment",help="Optional authorized indexed-mesh preview JSON")
    group.add_argument("--world-pages",help="Optional authorized world preview page directory")
    p.add_argument("--spatial-index",help="Optional local page spatial index JSON")
    p.add_argument("--scene-index",help="Optional source world scene candidate index JSON")
    p.add_argument("--poi-index",help="Optional world facility/resource candidate catalog")
    p.add_argument("--port",type=int,default=8765)
    p.add_argument("--studio-session",action="store_true",help="Studio owns process lifetime through stdin")
    p.add_argument("--authorized",required=True,action="store_true",help="Assert permission to inspect input data")
    a=p.parse_args()
    require(1024<=a.port<=65535 or (a.studio_session and a.port==0),"Invalid port")
    serve(Terrain(a.manifest,a.audit,a.metadata),a.port,a.environment,a.world_pages,a.visibility,a.spatial_index,a.scene_index,a.poi_index,a.studio_session)


if __name__=="__main__":
    main()
