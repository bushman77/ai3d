"""Native single-material EQGT v2 / EQGZ / PFS writer.

Binary layouts checked against EQGZI v1.9.3 src/geo.h, src/ter.h,
src/util.cpp and src/zon.h. Only AI3D's checkerboard OBJ dialect is
supported. No external compiler, Lua tables or Wine.
"""
from array import array
import math
from pathlib import Path
import struct

from .archive import MAX_PAYLOAD, inspect_archive, require, read_archive
from .generate import zone_name
from .lighting import pack_archive, white_zone

VERTEX = struct.Struct("<8f")
TRIANGLE = struct.Struct("<3IiI")
MAX_TRIANGLES = 2_500_000


def geometry(path, zone):
    """Use compact float arrays for OBJ attributes and expand face corners.

    Preserves source triangle order, positions, corner normals and UVs.
    No welding, resampling or implicit coordinate transforms.
    """
    positions, normals, uvs = array("f"), array("f"), array("f")
    vertices, triangles = bytearray(), bytearray()
    active = False
    library = False
    def attribute(fields, n, dest):
        require(len(fields) == n, "Incorrect OBJ attribute length")
        values = tuple(map(float, fields))
        require(all(math.isfinite(v) and abs(v) <= 1e9 for v in values),
                "Invalid OBJ attribute")
        dest.extend(values)
    def lookup(dest, token, n):
        index = int(token)
        require(1 <= index <= len(dest)//n, "Invalid positive OBJ index")
        start = (index-1)*n
        return dest[start:start+n]
    with Path(path).open(encoding="ascii") as stream:
        for number, line in enumerate(stream, 1):
            fields = line.split()
            if not fields or fields[0].startswith("#"):
                continue
            cmd, args = fields[0], fields[1:]
            try:
                if cmd == "mtllib":
                    require(not library and args == [f"{zone}.mtl"], "Unexpected material library")
                    library = True
                elif cmd == "o":
                    require(bool(args), "Missing object name")
                elif cmd == "usemtl":
                    require(library and args == ["terrain"], "Native writer supports only checkerboard terrain")
                    active = True
                elif cmd == "v":
                    attribute(args, 3, positions)
                elif cmd == "vn":
                    attribute(args, 3, normals)
                elif cmd == "vt":
                    attribute(args, 2, uvs)
                elif cmd == "f":
                    require(active and len(args) == 3, "Expected triangular face with terrain material")
                    require(len(triangles)//TRIANGLE.size < MAX_TRIANGLES, "Native triangle budget exceeded")
                    start = len(vertices)//VERTEX.size
                    for corner in args:
                        parts = corner.split("/")
                        require(len(parts) == 3 and all(parts), "Expected v/vt/vn")
                        p,t,n = parts
                        vertices.extend(VERTEX.pack(*lookup(positions,p,3),
                                                     *lookup(normals,n,3),*lookup(uvs,t,2)))
                    triangles.extend(TRIANGLE.pack(start,start+1,start+2,0,65536))
                else:
                    raise ValueError("Unsupported OBJ directive: " + cmd)
            except (ValueError, OverflowError, struct.error) as exc:
                raise ValueError(f"OBJ line {number}: {exc}") from exc
    require(bool(triangles), "Empty terrain")
    return vertices, triangles


def terrain_payload(vertices, triangles):
    strings = bytearray()
    def name(value):
        offset = len(strings)
        strings.extend(value.encode("ascii")+b"\0")
        return offset
    mat = name("terrain")
    shader = name("Opaque_MaxCB1.fx")
    prop = name("e_TextureDiffuse0")
    texture = name("terrain.png")
    nv, nt = len(vertices)//VERTEX.size, len(triangles)//TRIANGLE.size
    require(nv > 0 and nt > 0 and nv == nt*3 and
            len(vertices) == nv*VERTEX.size and len(triangles) == nt*TRIANGLE.size,
            "Invalid geometry lengths")
    header = struct.pack("<4s5I",b"EQGT",2,len(strings),1,nv,nt)
    material = struct.pack("<4I",0,mat,shader,1) + struct.pack("<3I",prop,2,texture)
    return b"".join((header,strings,material,vertices,triangles))


def zone_payload(zone, vertices, white):
    model = (zone+".ter").encode("ascii")+b"\0"
    strings = model+zone.encode("ascii")+b"\0"
    raw = (struct.pack("<4s6I",b"EQGZ",1,len(strings),1,1,0,0)+strings+
           struct.pack("<I",0)+struct.pack("<iI7f",0,len(model),0,0,0,0,0,0,1))
    return white_zone(raw,zone,vertices) if white else raw


def compile_native(source, target, zone, *, expected_triangles, white_lighting=False):
    zone_name(zone)
    source, target = Path(source), Path(target)
    require(not target.exists() and not target.is_symlink(), "Output already exists")
    require(type(expected_triangles) is int and 0 < expected_triangles <= MAX_TRIANGLES,
            "Invalid expected triangle count")
    require(expected_triangles*(3*VERTEX.size+TRIANGLE.size+12) < MAX_PAYLOAD,
            "Native archive exceeds payload budget")
    require((source/f"{zone}.mtl").read_text(encoding="ascii").split() ==
            ["newmtl","terrain","Kd","1.0","1.0","1.0","map_Kd","terrain.png"],
            "Unsupported native material definition")
    require((source/f"{zone}_material.txt").read_text(encoding="ascii").split() ==
            ["m","terrain","65536","Opaque_MaxCB1.fx"], "Unsupported native material flags")
    print(f"Native EQG: packing {expected_triangles} triangles without Wine",flush=True)
    vertices, triangles = geometry(source/f"{zone}.obj",zone)
    nv, nt = len(vertices)//VERTEX.size, len(triangles)//TRIANGLE.size
    require(nt == expected_triangles, "Native triangle count differs from source report")
    texture = (source/"terrain.png").read_bytes()
    require(texture.startswith(b"\x89PNG\r\n\x1a\n"), "Invalid checkerboard PNG")
    named = {zone+".ter":terrain_payload(vertices,triangles),
             zone+".zon":zone_payload(zone,nv,white_lighting),"terrain.png":texture}
    del vertices, triangles
    payload = pack_archive(named)
    with target.open("xb") as stream:
        try:
            stream.write(payload)
        except BaseException:
            stream.close()
            target.unlink()
            raise
    try:
        final = inspect_archive(target,zone,("terrain.png",))
        require(final["terrain"] == {"version":2,"materials":1,"vertices":nv,"triangles":nt},
                "Native archive geometry counts differ")
        actual,_,_,_ = read_archive(target)
        require(actual == named,"Native archive round-trip mismatch")
    except BaseException:
        target.unlink()
        raise
    final["compiler"] = "native_eqgt_v2"
    if white_lighting:
        final["lighting"] = {"zone_version":2,"vertices":nv,"rgba":"FFFFFFFF",
                             "purpose":"EQ Sage preview; client compatibility unverified"}
    return final
