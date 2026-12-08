"""Strict rectangular terrain manifest and geometric boundary validation."""
import json
import math
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value):
    require(type(value) in (int, float) and math.isfinite(value), "Expected finite number")
    return float(value)


def vector(value, length):
    require(isinstance(value, list) and len(value) == length, f"Expected {length}-vector")
    return tuple(map(number, value))


def load_manifest(path, allow_preview=False):
    path = Path(path).resolve()
    doc = json.loads(path.read_text())
    preview = doc["schema"] == "ai3d.terrain-grid-preview.v1"
    require((doc["schema"] == "ai3d.terrain-grid.v1" or (preview and allow_preview)) and
            doc["coordinate_space"] == "blender_z_up_m", "Unsupported terrain manifest (preview requires explicit opt-in)")
    w, h = doc["width"], doc["height"]
    require(type(w) is int and type(h) is int and 1 <= w*h <= 4096 and w > 0 and h > 0,
            "Invalid grid dimensions")
    size, tol = number(doc["tile_size_m"]), number(doc["tolerance_m"])
    require(size > 0 and 0 < tol < size/100, "Invalid size or tolerance")
    ox, oy = vector(doc["origin_m"], 2)
    tiles = {}
    for t in doc["tiles"]:
        x,y = t["x"],t["y"]
        require(type(x) is int and type(y) is int and 0 <= x < w and 0 <= y < h,
                "Tile index outside grid")
        require((x,y) not in tiles, f"Duplicate tile {(x,y)}")
        file = (path.parent / t["file"]).resolve()
        require(file.is_relative_to(path.parent) and file.is_file() and file.suffix.lower()==".glb",
                f"Invalid tile source {file}")
        scale = vector(t["scale"],3)
        require(all(s>0 for s in scale), "Scale must be positive")
        tiles[x,y] = {"file":file,"translation":vector(t["translation_m"],3),
                     "rotation":vector(t["rotation_deg"],3),"scale":scale,
                     "bounds":(ox+x*size,ox+(x+1)*size,oy-(y+1)*size,oy-y*size)}
    expected={(x,y) for y in range(h) for x in range(w)}
    excluded=set()
    if preview:
        for t in doc["excluded_tiles"]:
            x,y=t["x"],t["y"]
            require(type(x) is int and type(y) is int and (x,y) in expected and (x,y) not in excluded,
                    "Invalid excluded coordinate")
            excluded.add((x,y))
        require(bool(excluded) and bool(expected-excluded), "Expected nonempty partial grid")
    require(set(tiles)==expected-excluded, "Missing or unexpected tile coordinates")
    return tiles,w,h,tol


def boundaries(points, triangles, bounds, tol):
    """Require complete nonoverlapping perimeter segments on an axis-aligned rectangle."""
    xmin,xmax,ymin,ymax = bounds
    require(bool(points) and bool(triangles), "Empty tile mesh")
    for x,y,z in points:
        require(all(math.isfinite(v) for v in (x,y,z)), "Nonfinite vertex")
        require(xmin-tol <= x <= xmax+tol and ymin-tol <= y <= ymax+tol,
                "Vertex outside declared tile footprint")
    sides = {}
    for name,axis,limit,lo,hi in (
        ("west",0,xmin,ymin,ymax),("east",0,xmax,ymin,ymax),
        ("south",1,ymin,xmin,xmax),("north",1,ymax,xmin,xmax)):
        spans=[]
        for tri in triangles:
            for a,b in zip(tri, (*tri[1:],tri[0])):
                p,q=points[a],points[b]
                if abs(p[axis]-limit)>tol or abs(q[axis]-limit)>tol:
                    continue
                p,q=sorted((p,q), key=lambda v:v[1-axis])
                u,v=p[1-axis],q[1-axis]
                if v-u <= tol:
                    require(abs(p[2]-q[2])<=tol, f"{name}: vertical perimeter edge")
                    continue
                spans.append((u,v,p[2],q[2]))
        spans.sort()
        require(bool(spans), f"{name}: missing perimeter")
        require(abs(spans[0][0]-lo)<=tol and abs(spans[-1][1]-hi)<=tol,
                f"{name}: incomplete perimeter")
        for a,b in zip(spans,spans[1:]):
            require(abs(a[1]-b[0])<=tol, f"{name}: perimeter gap or overlap")
            require(abs(a[3]-b[2])<=tol, f"{name}: perimeter height discontinuity")
        sides[name]=spans
    return sides


def compare(a,b,tol):
    """Strict matching segmentation (no resampling or T-junction repair)."""
    require(len(a)==len(b), "Different boundary segment counts")
    error=0.0
    for sa,sb in zip(a,b):
        require(max(abs(sa[i]-sb[i]) for i in (0,1))<=tol, "Boundary XY mismatch")
        error=max(error,abs(sa[2]-sb[2]),abs(sa[3]-sb[3]))
    require(error<=tol, f"Boundary elevation mismatch: {error} m")
    return error


def validate_seams(sides,w,h,tol,excluded=()):
    expected={(x,y) for y in range(h) for x in range(w)}-set(excluded)
    require(bool(expected) and set(sides)==expected,"Missing or unexpected tile boundary")
    count=0
    error=0.0
    for y in range(h):
        for x in range(w):
            if (x,y) not in expected:
                continue
            for neighbor,own,other in (((x+1,y),"east","west"),((x,y+1),"south","north")):
                if neighbor not in sides:
                    continue
                try:
                    error=max(error,compare(sides[x,y][own],sides[neighbor][other],tol))
                except ValueError as exc:
                    raise ValueError(f"Seam {(x,y)} -> {neighbor}: {exc}") from exc
                count+=1
    require(count==sum((x+1,y) in expected for x,y in expected)+sum((x,y+1) in expected for x,y in expected),
            "Missing adjacent tile boundary")
    return {"adjacent_boundaries":count,"max_elevation_error_m":error,"tolerance_m":tol}
