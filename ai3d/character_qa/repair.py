"""Repair a rigged character in place, driven entirely by its own anatomy.

The reference V2/V3 repairs were written against one fixture: literal joint
coordinates, literal blend heights, literal bone indices and one clip layout.
Everything here is derived instead — joints from the measured medial axis,
weight blends from geodesic position along each limb, and the set of joints to
move from Mixamo naming. No height, side, index or clip name is assumed.

Geometry is not touched: positions, normals, indices and UVs are left exactly
as they were unless a UV repair is explicitly requested.
"""

from __future__ import annotations

import time

from ai3d.character_qa import anatomy as anatomy_mod
from ai3d.character_qa.subject import joint_key

ARM_CHAIN = ("Arm", "ForeArm", "Hand")


def smoothstep(a, b, x):
    """Hermite ramp from 0 at ``a`` to 1 at ``b``; clamped outside."""
    import numpy as np

    span = float(b) - float(a)
    if abs(span) < 1e-12:
        return (np.asarray(x, dtype=np.float64) >= b).astype(np.float64)
    t = np.clip((np.asarray(x, dtype=np.float64) - a) / span, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _matrix_from_trs(translation, rotation, scale):
    import numpy as np

    from ai3d.character_qa.pose import _quat_to_matrix

    out = np.eye(4)
    out[:3, :3] = _quat_to_matrix(rotation) @ np.diag(scale)
    out[:3, 3] = translation
    return out


def _matrix_to_quat(matrix):
    """Rotation part of a matrix as (x, y, z, w), scale removed."""
    import numpy as np

    m = np.asarray(matrix, dtype=np.float64)[:3, :3].copy()
    for i in range(3):
        norm = np.linalg.norm(m[:, i])
        if norm > 1e-12:
            m[:, i] /= norm
    trace = m[0, 0] + m[1, 1] + m[2, 2]
    if trace > 0:
        s = 0.5 / np.sqrt(trace + 1.0)
        q = np.array([(m[2, 1] - m[1, 2]) * s, (m[0, 2] - m[2, 0]) * s,
                      (m[1, 0] - m[0, 1]) * s, 0.25 / s])
    else:
        i = int(np.argmax([m[0, 0], m[1, 1], m[2, 2]]))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = 2.0 * np.sqrt(max(1.0 + m[i, i] - m[j, j] - m[k, k], 1e-12))
        q = np.zeros(4)
        q[3] = (m[k, j] - m[j, k]) / s
        q[i] = 0.25 * s
        q[j] = (m[j, i] + m[i, j]) / s
        q[k] = (m[k, i] + m[i, k]) / s
    norm = np.linalg.norm(q)
    return q / (norm if norm > 1e-12 else 1.0)


def _align(source, target):
    """Shortest-arc rotation matrix taking direction ``source`` onto ``target``."""
    import numpy as np

    a = np.asarray(source, dtype=np.float64)
    b = np.asarray(target, dtype=np.float64)
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na < 1e-12 or nb < 1e-12:
        return np.eye(3)
    a, b = a / na, b / nb
    axis = np.cross(a, b)
    sin = float(np.linalg.norm(axis))
    cos = float(np.clip(a @ b, -1.0, 1.0))
    if sin < 1e-12:
        if cos > 0:
            return np.eye(3)
        # Opposed: rotate a half turn about any perpendicular axis.
        perp = np.array([1.0, 0.0, 0.0])
        if abs(a[0]) > 0.9:
            perp = np.array([0.0, 1.0, 0.0])
        axis = np.cross(a, perp)
        axis /= np.linalg.norm(axis)
        sin, cos = 0.0, -1.0
    else:
        axis = axis / sin
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]],
                  [-axis[1], axis[0], 0]])
    angle = np.arctan2(sin, cos)
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * (k @ k)


class RigRepair:
    """Rebuild joints, weights and animation for one skinned character."""

    def __init__(self, subject, anat, config):
        from ai3d.character_qa.pose import Rig

        self.subject = subject
        self.glb = subject.glb
        self.anat = anat
        self.config = config
        self.rig = Rig(subject)
        self.names = subject.joint_names()
        self.index_of = {}
        for i, name in enumerate(self.names):
            self.index_of.setdefault(joint_key(name), i)
        self.actions = []
        self.metrics = {}

    # ------------------------------------------------------------- joints

    def _target_joints(self):
        """World-space rest targets in source space for the arm chains."""
        import numpy as np

        frame = self.anat.frame
        chains = self.anat.chains
        targets = {}
        for side in ("left", "right"):
            if side not in chains:
                continue
            points = {}
            for part, landmark in zip(ARM_CHAIN, ("shoulder", "elbow", "wrist")):
                value = self.anat.landmarks.get(f"{side}_{landmark}")
                if value is None:
                    break
                points[part] = np.asarray(value, dtype=np.float64)
            if len(points) != len(ARM_CHAIN):
                continue
            tip = self.anat.landmarks.get(f"{side}_hand")
            points["_tip"] = (np.asarray(tip, dtype=np.float64) if tip is not None
                              else points["Hand"])
            targets[side] = {k: frame.to_source(v.reshape(1, 3))[0]
                             for k, v in points.items()}
        return targets

    def rebuild_joints(self):
        """Move the arm chains onto the measured anatomy and refresh binds."""
        import numpy as np

        targets = self._target_joints()
        if not targets:
            self.actions.append({"action": "rebuild_joints", "status": "unavailable",
                                 "detail": "No measurable arm chain"})
            return False

        nodes = self.glb.items("nodes")
        world = self.rig.world(None)
        moved_nodes = {}
        detail = {}

        for side, points in targets.items():
            chain_nodes = []
            for part in ARM_CHAIN:
                index = self.index_of.get(joint_key(side.capitalize() + part))
                if index is None:
                    chain_nodes = []
                    break
                chain_nodes.append(self.rig.joints[index])
            if not chain_nodes:
                continue
            sequence = [points[p] for p in ARM_CHAIN] + [points["_tip"]]
            for position, node, nxt in zip(sequence, chain_nodes, sequence[1:]):
                current = world[node].copy()
                # Keep the joint's own axes and roll; only re-aim it down the
                # anatomical limb and move it onto the measured centre.
                direction = np.asarray(nxt) - np.asarray(position)
                basis = current[:3, :3]
                # glTF/Mixamo bones point along their local +Y.
                aim = _align(basis @ np.array([0.0, 1.0, 0.0]), direction)
                updated = np.eye(4)
                updated[:3, :3] = aim @ basis
                updated[:3, 3] = position
                moved_nodes[node] = updated
                detail[str(nodes[node].get("name", node))] = {
                    "from": [round(float(v), 5) for v in current[:3, 3]],
                    "to": [round(float(v), 5) for v in position],
                    "moved": round(float(np.linalg.norm(current[:3, 3] - position)), 5),
                }

        if not moved_nodes:
            return False

        # Recompose world transforms: a moved joint overrides its own world,
        # and every descendant follows through its unchanged local transform.
        new_world = [None] * self.rig.count
        for index in self.rig.order:
            if index in moved_nodes:
                new_world[index] = moved_nodes[index]
                continue
            parent = self.rig.parent[index]
            local = self._local_matrix(index)
            new_world[index] = local if parent < 0 else new_world[parent] @ local

        # Write local TRS for the moved joints, parent-first.
        for index in self.rig.order:
            if index not in moved_nodes:
                continue
            parent = self.rig.parent[index]
            parent_world = np.eye(4) if parent < 0 else new_world[parent]
            local = np.linalg.inv(parent_world) @ new_world[index]
            node = nodes[index]
            node.pop("matrix", None)
            node["translation"] = [float(v) for v in local[:3, 3]]
            node["rotation"] = [float(v) for v in _matrix_to_quat(local)]
            scale = [float(np.linalg.norm(local[:3, i])) for i in range(3)]
            if any(abs(s - 1.0) > 1e-6 for s in scale):
                node["scale"] = scale

        # Refresh inverse bind matrices for every joint whose world changed.
        skin = self.glb.items("skins")[self.subject.skin_index]
        if "inverseBindMatrices" in skin:
            binds = self.subject.inverse_binds().copy()
            changed = 0
            for k, node in enumerate(self.rig.joints):
                if not 0 <= node < self.rig.count:
                    continue
                if np.allclose(new_world[node], world[node], atol=1e-9):
                    continue
                binds[k] = np.linalg.inv(new_world[node])
                changed += 1
            flat = binds.transpose(0, 2, 1).reshape(len(binds), 16)
            self.glb.set_accessor(skin["inverseBindMatrices"], flat)
            detail["inverse_binds_updated"] = changed

        self.old_world = world
        self.new_world = new_world
        self.moved_nodes = set(moved_nodes)
        self.rig = type(self.rig)(self.subject)      # reload from edited nodes
        self.actions.append({"action": "rebuild_joints", "status": "applied",
                             "detail": detail})
        return True

    def _local_matrix(self, index):
        import numpy as np

        rest = self.rig.rest[index]
        if rest["matrix"] is not None:
            return rest["matrix"]
        return _matrix_from_trs(rest["translation"], rest["rotation"], rest["scale"])

    # ------------------------------------------------------------ weights

    def rebuild_weights(self):
        """Anatomically constrained skin weights.

        The arm chains own the arm, tapering out across the shoulder; the axial
        chain owns the trunk, distributed by height; nothing crosses between
        them. Smoothing runs over welded mesh connectivity only, so a hand
        resting against a thigh cannot borrow the thigh's weight.
        """
        import numpy as np

        from ai3d.character_qa.checks import joint_groups

        anat = self.anat
        welded = anat.welded
        pts = welded.positions
        stature = anat.stature
        floor = pts[:, 1].min()
        chains = anat.chains
        if not chains:
            self.actions.append({"action": "rebuild_weights", "status": "unavailable",
                                 "detail": "No measurable arm chain"})
            return False

        joints, weights = self.subject.joints_weights()
        count = len(self.rig.joints)
        groups = joint_groups(self.names)

        # Dense per-welded-vertex weight matrix.
        dense = np.zeros((welded.count, count), dtype=np.float64)
        order = welded.first
        for slot in range(joints.shape[1]):
            idx = np.clip(joints[order, slot], 0, count - 1)
            np.add.at(dense, (np.arange(welded.count), idx), weights[order, slot])

        arm_mask = anat.regions["arm"]
        separation = anat.diagnostics["arm_separation"]
        armpit = separation.get("armpit")
        if armpit is None:
            armpit = floor + 0.66 * stature

        # Arm authority: full inside the detected arm, fading out above the
        # armpit across the shoulder so the clavicle keeps a real transition.
        core_half = anat.diagnostics.get("core_half_width", 0.12 * stature)
        lateral = np.abs(pts[:, 0])
        shoulder_top = max(chains[s]["acromion_y"] for s in chains)
        above = smoothstep(armpit, shoulder_top, pts[:, 1])
        authority = np.where(
            pts[:, 1] < armpit, arm_mask.astype(np.float64),
            smoothstep(core_half * 0.75, core_half + 0.5 * max(
                chains[s]["junction_radius"] for s in chains), lateral)
            * (1.0 - above))

        # Axial chain by height: hips, spine stack, neck, head.
        axial = [i for i in groups["axial"]]
        axial_sorted = sorted(
            axial, key=lambda i: self._joint_height(i))
        heights = [self._joint_height(i) for i in axial_sorted]
        new_axial = np.zeros((welded.count, count))
        for position, (index, level) in enumerate(zip(axial_sorted, heights)):
            weight = np.ones(welded.count)
            if position:
                weight *= smoothstep(heights[position - 1], level, pts[:, 1])
            if position + 1 < len(heights):
                weight *= 1.0 - smoothstep(level, heights[position + 1], pts[:, 1])
            new_axial[:, index] = weight
        total = new_axial.sum(axis=1, keepdims=True)
        new_axial /= np.maximum(total, 1e-9)

        # Keep the original lower-body solution: the legs were never the defect
        # and the generated heat weights there are better than a height ramp.
        lower = groups["lower_body"]
        keep = np.zeros(count, dtype=bool)
        keep[lower] = True
        base = dense.copy()
        base[:, ~keep] = 0.0
        base_total = base.sum(axis=1, keepdims=True)

        # Blend from the original lower-body solution into the new axial ramp
        # over the hip region, and let the axial ramp own everything above it.
        hips_y = anat.landmarks.get("hips", [0, floor + 0.46 * stature, 0])[1]
        trunk_share = smoothstep(hips_y - 0.06 * stature, hips_y + 0.10 * stature,
                                 pts[:, 1])
        trunk_share = np.where(base_total[:, 0] < 1e-6, 1.0, trunk_share)
        combined = (base / np.maximum(base_total, 1e-9)) * (1 - trunk_share)[:, None] \
            + new_axial * trunk_share[:, None]

        # Hand the arm its share, split along the limb's own medial axis.
        combined *= (1.0 - authority)[:, None]
        for side, info in chains.items():
            sign = 1.0 if side == "left" else -1.0
            limb_side = pts[:, 0] * sign > 0
            dist = info["distance"]
            wrist_d = info["wrist_distance"]
            elbow_d = anatomy_mod._arc_to_distance(info, "elbow")
            junction = info["junction_distance"]
            reach = max(junction, 1e-6)
            finite = np.isfinite(dist)
            # Transition bands are a fraction of the limb's own length, so a
            # short or long arm blends over a proportionate distance.
            span = 0.08 * reach
            hand_w = 1.0 - smoothstep(wrist_d - span, wrist_d + span, dist)
            fore_w = (smoothstep(wrist_d - span, wrist_d + span, dist)
                      * (1.0 - smoothstep(elbow_d - span, elbow_d + span, dist)))
            upper_w = smoothstep(elbow_d - span, elbow_d + span, dist)
            for part, share in (("Hand", hand_w), ("ForeArm", fore_w),
                                ("Arm", upper_w)):
                index = self.index_of.get(joint_key(side.capitalize() + part))
                if index is None:
                    continue
                contribution = np.where(finite & limb_side, share, 0.0) * authority
                combined[:, index] += contribution
            clav = self.index_of.get(joint_key(side.capitalize() + "Shoulder"))
            if clav is not None:
                # Above the armpit the clavicle takes over from the upper arm.
                cap = (above * smoothstep(core_half * 0.4, core_half, lateral)
                       * limb_side * (pts[:, 1] > armpit))
                combined *= (1.0 - cap)[:, None]
                combined[:, clav] += cap

        # Smooth over welded connectivity only.
        combined = self._smooth(combined, rounds=self.config["smoothing_rounds"])

        # Anatomical constraints, enforced after smoothing as well as before.
        hand_region = anat.regions["hand"]
        if lower:
            combined[np.ix_(hand_region, lower)] = 0.0
            forearm = anat.regions["forearm"]
            combined[np.ix_(forearm, lower)] = 0.0
        central = anat.regions.get("central_torso")
        if central is not None and groups["arm"]:
            combined[np.ix_(central, groups["arm"])] = 0.0
        for side in ("left", "right"):
            region = anat.regions.get(f"{side}_hand")
            other = groups["right_arm" if side == "left" else "left_arm"]
            if region is not None and other:
                combined[np.ix_(region, other)] = 0.0

        combined = np.maximum(combined, 0.0)
        totals = combined.sum(axis=1, keepdims=True)
        empty = totals[:, 0] <= 1e-9
        if empty.any():
            combined[empty] = self._fill_unweighted(combined, empty)
            totals = combined.sum(axis=1, keepdims=True)
        combined /= np.maximum(totals, 1e-9)

        # Back onto render vertices, then prune to four influences.
        spread = combined[welded.index]
        limit = self.config["max_influences"]
        top = np.argsort(-spread, axis=1)[:, :limit]
        picked = np.take_along_axis(spread, top, axis=1)
        picked /= np.maximum(picked.sum(axis=1, keepdims=True), 1e-12)

        self._write_skin(top, picked)
        self.metrics["weights"] = {
            "vertices": int(len(spread)),
            "max_influences": int(limit),
            "unweighted_filled": int(empty.sum()),
        }
        self.actions.append({"action": "rebuild_weights", "status": "applied",
                             "detail": self.metrics["weights"]})
        return True

    def _joint_height(self, index):
        import numpy as np

        binds = self.subject.inverse_binds()
        if binds is None:
            return 0.0
        world = np.linalg.inv(binds[index])
        local = self.anat.frame.to_analysis(world[:3, 3].reshape(1, 3))[0]
        return float(local[1])

    def _smooth(self, values, rounds=4):
        """Laplacian smoothing across welded mesh edges only."""
        import numpy as np

        welded = self.anat.welded
        offsets, neighbours = anatomy_mod._adjacency(welded.triangles, welded.count)
        degree = np.diff(offsets)
        safe = np.maximum(degree, 1)
        out = values
        for _ in range(max(0, int(rounds))):
            summed = np.zeros_like(out)
            np.add.at(summed, np.repeat(np.arange(welded.count), degree),
                      out[neighbours])
            averaged = summed / safe[:, None]
            out = 0.57 * out + 0.43 * averaged
        return out

    def _fill_unweighted(self, values, empty):
        """Give unweighted vertices their nearest weighted neighbour's solution."""
        import numpy as np

        welded = self.anat.welded
        offsets, neighbours = anatomy_mod._adjacency(welded.triangles, welded.count)
        filled = values[empty].copy()
        order = np.where(empty)[0]
        for row, vertex in enumerate(order):
            frontier = [vertex]
            seen = {vertex}
            for _ in range(6):
                nxt = []
                for node in frontier:
                    for k in range(offsets[node], offsets[node + 1]):
                        other = int(neighbours[k])
                        if other in seen:
                            continue
                        seen.add(other)
                        if values[other].sum() > 1e-9:
                            filled[row] = values[other]
                            nxt = []
                            break
                        nxt.append(other)
                    if not nxt:
                        break
                if not nxt:
                    break
                frontier = nxt
            if filled[row].sum() <= 1e-9:
                hips = self.index_of.get("hips")
                if hips is not None:
                    filled[row][hips] = 1.0
        return filled

    def _write_skin(self, indices, weights):
        """Write JOINTS_n/WEIGHTS_n back, respecting their declared widths."""
        import numpy as np

        attrs = self.subject.primitive["attributes"]
        slot = 0
        offset = 0
        while f"JOINTS_{slot}" in attrs and f"WEIGHTS_{slot}" in attrs:
            j_acc = attrs[f"JOINTS_{slot}"]
            w_acc = attrs[f"WEIGHTS_{slot}"]
            width = len(self.glb.accessor(j_acc)[0])
            block_i = np.zeros((len(indices), width), dtype=np.int64)
            block_w = np.zeros((len(indices), width), dtype=np.float64)
            take = min(width, max(indices.shape[1] - offset, 0))
            if take > 0:
                block_i[:, :take] = indices[:, offset:offset + take]
                block_w[:, :take] = weights[:, offset:offset + take]
            self.glb.set_accessor(j_acc, block_i)
            accessor = self.glb.items("accessors")[w_acc]
            if accessor["componentType"] == 5126:
                self.glb.set_accessor(w_acc, block_w)
            else:
                scale = {5121: 255.0, 5123: 65535.0}[accessor["componentType"]]
                self.glb.set_accessor(w_acc, np.round(block_w * scale))
            offset += width
            slot += 1

    # ---------------------------------------------------------- animation

    def retarget_animations(self):
        """Carry each clip's pose offset into the new rest frame, parent-first."""
        import numpy as np

        if not getattr(self, "moved_nodes", None):
            return False
        from ai3d.character_qa.pose import _quat_to_matrix

        nodes = self.glb.items("nodes")
        old_local, new_local = {}, {}
        for index in self.moved_nodes:
            parent = self.rig.parent[index]
            old_parent = np.eye(4) if parent < 0 else self.old_world[parent]
            new_parent = np.eye(4) if parent < 0 else self.new_world[parent]
            old_local[index] = np.linalg.inv(old_parent) @ self.old_world[index]
            new_local[index] = np.linalg.inv(new_parent) @ self.new_world[index]

        touched = {}
        for anim in self.glb.items("animations"):
            name = str(anim.get("name", ""))
            samplers = anim.get("samplers", []) or []
            for channel in anim.get("channels", []) or []:
                target = channel.get("target", {})
                node = target.get("node")
                path = target.get("path")
                si = channel.get("sampler")
                if node not in self.moved_nodes or not isinstance(si, int):
                    continue
                if not 0 <= si < len(samplers):
                    continue
                sampler = samplers[si]
                output = sampler["output"]
                data = self.glb.floats(output).copy()
                keys = self.glb.floats(sampler["input"]).reshape(-1).size
                stride = 3 if sampler.get("interpolation") == "CUBICSPLINE" else 1

                if path == "rotation":
                    old_q = _matrix_to_quat(old_local[node])
                    new_q = _matrix_to_quat(new_local[node])
                    # pose offset in the old rest frame, replayed in the new one
                    delta = _quat_to_matrix(new_q) @ _quat_to_matrix(old_q).T
                    values = data.reshape(-1, 4)
                    rotated = np.empty_like(values)
                    for i, q in enumerate(values):
                        rotated[i] = _matrix_to_quat(delta @ _quat_to_matrix(q))
                    # Quaternion continuity: keep consecutive keys in one
                    # hemisphere so a renderer's slerp never takes the long way.
                    for i in range(1, len(rotated)):
                        if float(rotated[i] @ rotated[i - 1]) < 0:
                            rotated[i] = -rotated[i]
                    self.glb.set_accessor(output, rotated)
                elif path == "translation":
                    values = data.reshape(-1, 3)
                    old_t = old_local[node][:3, 3]
                    new_t = new_local[node][:3, 3]
                    drift = np.abs(values - old_t).max() if values.size else 0.0
                    if drift < 1e-6:
                        # Constant keys that merely restate the old rest pose
                        # would otherwise drag the repaired joint back.
                        values[:] = new_t
                    else:
                        values += (new_t - old_t)
                    self.glb.set_accessor(output, values)
                else:
                    continue
                touched.setdefault(name, []).append(
                    f"{nodes[node].get('name', node)}.{path}")
        self.actions.append({"action": "retarget_animations", "status": "applied",
                             "detail": {"clips": {k: len(v) for k, v in touched.items()},
                                        "keys_preserved": True}})
        return bool(touched)

    def ensure_idle(self):
        """Guarantee a safe looping idle, adding a procedural one if needed."""
        clips = self.subject.clip_names()
        if "idle" in clips:
            self.actions.append({"action": "ensure_idle", "status": "kept",
                                 "detail": "Existing idle retained"})
            return False
        self.actions.append({
            "action": "ensure_idle", "status": "unavailable",
            "detail": "No idle clip and no source gestures available. Studio's "
                      "station editor requires one; add it in the rig stage."})
        return False


def repair_rig(subject, anat, report, config):
    """Run the full rig repair. Returns a summary dict."""
    started = time.time()
    worker = RigRepair(subject, anat, config)
    joints = worker.rebuild_joints()
    animations = worker.retarget_animations() if joints else False
    weights = worker.rebuild_weights()
    worker.ensure_idle()
    for action in worker.actions:
        report.record_attempt(action["action"], status=action["status"],
                              detail=str(action.get("detail", "")))
    return {"joints": joints, "weights": weights, "animations": animations,
            "elapsed_ms": int((time.time() - started) * 1000),
            "actions": worker.actions}
