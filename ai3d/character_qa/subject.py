"""Classify a GLB and expose the one skinned humanoid mesh, if it has one.

Studio must keep opening ordinary GLBs for viewing, so an asset this module
cannot describe is reported as such rather than converted or guessed at.
"""

from __future__ import annotations

from ai3d.character_qa.glb import Glb, GlbError

# Studio's station rig and Mixamo retargeting both key off these names.
ARM_PARTS = ("Shoulder", "Arm", "ForeArm", "Hand")
REQUIRED_JOINTS = ("Hips", "Spine", "Head", "LeftArm", "RightArm",
                   "LeftForeArm", "RightForeArm", "LeftHand", "RightHand")

# Three levels, because the UV and projection checks must run at the game-mesh
# stage, which is finished and baked but not yet rigged.
SUPPORTED = "supported"        # single skinned Mixamo-named humanoid
MESH_ONLY = "mesh_only"        # single triangle mesh, no usable skin
UNSUPPORTED = "unsupported"    # nothing this analysis can describe


def joint_key(name):
    """Normalise a joint name so prefixes and separators do not matter.

    ``mixamorig:LeftArm``, ``mixamorigLeftArm`` and ``LeftArm`` all collapse to
    the same key, matching how Three.js sanitises node names.
    """
    text = str(name or "")
    if ":" in text:
        text = text.rsplit(":", 1)[-1]
    lowered = text.lower()
    # Only strip prefixes that cannot be the start of a real joint name.
    # "rig" is deliberately absent: it would eat the "Rig" of "RightArm".
    for prefix in ("mixamorig", "armature"):
        if lowered.startswith(prefix):
            text = text[len(prefix):]
            break
    return text.replace("_", "").replace(".", "").replace(" ", "").lower()


def _node_matrix(node):
    import numpy as np

    if "matrix" in node:
        return np.asarray(node["matrix"], dtype=np.float64).reshape(4, 4).T
    out = np.eye(4)
    if "scale" in node:
        out[:3, :3] = out[:3, :3] @ np.diag(np.asarray(node["scale"], float))
    if "rotation" in node:
        x, y, z, w = (float(v) for v in node["rotation"])
        rot = np.array([
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ])
        out[:3, :3] = rot @ out[:3, :3]
    if "translation" in node:
        out[:3, 3] = np.asarray(node["translation"], float)
    return out


def world_matrices(glb):
    """World matrix per node, composed down the scene graph."""
    import numpy as np

    nodes = glb.items("nodes")
    out = [None] * len(nodes)
    parent_of = {}
    for i, node in enumerate(nodes):
        for child in node.get("children", []) or []:
            if isinstance(child, int) and 0 <= child < len(nodes):
                parent_of[child] = i
    scenes = glb.items("scenes")
    scene = glb.doc.get("scene", 0)
    roots = []
    if isinstance(scene, int) and 0 <= scene < len(scenes):
        roots = [r for r in scenes[scene].get("nodes", []) or []
                 if isinstance(r, int) and 0 <= r < len(nodes)]
    if not roots:
        roots = [i for i in range(len(nodes)) if i not in parent_of]

    seen = set()
    stack = [(r, np.eye(4)) for r in roots]
    while stack:
        index, parent = stack.pop()
        if index in seen:
            continue
        seen.add(index)
        world = parent @ _node_matrix(nodes[index])
        out[index] = world
        for child in nodes[index].get("children", []) or []:
            if isinstance(child, int) and 0 <= child < len(nodes):
                stack.append((child, world))
    for i in range(len(nodes)):
        if out[i] is None:
            out[i] = np.eye(4)
    return out


class Subject:
    """What the QA pipeline needs to know about one asset."""

    def __init__(self, glb, *, support, reasons, mesh=None, skin=None,
                 node=None, primitive=None, prim_index=None):
        self.glb = glb
        self.support = support
        self.reasons = reasons
        self.mesh_index = mesh
        self.skin_index = skin
        self.node_index = node
        self.primitive = primitive
        self.prim_index = prim_index

    @property
    def supported(self):
        return self.support == SUPPORTED

    @property
    def has_geometry(self):
        """True when positions, triangles and UVs can be analysed."""
        return self.support in (SUPPORTED, MESH_ONLY) and self.primitive is not None

    @property
    def rigged(self):
        return self.support == SUPPORTED and self.skin_index is not None

    # ------------------------------------------------------------- geometry

    def positions(self):
        return self.glb.floats(self.primitive["attributes"]["POSITION"])

    def triangles(self):
        return self.glb.triangle_indices(self.primitive)

    def uvs(self, channel=0):
        key = f"TEXCOORD_{channel}"
        attrs = self.primitive.get("attributes", {})
        if key not in attrs:
            return None
        return self.glb.floats(attrs[key])

    def joints_weights(self):
        """Return (joint_indices, weights) stacked across all influence sets."""
        import numpy as np

        attrs = self.primitive.get("attributes", {})
        sets = []
        i = 0
        while f"JOINTS_{i}" in attrs and f"WEIGHTS_{i}" in attrs:
            sets.append((self.glb.accessor(attrs[f"JOINTS_{i}"]).astype(np.int64),
                         self.glb.floats(attrs[f"WEIGHTS_{i}"])))
            i += 1
        if not sets:
            return None, None
        return (np.concatenate([s[0] for s in sets], axis=1),
                np.concatenate([s[1] for s in sets], axis=1))

    def skin_joints(self):
        if self.skin_index is None:
            return []
        return list(self.glb.items("skins")[self.skin_index].get("joints", []) or [])

    def joint_names(self):
        nodes = self.glb.items("nodes")
        return [str(nodes[j].get("name", f"node{j}")) if 0 <= j < len(nodes) else ""
                for j in self.skin_joints()]

    def inverse_binds(self):
        import numpy as np

        skin = self.glb.items("skins")[self.skin_index]
        if "inverseBindMatrices" not in skin:
            return None
        raw = self.glb.floats(skin["inverseBindMatrices"])
        return raw.reshape(-1, 4, 4).transpose(0, 2, 1)

    def clip_names(self):
        return [str(a.get("name", f"clip{i}"))
                for i, a in enumerate(self.glb.items("animations"))]

    def as_dict(self):
        return {"support": self.support, "reasons": self.reasons,
                "mesh": self.mesh_index, "skin": self.skin_index,
                "primitive": self.prim_index,
                "joints": len(self.skin_joints()),
                "clips": self.clip_names()}


def classify(glb):
    """Decide whether this GLB is an AI3D-style rigged humanoid character."""
    reasons = []
    meshes = glb.items("meshes")
    skins = glb.items("skins")
    nodes = glb.items("nodes")

    if not meshes:
        return Subject(glb, support=UNSUPPORTED, reasons=["GLB contains no meshes"])

    # Find skinned mesh nodes.
    skinned = [(i, node) for i, node in enumerate(nodes)
               if isinstance(node.get("mesh"), int) and isinstance(node.get("skin"), int)]
    if not skins or not skinned:
        total_prims = sum(len(m.get("primitives", []) or []) for m in meshes)
        reasons.append(
            f"No skinned mesh: {len(meshes)} mesh(es), {total_prims} primitive(s), "
            f"{len(skins)} skin(s). Rig and animation repair are not possible.")
        # A finished game mesh is baked but not yet rigged, so geometry and UV
        # analysis must still run on it.
        if len(meshes) == 1:
            prims = [p for p in meshes[0].get("primitives", []) or []
                     if p.get("mode", 4) == 4]
            if len(prims) == 1 and "POSITION" in prims[0].get("attributes", {}):
                reasons.append("Treating it as an unrigged mesh: geometry, UV and "
                               "texture checks apply.")
                return Subject(glb, support=MESH_ONLY, reasons=reasons, mesh=0,
                               primitive=prims[0],
                               prim_index=(meshes[0].get("primitives") or []).index(prims[0]))
        return Subject(glb, support=UNSUPPORTED, reasons=reasons)

    if len(skinned) > 1:
        reasons.append(f"{len(skinned)} skinned mesh nodes; AI3D characters export "
                       f"one. Automatic repair would have to guess which is the body.")
        return Subject(glb, support=UNSUPPORTED, reasons=reasons)

    node_index, node = skinned[0]
    mesh_index, skin_index = node["mesh"], node["skin"]
    prims = [p for p in meshes[mesh_index].get("primitives", []) or []
             if p.get("mode", 4) == 4]
    allprims = meshes[mesh_index].get("primitives", []) or []
    if len(allprims) != len(prims):
        reasons.append(f"{len(allprims) - len(prims)} non-triangle primitive(s) present")
    if len(prims) != 1:
        reasons.append(f"The skinned mesh has {len(prims)} triangle primitives; "
                       f"AI3D characters use a single material and primitive.")
        return Subject(glb, support=UNSUPPORTED, reasons=reasons)

    prim = prims[0]
    attrs = prim.get("attributes", {})
    missing = [k for k in ("POSITION", "JOINTS_0", "WEIGHTS_0") if k not in attrs]
    if missing:
        reasons.append("Skinned primitive is missing " + ", ".join(missing))
        return Subject(glb, support=UNSUPPORTED, reasons=reasons)

    present = {joint_key(nodes[j].get("name")) for j in skins[skin_index].get("joints", [])
               if isinstance(j, int) and 0 <= j < len(nodes)}
    absent = [name for name in REQUIRED_JOINTS if joint_key(name) not in present]
    if absent:
        reasons.append("Skeleton is not Mixamo-compatible; missing joints: "
                       + ", ".join(absent))
        return Subject(glb, support=UNSUPPORTED, reasons=reasons)

    return Subject(glb, support=SUPPORTED, reasons=reasons, mesh=mesh_index,
                   skin=skin_index, node=node_index, primitive=prim,
                   prim_index=allprims.index(prim))


def open_subject(path):
    """Load and classify, raising :class:`GlbError` only for unreadable files."""
    glb = Glb.load(path)
    return classify(glb)
