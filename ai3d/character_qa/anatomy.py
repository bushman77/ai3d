"""Anatomical region detection for humanoid character meshes.

The reference repair cut the body at a literal height of 1.28 and called a
connected component an arm when its mean ``|x|`` exceeded 0.26. Both numbers
belong to one 1.988-unit-tall fixture facing one direction. Nothing here
hard-codes a height, a side or a facing: the frame is derived from the mesh,
the armpit is *found* by sweeping connectivity cuts, and every threshold is a
fraction of the subject's own stature or torso width.

The single :class:`Anatomy` result is reused by the UV, projection, weighting
and diagnostic code so they cannot disagree about where the hands are.
"""

from __future__ import annotations

import math

# Fractions of stature. Anthropometric, not fixture-derived: these bracket the
# plausible band for a landmark across adult and stylised humanoid proportions.
HIP_BAND = (0.44, 0.58)
SHOULDER_BAND = (0.74, 0.90)
MIN_COMPONENT_FRACTION = 0.0008   # of total welded vertices
LATERAL_MARGIN = 0.12             # of stature, beyond trunk half-width


class AnatomyError(RuntimeError):
    """The mesh is not a single humanoid body this analysis can describe."""


class Frame:
    """Orientation and scale normalisation, with a mapping back to source space.

    Analysis always happens in a right-handed frame where +Y is up, +Z is the
    direction the character faces and +X is the character's own left, with the
    origin between the feet. The source may be glTF Y-up or a Blender Z-up
    export, may face either way, and may be yawed off axis.

    ``rotation`` holds the analysis basis as rows in source space, so the
    mapping is exact and invertible and a repair can always be written back.
    """

    def __init__(self, rotation, origin, stature, up_axis, forward_sign, yaw_degrees):
        self.rotation = rotation
        self.origin = origin
        self.stature = stature
        self.up_axis = up_axis
        self.forward_sign = forward_sign
        self.yaw_degrees = yaw_degrees

    def to_analysis(self, points):
        import numpy as np

        pts = np.asarray(points, dtype=np.float64)
        return pts @ self.rotation.T - self.origin

    def to_source(self, points):
        import numpy as np

        pts = np.asarray(points, dtype=np.float64)
        return (pts + self.origin) @ self.rotation

    def direction_to_source(self, vectors):
        """Rotate a direction without translating it."""
        import numpy as np

        return np.asarray(vectors, dtype=np.float64) @ self.rotation

    def as_dict(self):
        return {"up_axis": self.up_axis, "forward_sign": self.forward_sign,
                "yaw_degrees": self.yaw_degrees, "stature": self.stature,
                "origin": [float(v) for v in self.origin],
                "rotation": [[float(c) for c in row] for row in self.rotation]}


def _principal_up(points):
    """Pick the up axis as the one with the largest extent; humanoids are tall."""
    import numpy as np

    extent = points.max(axis=0) - points.min(axis=0)
    return int(np.argmax(extent)), extent


def build_frame(positions, up_hint=None):
    """Derive an analysis frame from raw vertex positions."""
    import numpy as np

    pts = np.asarray(positions, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] != 3 or len(pts) < 16:
        raise AnatomyError("Need at least 16 three-dimensional vertices")
    if not np.isfinite(pts).all():
        raise AnatomyError("Vertex positions contain NaN or infinity")

    up, extent = _principal_up(pts)
    # A figure in a T-pose is genuinely about as wide as it is tall, so the
    # largest extent can be a near tie. glTF is defined Y-up, so break a tie in
    # favour of Y rather than letting rounding pick the shoulder axis.
    if abs(float(extent[1]) - float(extent[up])) <= 0.10 * float(extent[up]):
        up = 1
    if up_hint in (0, 1, 2):
        up = up_hint
    stature = float(extent[up])
    if stature <= 0:
        raise AnatomyError("Mesh has no vertical extent")
    widest = max(float(extent[(up + 1) % 3]), float(extent[(up + 2) % 3]))
    if stature < 0.80 * widest:
        # Reject only what is clearly wider than it is tall. A T-pose reaches
        # roughly its own stature across, so a stricter ratio would refuse a
        # perfectly ordinary character.
        raise AnatomyError(
            f"Mesh is {widest:.3f} across and only {stature:.3f} tall; "
            f"not a standing humanoid")

    up_vec = np.zeros(3)
    up_vec[up] = 1.0
    others = [i for i in range(3) if i != up]

    # The shoulder line is the dominant horizontal direction of the upper body,
    # found by PCA rather than assumed to be axis aligned, so a character yawed
    # off axis still analyses correctly.
    rel = pts[:, up] - pts[:, up].min()
    upper = pts[(rel > 0.50 * stature) & (rel < 0.95 * stature)]
    plane = pts[:, others] if len(upper) < 24 else upper[:, others]
    centred = plane - plane.mean(axis=0)
    cov = centred.T @ centred / max(len(centred) - 1, 1)
    values, vectors = np.linalg.eigh(cov)
    principal = vectors[:, int(np.argmax(values))]
    width_vec = np.zeros(3)
    width_vec[others[0]] = principal[0]
    width_vec[others[1]] = principal[1]
    width_vec /= max(np.linalg.norm(width_vec), 1e-12)
    yaw = math.degrees(math.atan2(abs(principal[1]), abs(principal[0])))
    yaw = min(yaw, 90.0 - yaw)

    depth_vec = np.cross(up_vec, width_vec)
    depth_vec /= max(np.linalg.norm(depth_vec), 1e-12)

    # Facing: the head sits forward of the chest on a standing figure, so the
    # depth skew between the head band and the torso band gives the sign.
    head = rel > 0.82 * stature
    torso = (rel > 0.55 * stature) & (rel < 0.78 * stature)
    forward_sign = 1.0
    if head.sum() >= 8 and torso.sum() >= 8:
        skew = float((pts[head] @ depth_vec).mean()
                     - (pts[torso] @ depth_vec).mean())
        if abs(skew) > 1e-9:
            forward_sign = 1.0 if skew > 0 else -1.0
    depth_vec = depth_vec * forward_sign
    # +X is the character's own left when +Y is up and +Z is forward.
    left_vec = np.cross(up_vec, depth_vec)
    left_vec /= max(np.linalg.norm(left_vec), 1e-12)

    rotation = np.vstack([left_vec, up_vec, depth_vec])
    if np.linalg.det(rotation) < 0:                      # keep it right handed
        rotation[0] = -rotation[0]
    mapped = pts @ rotation.T
    origin = np.array([
        0.5 * (mapped[:, 0].min() + mapped[:, 0].max()),
        mapped[:, 1].min(),
        0.5 * (mapped[:, 2].min() + mapped[:, 2].max()),
    ])
    return Frame(rotation, origin, stature, up, forward_sign, round(yaw, 2))


class Welded:
    """Positions welded across UV seams, with a map back to every render vertex.

    A repair must be able to move an analysis result back onto *all* duplicated
    render vertices and loops, or seams tear.
    """

    def __init__(self, positions, triangles):
        import numpy as np

        pts = np.asarray(positions, dtype=np.float64)
        # Quantising before unique() welds vertices split only for UV or normal
        # seams, without merging genuinely distinct surfaces.
        scale = max(np.ptp(pts, axis=0).max(), 1e-9)
        keys = np.round(pts / (scale * 1e-6)).astype(np.int64)
        _, first, inverse = np.unique(keys, axis=0, return_index=True,
                                      return_inverse=True)
        self.index = inverse.reshape(-1)
        self.count = int(self.index.max()) + 1 if len(self.index) else 0
        self.positions = pts[first]
        self.first = first
        self.triangles = self.index[np.asarray(triangles, dtype=np.int64)]
        self.render_count = len(pts)

    def spread(self, values):
        """Map one value per welded vertex onto every render vertex."""
        import numpy as np

        return np.asarray(values)[self.index]

    def gather_any(self, values):
        """Collapse render-vertex values onto welded vertices (first wins)."""
        import numpy as np

        return np.asarray(values)[self.first]


def _adjacency(triangles, count):
    """Undirected vertex adjacency as CSR-style (offsets, neighbours) arrays."""
    import numpy as np

    tri = np.asarray(triangles, dtype=np.int64)
    a = np.concatenate([tri[:, 0], tri[:, 1], tri[:, 2]])
    b = np.concatenate([tri[:, 1], tri[:, 2], tri[:, 0]])
    src = np.concatenate([a, b])
    dst = np.concatenate([b, a])
    order = np.argsort(src, kind="stable")
    src, dst = src[order], dst[order]
    offsets = np.zeros(count + 1, dtype=np.int64)
    np.add.at(offsets, src + 1, 1)
    np.cumsum(offsets, out=offsets)
    return offsets, dst


def components(triangles, count, subset=None):
    """Label connected components by vectorised label propagation.

    SciPy is not an AI3D runtime dependency, so this replaces
    ``scipy.sparse.csgraph.connected_components``. Minimum-label propagation
    with pointer jumping converges in O(log n) vectorised rounds, which keeps a
    sweep of several dozen connectivity cuts cheap.
    """
    import numpy as np

    tri = np.asarray(triangles, dtype=np.int64)
    if subset is not None:
        tri = tri[subset]
    if count == 0:
        return np.zeros(0, dtype=np.int64)
    if len(tri) == 0:
        return np.arange(count, dtype=np.int64)
    src = np.concatenate([tri[:, 0], tri[:, 1], tri[:, 2],
                          tri[:, 1], tri[:, 2], tri[:, 0]])
    dst = np.concatenate([tri[:, 1], tri[:, 2], tri[:, 0],
                          tri[:, 0], tri[:, 1], tri[:, 2]])
    labels = np.arange(count, dtype=np.int64)
    for _ in range(64):
        cand = labels.copy()
        np.minimum.at(cand, src, labels[dst])
        for _ in range(64):                      # jump to the component root
            nxt = cand[cand]
            if np.array_equal(nxt, cand):
                break
            cand = nxt
        if np.array_equal(cand, labels):
            break
        labels = cand
    _, labels = np.unique(labels, return_inverse=True)
    return labels.reshape(-1)


def _trunk_half_width(pts, y, stature, band=0.03):
    """Half width of the central mass at height ``y``."""
    import numpy as np

    slab = pts[np.abs(pts[:, 1] - y) < band * stature]
    if len(slab) < 6:
        return None
    # Use a central quantile so a stray hand does not inflate the torso.
    return float(np.quantile(np.abs(slab[:, 0]), 0.92))


def find_arm_separation(welded, frame):
    """Locate the armpit by sweeping connectivity cuts.

    Below the armpit the arms are separate surfaces; above it they merge with
    the torso. The highest cut that still yields two lateral components sits
    immediately below the armpit. Returns a dict describing the result, with
    ``status`` one of ``connectivity``, ``lateral`` or ``ambiguous``.
    """
    import numpy as np

    pts = welded.positions
    tri = welded.triangles
    stature = frame.stature
    floor = pts[:, 1].min()
    min_size = max(12, int(MIN_COMPONENT_FRACTION * welded.count))

    low = floor + HIP_BAND[0] * stature
    high = floor + SHOULDER_BAND[1] * stature
    best = None
    trace = []
    steps = 34
    for i in range(steps + 1):
        cut = low + (high - low) * i / steps
        below = (pts[tri, 1] < cut).all(axis=1)
        if below.sum() < 8:
            continue
        labels = components(tri, welded.count, subset=below)
        used = np.unique(tri[below])
        mask = np.zeros(welded.count, dtype=bool)
        mask[used] = True
        sizes = np.bincount(labels[mask], minlength=int(labels.max()) + 1)
        # The trunk is the component holding the lowest geometry.
        lowest = used[np.argmin(pts[used, 1])]
        trunk = labels[lowest]
        trunk_mask = mask & (labels == trunk)
        # Measure the torso from the trunk alone. Including the arms in this
        # slab inflates the half width until no limb looks lateral at all.
        half = _trunk_half_width(pts[trunk_mask], cut - 0.06 * stature, stature)
        if half is None:
            half = float(np.quantile(np.abs(pts[trunk_mask, 0]), 0.92)) \
                if trunk_mask.any() else 0.12 * stature
        candidates = []
        for label in np.unique(labels[mask]):
            if label == trunk or sizes[label] < min_size:
                continue
            sel = mask & (labels == label)
            block = pts[sel]
            offset = float(np.abs(block[:, 0]).mean())
            side = "left" if block[:, 0].mean() > 0 else "right"
            sign = 1.0 if side == "left" else -1.0
            # A limb hangs entirely to one side; a floating accessory or a
            # stray shell straddles the centre line.
            onesided = float((block[:, 0] * sign > 0).mean())
            if offset > 0.45 * half and onesided >= 0.88:
                candidates.append({"label": int(label), "vertices": int(sel.sum()),
                                   "side": side, "offset": offset,
                                   "one_sided": onesided,
                                   "min": [float(v) for v in block.min(axis=0)],
                                   "max": [float(v) for v in block.max(axis=0)]})
        # Keep the largest candidate per side; fingers can split off as extras.
        limbs = [max((c for c in candidates if c["side"] == s),
                     key=lambda c: c["vertices"], default=None)
                 for s in ("left", "right")]
        limbs = [c for c in limbs if c]
        trace.append({"cut": float(cut - floor) / stature,
                      "limbs": len(limbs), "candidates": len(candidates)})
        sides = {limb["side"] for limb in limbs}
        if len(limbs) == 2 and sides == {"left", "right"}:
            best = {"cut": float(cut), "limbs": limbs, "trunk": int(trunk),
                    "labels": labels, "mask": mask, "half_width": half,
                    "extra": [c for c in candidates if c not in limbs]}

    if best is not None:
        arm = np.zeros(welded.count, dtype=bool)
        # Include detached finger or cuff shells alongside the main limb so a
        # split hand is still treated as part of the arm.
        for limb in best["limbs"] + best["extra"]:
            arm |= best["mask"] & (best["labels"] == limb["label"])
        return {"status": "connectivity", "armpit": best["cut"],
                "armpit_fraction": float((best["cut"] - floor) / stature),
                "arm": arm, "limbs": best["limbs"], "trace": trace,
                "half_width": best["half_width"]}

    # No cut separated exactly two lateral limbs. Either the arms are raised
    # clear of the body (T-pose, where no cut below the armpit crosses them) or
    # the hands are fused to the thighs. Distinguish the two by lateral extent.
    # Measure the trunk between the hips and the armpit. At shoulder height a
    # T-pose puts the arms in the same slab, which would inflate the "trunk"
    # until nothing looks lateral. This band is arm-free whenever the
    # connectivity cut has already failed, which is when this path runs.
    mid_torso = floor + 0.60 * stature
    half = _trunk_half_width(pts, mid_torso, stature) or 0.14 * stature
    wide = np.abs(pts[:, 0]) > half + LATERAL_MARGIN * stature
    if wide.sum() >= 2 * min_size and {
            "left" if v > 0 else "right" for v in pts[wide, 0]} == {"left", "right"}:
        return {"status": "lateral", "armpit": None,
                "armpit_fraction": None, "arm": wide, "limbs": [],
                "trace": trace, "half_width": half,
                "detail": "Arms held clear of the torso; separated by lateral "
                          "extent rather than connectivity."}
    return {"status": "ambiguous", "armpit": None, "armpit_fraction": None,
            "arm": np.zeros(welded.count, dtype=bool), "limbs": [],
            "trace": trace, "half_width": half,
            "detail": "No cut below the shoulders separated a left and a right "
                      "limb, and no symmetric lateral mass was found. The arms "
                      "may be merged with the torso or the hands fused to the "
                      "thighs."}


def _geodesic(offsets, neighbours, seeds, count, positions):
    """Edge-length-weighted distance from seeds, Dijkstra over mesh edges."""
    import heapq

    import numpy as np

    dist = np.full(count, np.inf)
    heap = []
    for s in seeds:
        dist[s] = 0.0
        heap.append((0.0, int(s)))
    heapq.heapify(heap)
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue
        for k in range(offsets[u], offsets[u + 1]):
            v = int(neighbours[k])
            step = d + float(np.linalg.norm(positions[u] - positions[v]))
            if step < dist[v]:
                dist[v] = step
                heapq.heappush(heap, (step, v))
    return dist


def arm_axis(welded, frame, limb, offsets, neighbours, core_half):
    """Trace one arm's medial axis outward from the fingertip.

    Joints sit on the medial axis of their own local cross-section, which is
    measurable on any mesh. The hand swells past the wrist, so the wrist is the
    first radius minimum; the torso dwarfs the arm, so the shoulder junction is
    where the cross-section stops growing like a tube. No height, side or
    atlas constant is involved.
    """
    import numpy as np

    pts = welded.positions
    stature = frame.stature
    idx = np.where(limb)[0]
    if len(idx) < 16:
        return None
    span = pts[idx].max(axis=0) - pts[idx].min(axis=0)
    # The fingertip is the limb vertex geodesically furthest from where the
    # limb attaches to the body. That holds for a hanging arm, a T-pose and a
    # raised arm alike, with no assumption about which way the limb points.
    ring = [int(v) for v in idx
            if any(not limb[int(neighbours[k])]
                   for k in range(offsets[v], offsets[v + 1]))]
    if not ring:
        # A fully detached limb shell: fall back to the end furthest from the
        # rest of the body along the limb's own longest dimension.
        major = int(np.argmax(span))
        body = pts[~limb].mean(axis=0) if (~limb).any() else pts.mean(axis=0)
        tip = idx[np.argmax(np.abs(pts[idx, major] - body[major]))]
    else:
        from_body = _geodesic(offsets, neighbours, ring, welded.count, pts)
        reachable = idx[np.isfinite(from_body[idx])]
        if len(reachable) < 8:
            return None
        tip = reachable[np.argmax(from_body[reachable])]

    dist = _geodesic(offsets, neighbours, [tip], welded.count, pts)
    limit = 2.4 * float(span.max())
    # Band width adapts to how finely the limb is tessellated. A fixed step
    # leaves most bands empty on a coarse mesh, and the wrist cannot be
    # resolved from bands that hold three vertices each.
    bands_wanted = int(min(max(len(idx) // 6, 8), 64))
    step = max(limit / bands_wanted, 1e-9)
    bands = []
    for k in range(int(limit / step) + 1):
        sel = np.isfinite(dist) & (dist >= k * step) & (dist < (k + 1) * step)
        if sel.sum() < 3:
            bands.append(None)
            continue
        block = pts[sel]
        centroid = block.mean(axis=0)
        bands.append({"d": k * step, "n": int(sel.sum()),
                      "centroid": centroid,
                      "radius": float(np.linalg.norm(block - centroid, axis=1).mean())})
    bands = [b for b in bands if b]
    if len(bands) < 6:
        return None

    # ----------------------------------------------------- torso junction
    # The arm is a tube whose cross-section grows slowly; the torso it joins is
    # far larger. Compare each band's *growth rate* against the tube's own
    # median growth rate so far. A rate several times the limb's own means the
    # cross-section has stopped behaving like a limb. This is independent of
    # scale and of how finely the mesh is tessellated, unlike a jump in vertex
    # count, which a uniformly tessellated torso does not produce.
    radii_all = np.array([b["radius"] for b in bands], dtype=np.float64)
    growth = np.diff(radii_all, prepend=radii_all[0])
    junction = len(bands) - 1
    for i in range(4, len(bands)):
        history = np.abs(growth[1:i])
        if history.size < 3:
            continue
        # On a limb of nearly constant radius the median growth is almost zero,
        # and without a floor any ripple would clear "four times the median" and
        # place the junction at the wrist. A real junction is a jump worth a
        # noticeable fraction of the limb's own thickness.
        typical = max(float(np.median(history)),
                      0.02 * float(np.median(radii_all[:i])))
        if typical <= 0:
            typical = 1e-12
        if (growth[i] > 4.0 * typical
                and radii_all[i] > 1.25 * float(np.median(radii_all[max(0, i - 5):i]))):
            junction = i - 1
            break
    junction = max(junction, 3)
    tube = bands[:junction + 1]

    # ------------------------------------------------------------- wrist
    # The cross-section widens quickly across the palm, flattens at the wrist,
    # then grows again up the forearm. A plain local minimum is unreliable
    # because fused fingers make the profile monotonic, so take the flattest
    # point of the *growth rate* instead. Smoothing keeps one noisy band from
    # deciding the joint.
    radii = np.array([b["radius"] for b in tube], dtype=np.float64)
    growth = np.diff(radii, prepend=radii[0])
    kernel = np.ones(3) / 3.0
    smooth_growth = np.convolve(growth, kernel, mode="same")
    lo, hi = 2, max(3, int(0.55 * len(radii)))
    window = smooth_growth[lo:hi + 1]
    wrist_i = int(lo + np.argmin(window)) if window.size else min(2, len(radii) - 1)
    wrist_i = max(1, min(wrist_i, len(radii) - 2))

    # ---------------------------------------------------------- shoulder
    # The deltoid still stands at least one arm radius clear of the torso
    # core. Its top is the acromion; the joint centre is the medial point of
    # that cross-section, which is by construction inside the shoulder volume.
    r_junction = tube[-1]["radius"]
    sign = 1.0 if pts[limb, 0].mean() > 0 else -1.0
    floor = pts[:, 1].min()
    cap_low = tube[-1]["centroid"][1]
    acromion_y, surface_half = cap_low, core_half + r_junction
    probe = np.arange(cap_low, floor + 0.93 * stature, 0.01 * stature)
    for level in probe:
        slab = pts[(np.abs(pts[:, 1] - level) < 0.012 * stature)
                   & (pts[:, 0] * sign > 0)]
        if len(slab) < 4:
            break
        half = float(np.quantile(np.abs(slab[:, 0]), 0.95))
        if half < core_half + r_junction:
            break
        acromion_y, surface_half = float(level), half
    shoulder = np.array([sign * 0.5 * (core_half + surface_half), acromion_y,
                         float(tube[-1]["centroid"][2])])

    # ------------------------------------------------------------- elbow
    # Arc length along the medial axis, continued to the shoulder joint.
    nodes = [b["centroid"] for b in tube] + [shoulder]
    arc = [0.0]
    for a, b in zip(nodes, nodes[1:]):
        arc.append(arc[-1] + float(np.linalg.norm(np.asarray(b) - np.asarray(a))))
    wrist_arc = arc[wrist_i]
    total = arc[-1] - wrist_arc
    # The elbow lies about 45% of the way from the wrist to the shoulder;
    # equivalently the upper arm is slightly longer than the forearm.
    target = wrist_arc + 0.45 * total

    def at(value):
        for i in range(1, len(arc)):
            if arc[i] >= value:
                t = ((value - arc[i - 1]) / (arc[i] - arc[i - 1])
                     if arc[i] > arc[i - 1] else 0.0)
                return np.asarray(nodes[i - 1]) * (1 - t) + np.asarray(nodes[i]) * t
        return np.asarray(nodes[-1])

    return {
        "tip": pts[tip].copy(),
        "hand_end": np.asarray(tube[0]["centroid"]),
        "wrist": np.asarray(tube[wrist_i]["centroid"]),
        "elbow": at(target),
        "shoulder": shoulder,
        "wrist_distance": float(tube[wrist_i]["d"]),
        "junction_distance": float(tube[-1]["d"]),
        "junction_radius": r_junction,
        "acromion_y": float(acromion_y),
        "reach": float(arc[-1]),
        "distance": dist,
        "bands": [{"d": b["d"], "n": b["n"], "radius": b["radius"],
                   "centroid": [float(v) for v in b["centroid"]]} for b in tube],
    }


def _arc_to_distance(axis, joint):
    """Geodesic distance of the band whose centroid is nearest a joint point."""
    import numpy as np

    target = np.asarray(axis[joint], dtype=np.float64)
    best, best_d = axis["bands"][-1]["d"], float("inf")
    for band in axis["bands"]:
        gap = float(np.linalg.norm(np.asarray(band["centroid"]) - target))
        if gap < best_d:
            best, best_d = band["d"], gap
    return best


class Anatomy:
    """Regions and landmarks in both analysis and source space.

    ``chains`` holds the raw per-limb medial axis including the geodesic
    distance field, which a repair needs and a JSON report cannot carry.
    """

    def __init__(self, frame, welded, regions, landmarks, diagnostics, chains=None):
        self.frame = frame
        self.welded = welded
        self.regions = regions
        self.landmarks = landmarks
        self.diagnostics = diagnostics
        self.chains = chains or {}

    @property
    def stature(self):
        return self.frame.stature

    def render_region(self, name):
        """A boolean mask over every render vertex for one region."""
        return self.welded.spread(self.regions[name])

    def landmark_source(self, name):
        import numpy as np

        point = self.landmarks.get(name)
        if point is None:
            return None
        return self.frame.to_source(np.asarray([point]))[0]

    def as_dict(self):
        return {
            "frame": self.frame.as_dict(),
            "landmarks": {k: [float(c) for c in v]
                          for k, v in self.landmarks.items() if v is not None},
            "regions": {k: int(v.sum()) for k, v in self.regions.items()},
            "welded_vertices": self.welded.count,
            "render_vertices": self.welded.render_count,
            "diagnostics": self.diagnostics,
        }


def analyse(positions, triangles, *, up_hint=None):
    """Full anatomical analysis of one humanoid mesh."""
    import numpy as np

    frame = build_frame(positions, up_hint=up_hint)
    local = frame.to_analysis(positions)
    welded = Welded(local, triangles)
    pts = welded.positions
    stature = frame.stature
    floor = pts[:, 1].min()
    diagnostics = {"frame": frame.as_dict()}

    whole = components(welded.triangles, welded.count)
    shells = int(whole.max()) + 1 if welded.count else 0
    diagnostics["shells"] = shells
    sizes = np.bincount(whole, minlength=shells)
    diagnostics["shell_sizes"] = [int(v) for v in np.sort(sizes)[::-1][:8]]

    separation = find_arm_separation(welded, frame)
    diagnostics["arm_separation"] = {
        k: v for k, v in separation.items()
        if k not in ("arm", "labels", "mask", "trace")}
    diagnostics["arm_separation"]["trace"] = separation["trace"]
    arm = separation["arm"]

    offsets, neighbours = _adjacency(welded.triangles, welded.count)

    # ------------------------------------------------------------ landmarks
    landmarks = {}
    y = pts[:, 1]
    rel = (y - floor) / stature

    def centroid(mask):
        return [float(v) for v in pts[mask].mean(axis=0)] if mask.any() else None

    head = rel > 0.86
    if head.sum() >= 6:
        landmarks["head"] = centroid(head)
    neck_band = (rel > 0.80) & (rel < 0.87)
    if neck_band.sum() >= 6:
        landmarks["neck"] = centroid(neck_band)

    hip_y = None
    widths = []
    for i in range(24):
        level = floor + (HIP_BAND[0] + (HIP_BAND[1] - HIP_BAND[0]) * i / 23) * stature
        half = _trunk_half_width(pts[~arm], level, stature)
        if half:
            widths.append((half, level))
    if widths:
        hip_y = max(widths)[1]
        landmarks["hips"] = [0.0, float(hip_y), float(np.median(pts[~arm][
            np.abs(pts[~arm][:, 1] - hip_y) < 0.03 * stature][:, 2]))] \
            if (np.abs(pts[~arm][:, 1] - hip_y) < 0.03 * stature).any() else \
            [0.0, float(hip_y), 0.0]

    # Legs: below the hips, split left/right by the sign of x.
    for sign, side in ((1.0, "left"), (-1.0, "right")):
        leg = (~arm) & (rel < HIP_BAND[0]) & (pts[:, 0] * sign > 0)
        if leg.sum() < 12:
            continue
        for name, lo, hi in (("knee", 0.22, 0.30), ("ankle", 0.03, 0.09),
                             ("foot", 0.0, 0.035)):
            band = leg & (rel >= lo) & (rel <= hi)
            if band.sum() >= 6:
                landmarks[f"{side}_{name}"] = centroid(band)

    # Arm chain: trace the medial axis of each limb from the fingertip in.
    core_half = _trunk_half_width(
        pts[~arm], (separation["armpit"] or floor + SHOULDER_BAND[0] * stature)
        - 0.04 * stature, stature) or 0.12 * stature
    arm_chain = {}
    for sign, side in ((1.0, "left"), (-1.0, "right")):
        limb = arm & (pts[:, 0] * sign > 0)
        if limb.sum() < 16:
            continue
        axis = arm_axis(welded, frame, limb, offsets, neighbours, core_half)
        if not axis:
            continue
        axis["limb"] = limb
        arm_chain[side] = axis
        arm_chain[side]["vertices"] = int(limb.sum())
        for name in ("shoulder", "elbow", "wrist"):
            landmarks[f"{side}_{name}"] = [float(v) for v in axis[name]]
        landmarks[f"{side}_hand"] = [float(v) for v in axis["hand_end"]]
        landmarks[f"{side}_fingertip"] = [float(v) for v in axis["tip"]]
    diagnostics["arm_chain"] = {
        side: {k: (v if not hasattr(v, "tolist") else [float(c) for c in v])
               for k, v in info.items()
               if k not in ("bands", "distance", "limb")}
        for side, info in arm_chain.items()}
    diagnostics["core_half_width"] = float(core_half)

    # ------------------------------------------------------------- regions
    regions = {"arm": arm}
    regions["torso"] = (~arm) & (rel >= HIP_BAND[0]) & (rel <= 0.86)
    regions["head"] = (~arm) & (rel > 0.86)
    regions["legs"] = (~arm) & (rel < HIP_BAND[0])
    for sign, side in ((1.0, "left"), (-1.0, "right")):
        regions[f"{side}_arm"] = arm & (pts[:, 0] * sign > 0)
    # Hand and forearm follow the measured wrist and elbow, not a height.
    hand = np.zeros(welded.count, dtype=bool)
    forearm = np.zeros(welded.count, dtype=bool)
    for side, info in arm_chain.items():
        limb, dist = info["limb"], info["distance"]
        wrist_d = info["wrist_distance"]
        elbow_d = _arc_to_distance(info, "elbow")
        hand |= limb & np.isfinite(dist) & (dist <= wrist_d)
        forearm |= (limb & np.isfinite(dist) & (dist > wrist_d) & (dist <= elbow_d))
        regions[f"{side}_hand"] = limb & np.isfinite(dist) & (dist <= wrist_d)
    regions["hand"] = hand
    regions["forearm"] = forearm
    regions["upper_arm"] = arm & ~hand & ~forearm

    # The belt, trousers and central chest: the part of the body that must
    # never follow the arms. Deliberately excludes the shoulder cap above the
    # armpit, which the clavicle and shoulder joints are supposed to drive.
    armpit = separation["armpit"]
    hips_y = landmarks.get("hips", [0.0, floor + HIP_BAND[0] * stature, 0.0])[1]
    top = armpit if armpit is not None else floor + SHOULDER_BAND[0] * stature
    regions["central_torso"] = (
        (~arm) & (pts[:, 1] <= top) & (pts[:, 1] >= hips_y - 0.10 * stature)
        & (np.abs(pts[:, 0]) < 0.90 * core_half))

    # Face: the forward-facing part of the head. +Z is forward by construction.
    face = np.zeros(welded.count, dtype=bool)
    if regions["head"].any():
        hz = pts[regions["head"], 2]
        if len(hz) >= 6:
            cut = float(np.quantile(hz, 0.55))
            face = regions["head"] & (pts[:, 2] > cut)
    regions["face"] = face
    regions["nape"] = regions["head"] & ~face

    return Anatomy(frame, welded, regions, landmarks, diagnostics, arm_chain)


def plausibility(anatomy):
    """Check limb lengths and joint order against the subject's own stature."""
    import numpy as np

    stature = anatomy.stature
    issues = []
    measures = {}
    lm = anatomy.landmarks
    for side in ("left", "right"):
        chain = [f"{side}_shoulder", f"{side}_elbow", f"{side}_wrist", f"{side}_hand"]
        pts = [lm.get(name) for name in chain]
        if any(p is None for p in pts):
            issues.append(f"{side} arm chain incomplete: missing "
                          + ", ".join(n for n, p in zip(chain, pts) if p is None))
            continue
        upper = float(np.linalg.norm(np.array(pts[1]) - np.array(pts[0])))
        lower = float(np.linalg.norm(np.array(pts[2]) - np.array(pts[1])))
        measures[f"{side}_upper_arm_fraction"] = upper / stature
        measures[f"{side}_forearm_fraction"] = lower / stature
        # An adult upper arm and forearm are each roughly 0.14-0.20 of stature.
        for name, value in ((f"{side} upper arm", upper / stature),
                            (f"{side} forearm", lower / stature)):
            if not 0.08 <= value <= 0.28:
                issues.append(f"{name} is {value:.3f} of stature, outside 0.08-0.28")
        if lower > 0 and not 0.50 <= upper / lower <= 1.8:
            issues.append(f"{side} upper-arm to forearm ratio {upper / lower:.2f} "
                          "is outside 0.50-1.80")
    floor = anatomy.welded.positions[:, 1].min()
    for side in ("left", "right"):
        point = lm.get(f"{side}_wrist")
        shoulder = lm.get(f"{side}_shoulder")
        if point is None:
            continue
        fraction = (point[1] - floor) / stature
        measures[f"{side}_wrist_height_fraction"] = fraction
        # A wrist belongs level with the hip or lower on a figure whose arms
        # hang. An arm held out or up legitimately puts the wrist at shoulder
        # height, so only judge the height when the limb actually hangs.
        if shoulder is None:
            continue
        drop = shoulder[1] - point[1]
        reach = float(np.linalg.norm(np.asarray(shoulder) - np.asarray(point)))
        hanging = reach > 1e-9 and drop / reach > 0.70
        if hanging and fraction > 0.68:
            issues.append(f"{side} wrist sits at {fraction:.3f} of stature on a "
                          "hanging arm, above the plausible band")
    if lm.get("left_shoulder") and lm.get("right_shoulder"):
        asymmetry = abs(abs(lm["left_shoulder"][0]) - abs(lm["right_shoulder"][0]))
        measures["shoulder_asymmetry_fraction"] = asymmetry / stature
        if asymmetry / stature > 0.06:
            issues.append(f"shoulders differ laterally by {asymmetry / stature:.3f} "
                          "of stature")
    return measures, issues
