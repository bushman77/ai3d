"""Export evaluated static Blender meshes to the strict EQGZI OBJ dialect.

Diagnostic checkerboard or explicit diffuse-only materials. Source scenes are never saved or modified on disk.
"""
import json
import math
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eqemu_materials import Materials


def transform(p, scale=1.0):
    # Matches legacy EQGZI placement mapping: Blender XYZ -> -Y, X, Z.
    return (-p.y * scale, p.x * scale, p.z * scale)


def fmt(values):
    if not all(math.isfinite(v) and abs(v) <= 1e9 for v in values):
        raise ValueError("Non-finite or out-of-range OBJ coordinate")
    return " ".join(f"{v:.6f}" for v in values)


def main():
    scene, folder, zone, scale, mode = sys.argv[sys.argv.index("--")+1:]
    folder = Path(folder)
    scale = float(scale)
    bpy.ops.wm.open_mainfile(filepath=scene, load_ui=False, use_scripts=False)
    bpy.context.scene.frame_set(1)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    materials = Materials(folder, zone) if mode == "diffuse" else None
    current_material = None
    meshes = []
    warnings = []
    lo = [math.inf]*3
    hi = [-math.inf]*3
    triangles = 0
    index = 0
    with (folder / f"{zone}.obj").open("w", encoding="ascii", newline="\n") as objfile:
        objfile.write(f"mtllib {zone}.mtl\no scene\n")
        if materials is None:
            objfile.write("usemtl terrain\n")
        for instance in depsgraph.object_instances:
            obj = instance.object
            if obj.type != "MESH" or obj.hide_render or not instance.show_self:
                continue
            matrix = instance.matrix_world.copy()
            linear = matrix.to_3x3()
            if abs(linear.determinant()) < 1e-12:
                raise ValueError("Singular mesh transform: " + obj.name)
            normal_matrix = linear.inverted().transposed()
            reverse = linear.determinant() < 0
            mesh = obj.to_mesh()
            if mesh is None:
                continue
            count = 0
            try:
                mesh.calc_loop_triangles()
                uv = mesh.uv_layers.active
                if not uv:
                    warnings.append("Generated planar UVs: " + obj.name)
                for triangle in mesh.loop_triangles:
                    row = None
                    if materials is not None:
                        slot = triangle.material_index
                        mat = mesh.materials[slot] if slot < len(mesh.materials) else None
                        row = materials.material(mat)
                        if current_material != row["name"]:
                            current_material = row["name"]
                            objfile.write("usemtl " + current_material + "\n")
                    loops = list(triangle.loops)
                    if reverse:
                        loops.reverse()
                    corners = []
                    for loop_index in loops:
                        loop = mesh.loops[loop_index]
                        vertex = mesh.vertices[loop.vertex_index]
                        p = transform(matrix @ vertex.co, scale)
                        n = transform((normal_matrix @ mesh.corner_normals[loop_index].vector).normalized())
                        tex = tuple(uv.data[loop_index].uv) if uv else (p[0]/20, p[1]/20)
                        if row is not None:
                            tex = materials.uv(row, mesh, loop_index, (p[0]/20, p[1]/20))
                        for axis in range(3):
                            lo[axis] = min(lo[axis], p[axis])
                            hi[axis] = max(hi[axis], p[axis])
                        objfile.write("v " + fmt(p) + "\n")
                        objfile.write("vt " + fmt(tex) + "\n")
                        objfile.write("vn " + fmt(n) + "\n")
                        index += 1
                        corners.append(f"{index}/{index}/{index}")
                    objfile.write("f " + " ".join(corners) + "\n")
                    count += 1
            finally:
                obj.to_mesh_clear()
            if count:
                meshes.append({"name": obj.name, "triangles": count})
                triangles += count
    if not triangles:
        raise ValueError("No visible mesh triangles")
    textures = materials.write() if materials is not None else ["terrain.png"]
    if materials is not None:
        warnings.extend(materials.warnings)
    report = {"zone": zone, "source": str(scene), "triangles": triangles,
              "mesh_instances": meshes, "bounds_min": lo, "bounds_max": hi,
              "coordinate_mapping": "(-Y, X, Z)", "eq_units_per_blender_unit": scale,
              "materials": "diffuse_only" if materials else "diagnostic_checkerboard", "frame": 1,
              "material_count": len(materials.rows) if materials else 1,
              "material_inventory": materials.rows if materials else [], "textures": textures,
              "warnings": warnings + ["All meshes static; full PBR and alpha not supported.",
                 "Collision, client rendering and coordinate scale remain unverified."]}
    (folder / "geometry.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
