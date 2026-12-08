"""Opt-in EQ Sage preview lighting for single-terrain EQGZI archives."""
import struct
import zlib
from pathlib import Path

from .archive import DIRECTORY_CRC, MAX_PAYLOAD, filename_crc, inspect_archive, read_archive, require


def white_zone(raw, zone, vertices):
    require(len(raw) >= 28, "Truncated EQGZ header")
    magic, ver, strings, models, objects, regions, lights = struct.unpack_from("<4s6I", raw)
    require(magic == b"EQGZ" and ver in (1, 2), "Unsupported EQGZ version")
    require((models, objects, regions, lights) == (1, 1, 0, 0),
            "Lighting supports one terrain placeable with no regions or lights")
    end = 28 + strings
    stop = end + 4 + 36
    require(stop <= len(raw), "Truncated EQGZ terrain placeable")
    model_offset, = struct.unpack_from("<I", raw, end)
    object_id, name_offset = struct.unpack_from("<iI", raw, end+4)
    def string_at(offset):
        require(offset < strings, "Invalid EQGZ name offset")
        zero = raw.find(b"\0", 28+offset, end)
        require(zero >= 0, "Unterminated EQGZ name")
        return raw[28+offset:zero].decode("ascii")
    require(string_at(model_offset).lower() == f"{zone}.ter".lower() and object_id == 0,
            "Placeable does not refer to the requested terrain")
    string_at(name_offset)
    require(0 < vertices <= (MAX_PAYLOAD-stop-4)//4, "Invalid vertex lighting count")
    if ver == 2:
        require(len(raw) == stop+4+vertices*4, "Invalid existing EQGZ lighting length")
        count, = struct.unpack_from("<I", raw, stop)
        require(count == vertices, "Existing lighting count mismatch")
        require(raw[stop+4:] == b"\xff"*(4*vertices), "Refusing to replace existing nonwhite lighting")
        return raw
    require(len(raw) == stop, "Unexpected EQGZ trailing data")
    return raw[:4] + struct.pack("<I", 2) + raw[8:] + struct.pack("<I", vertices) + b"\xff"*(vertices*4)


def pack_archive(named):
    directory = bytearray(struct.pack("<I", len(named)))
    data = bytearray(12)
    entries = []
    def add(crc, payload):
        entries.append((crc, len(data), len(payload)))
        require(bool(payload), "Empty archive entry is unsupported")
        for pos in range(0, len(payload), 8192):
            block = payload[pos:pos+8192]
            comp = zlib.compress(block)
            data.extend(struct.pack("<II", len(comp), len(block)))
            data.extend(comp)
    for name, payload in named.items():
        encoded = name.encode("ascii")+b"\0"
        directory.extend(struct.pack("<I", len(encoded)))
        directory.extend(encoded)
        add(filename_crc(name), payload)
    require(sum(map(len, named.values()))+len(directory) <= MAX_PAYLOAD,
            "Lit archive exceeds decompressed limit")
    add(DIRECTORY_CRC, directory)
    offset = len(data)
    data.extend(struct.pack("<I", len(entries)))
    for entry in sorted(entries):
        data.extend(struct.pack("<III", *entry))
    require(len(data) <= MAX_PAYLOAD, "Lit archive exceeds compressed limit")
    struct.pack_into("<I4sI", data, 0, offset, b"PFS ", 0x20000)
    return data


def white_light_archive(source, target, zone, required_textures=()):
    """Never edit input; verify all repacked entries before publishing output."""
    source, target = Path(source), Path(target)
    require(source.resolve() != target.resolve(), "Source and output must differ")
    require(not target.exists() and not target.is_symlink(), "Output already exists")
    report = inspect_archive(source, zone, required_textures)
    named, _, _, _ = read_archive(source)
    zon = f"{zone}.zon"
    vertices = report["terrain"]["vertices"]
    named[zon] = white_zone(named[zon], zone, vertices)
    payload = pack_archive(named)
    # Exclusive creation avoids replacing even a concurrently created file.
    with target.open("xb") as stream:
        try:
            stream.write(payload)
        except BaseException:
            stream.close()
            target.unlink()
            raise
    try:
        final = inspect_archive(target, zone, required_textures)
        actual, _, _, _ = read_archive(target)
        require(actual == named, "Repacked archive contents differ")
    except BaseException:
        target.unlink()
        raise
    final["lighting"] = {"zone_version": 2, "vertices": vertices, "rgba": "FFFFFFFF",
                         "purpose": "EQ Sage preview; client compatibility unverified"}
    return final
