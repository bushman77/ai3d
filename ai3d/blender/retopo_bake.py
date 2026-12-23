"""Clean low-poly game mesh with baked textures (run inside Blender).

blender --background --factory-startup --python-exit-code 1 \
  --python ai3d/blender/retopo_bake.py -- --input 05_painted.glb \
  --output 06_game.glb --target-faces 8000

1. Joins the painted high-poly mesh (keeps its material) -> HIGH.
2. Copies it and voxel-remeshes the copy: one watertight shell, no
   overlapping parts (this is what makes automatic rig weights work).
3. QuadriFlow quad remesh to --target-faces quads (fallback: decimate).
4. Shrinkwraps the low mesh back onto HIGH, unwraps fresh UVs.
5. Cycles bakes HIGH -> LOW: base colour, tangent-space normal, roughness.
6. Exports only LOW, with the baked PNGs embedded; writes stats JSON.
"""
import argparse
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
# The repository root, so the UV gate shares one overlap detector with the
# inspector and the two can never disagree about what an overlap is.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import bpy  # noqa: E402
from mathutils.bvhtree import BVHTree  # noqa: E402

from common import (  # noqa: E402
    export_glb, import_glb, join_meshes, reset_scene, script_args, select_only,
    triangle_count, write_json,
)

try:
    from ai3d.character_qa import uvmap as _uvmap  # noqa: E402
except Exception as _exc:                          # pragma: no cover
    _uvmap = None
    _uvmap_error = repr(_exc)
else:
    _uvmap_error = ""


def parse():
    p = argparse.ArgumentParser()
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--target-faces", type=int, default=8000, help="Quad faces for QuadriFlow")
    p.add_argument("--method", choices=("quadriflow", "decimate"), default="quadriflow")
    p.add_argument("--voxel-ratio", type=float, default=0.004,
                   help="Voxel size as a fraction of the model height")
    p.add_argument("--texture-size", type=int, default=2048)
    p.add_argument("--samples", type=int, default=4)
    p.add_argument("--cage-ratio", type=float, default=0.012,
                   help="Bake ray distance as a fraction of the model height")
    p.add_argument("--device", choices=("CPU", "GPU"), default="CPU")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--head-boost", type=float, default=2.5,
                   help="Scale the head's UV islands by this before packing, so the face "
                        "gets more texture pixels (1 = off)")
    p.add_argument("--image-format", choices=("JPEG", "AUTO"), default="JPEG",
                   help="Texture format inside the GLB (JPEG is ~5x smaller than PNG)")
    p.add_argument("--jpeg-quality", type=int, default=90)
    p.add_argument("--view", action="append", default=[], metavar="KIND=PATH",
                   help="Sharp character view to project onto the colour (KIND: front, back, "
                        "left, right; PATH: a cutout PNG with transparency). Repeatable.")
    p.add_argument("--stats", type=Path)
    a = p.parse_args(script_args())
    views = []
    for item in a.view:
        kind, _, path = item.partition("=")
        if kind not in ("front", "back", "left", "right") or not Path(path).is_file():
            p.error(f"--view expects front|back|left|right=existing.png, got {item}")
        views.append((kind, path))
    a.views = views
    if a.target_faces < 100 or a.texture_size < 64:
        p.error("target-faces must be >= 100 and texture-size >= 64")
    if a.input.resolve() == a.output.resolve():
        p.error("output must differ from input")
    return a


def duplicate(obj, name):
    copy = obj.copy()
    copy.data = obj.data.copy()
    copy.name = copy.data.name = name
    bpy.context.collection.objects.link(copy)
    return copy


def voxel_remesh(obj, size):
    obj.data.remesh_voxel_size = size
    obj.data.remesh_voxel_adaptivity = 0.0
    select_only([obj])
    bpy.ops.object.voxel_remesh()


def non_manifold_count(obj):
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bad = sum(1 for e in bm.edges if not e.is_manifold) + sum(1 for v in bm.verts if not v.is_manifold)
    bm.free()
    return bad


def count_pieces(obj):
    """Connected pieces of a mesh (vertices at the same spot count as joined)."""
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bm.verts.ensure_lookup_table()
    seen, pieces = set(), 0
    for v in bm.verts:
        if v.index in seen:
            continue
        pieces += 1
        stack = [v]
        seen.add(v.index)
        while stack:
            x = stack.pop()
            for e in x.link_edges:
                w = e.other_vert(x)
                if w.index not in seen:
                    seen.add(w.index)
                    stack.append(w)
    bm.free()
    return pieces


def make_manifold(obj, rounds=4):
    """Remove the pinched vertices/edges voxel remesh leaves where thin parts touch.

    Also collapses near-zero-length edges: QuadriFlow refuses any mesh with an
    edge shorter than 1e-4, and voxel remesh produces a few of those.
    """
    select_only([obj])
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.dissolve_degenerate(threshold=2e-4)
    bpy.ops.object.mode_set(mode="OBJECT")
    for _ in range(rounds):
        if non_manifold_count(obj) == 0:
            # QuadriFlow also rejects inconsistent face winding.
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.mesh.normals_make_consistent(inside=False)
            bpy.ops.object.mode_set(mode="OBJECT")
            break
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_mode(type="VERT")
        bpy.ops.mesh.select_all(action="DESELECT")
        bpy.ops.mesh.select_non_manifold(extend=False, use_wire=True, use_boundary=False,
                                         use_multi_face=True, use_non_contiguous=True, use_verts=True)
        bpy.ops.mesh.delete(type="VERT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.delete_loose()
        bpy.ops.mesh.fill_holes(sides=0)
        bpy.ops.mesh.normals_make_consistent(inside=False)
        bpy.ops.object.mode_set(mode="OBJECT")
    return non_manifold_count(obj)


def decimate_to(obj, triangles):
    tris = triangle_count(obj)
    if tris > triangles:
        select_only([obj])
        mod = obj.modifiers.new("ai3d_decimate", "DECIMATE")
        mod.ratio = triangles / tris
        bpy.ops.object.modifier_apply(modifier=mod.name)


def quadriflow(obj, faces, seed):
    select_only([obj])
    before = len(obj.data.polygons)
    try:
        result = bpy.ops.object.quadriflow_remesh(
            target_faces=faces, use_mesh_symmetry=False, use_preserve_sharp=False,
            use_preserve_boundary=False, preserve_attributes=False,
            smooth_normals=False, mode="FACES", seed=seed,
        )
    except RuntimeError as exc:
        print("[retopo] QuadriFlow error:", str(exc).strip(), flush=True)
        return False
    after = len(obj.data.polygons)
    ok = "FINISHED" in result and after > 0 and after != before
    if not ok:
        print(f"[retopo] QuadriFlow did not change the mesh ({result}, {before}->{after})", flush=True)
    return ok


def shrinkwrap(obj, target):
    select_only([obj])
    mod = obj.modifiers.new("ai3d_shrinkwrap", "SHRINKWRAP")
    mod.target = target
    mod.wrap_method = "NEAREST_SURFACEPOINT"
    bpy.ops.object.modifier_apply(modifier=mod.name)


def uv_islands(bm, uv):
    """Faces grouped into UV islands (faces sharing an edge with matching UVs)."""
    parent = list(range(len(bm.faces)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    bm.faces.index_update()
    for edge in bm.edges:
        faces = edge.link_faces
        if len(faces) != 2:
            continue
        uvs = []
        for f in faces:
            pair = {}
            for loop in f.loops:
                if loop.vert in edge.verts:
                    pair[loop.vert.index] = loop[uv].uv.copy()
            uvs.append(pair)
        if all((uvs[0][k] - uvs[1][k]).length < 1e-6 for k in uvs[0]):
            parent[find(faces[0].index)] = find(faces[1].index)
    groups = {}
    for f in bm.faces:
        groups.setdefault(find(f.index), []).append(f)
    return list(groups.values())


def boost_head_uvs(obj, boost):
    """Reserve extra texture resolution for head and outstretched hands."""
    import bmesh
    bm = bmesh.from_edit_mesh(obj.data)
    uv = bm.loops.layers.uv.verify()
    zs = [v.co.z for v in bm.verts]
    zmin, height = min(zs), (max(zs) - min(zs)) or 1.0
    neck = zmin + 0.83 * height

    def area(faces):
        total = 0.0
        for f in faces:
            pts = [loop[uv].uv for loop in f.loops]
            total += abs(sum(a.x * b.y - b.x * a.y for a, b in zip(pts, pts[1:] + pts[:1]))) / 2
        return total

    # Work on whole islands so no new seams cross the fingers. Only allocate
    # the hand bonus when the arms extend clearly outside the torso.
    xs = [v.co.x for v in bm.verts if zmin+.28*height < v.co.z < neck]
    xmin, xmax = (min(xs), max(xs)) if xs else (0, 0)
    head_area = hand_area = total = 0.0
    for island in uv_islands(bm, uv):
        centers = [f.calc_center_median() for f in island]
        x = sum(c.x for c in centers) / len(centers)
        z = sum(c.z for c in centers) / len(centers)
        head = z >= neck
        hand = (not head and z > zmin+.28*height and xmax-xmin > .38*height
                and min(x-xmin,xmax-x) < .065*height)
        scale = boost if head else min(1.55, boost) if hand else 1.0
        allocated = area(island) * scale**2
        total += allocated
        if head:
            head_area += allocated
        if hand:
            hand_area += allocated
        if scale != 1.0:
            loops = [loop for f in island for loop in f.loops]
            cx = sum(lp[uv].uv.x for lp in loops) / len(loops)
            cy = sum(lp[uv].uv.y for lp in loops) / len(loops)
            for lp in loops:
                lp[uv].uv.x = cx + (lp[uv].uv.x - cx) * scale
                lp[uv].uv.y = cy + (lp[uv].uv.y - cy) * scale
    bmesh.update_edit_mesh(obj.data)
    return head_area / max(1e-9, total), hand_area / max(1e-9, total)


def mesh_uv_arrays(obj):
    """Triangles and UVs as arrays, welded into UV vertices.

    Loops that share a mesh vertex *and* a UV coordinate are one UV vertex, so
    island connectivity and legal-neighbour exclusion both behave the same way
    here as they do in the inspector.
    """
    import numpy as np

    mesh = obj.data
    mesh.calc_loop_triangles()
    layer = mesh.uv_layers.active
    if layer is None:
        return None, None
    loop_uv = np.empty((len(mesh.loops), 2), dtype=np.float64)
    layer.data.foreach_get("uv", loop_uv.ravel())
    loop_vert = np.empty(len(mesh.loops), dtype=np.int64)
    mesh.loops.foreach_get("vertex_index", loop_vert)

    keys = np.column_stack([loop_vert,
                            np.round(loop_uv * (1 << 20)).astype(np.int64)])
    _, first, inverse = np.unique(keys, axis=0, return_index=True,
                                  return_inverse=True)
    uv = loop_uv[first]
    tri_loops = np.empty((len(mesh.loop_triangles), 3), dtype=np.int64)
    mesh.loop_triangles.foreach_get("loops", tri_loops.ravel())
    return uv, inverse.reshape(-1)[tri_loops]


def uv_fold_report(obj, size):
    """Overlap report for the object's current UVs, or None when unavailable."""
    if _uvmap is None:
        return None
    uv, tris = mesh_uv_arrays(obj)
    if uv is None or tris is None or not len(tris):
        return None
    return _uvmap.analyse(uv, tris, int(size))


def _project_and_pack(angle_degrees, head_boost, obj, margin):
    select_only([obj])
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(angle_degrees),
                             island_margin=margin)
    share = boost_head_uvs(obj, head_boost)
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(margin=margin)
    bpy.ops.object.mode_set(mode="OBJECT")
    return share


def unwrap(obj, head_boost=1.0, size=2048, strategies=(66, 52, 40, 30),
           margin=0.008):
    """Unwrap, then prove the atlas has no self-overlap before anything bakes.

    A 66 degree angle limit lets one chart wrap past the curvature it can
    flatten, so the chart folds onto itself and two unrelated surfaces land on
    the same texels. That is cheap to fix here, where no texture exists yet,
    and expensive afterwards: once a bake has happened the colour in the folded
    area is already a blend of both surfaces and cannot be separated.

    Each strategy is a tighter angle limit. The first atlas with no
    incompatible overlap wins; otherwise the cleanest is kept and reported.
    """
    attempts = []
    best = None
    for angle in strategies:
        share = _project_and_pack(angle, head_boost, obj, margin)
        report = uv_fold_report(obj, size)
        if report is None:
            # Without the detector there is nothing to validate against, so
            # keep the historical behaviour rather than guessing.
            return share, {"validated": False, "attempts": attempts,
                           "reason": _uvmap_error or "UV detector unavailable"}
        record = {"angle_limit_degrees": angle,
                  "islands": report["islands"],
                  "incompatible_pairs": report["conflict_count"],
                  "shared_texels": report["shared_texels"],
                  "flipped": report["flipped_count"],
                  "degenerate": report["degenerate_count"],
                  "min_gutter_texels": report["min_gutter_texels"]}
        attempts.append(record)
        score = (report["shared_texels"], report["flipped_count"],
                 report["degenerate_count"])
        if best is None or score < best[0]:
            best = (score, angle, share, record)
        if report["shared_texels"] == 0 and report["flipped_count"] == 0:
            return share, {"validated": True, "chosen_angle": angle,
                           "attempts": attempts, "final": record}
        print(f"[AI3D UV] angle {angle} deg left {report['shared_texels']} shared "
              f"texels across {report['conflict_count']} chart pairs; retrying "
              f"with a tighter angle limit.", flush=True)

    # Nothing was clean. Re-apply the best strategy so the baked atlas is the
    # one that was measured, and report the shortfall instead of hiding it.
    _, angle, share, record = best
    share = _project_and_pack(angle, head_boost, obj, margin)
    final = uv_fold_report(obj, size)
    print(f"[AI3D UV] WARNING: no angle limit produced a clean atlas; kept "
          f"{angle} deg with {record['shared_texels']} shared texels.", flush=True)
    return share, {"validated": False, "chosen_angle": angle,
                   "attempts": attempts,
                   "final": {"shared_texels": final["shared_texels"],
                             "incompatible_pairs": final["conflict_count"]}
                   if final else record,
                   "reason": "Every unwrap strategy left overlapping charts."}


def dilate_images(obj, iterations=24):
    """Grow each texture's painted areas outward into the empty gutters.

    Paint3D leaves black gaps between its UV islands. Sampling near an island
    edge blends that black in, which bakes into dark 'stitch' lines on the
    game mesh. Filling the gaps with the nearest painted colour first removes
    them. Works on the in-memory copies only; files on disk are untouched.
    """
    import numpy as np
    seen, filled = set(), {}
    for slot in obj.material_slots:
        mat = slot.material
        if not mat or not mat.use_nodes:
            continue
        for node in mat.node_tree.nodes:
            img = getattr(node, "image", None)
            if img is None or img.name in seen or img.size[0] == 0:
                continue
            seen.add(img.name)
            w, h = img.size
            px = np.empty(w * h * 4, dtype=np.float32)
            img.pixels.foreach_get(px)
            px = px.reshape(h, w, 4)
            mask = (px[..., :3].max(axis=2) > 1.5 / 255) & (px[..., 3] > 0.5)
            empty = int((~mask).sum())
            if empty == 0 or mask.sum() == 0:
                continue
            rgb = px[..., :3] * mask[..., None]
            for _ in range(iterations):
                if mask.all():
                    break
                total = np.zeros_like(rgb)
                count = np.zeros(mask.shape, dtype=np.float32)
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                    total += np.roll(rgb, (dy, dx), axis=(0, 1))
                    count += np.roll(mask, (dy, dx), axis=(0, 1))
                grow = (~mask) & (count > 0)
                rgb[grow] = total[grow] / count[grow][:, None]
                mask = mask | grow
            px[..., :3] = np.where(mask[..., None], rgb, px[..., :3])
            px[..., 3] = 1.0
            img.pixels.foreach_set(px.ravel())
            img.update()
            filled[img.name] = round(empty / (w * h), 3)
    return filled


def new_image(name, size, colour, non_color):
    img = bpy.data.images.new(name, size, size, alpha=False)
    img.generated_color = colour
    if non_color:
        img.colorspace_settings.name = "Non-Color"
    return img


def surface_distance(low, high, height):
    """Mean / max distance (fraction of height) from the voxel shell to LOW.

    Measures detail lost by the low-poly mesh (0 = identical surface).
    """
    deps = bpy.context.evaluated_depsgraph_get()
    tree = BVHTree.FromObject(low, deps)
    dists = []
    mw = high.matrix_world
    for v in high.data.vertices:
        hit = tree.find_nearest(mw @ v.co)
        if hit[0] is not None:
            dists.append(hit[3])
    if not dists:
        return None, None
    return sum(dists) / len(dists) / height, max(dists) / height


def main():
    a = parse()
    t0 = time.monotonic()
    reset_scene()
    high = join_meshes(import_glb(a.input), "AI3D_HIGH")
    gutters = dilate_images(high)
    height = max(high.dimensions) or 1.0
    high_tris = triangle_count(high)

    # Fine voxel shell: the outer surface only (no inner, overlapping shells).
    # It is the shrinkwrap target and the reference for the error metric.
    shell = duplicate(high, "AI3D_SHELL")
    shell.data.materials.clear()
    voxel = a.voxel_ratio * height
    voxel_remesh(shell, voxel)
    voxel_faces = len(shell.data.polygons)
    area = sum(p.area for p in shell.data.polygons)
    shell_pieces = count_pieces(shell)

    method = a.method
    attempts = []
    low = None
    if method == "quadriflow":
        # QuadriFlow rejects fine voxel meshes where thin parts touch, and the
        # result is coarse anyway, so feed it a voxel size near half the
        # expected quad edge; coarsen and retry if it still refuses.
        edge = math.sqrt(area / a.target_faces)
        size = max(voxel, edge * 0.5)
        for _ in range(4):
            candidate = duplicate(high, "AI3D_LOW")
            candidate.data.materials.clear()
            voxel_remesh(candidate, size)
            make_manifold(candidate)
            ok = quadriflow(candidate, a.target_faces, a.seed)
            pieces = count_pieces(candidate) if ok else None
            if ok and pieces > shell_pieces:
                # QuadriFlow can cut thin limbs (forearms) off the body.
                print(f"[retopo] QuadriFlow split the mesh into {pieces} pieces "
                      f"(shape has {shell_pieces}); trying again", flush=True)
                ok = False
            attempts.append({"voxel_m": round(size, 5), "ok": ok, "pieces": pieces})
            if ok:
                low = candidate
                break
            bpy.data.objects.remove(candidate, do_unlink=True)
            size *= 1.5
        if low is None:
            print("[retopo] QuadriFlow refused every attempt; falling back to decimate", flush=True)
            method = "decimate (quadriflow failed)"
    if low is None:
        low = duplicate(shell, "AI3D_LOW")
        leftover = make_manifold(low)
        if leftover:
            print(f"[retopo] {leftover} non-manifold elements remain after cleanup", flush=True)
        decimate_to(low, a.target_faces * 2)
    shrinkwrap(low, shell)
    select_only([low])
    bpy.ops.object.shade_smooth()
    (head_share, hand_share), uv_gate = unwrap(low, a.head_boost, a.texture_size)
    uv_main = low.data.uv_layers.active.name

    # --- bake setup -------------------------------------------------------
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = a.device
    scene.cycles.samples = a.samples
    bake = scene.render.bake
    bake.use_selected_to_active = True
    bake.cage_extrusion = a.cage_ratio * height
    bake.max_ray_distance = a.cage_ratio * height * 4
    bake.margin = max(16, a.texture_size // 64)

    size = a.texture_size
    images = {
        "basecolor": new_image("ai3d_basecolor", size, (0.5, 0.5, 0.5, 1), False),
        "normal": new_image("ai3d_normal", size, (0.5, 0.5, 1.0, 1), True),
        "roughness": new_image("ai3d_roughness", size, (0.7, 0.7, 0.7, 1), True),
    }
    mat = bpy.data.materials.new("AI3D_GAME")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = nodes["Principled BSDF"]
    tex = {}
    for i, (key, img) in enumerate(images.items()):
        node = nodes.new("ShaderNodeTexImage")
        node.image = img
        node.location = (-700, 300 - i * 300)
        tex[key] = node
    low.data.materials.append(mat)

    passes = (
        ("basecolor", "DIFFUSE", {"pass_filter": {"COLOR"}}),
        ("normal", "NORMAL", {"normal_space": "TANGENT"}),
        ("roughness", "ROUGHNESS", {}),
    )
    baked = {}
    select_only([high, low], active=low)
    for key, bake_type, extra in passes:
        nodes.active = tex[key]
        start = time.monotonic()
        try:
            bpy.ops.object.bake(type=bake_type, **extra)
            baked[key] = round(time.monotonic() - start, 1)
            print(f"[bake] {key}: {baked[key]}s", flush=True)
        except RuntimeError as exc:
            print(f"[bake] {key} failed: {exc}", flush=True)
            if key == "basecolor":
                raise

    projected = []
    if a.views:
        from project import project
        start = time.monotonic()
        projected = project(low, a.views, images["basecolor"], uv_main, samples=1)
        print(f"[project] {len(projected)} views in {time.monotonic() - start:.1f}s: "
              f"{projected}", flush=True)
        scene.render.bake.use_selected_to_active = True
        nodes.active = tex["basecolor"]

    tex_dir = a.output.parent / (a.output.stem + "_textures")
    tex_dir.mkdir(parents=True, exist_ok=True)
    for key, img in images.items():
        if key not in baked:
            continue
        img.filepath_raw = str(tex_dir / f"{key}.png")
        img.file_format = "PNG"
        img.save()

    links.new(tex["basecolor"].outputs["Color"], bsdf.inputs["Base Color"])
    if "roughness" in baked:
        links.new(tex["roughness"].outputs["Color"], bsdf.inputs["Roughness"])
    if "normal" in baked:
        nmap = nodes.new("ShaderNodeNormalMap")
        nmap.location = (-300, -300)
        links.new(tex["normal"].outputs["Color"], nmap.inputs["Color"])
        links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    bsdf.inputs["Metallic"].default_value = 0.0

    mean_d, max_d = surface_distance(low, shell, height)
    bpy.data.objects.remove(shell, do_unlink=True)
    export_glb(a.output, [low], image_format=a.image_format, jpeg_quality=a.jpeg_quality)
    quads = sum(1 for p in low.data.polygons if len(p.vertices) == 4)
    stats = {
        "method": method,
        "high_triangles": high_tris,
        "voxel_size_m": round(voxel, 5),
        "voxel_faces": voxel_faces,
        "quadriflow_attempts": attempts,
        "low_faces": len(low.data.polygons),
        "low_pieces": count_pieces(low),
        "shape_pieces": shell_pieces,
        "low_quads_fraction": round(quads / max(1, len(low.data.polygons)), 3),
        "low_triangles": triangle_count(low),
        "texture_size": size,
        "head_uv_share": round(head_share, 3),
        "uv_validation": uv_gate,
        "hand_uv_share": round(hand_share, 3),
        "image_format": a.image_format,
        "baked": baked,
        "source_gutters_filled": gutters,
        "projected_views": projected,
        "surface_error_mean": None if mean_d is None else round(mean_d, 5),
        "surface_error_max": None if max_d is None else round(max_d, 5),
        "seconds": round(time.monotonic() - t0, 1),
    }
    print("[retopo]", stats, flush=True)
    if a.stats:
        write_json(a.stats, stats)


if __name__ == "__main__":
    main()
