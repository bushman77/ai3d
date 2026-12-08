"""Read and structurally validate PFS/EQG archives from the local compiler."""
import struct
import zlib
from pathlib import Path

DIRECTORY_CRC = 0x61580AC9
MAX_PAYLOAD = 512 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def filename_crc(name):
    """PFS uses non-reflected CRC32 with zero initial state and a NUL suffix."""
    crc = 0
    for byte in name.encode("ascii") + b"\0":
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04C11DB7 if crc & 0x80000000 else 0)) & 0xFFFFFFFF
    return crc


def read_archive(path):
    path = Path(path)
    require(path.stat().st_size <= MAX_PAYLOAD, "Archive exceeds inspection limit")
    data = path.read_bytes()
    require(len(data) >= 16, "Truncated PFS header")
    offset, magic, version = struct.unpack_from("<I4sI", data)
    require(magic == b"PFS ", "Invalid PFS signature")
    require(version == 0x20000, "Unsupported PFS version")
    require(12 <= offset <= len(data) - 4, "Invalid PFS directory offset")
    count, = struct.unpack_from("<I", data, offset)
    require(1 <= count <= (len(data) - offset - 4) // 12, "Invalid directory count")
    entries = {}
    ranges = []
    total = 0
    for i in range(count):
        crc, start, size = struct.unpack_from("<III", data, offset + 4 + 12*i)
        require(crc not in entries, "Duplicate PFS CRC")
        require(12 <= start < offset, "Invalid PFS entry offset")
        total += size
        require(total <= MAX_PAYLOAD, "Decompressed archive exceeds inspection limit")
        pos = start
        payload = bytearray()
        while len(payload) < size:
            require(pos + 8 <= offset, "Truncated PFS block header")
            compressed, original = struct.unpack_from("<II", data, pos)
            pos += 8
            require(0 < compressed <= offset - pos, "Invalid compressed block size")
            require(0 < original <= size - len(payload), "Invalid uncompressed block size")
            inflater = zlib.decompressobj()
            block = inflater.decompress(data[pos:pos+compressed], original + 1)
            require(len(block) == original and inflater.eof and not inflater.unused_data,
                    "Invalid PFS compressed block")
            payload.extend(block)
            pos += compressed
        entries[crc] = bytes(payload)
        ranges.append((start, pos))
    ranges.sort()
    require(all(a[1] <= b[0] for a, b in zip(ranges, ranges[1:])),
            "Overlapping PFS entries")
    directory = entries.pop(DIRECTORY_CRC, None)
    require(directory is not None and len(directory) >= 4, "Missing filename directory")
    names, = struct.unpack_from("<I", directory)
    require(names == len(entries), "Filename directory count mismatch")
    pos = 4
    named = {}
    for _ in range(names):
        require(pos + 4 <= len(directory), "Truncated filename length")
        length, = struct.unpack_from("<I", directory, pos)
        pos += 4
        require(1 < length <= len(directory)-pos, "Invalid filename length")
        raw = directory[pos:pos+length]
        pos += length
        require(raw.endswith(b"\0") and b"\0" not in raw[:-1], "Invalid filename terminator")
        name = raw[:-1].decode("ascii")
        require(name not in named, "Duplicate filename")
        crc = filename_crc(name)
        require(crc in entries, "Filename CRC mismatch: " + name)
        named[name] = entries.pop(crc)
    require(pos == len(directory) and not entries, "Filename directory mismatch")
    return named, version, count, len(data)


def inspect_archive(path, zone=None, required_textures=()):
    named, version, count, size = read_archive(path)
    terrain = None
    if zone is not None:
        for extension, signature in (("ter", b"EQGT"), ("zon", b"EQGZ")):
            name = f"{zone}.{extension}"
            require(named.get(name, b"").startswith(signature), "Missing or invalid " + name)
        raw = named[f"{zone}.ter"]
        require(len(raw) >= 24, "Truncated EQGT header")
        _, ver, strings, mats, verts, tris = struct.unpack_from("<4s5I", raw)
        require(ver == 2 and 24 + strings <= len(raw), "Invalid EQGT v2 header")
        terrain = {"version": ver, "materials": mats, "vertices": verts, "triangles": tris}
        for name in required_textures:
            require(named.get(name, b"").startswith(b"\x89PNG\r\n\x1a\n"),
                    "Missing or invalid PNG: " + name)
    return {"archive": str(path), "format": "PFS", "version": version,
            "archive_bytes": size, "directory_entries": count, "terrain": terrain,
            "files": [{"name": name, "bytes": len(payload),
                       "signature_hex": payload[:12].hex()}
                      for name, payload in named.items()]}
