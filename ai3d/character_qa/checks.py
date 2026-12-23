"""The check suite: every finding the inspector and the quality gates share.

Each check has a stable identifier so a report can be compared across
revisions and a gate can name exactly what blocked it. A check that cannot run
reports ``unavailable`` and keeps its ``required`` flag, so missing evidence
blocks release instead of quietly passing.
"""

from __future__ import annotations

import time

from ai3d.character_qa import anatomy as anatomy_mod
from ai3d.character_qa import pose as pose_mod
from ai3d.character_qa import uvmap
from ai3d.character_qa.glb import GlbError
from ai3d.character_qa.report import (CRITICAL, FAIL, INFO, MAJOR, MINOR,
                                      NEEDS_REVIEW, PASS, UNAVAILABLE, WARNING,
                                      Check)
from ai3d.character_qa.subject import MESH_ONLY, SUPPORTED, joint_key

DEFAULTS = {
    # Fractions of the subject's own stature or of its own rest measurements.
    # None is a count, a texel figure, or a ratio; none is a world-space size.
    "max_shared_texels": 0,
    "max_flipped_triangles": 0,
    "max_degenerate_uv_triangles": 0,
    "min_gutter_texels": 4.0,
    "max_influences": 4,
    "weight_sum_tolerance": 1e-4,
    "max_hand_lower_body_weight": 0.02,
    "max_arm_torso_weight": 0.05,
    "max_torso_flare_ratio": 1.25,
    "max_hand_leak_fraction": 0.04,
    "max_stretch_ratio": 2.5,
    "max_stretched_edge_share": 0.005,
    "max_loop_gap_fraction": 0.004,
    "pose_samples": 21,
    "smoothing_rounds": 4,
    "max_repair_attempts": 3,
}

LOWER_BODY = ("upleg", "leg", "foot", "toebase", "toe")
ARM = ("shoulder", "arm", "forearm", "hand", "thumb", "index", "middle",
       "ring", "pinky")
AXIAL = ("hips", "spine", "spine1", "spine2", "neck", "head", "headtop")


def _side_and_part(name):
    key = joint_key(name)
    side = ""
    if key.startswith("left"):
        side, key = "left", key[4:]
    elif key.startswith("right"):
        side, key = "right", key[5:]
    return side, key


def joint_groups(names):
    """Group skin joints by anatomical role from their Mixamo-style names."""
    groups = {"lower_body": [], "arm": [], "axial": [], "other": [],
              "left_arm": [], "right_arm": []}
    for i, name in enumerate(names):
        side, key = _side_and_part(name)
        if any(key.startswith(p) for p in LOWER_BODY):
            groups["lower_body"].append(i)
        elif key in AXIAL or any(key.startswith(p) for p in ("spine", "neck", "head", "hips")):
            groups["axial"].append(i)
        elif any(key.startswith(p) for p in ARM):
            groups["arm"].append(i)
            if side:
                groups[f"{side}_arm"].append(i)
        else:
            groups["other"].append(i)
    return groups


# --------------------------------------------------------------- structure

def structure_checks(subject, report):
    """Container, accessor and image integrity. Runs on any readable GLB."""
    import numpy as np

    glb = subject.glb
    out = []
    started = time.time()

    ok, reason = glb.writable()
    out.append(Check(
        "glb.structure.container", "export", "Self-contained GLB container",
        severity=CRITICAL, status=PASS if ok else WARNING,
        finding="Single embedded buffer." if ok
        else f"Not a single embedded buffer: {reason}. Inspection continues; "
             f"in-place repair is not possible.",
        measured={"buffers": len(glb.items("buffers")),
                  "buffer_views": len(glb.items("bufferViews")),
                  "bin_bytes": len(glb.binary)},
        action="" if ok else "Re-export as a self-contained GLB.",
        required=False))

    bad = []
    nonfinite = []
    for i, accessor in enumerate(glb.items("accessors")):
        try:
            data = glb.accessor(i)
        except GlbError as exc:
            bad.append({"accessor": i, "error": str(exc)})
            continue
        if data.dtype.kind == "f" and data.size and not np.isfinite(data).all():
            nonfinite.append(i)
    out.append(Check(
        "glb.structure.accessors", "export", "Accessor ranges inside the buffer",
        severity=CRITICAL, status=FAIL if bad else PASS,
        finding=(f"{len(bad)} accessor(s) address memory outside their buffer view."
                 if bad else
                 f"All {len(glb.items('accessors'))} accessors resolve inside their "
                 f"buffer views."),
        measured={"accessors": len(glb.items("accessors")), "invalid": bad[:8]},
        action="Re-export the asset; the file is structurally corrupt." if bad else ""))
    out.append(Check(
        "glb.structure.finite", "export", "Numeric data is finite",
        severity=CRITICAL, status=FAIL if nonfinite else PASS,
        finding=(f"Accessors {nonfinite[:8]} contain NaN or infinity."
                 if nonfinite else "No NaN or infinite values in float accessors."),
        measured={"nonfinite_accessors": nonfinite[:16]},
        action="Re-export; downstream skinning will produce invalid geometry."
        if nonfinite else ""))

    images = glb.items("images")
    sizes = []
    for i, image in enumerate(images):
        entry = {"image": i, "mime": image.get("mimeType")}
        try:
            if "bufferView" in image:
                raw, _ = glb.view_bytes(image["bufferView"])
                entry.update(_image_size(bytes(raw[:64])))
                entry["bytes"] = len(raw)
        except GlbError as exc:
            entry["error"] = str(exc)
        sizes.append(entry)
    odd = [s for s in sizes if s.get("width") and
           (s["width"] & (s["width"] - 1) or s["height"] & (s["height"] - 1))]
    out.append(Check(
        "glb.texture.dimensions", "texture", "Texture dimensions",
        severity=MINOR, status=UNAVAILABLE if not images else
        (WARNING if odd else PASS),
        finding=("No embedded images." if not images else
                 f"{len(odd)} image(s) are not power-of-two; mipmapping may be "
                 f"disabled by the runtime." if odd else
                 f"{len(images)} embedded image(s), all power-of-two."),
        measured={"images": sizes}, required=False,
        action="Resize to a power of two before baking." if odd else ""))

    for check in out:
        check.elapsed_ms = int((time.time() - started) * 1000 / max(len(out), 1))
    return out


def _image_size(head):
    """Read width/height from a PNG, JPEG or WebP header prefix."""
    import struct

    try:
        if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
            w, h = struct.unpack_from(">II", head, 16)
            return {"format": "png", "width": int(w), "height": int(h)}
        if head[:2] == b"\xff\xd8":
            return {"format": "jpeg"}
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            return {"format": "webp"}
    except Exception:
        pass
    return {}


# ---------------------------------------------------------------- subject

def subject_check(subject):
    support = subject.support
    if support == SUPPORTED:
        status, finding = PASS, (
            f"Rigged humanoid with {len(subject.skin_joints())} joints and "
            f"{len(subject.clip_names())} clip(s).")
    elif support == MESH_ONLY:
        status, finding = WARNING, (
            "Unrigged mesh. Geometry, UV and texture checks apply; skeleton, "
            "weight and animation checks cannot run. " + " ".join(subject.reasons))
    else:
        status, finding = UNAVAILABLE, (
            "Not an AI3D rigged character. " + " ".join(subject.reasons))
    return Check(
        "subject.classification", "export", "Asset is an AI3D character",
        severity=CRITICAL, status=status, finding=finding,
        measured=subject.as_dict(), required=False,
        action="" if support == SUPPORTED else
        "Open it in the viewer as an ordinary GLB; automatic repair is limited.")


# ---------------------------------------------------------------- geometry

def geometry_checks(subject, anat, report):
    import numpy as np

    out = []
    positions = subject.positions()
    tris = subject.triangles()

    areas = None
    try:
        p = positions[tris]
        cross = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        areas = 0.5 * np.linalg.norm(cross, axis=1)
    except Exception:
        pass
    collapsed = int((areas < 1e-12).sum()) if areas is not None else 0
    out.append(Check(
        "mesh.integrity.triangles", "shape", "Triangles have area",
        severity=MAJOR, status=WARNING if collapsed else PASS,
        finding=(f"{collapsed} collapsed triangle(s) of {len(tris)}."
                 if collapsed else f"All {len(tris)} triangles have area."),
        measured={"triangles": int(len(tris)), "collapsed": collapsed},
        required=False,
        action="Remove collapsed triangles before baking." if collapsed else ""))

    if anat is None:
        out.append(Check(
            "anatomy.regions", "shape", "Anatomical regions detected",
            severity=CRITICAL, status=UNAVAILABLE,
            finding="Anatomical analysis did not run; see subject.classification.",
            action="Repair cannot proceed without a region map."))
        return out

    separation = anat.diagnostics["arm_separation"]
    status = {"connectivity": PASS, "lateral": WARNING,
              "ambiguous": NEEDS_REVIEW}[separation["status"]]
    out.append(Check(
        "anatomy.arm_separation", "shape", "Arms separated from the torso",
        severity=CRITICAL, status=status,
        finding=(
            f"Armpit found at {separation['armpit_fraction']:.3f} of stature by "
            f"connectivity cut; {int(anat.regions['arm'].sum())} welded arm vertices."
            if separation["status"] == "connectivity" else
            separation.get("detail", "")),
        measured={"status": separation["status"],
                  "armpit_fraction": separation.get("armpit_fraction"),
                  "arm_vertices": int(anat.regions["arm"].sum()),
                  "shells": anat.diagnostics["shells"]},
        regions=["arm", "torso"],
        action="" if separation["status"] == "connectivity" else
        "Check the pose and whether the hands are fused to the body. A human "
        "must confirm the arm region before weights are rebuilt."))

    measures, issues = anatomy_mod.plausibility(anat)
    out.append(Check(
        "anatomy.landmarks", "shape", "Limb proportions are plausible",
        severity=MAJOR, status=WARNING if issues else
        (PASS if measures else UNAVAILABLE),
        finding=("; ".join(issues) if issues else
                 "Limb lengths and joint order are within the plausible band."
                 if measures else "No arm chain was measurable."),
        measured={k: round(float(v), 4) for k, v in measures.items()},
        thresholds={"limb_fraction_of_stature": [0.08, 0.28],
                    "upper_to_forearm_ratio": [0.50, 1.8]},
        required=bool(measures),
        action="Review the detected arm region." if issues else ""))

    shells = anat.diagnostics["shells"]
    out.append(Check(
        "mesh.integrity.shells", "shape", "Body is one connected surface",
        severity=MINOR, status=PASS if shells == 1 else WARNING,
        finding=(f"One connected surface." if shells == 1 else
                 f"{shells} disconnected surfaces; sizes "
                 f"{anat.diagnostics['shell_sizes']}. Detached shells are treated "
                 f"as accessories unless they fall inside a limb region."),
        measured={"shells": shells, "sizes": anat.diagnostics["shell_sizes"]},
        required=False))
    return out


# --------------------------------------------------------------------- uv

def uv_checks(subject, anat, report, config):
    out = []
    uv = subject.uvs()
    if uv is None:
        out.append(Check(
            "uv.presence", "game", "Mesh has a UV channel",
            severity=CRITICAL, status=FAIL,
            finding="The primitive has no TEXCOORD_0; nothing can be textured.",
            action="Re-run the retopology and bake stage."))
        return out, None
    out.append(Check(
        "uv.presence", "game", "Mesh has a UV channel", severity=CRITICAL,
        status=PASS, finding="TEXCOORD_0 present.",
        measured={"uv_vertices": int(len(uv))}))

    size = _texture_size(subject) or 2048
    tris = subject.triangles()
    region_of = None
    positions = None
    stature = None
    if anat is not None:
        import numpy as np

        names = ("hand", "forearm", "upper_arm", "torso", "legs", "head", "face")
        lookup = np.full(len(subject.positions()), "", dtype=object)
        for name in names:
            lookup[anat.render_region(name)] = name
        region_of = lambda v: lookup[v]            # noqa: E731
        positions = anat.frame.to_analysis(subject.positions())
        stature = anat.stature

    atlas = uvmap.analyse(uv, tris, size, region_of=region_of,
                          positions=positions, stature=stature)

    conflicts = atlas["conflict_count"]
    shared = atlas["shared_texels"]
    worst = atlas["conflicts"][0] if atlas["conflicts"] else None
    out.append(Check(
        "uv.overlap", "game", "No incompatible UV overlap",
        severity=CRITICAL, status=FAIL if shared > config["max_shared_texels"] else PASS,
        finding=(
            f"{conflicts} incompatible triangle pairs share {shared} texels at "
            f"{size}px ({atlas['cross_region_conflicts']} of them across different "
            f"anatomical regions). Worst pair overlaps "
            f"{worst['texels']:.0f} texels"
            + (f" between {' and '.join(worst.get('regions', []))}" if worst and worst.get("regions") else "")
            + "." if shared else
            f"No incompatible overlap across the {size}px atlas; "
            f"{atlas['kinds']['mirrored']} deliberate mirrored pair(s) and "
            f"{atlas['kinds']['folded']} same-surface fold(s) excluded."),
        measured={"incompatible_pairs": conflicts, "shared_texels": shared,
                  "overlap_area_texels": atlas["overlap_area_texels"],
                  "cross_region_pairs": atlas["cross_region_conflicts"],
                  "kinds": atlas["kinds"], "islands": atlas["islands"],
                  "examples": atlas["conflicts"][:6],
                  "raster_truncated": atlas["truncated"]},
        thresholds={"max_shared_texels": config["max_shared_texels"]},
        regions=sorted({r for c in atlas["conflicts"] for r in c.get("regions", [])}),
        action="Split the affected charts, re-unwrap and repack with padding, "
               "then rebake every dependent map." if shared else ""))

    out.append(Check(
        "uv.flipped", "game", "No flipped UV triangles", severity=MAJOR,
        status=FAIL if atlas["flipped_count"] > config["max_flipped_triangles"] else PASS,
        finding=(f"{atlas['flipped_count']} triangle(s) have inverted UV winding."
                 if atlas["flipped_count"] else "UV winding is consistent."),
        measured={"flipped": atlas["flipped_count"],
                  "examples": atlas["flipped_triangles"][:8]},
        thresholds={"max_flipped": config["max_flipped_triangles"]},
        action="Re-unwrap the affected chart." if atlas["flipped_count"] else ""))

    out.append(Check(
        "uv.degenerate", "game", "No zero-area UV triangles", severity=MAJOR,
        status=FAIL if atlas["degenerate_count"] > config["max_degenerate_uv_triangles"]
        else PASS,
        finding=(f"{atlas['degenerate_count']} UV triangle(s) have no area and "
                 f"cannot receive texture." if atlas["degenerate_count"]
                 else "Every UV triangle has area."),
        measured={"degenerate": atlas["degenerate_count"],
                  "examples": atlas["degenerate_triangles"][:8]},
        thresholds={"max_degenerate": config["max_degenerate_uv_triangles"]},
        action="Re-unwrap the affected chart." if atlas["degenerate_count"] else ""))

    out.append(Check(
        "uv.bounds", "game", "UVs inside the 0-1 square", severity=MINOR,
        status=WARNING if atlas["out_of_bounds_vertices"] else PASS,
        finding=(f"{atlas['out_of_bounds_vertices']} UV vertices fall outside 0-1; "
                 f"they will wrap or clamp." if atlas["out_of_bounds_vertices"]
                 else "All UVs are inside the unit square."),
        measured={"out_of_bounds": atlas["out_of_bounds_vertices"]},
        required=False))

    gutter = atlas["min_gutter_texels"]
    gutter_blocked = bool(shared)
    out.append(Check(
        "uv.gutter", "game", "Gutter wide enough for mipmapping",
        severity=MINOR,
        status=UNAVAILABLE if gutter is None else
        (NEEDS_REVIEW if gutter_blocked else
         (WARNING if gutter < config["min_gutter_texels"] else PASS)),
        finding=(
            "No rasterised coverage to measure." if gutter is None else
            f"Islands already overlap, so the {gutter} texel figure measures the "
            f"overlap rather than a gutter. Re-measure after uv.overlap passes."
            if gutter_blocked else
            f"Closest gap between different islands is {gutter} texels at {size}px, "
            f"safe to mip level {atlas['safe_mip_levels']}."),
        measured={"min_gutter_texels": gutter,
                  "safe_mip_levels": atlas["safe_mip_levels"],
                  "texture_size": size},
        thresholds={"min_gutter_texels": config["min_gutter_texels"]},
        required=False,
        action="Repack with a larger island margin." if
        (gutter is not None and not gutter_blocked
         and gutter < config["min_gutter_texels"]) else ""))
    return out, atlas


def _texture_size(subject):
    """Actual base-colour texture width, when it can be read from the GLB."""
    glb = subject.glb
    prim = subject.primitive or {}
    material_index = prim.get("material")
    materials = glb.items("materials")
    if not isinstance(material_index, int) or not 0 <= material_index < len(materials):
        return None
    pbr = materials[material_index].get("pbrMetallicRoughness", {})
    ref = pbr.get("baseColorTexture")
    if not isinstance(ref, dict):
        return None
    textures = glb.items("textures")
    index = ref.get("index")
    if not isinstance(index, int) or not 0 <= index < len(textures):
        return None
    source = textures[index].get("source")
    images = glb.items("images")
    if not isinstance(source, int) or not 0 <= source < len(images):
        return None
    image = images[source]
    if "bufferView" not in image:
        return None
    try:
        raw, _ = glb.view_bytes(image["bufferView"])
    except GlbError:
        return None
    info = _image_size(bytes(raw[:64]))
    return info.get("width")


# ------------------------------------------------------------------- skin

def skin_checks(subject, anat, report, config):
    import numpy as np

    out = []
    joints, weights = subject.joints_weights()
    if joints is None:
        out.append(Check(
            "skin.weights.present", "rig", "Mesh has skin weights",
            severity=CRITICAL, status=UNAVAILABLE,
            finding="No JOINTS_0/WEIGHTS_0; the mesh is not skinned.",
            required=False,
            action="Run the rig stage."))
        return out

    names = subject.joint_names()
    groups = joint_groups(names)
    count = len(subject.skin_joints())

    sums = weights.sum(axis=1)
    off = np.abs(sums - 1.0) > config["weight_sum_tolerance"]
    negative = int((weights < 0).sum())
    nonfinite = int((~np.isfinite(weights)).sum())
    out.append(Check(
        "skin.weights.normalized", "rig", "Weights are finite and sum to one",
        severity=CRITICAL,
        status=FAIL if (off.any() or negative or nonfinite) else PASS,
        finding=(f"{int(off.sum())} vertices have weights summing outside "
                 f"1±{config['weight_sum_tolerance']:g} "
                 f"(worst {float(np.abs(sums - 1).max()):.2e}); "
                 f"{negative} negative and {nonfinite} non-finite weights."
                 if (off.any() or negative or nonfinite)
                 else f"All {len(weights)} vertices sum to one within "
                      f"{config['weight_sum_tolerance']:g}."),
        measured={"vertices": int(len(weights)),
                  "unnormalized": int(off.sum()),
                  "worst_deviation": float(np.abs(sums - 1).max()),
                  "negative": negative, "nonfinite": nonfinite},
        thresholds={"tolerance": config["weight_sum_tolerance"]},
        action="Renormalise skin weights." if off.any() else ""))

    active = int((weights > 0).sum(axis=1).max()) if len(weights) else 0
    out.append(Check(
        "skin.weights.influences", "rig", "At most four active influences",
        severity=MAJOR,
        status=FAIL if active > config["max_influences"] else PASS,
        finding=f"Maximum {active} active influences per vertex.",
        measured={"max_active_influences": active},
        thresholds={"max_influences": config["max_influences"]},
        action="Prune to the four strongest influences and renormalise."
        if active > config["max_influences"] else ""))

    unweighted = int((sums <= 1e-6).sum())
    out.append(Check(
        "skin.weights.unweighted", "rig", "No unweighted skinned vertices",
        severity=CRITICAL, status=FAIL if unweighted else PASS,
        finding=(f"{unweighted} skinned vertices have no influence and will "
                 f"collapse to the origin." if unweighted
                 else "Every skinned vertex has an influence."),
        measured={"unweighted": unweighted},
        action="Fill unweighted vertices from their mesh neighbours."
        if unweighted else ""))

    out_of_range = int(((joints < 0) | (joints >= count)).sum())
    used = np.unique(joints[weights > 0]) if (weights > 0).any() else np.array([])
    unused = [names[i] for i in range(count) if i not in set(used.tolist())]
    out.append(Check(
        "skin.weights.joint_range", "rig", "Joint indices address real joints",
        severity=CRITICAL, status=FAIL if out_of_range else PASS,
        finding=(f"{out_of_range} influences reference a joint outside the "
                 f"{count}-joint skin." if out_of_range
                 else f"All influences address one of {count} joints; "
                      f"{len(unused)} joint(s) carry no weight."),
        measured={"out_of_range": out_of_range, "joints": count,
                  "unused_joints": unused[:12]},
        action="Rebuild the skin." if out_of_range else ""))

    if anat is None:
        return out

    # ---------------------------------------------------- anatomical leaks
    hand = anat.render_region("hand")
    lower = groups["lower_body"]
    if hand.sum() and lower:
        share = weights[hand][:, :].copy()
        mask = np.isin(joints[hand], lower)
        leak = float((share * mask).sum(axis=1).mean())
        worst = float((share * mask).sum(axis=1).max())
        out.append(Check(
            "skin.leak.hand_lower_body", "rig",
            "Hands are not driven by the legs", severity=CRITICAL,
            status=FAIL if leak > config["max_hand_lower_body_weight"] else PASS,
            finding=(f"{leak * 100:.1f}% of mean hand weight sits on lower-body "
                     f"joints (worst vertex {worst * 100:.1f}%). Hands beside the "
                     f"thighs were weighted to the nearest bone rather than the arm."
                     if leak > config["max_hand_lower_body_weight"]
                     else f"Hand weight on lower-body joints is {leak * 100:.2f}%."),
            measured={"mean_lower_body_weight": round(leak, 5),
                      "max_lower_body_weight": round(worst, 5),
                      "hand_vertices": int(hand.sum()),
                      "lower_body_joints": [names[i] for i in lower]},
            thresholds={"max_mean_weight": config["max_hand_lower_body_weight"]},
            regions=["hand", "legs"],
            action="Rebuild weights with the anatomical region constraint."
            if leak > config["max_hand_lower_body_weight"] else ""))

    # The handoff asks specifically about the belt, trousers and central torso.
    # The shoulder cap above the armpit is legitimately arm-driven, so testing
    # the whole torso band would condemn a correct rig.
    torso = anat.render_region("central_torso")
    arms = groups["arm"]
    if torso.sum() and arms:
        share = weights[torso]
        mask = np.isin(joints[torso], arms)
        leak = float((share * mask).sum(axis=1).mean())
        worst = float((share * mask).sum(axis=1).max())
        out.append(Check(
            "skin.leak.arm_torso", "rig", "Torso is not driven by the arms",
            severity=MAJOR,
            status=FAIL if leak > config["max_arm_torso_weight"] else PASS,
            finding=(f"{leak * 100:.1f}% of mean torso weight sits on arm joints "
                     f"(worst vertex {worst * 100:.1f}%); the jacket and belt will "
                     f"follow the arms." if leak > config["max_arm_torso_weight"]
                     else f"Torso weight on arm joints is {leak * 100:.2f}%."),
            measured={"mean_arm_weight": round(leak, 5),
                      "max_arm_weight": round(worst, 5),
                      "torso_vertices": int(torso.sum())},
            thresholds={"max_mean_weight": config["max_arm_torso_weight"]},
            regions=["torso", "arm"],
            action="Rebuild weights with the anatomical region constraint."
            if leak > config["max_arm_torso_weight"] else ""))

    # Cross-side contamination: a left-hand vertex driven by right-arm joints.
    for side in ("left", "right"):
        region = anat.render_region(f"{side}_hand")
        other = groups["right_arm" if side == "left" else "left_arm"]
        if region.sum() < 4 or not other:
            continue
        mask = np.isin(joints[region], other)
        leak = float((weights[region] * mask).sum(axis=1).mean())
        out.append(Check(
            f"skin.leak.{side}_hand_cross_side", "rig",
            f"{side.capitalize()} hand is not driven by the other arm",
            severity=MAJOR, status=FAIL if leak > 0.01 else PASS,
            finding=(f"{leak * 100:.1f}% of {side} hand weight sits on the other "
                     f"arm's joints." if leak > 0.01
                     else f"Cross-side weight is {leak * 100:.2f}%."),
            measured={"mean_cross_side_weight": round(leak, 5),
                      "vertices": int(region.sum())},
            regions=[f"{side}_hand"],
            action="Smooth across real mesh connectivity only." if leak > 0.01 else ""))
    return out


# ---------------------------------------------------------------- the rig

def rig_checks(subject, anat, report, config):
    import numpy as np

    out = []
    names = subject.joint_names()
    nodes = subject.glb.items("nodes")
    present = {joint_key(n) for n in names}
    # Compare through joint_key on both sides so the two never disagree.
    expected = ("Hips", "Spine", "Head", "LeftArm", "RightArm", "LeftForeArm",
                "RightForeArm", "LeftHand", "RightHand")
    missing = [n for n in expected if joint_key(n) not in present]
    out.append(Check(
        "rig.joints.naming", "rig", "Mixamo-compatible joint names",
        severity=CRITICAL, status=FAIL if missing else PASS,
        finding=(f"Missing joints: {', '.join(missing)}. Studio's station "
                 f"controls and Mixamo retargeting both key off these names."
                 if missing else
                 f"All {len(names)} joints follow the Mixamo naming the Studio "
                 f"station controls expect."),
        measured={"joints": len(names), "missing": missing},
        action="Rebuild the armature with the Mixamo prefix." if missing else ""))

    binds = subject.inverse_binds()
    if binds is None:
        out.append(Check(
            "rig.bind.matrices", "rig", "Inverse bind matrices present",
            severity=MAJOR, status=WARNING,
            finding="The skin has no inverseBindMatrices; identity is assumed.",
            required=False))
    else:
        bad = int((~np.isfinite(binds)).any(axis=(1, 2)).sum())
        singular = 0
        for matrix in binds:
            if abs(float(np.linalg.det(matrix))) < 1e-12:
                singular += 1
        out.append(Check(
            "rig.bind.matrices", "rig", "Inverse bind matrices are invertible",
            severity=CRITICAL, status=FAIL if (bad or singular) else PASS,
            finding=(f"{bad} non-finite and {singular} singular inverse bind "
                     f"matrices." if (bad or singular)
                     else f"All {len(binds)} inverse bind matrices are finite and "
                          f"invertible."),
            measured={"matrices": len(binds), "nonfinite": bad, "singular": singular},
            action="Rebuild the bind pose." if (bad or singular) else ""))

    if anat is None or binds is None:
        return out

    # Joint placement against the anatomical landmarks.
    rig = pose_mod.Rig(subject)
    world = rig.joint_matrices(None)
    rest_world = []
    for k, node in enumerate(rig.joints):
        rest_world.append(np.linalg.inv(binds[k]))
    frame = anat.frame
    offenders = []
    review = []
    measured = {}
    # Tolerances follow how well each joint can actually be measured.
    #
    # The wrist is the strong signal: the hand swells past it, so the cross
    # section has a real waist to find, and it is also the joint the handoff
    # documents as misplaced (rig 1.224 against an actual 0.991). It is held
    # tight.
    #
    # The elbow has no such feature on a limb that hangs straight -- there is
    # nothing in the geometry that says "elbow" -- so it is estimated by
    # proportion along the medial axis and can only be trusted to about a
    # tenth of stature.
    #
    # The shoulder is a volume rather than a point; the handoff asks only that
    # the joint sit inside it. And when the arms did not separate by
    # connectivity, the estimate rests on a deltoid cap that a raised or
    # outstretched arm does not present, so it is sent for review, not failed.
    tolerance = {"shoulder": 0.10, "elbow": 0.12, "wrist": 0.06}
    confident = anat.diagnostics["arm_separation"]["status"] == "connectivity"
    for side in ("left", "right"):
        for part, landmark in (("Arm", "shoulder"), ("ForeArm", "elbow"),
                               ("Hand", "wrist")):
            key = joint_key(side.capitalize() + part)
            index = next((i for i, n in enumerate(names) if joint_key(n) == key), None)
            point = anat.landmarks.get(f"{side}_{landmark}")
            if index is None or point is None:
                continue
            placed = frame.to_analysis(rest_world[index][:3, 3].reshape(1, 3))[0]
            gap = float(np.linalg.norm(placed - np.asarray(point)))
            fraction = gap / anat.stature
            measured[f"{side}_{landmark}_offset_fraction"] = round(fraction, 4)
            measured[f"{side}_{landmark}_rig_y"] = round(float(placed[1]), 4)
            measured[f"{side}_{landmark}_mesh_y"] = round(float(point[1]), 4)
            limit = tolerance[landmark]
            if fraction <= limit:
                continue
            message = (f"{side} {landmark} is {fraction:.3f} of stature "
                       f"({gap:.3f} units) from the mesh landmark "
                       f"(rig y {placed[1]:.3f} vs mesh y {point[1]:.3f}, "
                       f"tolerance {limit:.2f})")
            if landmark == "shoulder" and not confident:
                review.append(message)
            else:
                offenders.append(message)
    if offenders:
        status = FAIL
    elif review:
        status = NEEDS_REVIEW
    elif measured:
        status = PASS
    else:
        status = UNAVAILABLE
    out.append(Check(
        "rig.joints.placement", "rig", "Joints sit inside their anatomy",
        severity=CRITICAL, status=status,
        finding=("; ".join(offenders) if offenders else
                 "; ".join(review) + ". The arms did not separate by "
                 "connectivity, so the shoulder estimate needs a human check."
                 if review else
                 "Every arm joint sits within tolerance of the measured "
                 "landmark." if measured else
                 "No arm landmarks were measurable for comparison."),
        measured=measured, thresholds={"max_offset_fraction": tolerance},
        regions=["arm", "hand"],
        required=bool(measured),
        action="Rebuild joint positions and inverse bind matrices from the "
               "anatomical medial axis." if offenders else ""))
    return out


# ------------------------------------------------------------- animation

def animation_checks(subject, anat, report, config):
    import numpy as np

    out = []
    clips = subject.clip_names()
    out.append(Check(
        "anim.clips.present", "rig", "Animation clips present",
        severity=MAJOR, status=UNAVAILABLE if not clips else PASS,
        finding=("No animation clips." if not clips else
                 f"{len(clips)} clip(s): {', '.join(clips)}."),
        measured={"clips": clips}, required=False,
        action="Run the rig stage with gestures." if not clips else ""))
    if not clips:
        return out

    out.append(Check(
        "anim.clips.idle", "rig", "Studio's required idle clip exists",
        severity=MAJOR, status=PASS if "idle" in clips else FAIL,
        finding=("An 'idle' clip is present, which Studio's station editor "
                 "requires." if "idle" in clips else
                 "No clip named 'idle'; bindStation() rejects the asset."),
        measured={"clips": clips},
        action="Add a looping idle clip." if "idle" not in clips else ""))

    joints, weights = subject.joints_weights()
    if joints is None or anat is None:
        return out

    positions = subject.positions()
    rig = pose_mod.Rig(subject)
    rest = rig.skin(positions, joints, weights, None)

    flare_rows = {}
    leak_rows = {}
    stretch_rows = {}
    loop_rows = {}
    nonfinite = []
    tris_all = subject.triangles()
    edges = np.unique(np.sort(np.vstack([tris_all[:, [0, 1]], tris_all[:, [1, 2]],
                                         tris_all[:, [2, 0]]]), axis=1), axis=0)
    rest_edge = np.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
    # Ignore edges too short to give a meaningful ratio.
    live_edge = rest_edge > 1e-4 * anat.stature
    stretched_rows = {}
    stretch_frames = {}

    for name in clips:
        anim = rig.clip(name)
        times = rig.sample_times(anim, config["pose_samples"])
        worst_flare, worst_stretch, worst_count = 0.0, 0.0, 0
        first = last = None
        for t in times:
            posed = rig.skin(positions, joints, weights, rig.sample(anim, t))
            if not np.isfinite(posed).all():
                nonfinite.append(name)
                break
            flare = pose_mod.torso_flare(anat, rest, posed)
            if flare:
                worst_flare = max(worst_flare, flare["ratio"])
            length = np.linalg.norm(posed[edges[:, 0]] - posed[edges[:, 1]], axis=1)
            ratio = length[live_edge] / rest_edge[live_edge]
            worst_stretch = max(worst_stretch, float(ratio.max()))
            over = ratio > config["max_stretch_ratio"]
            if int(over.sum()) > worst_count:
                worst_count = int(over.sum())
                hot = np.zeros(len(edges), dtype=bool)
                hot[np.where(live_edge)[0][over]] = True
                stretch_frames[name] = {"time": round(float(t), 3),
                                        "vertices": np.unique(edges[hot])}
            if first is None:
                first = posed
            last = posed
        flare_rows[name] = round(worst_flare, 3)
        stretch_rows[name] = round(worst_stretch, 3)
        stretched_rows[name] = worst_count
        if first is not None and last is not None and rig.duration(anim) > 0:
            gap = float(np.linalg.norm(last - first, axis=1).max()) / anat.stature
            loop_rows[name] = round(gap, 5)
        # Hand leak is measured against the clip's own extreme, not the mean.
        leak_rows[name] = round(_clip_hand_leak(rig, anat, positions, joints,
                                                weights, rest, anim, times), 5)

    out.append(Check(
        "anim.pose.finite", "rig", "Posed geometry stays finite",
        severity=CRITICAL, status=FAIL if nonfinite else PASS,
        finding=(f"Clips {sorted(set(nonfinite))} produce NaN vertices."
                 if nonfinite else
                 f"All {len(clips)} clips produce finite geometry across "
                 f"{config['pose_samples']} samples."),
        measured={"nonfinite_clips": sorted(set(nonfinite))},
        action="Rebuild the affected channels." if nonfinite else ""))

    worst_clip = max(flare_rows, key=flare_rows.get) if flare_rows else None
    worst = flare_rows.get(worst_clip, 0.0)
    out.append(Check(
        "anim.pose.torso_flare", "rig", "Torso does not balloon when animated",
        severity=CRITICAL,
        status=FAIL if worst > config["max_torso_flare_ratio"] else PASS,
        finding=(f"The waist spreads to {worst:.2f}x its rest half-width during "
                 f"'{worst_clip}'. Arm weights are pulling the torso outward."
                 if worst > config["max_torso_flare_ratio"] else
                 f"Worst waist spread is {worst:.2f}x rest width, in "
                 f"'{worst_clip}'."),
        measured={"per_clip_flare_ratio": flare_rows, "worst_clip": worst_clip},
        thresholds={"max_ratio": config["max_torso_flare_ratio"]},
        regions=["torso"],
        action="Rebuild weights and joints, then re-measure."
        if worst > config["max_torso_flare_ratio"] else ""))

    worst_leak_clip = max(leak_rows, key=leak_rows.get) if leak_rows else None
    worst_leak = leak_rows.get(worst_leak_clip, 0.0)
    out.append(Check(
        "anim.pose.hand_leak", "rig", "Hands do not follow the legs",
        severity=MAJOR,
        status=FAIL if worst_leak > config["max_hand_leak_fraction"] else PASS,
        finding=(f"Hand vertices move {worst_leak:.3f} of stature when only "
                 f"lower-body joints are posed, during '{worst_leak_clip}'."
                 if worst_leak > config["max_hand_leak_fraction"] else
                 f"Hand displacement under lower-body-only motion peaks at "
                 f"{worst_leak:.4f} of stature."),
        measured={"per_clip_hand_leak": leak_rows},
        thresholds={"max_fraction": config["max_hand_leak_fraction"]},
        regions=["hand"],
        action="Remove lower-body influence from the hands."
        if worst_leak > config["max_hand_leak_fraction"] else ""))

    worst_stretch_clip = max(stretch_rows, key=stretch_rows.get) if stretch_rows else None
    worst_stretch = stretch_rows.get(worst_stretch_clip, 0.0)
    total_edges = int(live_edge.sum())
    worst_count = max(stretched_rows.values()) if stretched_rows else 0
    share = worst_count / max(total_edges, 1)
    # One outlier edge is a local artefact; a sheet of them is a broken rig.
    # Judge on how much of the mesh is affected, and report the worst edge too.
    limit = config["max_stretched_edge_share"]
    status = PASS if worst_count == 0 else (WARNING if share < limit else FAIL)
    # Say *where* the stretch is: a few edges at the shoulder blend is a local
    # artefact, the same count spread over the torso is a broken region.
    hot_regions = {}
    if worst_stretch_clip in stretch_frames:
        verts = stretch_frames[worst_stretch_clip]["vertices"]
        for region in ("hand", "forearm", "upper_arm", "central_torso",
                       "torso", "legs", "head"):
            hit = int(anat.render_region(region)[verts].sum())
            if hit:
                hot_regions[region] = hit
    out.append(Check(
        "anim.pose.stretch", "rig", "No abnormal edge stretch",
        severity=MAJOR, status=status,
        finding=(f"Worst edge stretch is {worst_stretch:.2f}x rest length, in "
                 f"'{worst_stretch_clip}'." if worst_count == 0 else
                 f"{worst_count} of {total_edges} edges ({share * 100:.3f}%) exceed "
                 f"{config['max_stretch_ratio']}x rest length at one sampled frame; "
                 f"the worst reaches {worst_stretch:.2f}x in '{worst_stretch_clip}'."
                 + (f" Concentrated in {', '.join(hot_regions)}."
                    if hot_regions else "")
                 + (" A handful of local outliers rather than a broken region."
                    if status == WARNING else "")),
        measured={"per_clip_max_stretch": stretch_rows,
                  "per_clip_stretched_edges": stretched_rows,
                  "live_edges": total_edges,
                  "worst_stretched_share": round(share, 6),
                  "affected_regions": hot_regions},
        thresholds={"max_ratio": config["max_stretch_ratio"],
                    "max_share": limit},
        required=False,
        action="Check joint placement and weight smoothing near the affected "
               "edges." if worst_count else ""))

    bad_loops = {k: v for k, v in loop_rows.items()
                 if v > config["max_loop_gap_fraction"]}
    out.append(Check(
        "anim.loop.continuity", "rig", "Looping clips return to their start",
        severity=MINOR, status=WARNING if bad_loops else
        (PASS if loop_rows else UNAVAILABLE),
        finding=(f"{', '.join(bad_loops)} do not return to the first frame "
                 f"(worst {max(bad_loops.values()):.4f} of stature); a loop will "
                 f"visibly jump." if bad_loops else
                 "Every timed clip returns to its first frame." if loop_rows
                 else "No timed clips to measure."),
        measured={"per_clip_loop_gap": loop_rows},
        thresholds={"max_fraction": config["max_loop_gap_fraction"]},
        required=False,
        action="Match the last keyframe to the first." if bad_loops else ""))
    return out


def _clip_hand_leak(rig, anat, positions, joints, weights, rest, anim, times):
    """Largest hand displacement caused by lower-body joints alone."""
    import numpy as np

    names = [str(rig.nodes[j].get("name", "")) for j in rig.joints]
    lower = joint_groups(names)["lower_body"]
    if not lower:
        return 0.0
    lower_nodes = {rig.joints[i] for i in lower}
    hand = anat.render_region("hand")
    if hand.sum() < 4:
        return 0.0
    worst = 0.0
    for t in times:
        full = rig.sample(anim, t)
        only_lower = {n: v for n, v in full.items() if n in lower_nodes}
        posed = rig.skin(positions, joints, weights, only_lower)
        if not np.isfinite(posed).all():
            continue
        shift = np.linalg.norm(posed[hand] - rest[hand], axis=1).max()
        worst = max(worst, float(shift) / anat.stature)
    return worst


# ----------------------------------------------------------------- driver

def run_all(subject, report, config=None):
    """Run every applicable check and return the anatomy result for reuse."""
    settings = dict(DEFAULTS)
    settings.update(config or {})
    report.config.update(settings)

    report.add(subject_check(subject))
    for check in structure_checks(subject, report):
        report.add(check)

    anat = None
    if subject.has_geometry:
        try:
            anat = anatomy_mod.analyse(subject.positions(), subject.triangles())
        except (anatomy_mod.AnatomyError, GlbError, ValueError) as exc:
            report.add(Check(
                "anatomy.regions", "shape", "Anatomical regions detected",
                severity=CRITICAL, status=NEEDS_REVIEW,
                finding=f"Anatomical analysis could not describe this mesh: {exc}",
                action="Confirm the asset is a single standing humanoid body."))
    if subject.has_geometry:
        for check in geometry_checks(subject, anat, report):
            report.add(check)
        uv_out, atlas = uv_checks(subject, anat, report, settings)
        for check in uv_out:
            report.add(check)
    if subject.supported:
        for check in skin_checks(subject, anat, report, settings):
            report.add(check)
        for check in rig_checks(subject, anat, report, settings):
            report.add(check)
        for check in animation_checks(subject, anat, report, settings):
            report.add(check)
    if anat is not None:
        report.notes.append("Anatomy: " + repr(anat.as_dict()["frame"]))
    return anat
