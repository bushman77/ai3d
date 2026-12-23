"""Small synthetic character fixtures for the character QA tests.

The handoff's models are private regression data and stay out of Git, so the
automated tests build their own humanoids here: parametric, a few kilobytes
each, and deliberately varied in pose, orientation, scale and defect. An
opt-in environment variable points the same tests at the private bundle when
it is available.

Nothing in here imports bpy; the GLBs are assembled byte by byte.
"""

from __future__ import annotations

import json
import struct

import numpy as np

EXTERNAL_ENV = "AI3D_QA_FIXTURES"

# Mixamo-style chain the Studio station controls and the repair both expect.
JOINTS = [
    ("mixamorig:Hips", None),
    ("mixamorig:Spine", 0),
    ("mixamorig:Spine1", 1),
    ("mixamorig:Neck", 2),
    ("mixamorig:Head", 3),
    ("mixamorig:LeftShoulder", 2),
    ("mixamorig:LeftArm", 5),
    ("mixamorig:LeftForeArm", 6),
    ("mixamorig:LeftHand", 7),
    ("mixamorig:RightShoulder", 2),
    ("mixamorig:RightArm", 9),
    ("mixamorig:RightForeArm", 10),
    ("mixamorig:RightHand", 11),
    ("mixamorig:LeftUpLeg", 0),
    ("mixamorig:LeftLeg", 13),
    ("mixamorig:LeftFoot", 14),
    ("mixamorig:RightUpLeg", 0),
    ("mixamorig:RightLeg", 16),
    ("mixamorig:RightFoot", 17),
]


def _tube(centres, radii, segments=10, close_start=False, close_end=False):
    """A tube through a polyline, built the way a UV-mapped model is built.

    The seam column is duplicated in position, so the part carries genuine UV
    seam duplicates and unwraps into one rectangular chart with no wrap-around
    triangle. That also exercises the welding path the analysis depends on.

    Returns (positions, triangles, grid) where ``grid`` is (rings, columns)
    describing the first rings*columns vertices.
    """
    centres = np.asarray(centres, dtype=np.float64)
    radii = np.asarray(radii, dtype=np.float64)
    columns = segments + 1                      # last column repeats the first
    angles = np.linspace(0, 2 * np.pi, columns)
    rings = []
    for centre, radius in zip(centres, radii):
        rings.append(np.stack([
            centre[0] + radius * np.cos(angles),
            np.full(columns, centre[1]),
            centre[2] + radius * np.sin(angles),
        ], axis=1))
    positions = np.concatenate(rings, axis=0)
    tris = []
    for r in range(len(rings) - 1):
        base, nxt = r * columns, (r + 1) * columns
        for s in range(segments):
            tris.append([base + s, nxt + s, nxt + s + 1])
            tris.append([base + s, nxt + s + 1, base + s + 1])
    grid = (len(rings), columns)
    if close_start:
        hub = len(positions)
        positions = np.vstack([positions, centres[0]])
        for s in range(segments):
            tris.append([hub, s + 1, s])
    if close_end:
        hub = len(positions)
        positions = np.vstack([positions, centres[-1]])
        base = (len(rings) - 1) * columns
        for s in range(segments):
            tris.append([hub, base + s, base + s + 1])
    return positions, np.asarray(tris, dtype=np.int64), grid


def resample(path, radii, count):
    """Resample a polyline and its radii to ``count`` evenly spaced samples.

    Real limbs carry many rings; a four-ring arm cannot resolve a wrist, so the
    fixtures subdivide their limbs to a realistic density.
    """
    path = np.asarray(path, dtype=np.float64)
    radii = np.asarray(radii, dtype=np.float64)
    steps = np.concatenate([[0.0], np.cumsum(
        np.linalg.norm(np.diff(path, axis=0), axis=1))])
    if steps[-1] <= 0:
        return path, radii
    wanted = np.linspace(0.0, steps[-1], count)
    out = np.stack([np.interp(wanted, steps, path[:, i]) for i in range(3)], axis=1)
    return out, np.interp(wanted, steps, radii)


def _merge(parts):
    """Concatenate parts, returning vertex ranges and grids per part."""
    positions, triangles, meta = [], [], []
    offset = 0
    for name, (p, t, grid) in parts:
        positions.append(p)
        triangles.append(t + offset)
        meta.append({"name": name, "start": offset, "stop": offset + len(p),
                     "rings": grid[0], "columns": grid[1]})
        offset += len(p)
    return np.concatenate(positions), np.concatenate(triangles), meta


def humanoid(stature=1.8, pose="a", segments=10, arm_gap=0.0085):
    """A standing figure whose arms hang beside, but clear of, the torso.

    ``pose`` is ``a`` for arms down beside the hips, ``t`` for arms straight
    out, or ``wide`` for a broad stance with hands against the thighs.

    Returns (positions, triangles, parts).
    """
    # Fractions of stature from standard adult anthropometry, so the
    # plausibility measures are testing something real rather than agreeing
    # with a shape invented to satisfy them.
    H = float(stature)
    hip_y = 0.530 * H          # greater trochanter
    armpit_y = 0.725 * H
    shoulder_y = 0.818 * H     # acromion
    neck_y = 0.855 * H
    elbow_y = 0.630 * H
    wrist_y = 0.485 * H
    finger_y = 0.390 * H
    knee_y = 0.285 * H
    torso_r = 0.105 * H

    parts = [("torso", _tube(
        [[0, hip_y - 0.06 * H, 0], [0, hip_y, 0], [0, armpit_y, 0],
         [0, shoulder_y, 0], [0, neck_y, 0]],
        [0.95 * torso_r, torso_r, torso_r, 0.97 * torso_r, 0.45 * torso_r],
        segments))]
    # A nose bump so the facing direction is measurable from the mesh.
    parts.append(("head", _tube(
        [[0, neck_y, 0], [0, 0.90 * H, 0.012 * H], [0, 0.96 * H, 0.005 * H],
         [0, 1.0 * H, 0]],
        [0.40 * torso_r, 0.62 * torso_r, 0.60 * torso_r, 0.22 * torso_r],
        segments)))

    shoulder_x = torso_r + arm_gap * H + 0.040 * H
    for sign, side in ((1.0, "left"), (-1.0, "right")):
        if pose == "t":
            # Arms straight out: a real span is close to the subject's stature.
            path = [[sign * 0.130 * H, shoulder_y, 0],
                    [sign * 0.145 * H, shoulder_y, 0],
                    [sign * 0.270 * H, shoulder_y, 0],
                    [sign * 0.400 * H, shoulder_y, 0],
                    [sign * 0.455 * H, shoulder_y, 0]]
            radii = [0.060 * H, 0.052 * H, 0.040 * H, 0.032 * H, 0.036 * H]
        elif pose == "wide":
            # Hands pressed against the thighs: the hardest case for any
            # nearest-bone weighting, and the defect the handoff describes.
            path = [[sign * 0.130 * H, shoulder_y, 0],
                    [sign * shoulder_x, armpit_y, 0],
                    [sign * (shoulder_x + 0.004 * H), elbow_y, 0.004 * H],
                    [sign * (shoulder_x - 0.012 * H), wrist_y, 0.012 * H],
                    [sign * (shoulder_x - 0.016 * H), finger_y, 0.018 * H]]
            radii = [0.060 * H, 0.052 * H, 0.040 * H, 0.030 * H, 0.036 * H]
        else:
            path = [[sign * 0.130 * H, shoulder_y, 0],
                    [sign * shoulder_x, armpit_y, 0],
                    [sign * (shoulder_x + 0.014 * H), elbow_y, 0.002 * H],
                    [sign * (shoulder_x + 0.022 * H), wrist_y, 0.010 * H],
                    [sign * (shoulder_x + 0.020 * H), finger_y, 0.015 * H]]
            radii = [0.060 * H, 0.052 * H, 0.040 * H, 0.030 * H, 0.036 * H]
        parts.append((f"{side}_arm", _tube(*resample(path, radii, 14), segments)))
        parts.append((f"{side}_leg", _tube(*resample(
            [[sign * 0.055 * H, hip_y, 0], [sign * 0.058 * H, knee_y, 0],
             [sign * 0.058 * H, 0.055 * H, 0], [sign * 0.058 * H, 0.0, 0.012 * H]],
            [0.066 * H, 0.052 * H, 0.030 * H, 0.030 * H], 12), segments)))

    positions, triangles, meta = _merge(parts)
    index = {m["name"]: m for m in meta}

    # Attach the limbs by making their first ring coincide in position with a
    # torso ring. Welding then joins them into one surface, while the two rings
    # keep separate UVs -- which is exactly the seam-duplicate case a real
    # model has, and avoids bridge triangles that would span two UV charts.
    def ring(name, ring_index):
        m = index[name]
        base = m["start"] + ring_index * m["columns"]
        return base + np.arange(m["columns"])

    positions[ring("head", 0)] = positions[ring("torso", 4)]
    for side in ("left", "right"):
        positions[ring(f"{side}_arm", 0)] = positions[ring("torso", 3)]
        positions[ring(f"{side}_leg", 0)] = positions[ring("torso", 1)]

    return positions, triangles, meta


def planar_uvs(positions, triangles, parts, fold=False):
    """One rectangular chart per part, packed into tiles with real gutters.

    Each tube unwraps along its own (ring, column) grid, which is exactly what
    a clean unwrap produces. With ``fold`` one chart is reflected back over
    itself, which is what too permissive an unwrap angle does.
    """
    uv = np.full((len(positions), 2), 0.5, dtype=np.float64)
    tiles_x, tiles_y = 3, 2
    margin = 0.02
    for i, part in enumerate(parts):
        col, row = i % tiles_x, i // tiles_x
        u0 = (col + margin) / tiles_x
        u1 = (col + 1 - margin) / tiles_x
        v0 = (row + margin) / tiles_y
        v1 = (row + 1 - margin) / tiles_y
        rings, columns = part["rings"], part["columns"]
        grid = part["start"] + np.arange(rings * columns)
        cu = np.tile(np.linspace(u0, u1, columns), rings)
        cv = np.repeat(np.linspace(v0, v1, rings), columns)
        uv[grid, 0] = cu
        uv[grid, 1] = cv
        # Cap hubs sit just inside the chart so their fans keep real area.
        for hub in range(part["start"] + rings * columns, part["stop"]):
            uv[hub] = [0.5 * (u0 + u1), v0 if hub % 2 else v1]
        if fold and part["name"] == "torso":
            high = uv[grid, 1] > 0.5 * (v0 + v1)
            uv[grid[high], 1] = (v0 + v1) - uv[grid[high], 1]
    return uv


def skin_for(positions, stature, parts, joints=JOINTS, bad_hands=False,
             defect=False, pose="a"):
    """Weights built from the part each vertex belongs to.

    With ``bad_hands`` the weights come from nearest-bone distance instead,
    which is what hands a riding beside the thighs to the upper leg -- the
    defect the handoff describes.
    """
    p = np.asarray(positions, dtype=np.float64)
    rest = joint_rest(stature, defect=defect, pose=pose)
    names = [n for n, _ in joints]
    points = np.asarray([rest[n] for n in names])
    d = np.linalg.norm(p[:, None, :] - points[None, :, :], axis=2)

    if not bad_hands:
        # Restrict each part to the joints that may legitimately drive it.
        allowed = {
            "torso": ("Hips", "Spine", "Spine1", "Neck"),
            "head": ("Neck", "Head", "Spine1"),
            "left_arm": ("LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand"),
            "right_arm": ("RightShoulder", "RightArm", "RightForeArm", "RightHand"),
            "left_leg": ("Hips", "LeftUpLeg", "LeftLeg", "LeftFoot"),
            "right_leg": ("Hips", "RightUpLeg", "RightLeg", "RightFoot"),
        }
        for part in parts:
            keys = allowed.get(part["name"], ())
            block = slice(part["start"], part["stop"])
            for j, name in enumerate(names):
                bare = name.split(":")[-1]
                if not any(bare == k or bare.endswith(k) for k in keys):
                    d[block, j] += 100.0 * stature

    order = np.argsort(d, axis=1)[:, :4]
    picked = np.take_along_axis(d, order, axis=1)
    weight = 1.0 / np.maximum(picked, 1e-6) ** 2
    weight /= weight.sum(axis=1, keepdims=True)
    return order.astype(np.uint16), weight.astype(np.float32)


def joint_rest(stature, defect=False, pose="a"):
    """World rest positions for the synthetic skeleton.

    The arm chain follows the pose, because a skeleton that assumes hanging
    arms would be genuinely wrong for a T-pose and the placement check would
    be right to say so.

    With ``defect`` the arm chain is placed the way a nearest-bone rigger
    places it when the hands hang beside the hips: every joint rides too high,
    which is the V2 failure the handoff documents.
    """
    H = float(stature)
    out = {
        "mixamorig:Hips": [0, 0.530 * H, 0],
        "mixamorig:Spine": [0, 0.590 * H, 0],
        "mixamorig:Spine1": [0, 0.670 * H, 0],
        "mixamorig:Neck": [0, 0.845 * H, 0],
        "mixamorig:Head": [0, 0.890 * H, 0],
    }
    reach = 0.105 + 0.0085 + 0.040          # torso radius + gap + half arm
    for sign, side in ((1.0, "Left"), (-1.0, "Right")):
        out[f"mixamorig:{side}Shoulder"] = [sign * 0.035 * H, 0.800 * H, 0]
        if defect:
            out[f"mixamorig:{side}Arm"] = [sign * 0.120 * H, 0.800 * H, 0]
            out[f"mixamorig:{side}ForeArm"] = [sign * 0.150 * H, 0.700 * H, 0]
            out[f"mixamorig:{side}Hand"] = [sign * 0.160 * H, 0.640 * H, 0]
        elif pose == "t":
            out[f"mixamorig:{side}Arm"] = [sign * 0.145 * H, 0.818 * H, 0]
            out[f"mixamorig:{side}ForeArm"] = [sign * 0.270 * H, 0.818 * H, 0]
            out[f"mixamorig:{side}Hand"] = [sign * 0.400 * H, 0.818 * H, 0]
        elif pose == "wide":
            out[f"mixamorig:{side}Arm"] = [sign * 0.150 * H, 0.818 * H, 0]
            out[f"mixamorig:{side}ForeArm"] = [sign * (reach + 0.004) * H,
                                               0.630 * H, 0.004 * H]
            out[f"mixamorig:{side}Hand"] = [sign * (reach - 0.012) * H,
                                            0.485 * H, 0.012 * H]
        else:
            out[f"mixamorig:{side}Arm"] = [sign * 0.150 * H, 0.818 * H, 0]
            out[f"mixamorig:{side}ForeArm"] = [sign * (reach + 0.014) * H,
                                               0.630 * H, 0.002 * H]
            out[f"mixamorig:{side}Hand"] = [sign * (reach + 0.022) * H,
                                            0.485 * H, 0.010 * H]
        out[f"mixamorig:{side}UpLeg"] = [sign * 0.055 * H, 0.530 * H, 0]
        out[f"mixamorig:{side}Leg"] = [sign * 0.058 * H, 0.285 * H, 0]
        out[f"mixamorig:{side}Foot"] = [sign * 0.058 * H, 0.030 * H, 0]
    return out


def _pad(data, filler=b"\0", alignment=4):
    """glTF pads the JSON chunk with spaces and the BIN chunk with zeros."""
    return data + filler * (-len(data) % alignment)


class GlbBuilder:
    """Assemble a minimal self-contained GLB."""

    def __init__(self):
        self.doc = {"asset": {"version": "2.0", "generator": "ai3d-qa-fixture"},
                    "buffers": [{"byteLength": 0}], "bufferViews": [],
                    "accessors": [], "meshes": [], "nodes": [], "scenes": [],
                    "scene": 0}
        self.binary = bytearray()

    def add_view(self, data, target=None):
        self.binary += b"\0" * (-len(self.binary) % 4)
        offset = len(self.binary)
        self.binary += data
        view = {"buffer": 0, "byteOffset": offset, "byteLength": len(data)}
        if target:
            view["target"] = target
        self.doc["bufferViews"].append(view)
        return len(self.doc["bufferViews"]) - 1

    def add_accessor(self, array, kind, component, *, minmax=False, target=None):
        dtype = {5126: "<f4", 5123: "<u2", 5125: "<u4", 5121: "u1"}[component]
        payload = np.ascontiguousarray(array, dtype=np.dtype(dtype))
        view = self.add_view(payload.tobytes(), target)
        per = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[kind]
        accessor = {"bufferView": view, "componentType": component,
                    "count": int(payload.size // per), "type": kind}
        if minmax:
            flat = payload.reshape(-1, per).astype(np.float64)
            accessor["min"] = [float(v) for v in flat.min(axis=0)]
            accessor["max"] = [float(v) for v in flat.max(axis=0)]
        self.doc["accessors"].append(accessor)
        return len(self.doc["accessors"]) - 1

    def build(self):
        self.doc["buffers"][0]["byteLength"] = len(self.binary)
        raw = _pad(json.dumps(self.doc, separators=(",", ":")).encode("utf-8"), b" ")
        payload = _pad(bytes(self.binary), b"\0")
        total = 12 + 8 + len(raw) + 8 + len(payload)
        out = struct.pack("<4sII", b"glTF", 2, total)
        out += struct.pack("<II", len(raw), 0x4E4F534A) + raw
        out += struct.pack("<II", len(payload), 0x004E4942) + payload
        return out


def character_glb(stature=1.8, pose="a", *, rigged=True, fold_uvs=False,
                  bad_hands=False, up="y", yaw=0.0, with_idle=True,
                  segments=10):
    """A complete synthetic character GLB, with optional defects."""
    positions, triangles, parts = humanoid(stature, pose, segments)
    uv = planar_uvs(positions, triangles, parts, fold=fold_uvs)
    rest = joint_rest(stature, defect=bad_hands, pose=pose)

    transform = np.eye(3)
    if yaw:
        a = np.radians(yaw)
        transform = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0],
                              [-np.sin(a), 0, np.cos(a)]]) @ transform
    if up == "z":
        transform = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]]) @ transform
    placed = positions @ transform.T
    rest = {k: list(np.asarray(v, dtype=np.float64) @ transform.T)
            for k, v in rest.items()}

    b = GlbBuilder()
    pos_acc = b.add_accessor(placed, "VEC3", 5126, minmax=True, target=34962)
    uv_acc = b.add_accessor(uv, "VEC2", 5126, target=34962)
    idx_acc = b.add_accessor(triangles.reshape(-1), "SCALAR", 5125, target=34963)
    attributes = {"POSITION": pos_acc, "TEXCOORD_0": uv_acc}

    if rigged:
        order, weight = skin_for(positions, stature, parts, pose=pose,
                                 bad_hands=bad_hands, defect=bad_hands)
        attributes["JOINTS_0"] = b.add_accessor(order, "VEC4", 5123, target=34962)
        attributes["WEIGHTS_0"] = b.add_accessor(weight, "VEC4", 5126, target=34962)

    b.doc["meshes"].append({"name": "AI3D_LOW",
                            "primitives": [{"attributes": attributes,
                                            "indices": idx_acc, "mode": 4}]})

    nodes = b.doc["nodes"]
    if rigged:
        joint_nodes = {}
        for i, (name, parent) in enumerate(JOINTS):
            nodes.append({"name": name})
            joint_nodes[name] = i
        for i, (name, parent) in enumerate(JOINTS):
            point = np.asarray(rest[name], dtype=np.float64)
            if parent is None:
                nodes[i]["translation"] = [float(v) for v in point]
            else:
                parent_point = np.asarray(rest[JOINTS[parent][0]], dtype=np.float64)
                nodes[i]["translation"] = [float(v) for v in (point - parent_point)]
                nodes[parent].setdefault("children", []).append(i)
        binds = []
        for name, _ in JOINTS:
            matrix = np.eye(4)
            matrix[:3, 3] = -np.asarray(rest[name], dtype=np.float64)
            binds.append(matrix.T.reshape(-1))
        bind_acc = b.add_accessor(np.asarray(binds), "MAT4", 5126)
        b.doc["skins"] = [{"joints": list(range(len(JOINTS))),
                           "inverseBindMatrices": bind_acc, "name": "AI3D_SKIN"}]
        mesh_node = len(nodes)
        nodes.append({"name": "AI3D_BODY", "mesh": 0, "skin": 0})
        roots = [0, mesh_node]
        if with_idle:
            spine = joint_nodes["mixamorig:Spine1"]
            times = np.asarray([0.0, 1.0, 2.0], dtype=np.float32)
            swing = np.asarray([[0, 0, 0, 1],
                                [0.03, 0, 0, 0.99955],
                                [0, 0, 0, 1]], dtype=np.float32)
            t_acc = b.add_accessor(times, "SCALAR", 5126, minmax=True)
            r_acc = b.add_accessor(swing, "VEC4", 5126)
            b.doc["animations"] = [{
                "name": "idle",
                "samplers": [{"input": t_acc, "output": r_acc,
                              "interpolation": "LINEAR"}],
                "channels": [{"sampler": 0,
                              "target": {"node": spine, "path": "rotation"}}],
            }]
    else:
        mesh_node = len(nodes)
        nodes.append({"name": "AI3D_BODY", "mesh": 0})
        roots = [mesh_node]

    b.doc["scenes"].append({"nodes": roots})
    return b.build()


def unsupported_glb():
    """Two separate unskinned meshes: an ordinary GLB, not a character."""
    b = GlbBuilder()
    for i, offset in enumerate((0.0, 2.0)):
        p, t, _ = _tube([[offset, 0, 0], [offset, 1, 0]], [0.2, 0.2], 6)
        pos = b.add_accessor(p, "VEC3", 5126, minmax=True, target=34962)
        idx = b.add_accessor(t.reshape(-1), "SCALAR", 5125, target=34963)
        b.doc["meshes"].append({"name": f"part{i}",
                                "primitives": [{"attributes": {"POSITION": pos},
                                                "indices": idx, "mode": 4}]})
        b.doc["nodes"].append({"mesh": i})
    b.doc["scenes"].append({"nodes": [0, 1]})
    return b.build()
