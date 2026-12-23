"""Bounds-checked reader/writer for self-contained binary glTF 2.0.

This deliberately does not use a glTF library. Every offset, stride and length
is validated against the actual BIN chunk before any array is produced, so a
malformed or truncated asset raises :class:`GlbError` instead of handing back a
view onto unrelated memory.

Only single-buffer embedded GLBs are writable. Multi-buffer or URI-referenced
assets can still be *read* for inspection; :meth:`Glb.writable` reports whether
a repair may be published.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

_JSON = 0x4E4F534A
_BIN = 0x004E4942

COMPONENT = {
    5120: ("<i1", 1), 5121: ("<u1", 1), 5122: ("<i2", 2),
    5123: ("<u2", 2), 5125: ("<u4", 4), 5126: ("<f4", 4),
}
COMPONENTS_PER = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4,
                  "MAT2": 4, "MAT3": 9, "MAT4": 16}
# glTF 2.0 requires these for index/joint accessors; used for clearer messages.
INDEX_TYPES = (5121, 5123, 5125)


class GlbError(RuntimeError):
    """Structural problem that prevents any further interpretation."""


def _check(condition, message):
    if not condition:
        raise GlbError(message)


class Glb:
    """A parsed GLB. ``doc`` is the glTF JSON; ``views`` are raw bufferView bytes."""

    def __init__(self, doc, binary, path=None):
        self.doc = doc
        self.binary = bytearray(binary)
        self.path = Path(path) if path else None
        self._cache = {}

    # ------------------------------------------------------------------ load

    @classmethod
    def load(cls, path):
        path = Path(path)
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise GlbError(f"Cannot read {path}: {exc}") from exc
        return cls.parse(data, path)

    @classmethod
    def parse(cls, data, path=None):
        _check(len(data) >= 20, "GLB shorter than a glTF header")
        magic, version, total = struct.unpack_from("<4sII", data, 0)
        _check(magic == b"glTF", "Not a binary glTF (bad magic)")
        _check(version == 2, f"Unsupported glTF container version {version}")
        _check(total == len(data),
               f"GLB header length {total} does not match file size {len(data)}")
        offset, json_raw, binary = 12, None, b""
        while offset + 8 <= len(data):
            length, kind = struct.unpack_from("<II", data, offset)
            offset += 8
            _check(offset + length <= len(data), "GLB chunk runs past end of file")
            chunk = data[offset:offset + length]
            if kind == _JSON and json_raw is None:
                json_raw = chunk
            elif kind == _BIN and not binary:
                binary = chunk
            offset += length + (-length % 4)
        _check(json_raw is not None, "GLB has no JSON chunk")
        try:
            doc = json.loads(json_raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise GlbError(f"GLB JSON chunk is not valid UTF-8 JSON: {exc}") from exc
        _check(isinstance(doc, dict), "GLB JSON chunk is not an object")
        return cls(doc, binary, path)

    # ------------------------------------------------------------- accessors

    def items(self, name):
        value = self.doc.get(name, [])
        return value if isinstance(value, list) else []

    def writable(self):
        """Return (ok, reason). Only single embedded buffers may be rewritten."""
        buffers = self.items("buffers")
        if len(buffers) != 1:
            return False, f"expected exactly one buffer, found {len(buffers)}"
        if "uri" in buffers[0]:
            return False, "buffer is URI-referenced rather than embedded"
        declared = buffers[0].get("byteLength")
        if declared != len(self.binary):
            return False, (f"buffer byteLength {declared} does not match the "
                           f"{len(self.binary)}-byte BIN chunk")
        return True, ""

    def view_bytes(self, index):
        views = self.items("bufferViews")
        _check(isinstance(index, int) and 0 <= index < len(views),
               f"bufferView index {index} out of range")
        view = views[index]
        start = view.get("byteOffset", 0)
        length = view.get("byteLength")
        _check(isinstance(start, int) and start >= 0, "negative bufferView byteOffset")
        _check(isinstance(length, int) and length >= 0, "invalid bufferView byteLength")
        _check(view.get("buffer", 0) == 0 or len(self.items("buffers")) > view.get("buffer", 0),
               "bufferView references a missing buffer")
        _check(start + length <= len(self.binary),
               f"bufferView {index} spans {start}..{start + length} beyond the "
               f"{len(self.binary)}-byte buffer")
        return memoryview(self.binary)[start:start + length], view

    def accessor(self, index):
        """Return accessor data as an (count, components) float/int numpy array."""
        if index in self._cache:
            return self._cache[index]
        import numpy as np

        accessors = self.items("accessors")
        _check(isinstance(index, int) and 0 <= index < len(accessors),
               f"accessor index {index} out of range")
        a = accessors[index]
        kind = a.get("type")
        ctype = a.get("componentType")
        count = a.get("count")
        _check(kind in COMPONENTS_PER, f"accessor {index} has unknown type {kind!r}")
        _check(ctype in COMPONENT, f"accessor {index} has unknown componentType {ctype!r}")
        _check(isinstance(count, int) and count >= 0, f"accessor {index} has invalid count")
        dtype, size = COMPONENT[ctype]
        per = COMPONENTS_PER[kind]
        element = per * size

        if "bufferView" not in a:
            out = np.zeros((count, per), dtype=np.dtype(dtype))
        else:
            raw, view = self.view_bytes(a["bufferView"])
            start = a.get("byteOffset", 0)
            _check(isinstance(start, int) and start >= 0,
                   f"accessor {index} has a negative byteOffset")
            stride = view.get("byteStride") or element
            _check(isinstance(stride, int) and stride >= element,
                   f"accessor {index} byteStride {stride} is smaller than its "
                   f"{element}-byte element")
            if count:
                span = start + stride * (count - 1) + element
                _check(span <= len(raw),
                       f"accessor {index} needs {span} bytes of a "
                       f"{len(raw)}-byte bufferView")
            if stride == element:
                out = np.frombuffer(raw, dtype=np.dtype(dtype), offset=start,
                                    count=count * per).reshape(count, per).copy()
            else:
                flat = np.frombuffer(raw, dtype=np.uint8, offset=start,
                                     count=stride * count if count else 0)
                rows = flat.reshape(count, stride)[:, :element].copy()
                out = rows.view(np.dtype(dtype)).reshape(count, per)

        if "sparse" in a:
            out = self._apply_sparse(index, a["sparse"], out, per, dtype)
        self._cache[index] = out
        return out

    def _apply_sparse(self, index, sparse, dense, per, dtype):
        import numpy as np

        n = sparse.get("count")
        _check(isinstance(n, int) and 0 < n <= len(dense),
               f"accessor {index} sparse count {n} is out of range")
        idx_spec, val_spec = sparse.get("indices"), sparse.get("values")
        _check(isinstance(idx_spec, dict) and isinstance(val_spec, dict),
               f"accessor {index} has a malformed sparse block")
        raw, view = self.view_bytes(idx_spec["bufferView"])
        ictype = idx_spec.get("componentType")
        _check(ictype in COMPONENT, f"accessor {index} sparse index componentType")
        idtype, isize = COMPONENT[ictype]
        ioff = idx_spec.get("byteOffset", 0)
        _check(ioff + isize * n <= len(raw), f"accessor {index} sparse indices overrun")
        indices = np.frombuffer(raw, dtype=np.dtype(idtype), offset=ioff, count=n)
        _check(indices.size == 0 or int(indices.max()) < len(dense),
               f"accessor {index} sparse index exceeds accessor count")
        vraw, vview = self.view_bytes(val_spec["bufferView"])
        voff = val_spec.get("byteOffset", 0)
        vsize = np.dtype(dtype).itemsize * per
        _check(voff + vsize * n <= len(vraw), f"accessor {index} sparse values overrun")
        values = np.frombuffer(vraw, dtype=np.dtype(dtype), offset=voff,
                               count=n * per).reshape(n, per)
        out = dense.copy()
        out[indices] = values
        return out

    def floats(self, index):
        """Accessor as float64, applying glTF normalized-integer rules."""
        import numpy as np

        data = self.accessor(index).astype(np.float64)
        a = self.items("accessors")[index]
        if a.get("normalized"):
            scale = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0}
            ctype = a["componentType"]
            if ctype in scale:
                data = data / scale[ctype]
                if ctype in (5120, 5122):
                    data = np.maximum(data, -1.0)
        return data

    def set_accessor(self, index, array):
        """Overwrite an accessor in place. Shape and dtype must be unchanged."""
        import numpy as np

        a = self.items("accessors")[index]
        _check("bufferView" in a, f"accessor {index} has no bufferView to write")
        raw, view = self.view_bytes(a["bufferView"])
        dtype, size = COMPONENT[a["componentType"]]
        per = COMPONENTS_PER[a["type"]]
        element = per * size
        stride = view.get("byteStride") or element
        _check(stride == element,
               f"accessor {index} is interleaved; repack before writing")
        payload = np.ascontiguousarray(array, dtype=np.dtype(dtype))
        _check(payload.shape == (a["count"], per),
               f"accessor {index} expects shape {(a['count'], per)}, got {payload.shape}")
        start = (view.get("byteOffset", 0)) + a.get("byteOffset", 0)
        self.binary[start:start + payload.nbytes] = payload.tobytes()
        self._cache.pop(index, None)
        if "min" in a or "max" in a:
            values = payload.astype(np.float64)
            a["min"] = [float(v) for v in values.min(axis=0)] if payload.size else a.get("min")
            a["max"] = [float(v) for v in values.max(axis=0)] if payload.size else a.get("max")

    # -------------------------------------------------------------- geometry

    def skinned_primitives(self):
        """Yield (mesh_index, primitive_index, primitive) for triangle primitives."""
        for mi, mesh in enumerate(self.items("meshes")):
            prims = mesh.get("primitives", [])
            for pi, prim in enumerate(prims if isinstance(prims, list) else []):
                yield mi, pi, prim

    def triangle_indices(self, prim):
        """Triangle index array (n, 3) for a primitive, generated if absent."""
        import numpy as np

        attrs = prim.get("attributes", {})
        _check("POSITION" in attrs, "primitive has no POSITION attribute")
        count = self.items("accessors")[attrs["POSITION"]]["count"]
        if "indices" in prim:
            flat = self.accessor(prim["indices"]).reshape(-1).astype(np.int64)
        else:
            flat = np.arange(count, dtype=np.int64)
        _check(flat.size % 3 == 0,
               f"index count {flat.size} is not a multiple of three")
        if flat.size:
            _check(int(flat.max()) < count,
                   f"index {int(flat.max())} exceeds the {count}-vertex POSITION accessor")
            _check(int(flat.min()) >= 0, "negative vertex index")
        return flat.reshape(-1, 3)

    # ------------------------------------------------------------------ save

    def serialize(self):
        ok, reason = self.writable()
        _check(ok, f"Cannot rewrite this GLB: {reason}")
        self.doc["buffers"][0]["byteLength"] = len(self.binary)
        raw = json.dumps(self.doc, separators=(",", ":")).encode("utf-8")
        raw += b" " * (-len(raw) % 4)
        payload = bytes(self.binary)
        payload += b"\0" * (-len(payload) % 4)
        total = 12 + 8 + len(raw) + (8 + len(payload) if payload else 0)
        out = struct.pack("<4sII", b"glTF", 2, total)
        out += struct.pack("<II", len(raw), _JSON) + raw
        if payload:
            out += struct.pack("<II", len(payload), _BIN) + payload
        return out

    def save_new(self, path):
        """Write to a path that must not already exist."""
        path = Path(path)
        data = self.serialize()
        with path.open("xb") as stream:
            stream.write(data)
        return path


def digest(path):
    hasher = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def digest_bytes(data):
    return hashlib.sha256(data).hexdigest()
