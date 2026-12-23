"""UV atlas analysis: overlap, flips, degenerate charts, gutters and bleed.

Overlap is found with a bounded raster pass at the real texture size and then
*confirmed* with an exact 2-D triangle intersection, so a shared texel centre
is never reported without geometry to back it. Triangles that merely share an
edge or a corner are legal neighbours and are excluded; charts that coincide
exactly are reported as deliberate mirrored sharing rather than as a conflict.

Nothing here knows about a particular atlas, island number or texture size.
"""

from __future__ import annotations

MAX_RASTER = 2048          # cap the confirmation raster, independent of atlas size
SLIVER_TEXELS = 0.75       # ignore confirmed overlaps smaller than this


def signed_areas(uv, triangles, size=1.0):
    """Signed UV area per triangle, in texel² when ``size`` is a resolution."""
    import numpy as np

    tri = uv[triangles] * size
    a = tri[:, 1] - tri[:, 0]
    b = tri[:, 2] - tri[:, 0]
    return 0.5 * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])


def _tri_overlap_area(p, q):
    """Area of intersection of two 2-D triangles, by convex polygon clipping."""
    import numpy as np

    poly = [np.asarray(v, dtype=np.float64) for v in p]
    if len(poly) < 3:
        return 0.0
    # Orient the clip triangle counter-clockwise.
    clip = [np.asarray(v, dtype=np.float64) for v in q]
    area = ((clip[1][0] - clip[0][0]) * (clip[2][1] - clip[0][1])
            - (clip[1][1] - clip[0][1]) * (clip[2][0] - clip[0][0]))
    if area < 0:
        clip = clip[::-1]
    for i in range(3):
        a, b = clip[i], clip[(i + 1) % 3]
        edge = b - a
        out = []
        for j, current in enumerate(poly):
            prev = poly[j - 1]
            side_c = edge[0] * (current[1] - a[1]) - edge[1] * (current[0] - a[0])
            side_p = edge[0] * (prev[1] - a[1]) - edge[1] * (prev[0] - a[0])
            if side_c >= 0:
                if side_p < 0:
                    t = side_p / (side_p - side_c)
                    out.append(prev + t * (current - prev))
                out.append(current)
            elif side_p >= 0:
                t = side_p / (side_p - side_c)
                out.append(prev + t * (current - prev))
        poly = out
        if len(poly) < 3:
            return 0.0
    total = 0.0
    for i in range(1, len(poly) - 1):
        total += 0.5 * abs((poly[i][0] - poly[0][0]) * (poly[i + 1][1] - poly[0][1])
                           - (poly[i][1] - poly[0][1]) * (poly[i + 1][0] - poly[0][0]))
    return float(total)


def _coincident(p, q, tol):
    """True when two UV triangles occupy the same place, in any winding."""
    import numpy as np

    for shift in range(3):
        rolled = np.roll(q, shift, axis=0)
        if np.abs(p - rolled).max() <= tol:
            return True
        if np.abs(p - rolled[::-1]).max() <= tol:
            return True
    return False


def islands(triangles, count):
    """Label UV islands: triangles connected through shared UV vertex indices.

    Seam duplicates already exist as separate vertex indices, so index
    connectivity is exactly UV connectivity.
    """
    from ai3d.character_qa.anatomy import components

    return components(triangles, count)


def analyse(uv, triangles, size, *, region_of=None, positions=None,
            stature=None, max_pairs=200000):
    """Full atlas analysis at an actual texture resolution.

    ``region_of`` maps a vertex index to an anatomical region name and
    ``positions`` are analysis-space vertices; both are used only to *describe*
    and classify a conflict, never to find one.
    """
    import numpy as np

    uv = np.asarray(uv, dtype=np.float64)
    tris = np.asarray(triangles, dtype=np.int64)
    resolution = int(max(8, min(size, MAX_RASTER)))
    scale = resolution / float(size)

    areas = signed_areas(uv, tris, size)
    degenerate = np.where(np.abs(areas) < 1e-9)[0]
    flipped = np.where(areas < -1e-9)[0]
    positive = np.where(areas > 1e-9)[0]
    # Winding is a convention; the minority sign is what matters.
    if len(flipped) > len(positive):
        flipped, positive = positive, flipped

    outside = np.where((uv < -1e-6) | (uv > 1 + 1e-6))[0]

    # ------------------------------------------------- bounded raster pass
    occupancy = np.full((resolution, resolution), -1, dtype=np.int32)
    shared_mask = np.zeros((resolution, resolution), dtype=bool)
    vertex_sets = [set(row) for row in tris.tolist()]
    pairs = set()
    pixels = uv * size * scale - 0.5
    truncated = False
    for t in range(len(tris)):
        if abs(areas[t]) < 1e-9:
            continue
        a, b, c = pixels[tris[t]]
        det = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(det) < 1e-12:
            continue
        lo = np.maximum(0, np.ceil(np.minimum(np.minimum(a, b), c)).astype(int))
        hi = np.minimum(resolution - 1,
                        np.floor(np.maximum(np.maximum(a, b), c)).astype(int))
        if hi[0] < lo[0] or hi[1] < lo[1]:
            continue
        yy, xx = np.mgrid[lo[1]:hi[1] + 1, lo[0]:hi[0] + 1]
        dx, dy = xx - a[0], yy - a[1]
        s = (dx * (c[1] - a[1]) - dy * (c[0] - a[0])) / det
        r = (dy * (b[0] - a[0]) - dx * (b[1] - a[1])) / det
        inside = (r >= 0) & (s >= 0) & (s + r <= 1)
        if not inside.any():
            continue
        ys, xs = yy[inside], xx[inside]
        previous = occupancy[ys, xs]
        claimed = previous >= 0
        if claimed.any():
            for other in np.unique(previous[claimed]):
                other = int(other)
                if vertex_sets[other] & vertex_sets[t]:
                    continue        # a legal neighbour sharing an edge or corner
                pairs.add((min(other, t), max(other, t)))
                hit = claimed & (previous == other)
                shared_mask[ys[hit], xs[hit]] = True
                if len(pairs) >= max_pairs:
                    truncated = True
                    break
        occupancy[ys, xs] = t
        if truncated:
            break

    # ----------------------------------------------- exact confirmation
    tolerance = 0.5 / float(size)
    near = 0.02 * float(stature) if stature else None
    conflicts = []
    kinds = {"mirrored": 0, "folded": 0, "incompatible": 0, "sliver": 0}
    for first, second in sorted(pairs):
        p, q = uv[tris[first]], uv[tris[second]]
        overlap = _tri_overlap_area(p * size, q * size)
        if overlap <= SLIVER_TEXELS:
            kinds["sliver"] += 1
            continue
        entry = {"triangles": [first, second], "texels": round(overlap, 2)}
        if region_of is not None:
            left = {region_of(int(v)) for v in tris[first]}
            right = {region_of(int(v)) for v in tris[second]}
            entry["regions"] = sorted(n for n in (left | right) if n)
            entry["cross_region"] = bool(left and right and not (left & right))
        kind = "incompatible"
        if positions is not None and near is not None:
            a = positions[tris[first]].mean(axis=0)
            b = positions[tris[second]].mean(axis=0)
            gap = float(np.linalg.norm(a - b))
            mirror = b.copy()
            mirror[0] = -mirror[0]
            mirror_gap = float(np.linalg.norm(a - mirror))
            entry["surface_gap_fraction"] = round(gap / float(stature), 4)
            if (_coincident(p, q, tolerance) and mirror_gap < near
                    and a[0] * b[0] < 0 and abs(a[0]) > near):
                kind = "mirrored"
            elif gap < near:
                kind = "folded"
        elif _coincident(p, q, tolerance):
            kind = "mirrored"
        entry["kind"] = kind
        kinds[kind] += 1
        conflicts.append(entry)

    conflicts.sort(key=lambda c: -c["texels"])
    blocking = [c for c in conflicts if c["kind"] == "incompatible"]

    label = islands(tris, int(tris.max()) + 1 if tris.size else 0)
    island_of_tri = label[tris[:, 0]] if tris.size else np.zeros(0, dtype=np.int64)
    island_count = int(len(np.unique(island_of_tri))) if tris.size else 0

    result = {
        "texture_size": int(size),
        "raster_resolution": resolution,
        "triangles": int(len(tris)),
        "islands": island_count,
        "degenerate_triangles": [int(v) for v in degenerate[:64]],
        "degenerate_count": int(len(degenerate)),
        "flipped_triangles": [int(v) for v in flipped[:64]],
        "flipped_count": int(len(flipped)),
        "out_of_bounds_vertices": int(len(np.unique(outside))),
        "candidate_pairs": len(pairs),
        "kinds": kinds,
        "conflicts": [c for c in conflicts if c["kind"] == "incompatible"][:120],
        "conflict_count": len(blocking),
        "all_conflict_count": len(conflicts),
        "overlap_area_texels": round(sum(c["texels"] for c in blocking), 2),
        "shared_texels": int(shared_mask.sum()
                             * (float(size) / resolution) ** 2),
        "cross_region_conflicts": sum(1 for c in blocking
                                      if c.get("cross_region")),
        "truncated": truncated,
    }
    result.update(gutters(uv, tris, occupancy, island_of_tri, resolution, size))
    return result


def gutters(uv, tris, occupancy, island_of_tri, resolution, size):
    """Smallest gap between different islands, in texels at the real size.

    Mip level *n* averages 2**n texels, so a gutter narrower than 2**n lets a
    neighbouring chart bleed in at that level.
    """
    import numpy as np

    filled = occupancy >= 0
    if not filled.any() or island_of_tri.size == 0:
        return {"min_gutter_texels": None, "safe_mip_levels": None}
    owner = np.full(occupancy.shape, -1, dtype=np.int64)
    owner[filled] = island_of_tri[occupancy[filled]]
    # One-texel dilation in four directions; a neighbour from another island
    # at distance d means the gutter is d texels wide.
    # Shift by slicing rather than rolling: wrapping the atlas edge would call
    # two islands at opposite borders neighbours and understate every gutter.
    gap = None
    for step in range(1, 9):
        views = [
            (owner[step:, :], owner[:-step, :]),
            (owner[:, step:], owner[:, :-step]),
        ]
        for near_side, far_side in views:
            clash = (near_side >= 0) & (far_side >= 0) & (near_side != far_side)
            if clash.any():
                gap = step
                break
        if gap is not None:
            break
    if gap is None:
        gap = 9
    texels = gap * float(size) / resolution
    return {"min_gutter_texels": round(texels, 2),
            "safe_mip_levels": int(max(0, np.floor(np.log2(max(texels, 1e-9)))))}
