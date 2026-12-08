"""Generate original, deterministic textured terrain in EQ coordinate units."""
import math
import re
import struct
import zlib
from pathlib import Path


def zone_name(name):
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", name):
        raise ValueError("Zone must be 1-32 lowercase letters, digits or underscores, starting with a letter")
    return name


def checkerboard():
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    size = 256
    pixels = bytearray()
    for y in range(size):
        pixels.append(0)
        for x in range(size):
            pixels.extend((190, 160, 110) if (x//32 + y//32) % 2 == 0 else (105, 85, 60))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels))
            + chunk(b"IEND", b""))


def generate_sources(folder, zone, width=100, length=100):
    zone_name(zone)
    if not all(math.isfinite(v) and 1 <= v <= 100000 for v in (width, length)):
        raise ValueError("Width and length must be finite, between 1 and 100000 EQ units")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    x, y = width/2, length/2
    (folder / f"{zone}.obj").write_text(f"""mtllib {zone}.mtl
o terrain
v {-x:.6f} {-y:.6f} 0.000000
v {x:.6f} {-y:.6f} 0.000000
v {x:.6f} {y:.6f} 0.000000
v {-x:.6f} {y:.6f} 0.000000
vt 0.000000 0.000000
vt 1.000000 0.000000
vt 1.000000 1.000000
vt 0.000000 1.000000
vn 0.000000 0.000000 1.000000
usemtl terrain
f 1/1/1 2/2/1 3/3/1
f 1/1/1 3/3/1 4/4/1
""", encoding="ascii")
    (folder / f"{zone}.mtl").write_text("newmtl terrain\nKd 1.0 1.0 1.0\nmap_Kd terrain.png\n", encoding="ascii")
    (folder / f"{zone}_material.txt").write_text("m terrain 65536 Opaque_MaxCB1.fx\n", encoding="ascii")
    (folder / "terrain.png").write_bytes(checkerboard())
    return folder
