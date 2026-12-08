"""Explicit diffuse-only material translation for EQGZI; runs inside Blender."""
import math
from pathlib import Path
import struct
import zlib

import bpy
from mathutils import Euler, Vector

PNG = b"\x89PNG\r\n\x1a\n"


def solid_png(path, rgba):
    def srgb(v):
        v = max(0.0, min(1.0, v))
        return round(255 * (12.92*v if v <= .0031308 else 1.055*v**(1/2.4)-.055))
    color = bytes(srgb(v) for v in rgba[:3])
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.write_bytes(PNG + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress((b"\0" + color*16)*16)) + chunk(b"IEND", b""))


def incoming(socket):
    return socket.links[0].from_socket if socket.is_linked else None


def uv_plan(socket):
    """Resolve image UV input, including common glTF POINT mapping nodes."""
    link = incoming(socket)
    if link is None:
        return None, []
    node = link.node
    if node.type == "UVMAP":
        return node.uv_map or None, []
    if node.type == "TEX_COORD" and link.name == "UV":
        return None, []
    if node.type == "MAPPING" and node.vector_type == "POINT":
        if any(node.inputs[k].is_linked for k in ("Location", "Rotation", "Scale")):
            raise ValueError("Dynamic texture mapping requires baking")
        name, transforms = uv_plan(node.inputs["Vector"])
        transforms.append((tuple(node.inputs["Location"].default_value),
                           tuple(node.inputs["Rotation"].default_value),
                           tuple(node.inputs["Scale"].default_value)))
        return name, transforms
    raise ValueError("Unsupported UV input: " + node.type)


class Materials:
    def __init__(self, folder, zone):
        self.folder, self.zone = Path(folder), zone
        self.cache = {}
        self.images = {}
        self.rows = []
        self.warnings = []

    def image_png(self, image):
        key = image.as_pointer()
        if key in self.images:
            return self.images[key]
        if image.source not in {"FILE", "GENERATED"} or not all(image.size):
            raise ValueError("Missing or unsupported image: " + image.name)
        name = f"img_{len(self.images):04d}.png"
        path = self.folder / name
        # Preserve original packed PNG exactly where possible.
        packed = image.packed_file
        if packed and bytes(packed.data).startswith(PNG):
            path.write_bytes(bytes(packed.data))
        else:
            previous = image.file_format
            try:
                image.file_format = "PNG"
                image.save(filepath=str(path), save_copy=True)
            finally:
                image.file_format = previous
        if not path.is_file() or not path.read_bytes()[:8] == PNG:
            raise ValueError("Could not export PNG: " + image.name)
        self.images[key] = name
        return name

    def material(self, mat):
        key = mat.as_pointer() if mat else None
        if key in self.cache:
            return self.cache[key]
        name = f"mat_{len(self.rows):04d}"
        original = mat.name if mat else "(unassigned)"
        color = tuple(mat.diffuse_color) if mat else (.8,.8,.8,1)
        uv_name, mappings = None, []
        texture = None
        kind = "solid"
        if mat and mat.use_nodes:
            outputs = [n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output]
            surface = incoming(outputs[0].inputs["Surface"]) if outputs else None
            if not surface or surface.node.type != "BSDF_PRINCIPLED":
                raise ValueError(f"{original}: non-Principled surface requires baking")
            shader = surface.node
            base = shader.inputs["Base Color"]
            color = tuple(base.default_value)
            link = incoming(base)
            if link:
                node = link.node
                if node.type == "TEX_IMAGE" and link.name == "Color" and node.image:
                    if node.projection != "FLAT":
                        raise ValueError(f"{original}: non-flat image projection requires baking")
                    uv_name, mappings = uv_plan(node.inputs["Vector"])
                    texture = self.image_png(node.image)
                    kind = "image"
                    if node.extension != "REPEAT":
                        self.warnings.append(f"{original}: texture extension {node.extension} not translated")
                elif node.type == "RGB":
                    color = tuple(link.default_value)
                else:
                    raise ValueError(f"{original}: unsupported base color graph ({node.type}); bake it first")
            alpha = shader.inputs["Alpha"]
            if alpha.is_linked or alpha.default_value < .999:
                self.warnings.append(f"{original}: transparency not translated; exported opaque")
            for label in ("Normal", "Metallic", "Roughness", "Emission Color", "Transmission Weight"):
                socket = shader.inputs.get(label)
                if socket and socket.is_linked:
                    self.warnings.append(f"{original}: {label} texture not translated")
            if shader.inputs["Emission Strength"].default_value > 0:
                self.warnings.append(f"{original}: emission not translated")
        if texture is None:
            texture = name + ".png"
            solid_png(self.folder / texture, color)
        row = {"name": name, "source_material": original, "texture": texture, "kind": kind,
               "uv_layer": uv_name, "uv_mappings": mappings}
        self.rows.append(row)
        self.cache[key] = row
        return row

    def uv(self, row, mesh, loop_index, fallback):
        name = row["uv_layer"]
        layer = mesh.uv_layers.get(name) if name else next(
            (uv for uv in mesh.uv_layers if uv.active_render), mesh.uv_layers.active)
        if not layer:
            if row["kind"] == "image":
                raise ValueError(f'{row["source_material"]}: required UV layer missing')
            return fallback
        u, v = layer.data[loop_index].uv
        p = Vector((u, v, 0))
        for location, rotation, scale in row["uv_mappings"]:
            p = Euler(rotation, "XYZ").to_matrix() @ Vector(tuple(p[i]*scale[i] for i in range(3)))
            p += Vector(location)
        return p.x, p.y

    def write(self):
        (self.folder / f"{self.zone}.mtl").write_text("".join(
            f'newmtl {r["name"]}\nKd 1.0 1.0 1.0\nmap_Kd {r["texture"]}\n\n'
            for r in self.rows), encoding="ascii")
        (self.folder / f"{self.zone}_material.txt").write_text("".join(
            f'm {r["name"]} 65536 Opaque_MaxCB1.fx\n' for r in self.rows), encoding="ascii")
        return sorted({r["texture"] for r in self.rows})
