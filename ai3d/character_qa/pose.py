"""Evaluate skinned vertex positions for a glTF clip, on the CPU.

This mirrors what a renderer does: sample the animation channels, compose node
world matrices, build joint matrices from the inverse bind matrices and apply
linear blend skinning. It exists so deformation can be measured with no GPU,
no Node and no renderer, and so a quality gate can run inside the pipeline.

Per the glTF specification the skinned mesh node's own transform is ignored.
"""

from __future__ import annotations

REST = "__rest__"


def _quat_to_matrix(q):
    import numpy as np

    q = np.asarray(q, dtype=np.float64)
    norm = np.linalg.norm(q, axis=-1, keepdims=True)
    q = q / np.where(norm > 0, norm, 1.0)
    x, y, z, w = q[..., 0], q[..., 1], q[..., 2], q[..., 3]
    out = np.empty(q.shape[:-1] + (3, 3))
    out[..., 0, 0] = 1 - 2 * (y * y + z * z)
    out[..., 0, 1] = 2 * (x * y - z * w)
    out[..., 0, 2] = 2 * (x * z + y * w)
    out[..., 1, 0] = 2 * (x * y + z * w)
    out[..., 1, 1] = 1 - 2 * (x * x + z * z)
    out[..., 1, 2] = 2 * (y * z - x * w)
    out[..., 2, 0] = 2 * (x * z - y * w)
    out[..., 2, 1] = 2 * (y * z + x * w)
    out[..., 2, 2] = 1 - 2 * (x * x + y * y)
    return out


def _slerp(a, b, t):
    import numpy as np

    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    dot = float(a @ b)
    if dot < 0:
        b, dot = -b, -dot
    if dot > 0.9995:
        out = a + t * (b - a)
        return out / max(np.linalg.norm(out), 1e-12)
    theta = np.arccos(max(min(dot, 1.0), -1.0))
    sin = np.sin(theta)
    return (np.sin((1 - t) * theta) / sin) * a + (np.sin(t * theta) / sin) * b


class Rig:
    """Node hierarchy plus sampled animation, ready to pose a skinned mesh."""

    def __init__(self, subject):
        import numpy as np

        self.subject = subject
        self.glb = subject.glb
        self.nodes = self.glb.items("nodes")
        self.count = len(self.nodes)
        self.parent = [-1] * self.count
        for i, node in enumerate(self.nodes):
            for child in node.get("children", []) or []:
                if isinstance(child, int) and 0 <= child < self.count:
                    self.parent[child] = i
        # Topological order so a parent is always composed before its children.
        self.order = []
        pending = [i for i in range(self.count) if self.parent[i] == -1]
        seen = set()
        while pending:
            index = pending.pop()
            if index in seen:
                continue
            seen.add(index)
            self.order.append(index)
            for child in self.nodes[index].get("children", []) or []:
                if isinstance(child, int) and 0 <= child < self.count:
                    pending.append(child)
        for i in range(self.count):
            if i not in seen:
                self.order.append(i)

        self.rest = []
        for node in self.nodes:
            t = np.asarray(node.get("translation", [0.0, 0.0, 0.0]), float)
            r = np.asarray(node.get("rotation", [0.0, 0.0, 0.0, 1.0]), float)
            s = np.asarray(node.get("scale", [1.0, 1.0, 1.0]), float)
            self.rest.append({"translation": t, "rotation": r, "scale": s,
                              "matrix": np.asarray(node["matrix"], float).reshape(4, 4).T
                              if "matrix" in node else None})
        self.joints = subject.skin_joints()
        self.inverse_bind = subject.inverse_binds()
        if self.inverse_bind is None:
            self.inverse_bind = np.repeat(np.eye(4)[None], len(self.joints), axis=0)

    # ------------------------------------------------------------ sampling

    def clip(self, name):
        for anim in self.glb.items("animations"):
            if str(anim.get("name", "")) == name:
                return anim
        return None

    def duration(self, anim):
        best = 0.0
        for sampler in anim.get("samplers", []) or []:
            times = self.glb.floats(sampler["input"])
            if times.size:
                best = max(best, float(times.max()))
        return best

    def sample(self, anim, time):
        """Return per-node TRS overrides for one clip at one time."""
        import numpy as np

        out = {}
        if anim is None:
            return out
        samplers = anim.get("samplers", []) or []
        for channel in anim.get("channels", []) or []:
            target = channel.get("target", {})
            node = target.get("node")
            path = target.get("path")
            index = channel.get("sampler")
            if not isinstance(node, int) or not 0 <= node < self.count:
                continue
            if not isinstance(index, int) or not 0 <= index < len(samplers):
                continue
            if path not in ("translation", "rotation", "scale"):
                continue
            sampler = samplers[index]
            times = self.glb.floats(sampler["input"]).reshape(-1)
            values = self.glb.floats(sampler["output"])
            if times.size == 0 or values.shape[0] == 0:
                continue
            mode = sampler.get("interpolation", "LINEAR")
            if mode == "CUBICSPLINE":
                values = values.reshape(times.size, 3, -1)[:, 1, :]
            else:
                values = values.reshape(times.size, -1)
            if time <= times[0]:
                picked = values[0]
            elif time >= times[-1]:
                picked = values[-1]
            else:
                i = int(np.searchsorted(times, time, side="right")) - 1
                i = max(0, min(i, times.size - 2))
                span = times[i + 1] - times[i]
                t = 0.0 if span <= 0 else float((time - times[i]) / span)
                if mode == "STEP":
                    picked = values[i]
                elif path == "rotation":
                    picked = _slerp(values[i], values[i + 1], t)
                else:
                    picked = values[i] * (1 - t) + values[i + 1] * t
            out.setdefault(node, {})[path] = np.asarray(picked, dtype=np.float64)
        return out

    # ---------------------------------------------------------- evaluation

    def world(self, overrides=None):
        import numpy as np

        overrides = overrides or {}
        world = [None] * self.count
        for index in self.order:
            rest = self.rest[index]
            over = overrides.get(index, {})
            if rest["matrix"] is not None and not over:
                local = rest["matrix"]
            else:
                t = over.get("translation", rest["translation"])
                r = over.get("rotation", rest["rotation"])
                s = over.get("scale", rest["scale"])
                local = np.eye(4)
                local[:3, :3] = _quat_to_matrix(r) @ np.diag(s)
                local[:3, 3] = t
            parent = self.parent[index]
            world[index] = local if parent < 0 else world[parent] @ local
        return world

    def joint_matrices(self, overrides=None):
        import numpy as np

        world = self.world(overrides)
        out = np.empty((len(self.joints), 4, 4))
        for k, node in enumerate(self.joints):
            matrix = world[node] if 0 <= node < self.count else np.eye(4)
            out[k] = matrix @ self.inverse_bind[k]
        return out

    def skin(self, positions, joints, weights, overrides=None):
        """Linear blend skinning. Returns posed positions."""
        import numpy as np

        matrices = self.joint_matrices(overrides)
        n = len(positions)
        homogeneous = np.concatenate([positions, np.ones((n, 1))], axis=1)
        out = np.zeros((n, 3))
        total = np.zeros(n)
        limit = len(matrices)
        for slot in range(joints.shape[1]):
            w = weights[:, slot]
            active = w > 0
            if not active.any():
                continue
            idx = np.clip(joints[:, slot], 0, max(limit - 1, 0))
            transformed = np.einsum("nij,nj->ni", matrices[idx], homogeneous)
            out += transformed[:, :3] * w[:, None]
            total += w
        safe = total > 1e-9
        out[safe] /= total[safe, None]
        out[~safe] = positions[~safe]
        return out

    def pose(self, positions, joints, weights, clip_name, time):
        if clip_name == REST:
            return self.skin(positions, joints, weights, None)
        anim = self.clip(clip_name)
        return self.skin(positions, joints, weights, self.sample(anim, time))

    def sample_times(self, anim, count=21):
        """Endpoints plus evenly spaced interior samples, as a renderer would."""
        if anim is None:
            return [0.0]
        total = self.duration(anim)
        if total <= 0:
            return [0.0]
        return [total * i / (count - 1) for i in range(count)]


def torso_flare(anatomy, rest, posed):
    """Lateral spread of the waist band relative to its own rest width.

    The handoff's harness measured one fixture's waist in millimetres. A ratio
    against the subject's own rest half-width carries the same signal to any
    character, at any scale, in any orientation.
    """
    import numpy as np

    frame = anatomy.frame
    local_rest = frame.to_analysis(rest)
    local_posed = frame.to_analysis(posed)
    floor = local_rest[:, 1].min()
    stature = frame.stature
    hips = anatomy.landmarks.get("hips")
    armpit = anatomy.diagnostics.get("arm_separation", {}).get("armpit")
    low = (hips[1] if hips else floor + 0.46 * stature)
    high = armpit if armpit else floor + 0.64 * stature
    if high <= low:
        low, high = floor + 0.46 * stature, floor + 0.64 * stature
    band_low = low + 0.50 * (high - low)
    band_high = low + 0.78 * (high - low)

    torso = anatomy.render_region("torso")
    band = torso & (local_rest[:, 1] >= band_low) & (local_rest[:, 1] <= band_high)
    if band.sum() < 8:
        return None
    rest_half = float(np.abs(local_rest[band, 0]).max())
    posed_half = float(np.abs(local_posed[band, 0]).max())
    if rest_half <= 1e-9:
        return None
    return {"rest_half_width": rest_half, "posed_half_width": posed_half,
            "ratio": posed_half / rest_half, "vertices": int(band.sum()),
            "band": [float(band_low - floor) / stature,
                     float(band_high - floor) / stature]}


def hand_thigh_leak(anatomy, rest, posed):
    """How far hand vertices travel when only lower-body joints move.

    A hand weighted to the upper leg swings with the leg. Measured as hand
    displacement relative to the subject's own stature.
    """
    import numpy as np

    hand = anatomy.render_region("hand")
    if hand.sum() < 4:
        return None
    shift = np.linalg.norm(posed[hand] - rest[hand], axis=1)
    return {"max_fraction": float(shift.max() / anatomy.stature),
            "mean_fraction": float(shift.mean() / anatomy.stature),
            "vertices": int(hand.sum())}
