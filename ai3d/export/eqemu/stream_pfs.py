"""Disk-backed PFS writer and incremental verification for generated archives."""
import hashlib
import struct
import zlib
from pathlib import Path

from .archive import DIRECTORY_CRC, MAX_PAYLOAD, filename_crc, require

BLOCK = 8192


def digest(path):
    sha = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            sha.update(block)
    return sha.hexdigest()


def write_pfs(target, files):
    """Compress bounded blocks; validate each decompressed entry against its source digest."""
    files = {name: Path(path) for name, path in files.items()}
    directory = bytearray(struct.pack("<I", len(files)))
    for name in files:
        raw = name.encode("ascii")+b"\0"
        directory.extend(struct.pack("<I", len(raw))+raw)
    require(sum(p.stat().st_size for p in files.values())+len(directory) <= MAX_PAYLOAD,
            "Archive exceeds current 512 MiB payload limit; partition the grid")
    entries, hashes = [], {}
    def add(out, crc, blocks):
        require(crc not in hashes, "Duplicate PFS CRC")
        start = out.tell()
        sha = hashlib.sha256()
        size = 0
        for block in blocks:
            require(0 < len(block) <= BLOCK, "Invalid PFS source block")
            sha.update(block)
            size += len(block)
            comp = zlib.compress(block)
            out.write(struct.pack("<II",len(comp),len(block)))
            out.write(comp)
        require(size > 0, "Empty PFS entry")
        entries.append((crc,start,size))
        hashes[crc] = sha.digest()
    def chunks(path):
        with path.open("rb") as f:
            yield from iter(lambda:f.read(BLOCK),b"")
    target = Path(target)
    with target.open("xb") as out:
        try:
            out.write(bytes(12))
            for name,path in files.items():
                add(out,filename_crc(name),chunks(path))
            add(out,DIRECTORY_CRC,(directory[i:i+BLOCK] for i in range(0,len(directory),BLOCK)))
            offset = out.tell()
            out.write(struct.pack("<I",len(entries)))
            for entry in sorted(entries):
                out.write(struct.pack("<III",*entry))
            require(out.tell() <= MAX_PAYLOAD, "Archive exceeds compressed limit")
            out.seek(0)
            out.write(struct.pack("<I4sI",offset,b"PFS ",0x20000))
        except BaseException:
            out.close()
            target.unlink()
            raise
    try:
        with target.open("rb") as f:
            require(f.read(12)==struct.pack("<I4sI",offset,b"PFS ",0x20000),"PFS header mismatch")
            f.seek(offset)
            require(f.read(4)==struct.pack("<I",len(entries)),"PFS count mismatch")
            for entry in sorted(entries):
                require(f.read(12)==struct.pack("<III",*entry),"PFS directory mismatch")
            require(not f.read(1),"PFS trailing data")
            end = 12
            for crc,start,size in sorted(entries,key=lambda e:e[1]):
                require(start==end,"PFS gap or overlap")
                f.seek(start)
                sha=hashlib.sha256()
                remaining=size
                while remaining:
                    require(f.tell()+8<=offset,"Truncated PFS block")
                    compressed,original=struct.unpack("<II",f.read(8))
                    require(0<original<=min(BLOCK,remaining) and
                            0<compressed<=BLOCK+128 and f.tell()+compressed<=offset,"Bad PFS block")
                    inflater=zlib.decompressobj()
                    raw=inflater.decompress(f.read(compressed),original+1)
                    require(len(raw)==original and inflater.eof and not inflater.unused_data,"Bad PFS data")
                    sha.update(raw)
                    remaining-=original
                require(sha.digest()==hashes[crc],"PFS payload digest mismatch")
                end=f.tell()
            require(end==offset,"PFS payload extent mismatch")
    except BaseException:
        target.unlink()
        raise
    return {"archive_bytes":target.stat().st_size,"directory_entries":len(entries),
            "verification":"streamed directory and decompressed SHA-256 round trip"}
