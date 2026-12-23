"""Tests for the CPU character inspection and repair package.

These run entirely on synthetic fixtures so they need no private assets, no
Blender, no GPU and no network. Set AI3D_QA_FIXTURES to the extracted handoff
directory to additionally run the regression comparisons against the real
models; without it those tests skip rather than fail.
"""

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

import character_qa_fixtures as fixtures  # noqa: E402
from ai3d.character_qa import anatomy as anatomy_mod  # noqa: E402
from ai3d.character_qa import checks as checks_mod  # noqa: E402
from ai3d.character_qa import repair as repair_mod  # noqa: E402
from ai3d.character_qa import revisions as revisions_mod  # noqa: E402
from ai3d.character_qa import uvmap  # noqa: E402
from ai3d.character_qa.api import inspect_character, repair_character  # noqa: E402
from ai3d.character_qa.glb import Glb, GlbError  # noqa: E402
from ai3d.character_qa.pose import Rig  # noqa: E402
from ai3d.character_qa.report import (FAIL, NEEDS_REVIEW, PASS,  # noqa: E402
                                      UNAVAILABLE, Check, Report, load)
from ai3d.character_qa.subject import (MESH_ONLY, SUPPORTED,  # noqa: E402
                                       UNSUPPORTED, classify, joint_key)

EXTERNAL = os.environ.get(fixtures.EXTERNAL_ENV)
STATURE = 1.8


def write_temp(data, suffix=".glb"):
    handle = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    handle.write(data)
    handle.close()
    return Path(handle.name)


class GlbStructureTests(unittest.TestCase):
    def test_round_trip_preserves_accessors(self):
        glb = Glb.parse(fixtures.character_glb(STATURE))
        before = glb.floats(glb.items("meshes")[0]["primitives"][0]
                            ["attributes"]["POSITION"]).copy()
        again = Glb.parse(glb.serialize())
        after = again.floats(again.items("meshes")[0]["primitives"][0]
                             ["attributes"]["POSITION"])
        np.testing.assert_allclose(before, after, rtol=0, atol=0)

    def test_rejects_truncated_file(self):
        data = fixtures.character_glb(STATURE)
        with self.assertRaises(GlbError):
            Glb.parse(data[:40])

    def test_rejects_wrong_declared_length(self):
        data = bytearray(fixtures.character_glb(STATURE))
        struct.pack_into("<I", data, 8, len(data) + 16)
        with self.assertRaises(GlbError):
            Glb.parse(bytes(data))

    def test_accessor_outside_buffer_view_is_rejected(self):
        glb = Glb.parse(fixtures.character_glb(STATURE))
        glb.items("accessors")[0]["count"] = 10 ** 6
        with self.assertRaises(GlbError):
            glb.accessor(0)

    def test_buffer_view_past_binary_chunk_is_rejected(self):
        glb = Glb.parse(fixtures.character_glb(STATURE))
        glb.items("bufferViews")[0]["byteLength"] = len(glb.binary) + 1024
        with self.assertRaises(GlbError):
            glb.view_bytes(0)

    def test_non_json_chunk_is_rejected(self):
        data = bytearray(fixtures.character_glb(STATURE))
        data[20:24] = b"\xff\xfe\xfd\xfc"
        with self.assertRaises(GlbError):
            Glb.parse(bytes(data))


class SubjectClassificationTests(unittest.TestCase):
    def test_rigged_character_is_supported(self):
        subject = classify(Glb.parse(fixtures.character_glb(STATURE)))
        self.assertEqual(subject.support, SUPPORTED)
        self.assertTrue(subject.rigged)
        self.assertIn("idle", subject.clip_names())

    def test_unrigged_mesh_still_allows_geometry_checks(self):
        subject = classify(Glb.parse(fixtures.character_glb(STATURE, rigged=False)))
        self.assertEqual(subject.support, MESH_ONLY)
        self.assertTrue(subject.has_geometry)
        self.assertFalse(subject.rigged)

    def test_multi_mesh_asset_is_unsupported_not_converted(self):
        subject = classify(Glb.parse(fixtures.unsupported_glb()))
        self.assertEqual(subject.support, UNSUPPORTED)
        self.assertFalse(subject.has_geometry)
        self.assertTrue(subject.reasons)

    def test_joint_key_does_not_eat_right_prefix(self):
        # "rig" must never be stripped as a prefix or RightArm becomes htArm.
        self.assertEqual(joint_key("mixamorig:RightArm"), "rightarm")
        self.assertEqual(joint_key("mixamorigRightArm"), "rightarm")
        self.assertEqual(joint_key("RightArm"), "rightarm")
        self.assertEqual(joint_key("mixamorig:LeftForeArm"), "leftforearm")


class AnatomyTests(unittest.TestCase):
    def analyse(self, **kwargs):
        subject = classify(Glb.parse(fixtures.character_glb(segments=12, **kwargs)))
        return anatomy_mod.analyse(subject.positions(), subject.triangles())

    def test_arms_separate_by_connectivity_when_they_hang(self):
        anat = self.analyse(stature=STATURE, pose="a")
        separation = anat.diagnostics["arm_separation"]
        self.assertEqual(separation["status"], "connectivity")
        # The junction must be found, not assumed. The synthetic figure welds
        # each arm to the torso's shoulder ring, so its topological junction is
        # higher than a real armpit; what matters is that the sweep located it
        # somewhere between the hips and the top of the shoulders.
        self.assertTrue(0.55 < separation["armpit_fraction"] < 0.90,
                        separation["armpit_fraction"])
        self.assertGreater(int(anat.regions["arm"].sum()), 40)

    def test_hands_against_thighs_still_separate(self):
        anat = self.analyse(stature=STATURE, pose="wide")
        self.assertEqual(anat.diagnostics["arm_separation"]["status"], "connectivity")

    def test_t_pose_falls_back_to_lateral_extent(self):
        anat = self.analyse(stature=STATURE, pose="t")
        self.assertEqual(anat.diagnostics["arm_separation"]["status"], "lateral")
        self.assertIsNotNone(anat.landmarks.get("left_wrist"))

    def test_landmarks_match_the_fixture_anatomy(self):
        anat = self.analyse(stature=STATURE, pose="a")
        expected = {"left_shoulder": 0.818, "left_elbow": 0.630, "left_wrist": 0.485}
        for name, fraction in expected.items():
            point = anat.landmarks.get(name)
            self.assertIsNotNone(point, name)
            got = point[1] / anat.stature
            self.assertLess(abs(got - fraction), 0.05,
                            f"{name} at {got:.3f}, expected {fraction:.3f}")

    def test_frame_is_invariant_under_scale_orientation_and_yaw(self):
        reference = None
        for kwargs in ({"stature": STATURE}, {"stature": 0.6}, {"stature": 3.4},
                       {"stature": STATURE, "up": "z"},
                       {"stature": STATURE, "yaw": 41.0},
                       {"stature": STATURE, "yaw": 180.0}):
            anat = self.analyse(pose="a", **kwargs)
            wrist = np.asarray(anat.landmarks["left_wrist"]) / anat.stature
            if reference is None:
                reference = wrist
            else:
                np.testing.assert_allclose(wrist, reference, atol=2e-3,
                                           err_msg=f"frame changed for {kwargs}")

    def test_plausibility_accepts_a_sane_figure(self):
        anat = self.analyse(stature=STATURE, pose="a")
        measures, issues = anatomy_mod.plausibility(anat)
        self.assertEqual(issues, [])
        self.assertGreater(measures["left_upper_arm_fraction"], 0.08)

    def test_non_humanoid_reports_ambiguity_rather_than_guessing(self):
        # A flat sheet of triangles is not a body. The contract is that it is
        # reported as ambiguous with no arm chain, never given invented joints.
        flat = np.random.default_rng(3).normal(size=(400, 3)) * [4.0, 0.05, 4.0]
        tris = np.arange(399 // 3 * 3).reshape(-1, 3)
        anat = anatomy_mod.analyse(flat, tris)
        self.assertEqual(anat.diagnostics["arm_separation"]["status"], "ambiguous")
        self.assertNotIn("left_wrist", anat.landmarks)
        self.assertEqual(anat.chains, {})

    def test_unusable_geometry_raises(self):
        with self.assertRaises(anatomy_mod.AnatomyError):
            anatomy_mod.analyse(np.zeros((4, 3)), np.array([[0, 1, 2]]))
        bad = np.random.default_rng(1).normal(size=(40, 3))
        bad[3, 1] = np.nan
        with self.assertRaises(anatomy_mod.AnatomyError):
            anatomy_mod.analyse(bad, np.arange(39).reshape(-1, 3))
        with self.assertRaises(anatomy_mod.AnatomyError):
            anatomy_mod.analyse(np.zeros((30, 3)), np.arange(30).reshape(-1, 3))

    def test_welded_mapping_covers_every_render_vertex(self):
        subject = classify(Glb.parse(fixtures.character_glb(STATURE, segments=12)))
        anat = anatomy_mod.analyse(subject.positions(), subject.triangles())
        spread = anat.render_region("arm")
        self.assertEqual(len(spread), len(subject.positions()))
        self.assertEqual(anat.welded.render_count, len(subject.positions()))

    def test_components_matches_a_reference_labelling(self):
        # Two disjoint triangles must come out as two components.
        tris = np.array([[0, 1, 2], [3, 4, 5]])
        labels = anatomy_mod.components(tris, 6)
        self.assertEqual(len(set(labels[:3].tolist())), 1)
        self.assertEqual(len(set(labels[3:].tolist())), 1)
        self.assertNotEqual(labels[0], labels[3])


class UvTests(unittest.TestCase):
    def build(self, fold):
        subject = classify(Glb.parse(
            fixtures.character_glb(STATURE, segments=12, fold_uvs=fold)))
        return subject.uvs(), subject.triangles()

    def test_clean_atlas_reports_no_incompatible_overlap(self):
        uv, tris = self.build(False)
        result = uvmap.analyse(uv, tris, 512)
        self.assertEqual(result["conflict_count"], 0, result["conflicts"][:3])
        self.assertEqual(result["shared_texels"], 0)

    def test_folded_chart_is_detected(self):
        uv, tris = self.build(True)
        result = uvmap.analyse(uv, tris, 512)
        self.assertGreater(result["conflict_count"], 0)
        self.assertGreater(result["shared_texels"], 0)

    def test_adjacent_triangles_are_not_reported(self):
        # Two triangles sharing an edge tile the plane and must never count.
        uv = np.array([[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]])
        tris = np.array([[0, 1, 2], [0, 2, 3]])
        result = uvmap.analyse(uv, tris, 256)
        self.assertEqual(result["conflict_count"], 0)

    def test_exact_overlap_area_matches_monte_carlo(self):
        rng = np.random.default_rng(11)
        for _ in range(12):
            p = rng.random((3, 2)) * 100.0
            q = rng.random((3, 2)) * 100.0
            exact = uvmap._tri_overlap_area(p, q)
            u1, u2 = rng.random(40000), rng.random(40000)
            flip = u1 + u2 > 1
            u1[flip], u2[flip] = 1 - u1[flip], 1 - u2[flip]
            pts = p[0] + u1[:, None] * (p[1] - p[0]) + u2[:, None] * (p[2] - p[0])
            v0, v1 = q[1] - q[0], q[2] - q[0]
            det = v0[0] * v1[1] - v0[1] * v1[0]
            d = pts - q[0]
            s = (d[:, 0] * v1[1] - d[:, 1] * v1[0]) / det
            t = (d[:, 1] * v0[0] - d[:, 0] * v0[1]) / det
            inside = (s >= 0) & (t >= 0) & (s + t <= 1)
            area_p = abs(0.5 * ((p[1, 0] - p[0, 0]) * (p[2, 1] - p[0, 1])
                                - (p[1, 1] - p[0, 1]) * (p[2, 0] - p[0, 0])))
            estimate = inside.mean() * area_p
            self.assertLess(abs(exact - estimate), max(0.02 * area_p, 1.0))

    def test_degenerate_and_flipped_triangles_are_counted(self):
        uv = np.array([[0.1, 0.1], [0.5, 0.1], [0.1, 0.5], [0.1, 0.1], [0.5, 0.1]])
        tris = np.array([[0, 2, 1], [3, 4, 3]])
        result = uvmap.analyse(uv, tris, 256)
        self.assertGreaterEqual(result["degenerate_count"], 1)

    def test_gutter_does_not_wrap_across_the_atlas_edge(self):
        # Two charts at opposite borders are far apart, not neighbours.
        uv = np.array([[0.01, 0.1], [0.05, 0.1], [0.01, 0.4],
                       [0.95, 0.1], [0.99, 0.1], [0.95, 0.4]])
        tris = np.array([[0, 1, 2], [3, 4, 5]])
        result = uvmap.analyse(uv, tris, 256)
        self.assertEqual(result["conflict_count"], 0)
        self.assertGreaterEqual(result["min_gutter_texels"] or 99, 8)


class PoseTests(unittest.TestCase):
    def test_rest_pose_reproduces_the_bind_positions(self):
        subject = classify(Glb.parse(fixtures.character_glb(STATURE, segments=12)))
        joints, weights = subject.joints_weights()
        rig = Rig(subject)
        rest = rig.skin(subject.positions(), joints, weights, None)
        np.testing.assert_allclose(rest, subject.positions(), atol=1e-6)

    def test_posed_geometry_stays_finite(self):
        subject = classify(Glb.parse(fixtures.character_glb(STATURE, segments=12)))
        joints, weights = subject.joints_weights()
        rig = Rig(subject)
        anim = rig.clip("idle")
        for t in rig.sample_times(anim, 9):
            posed = rig.skin(subject.positions(), joints, weights, rig.sample(anim, t))
            self.assertTrue(np.isfinite(posed).all())

    def test_rotating_one_joint_moves_only_its_subtree(self):
        subject = classify(Glb.parse(fixtures.character_glb(STATURE, segments=12)))
        joints, weights = subject.joints_weights()
        rig = Rig(subject)
        rest = rig.skin(subject.positions(), joints, weights, None)
        names = subject.joint_names()
        hand = next(i for i, n in enumerate(names) if joint_key(n) == "lefthand")
        node = rig.joints[hand]
        turned = rig.skin(subject.positions(), joints, weights,
                          {node: {"rotation": np.array([0.3, 0.0, 0.0, 0.954])}})
        shift = np.linalg.norm(turned - rest, axis=1)
        self.assertGreater(shift.max(), 1e-4)
        # No vertex of the *other* arm may move when one hand rotates. Testing
        # by sign of x would be wrong: each arm's welded shoulder ring wraps
        # right around the torso, so it has vertices on both sides.
        _, _, parts = fixtures.humanoid(STATURE, "a", 12)
        other = next(p for p in parts if p["name"] == "right_arm")
        block = shift[other["start"]:other["stop"]]
        self.assertLess(block.max(), 1e-9)


class CheckSuiteTests(unittest.TestCase):
    def report_for(self, **kwargs):
        subject = classify(Glb.parse(fixtures.character_glb(segments=12, **kwargs)))
        report = Report()
        checks_mod.run_all(subject, report)
        return report

    def test_clean_character_has_no_blocking_checks(self):
        report = self.report_for(stature=STATURE, pose="a")
        blocking = [c.id for c in report.blocking()]
        self.assertEqual(blocking, [], report.text_summary())

    def test_hand_weighted_to_the_leg_is_caught(self):
        report = self.report_for(stature=STATURE, pose="wide", bad_hands=True)
        check = report.find("skin.leak.hand_lower_body")
        self.assertIsNotNone(check)
        self.assertEqual(check.status, FAIL)
        self.assertGreater(check.measured["mean_lower_body_weight"], 0.02)

    def test_misplaced_joints_are_caught(self):
        report = self.report_for(stature=STATURE, pose="wide", bad_hands=True)
        check = report.find("rig.joints.placement")
        self.assertEqual(check.status, FAIL)
        self.assertIn("wrist", check.finding)

    def test_folded_uvs_are_caught(self):
        report = self.report_for(stature=STATURE, pose="a", fold_uvs=True)
        check = report.find("uv.overlap")
        self.assertEqual(check.status, FAIL)
        self.assertGreater(check.measured["shared_texels"], 0)

    def test_unrigged_mesh_reports_rig_checks_as_unavailable_not_pass(self):
        report = self.report_for(stature=STATURE, rigged=False)
        self.assertIsNone(report.find("rig.joints.placement"))
        subject_check = report.find("subject.classification")
        self.assertEqual(subject_check.status, "warning")
        # Geometry and UV checks must still have run.
        self.assertIsNotNone(report.find("uv.overlap"))

    def test_unsupported_asset_is_named_not_guessed(self):
        subject = classify(Glb.parse(fixtures.unsupported_glb()))
        report = Report()
        checks_mod.run_all(subject, report)
        check = report.find("subject.classification")
        self.assertEqual(check.status, UNAVAILABLE)
        self.assertIsNone(report.find("uv.overlap"))

    def test_joint_groups_classify_mixamo_names(self):
        groups = checks_mod.joint_groups([n for n, _ in fixtures.JOINTS])
        self.assertIn(6, groups["arm"])          # LeftArm
        self.assertTrue(groups["left_arm"])
        self.assertTrue(groups["right_arm"])
        self.assertTrue(groups["lower_body"])
        self.assertTrue(groups["axial"])


class ReportTests(unittest.TestCase):
    def test_unavailable_required_check_blocks_release(self):
        check = Check("x.y", "rig", "t", severity="critical", status=UNAVAILABLE,
                      required=True)
        self.assertTrue(check.blocking)

    def test_unavailable_optional_check_does_not_block(self):
        check = Check("x.y", "rig", "t", severity="critical", status=UNAVAILABLE,
                      required=False)
        self.assertFalse(check.blocking)

    def test_needs_review_is_not_a_pass(self):
        report = Report()
        report.add(Check("a.b", "rig", "t", status=NEEDS_REVIEW))
        self.assertEqual(report.verdict(), NEEDS_REVIEW)

    def test_round_trip_through_disk(self):
        report = Report(subject={"path": "x.glb"})
        report.add(Check("a.b", "rig", "t", status=PASS))
        with tempfile.TemporaryDirectory() as tmp:
            path = report.write(Path(tmp) / "r.json")
            data = load(path)
        self.assertEqual(data["summary"]["verdict"], PASS)
        self.assertEqual(data["checks"][0]["id"], "a.b")

    def test_future_report_version_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.json"
            path.write_text(json.dumps({"report_version": 999}))
            with self.assertRaises(ValueError):
                load(path)


class RepairTests(unittest.TestCase):
    def test_repair_fixes_the_injected_defects(self):
        data = fixtures.character_glb(STATURE, pose="wide", segments=12,
                                      bad_hands=True)
        glb = Glb.parse(data)
        subject = classify(glb)
        before = Report()
        checks_mod.run_all(subject, before)
        blocking_before = {c.id for c in before.blocking()}
        self.assertIn("skin.leak.hand_lower_body", blocking_before)

        anat = anatomy_mod.analyse(subject.positions(), subject.triangles())
        repair_mod.repair_rig(subject, anat, before, dict(checks_mod.DEFAULTS))

        after = Report()
        checks_mod.run_all(classify(Glb.parse(glb.serialize())), after)
        blocking_after = {c.id for c in after.blocking()}
        self.assertNotIn("skin.leak.hand_lower_body", blocking_after)
        self.assertNotIn("rig.joints.placement", blocking_after)
        self.assertLess(len(blocking_after), len(blocking_before))

    def test_repair_does_not_touch_geometry(self):
        glb = Glb.parse(fixtures.character_glb(STATURE, pose="wide", segments=12,
                                               bad_hands=True))
        subject = classify(glb)
        positions = subject.positions().copy()
        uv = subject.uvs().copy()
        tris = subject.triangles().copy()
        anat = anatomy_mod.analyse(positions, tris)
        repair_mod.repair_rig(subject, anat, Report(), dict(checks_mod.DEFAULTS))
        after = classify(Glb.parse(glb.serialize()))
        np.testing.assert_allclose(after.positions(), positions, atol=0, rtol=0)
        np.testing.assert_allclose(after.uvs(), uv, atol=0, rtol=0)
        np.testing.assert_array_equal(after.triangles(), tris)

    def test_weights_stay_normalised_and_bounded(self):
        glb = Glb.parse(fixtures.character_glb(STATURE, pose="wide", segments=12,
                                               bad_hands=True))
        subject = classify(glb)
        anat = anatomy_mod.analyse(subject.positions(), subject.triangles())
        repair_mod.repair_rig(subject, anat, Report(), dict(checks_mod.DEFAULTS))
        after = classify(Glb.parse(glb.serialize()))
        joints, weights = after.joints_weights()
        self.assertTrue(np.isfinite(weights).all())
        self.assertGreaterEqual(float(weights.min()), 0.0)
        np.testing.assert_allclose(weights.sum(axis=1), 1.0, atol=1e-4)
        self.assertLessEqual(int((weights > 0).sum(axis=1).max()), 4)
        count = len(after.skin_joints())
        self.assertTrue(((joints >= 0) & (joints < count)).all())

    def test_clip_names_and_durations_survive(self):
        glb = Glb.parse(fixtures.character_glb(STATURE, pose="wide", segments=12,
                                               bad_hands=True))
        subject = classify(glb)
        before = subject.clip_names()
        rig_before = Rig(subject)
        durations = [rig_before.duration(a) for a in glb.items("animations")]
        anat = anatomy_mod.analyse(subject.positions(), subject.triangles())
        repair_mod.repair_rig(subject, anat, Report(), dict(checks_mod.DEFAULTS))
        after = classify(Glb.parse(glb.serialize()))
        self.assertEqual(after.clip_names(), before)
        rig_after = Rig(after)
        self.assertEqual([rig_after.duration(a)
                          for a in after.glb.items("animations")], durations)

    def test_smoothstep_is_clamped_and_monotonic(self):
        xs = np.linspace(-1.0, 2.0, 25)
        values = repair_mod.smoothstep(0.0, 1.0, xs)
        self.assertAlmostEqual(float(values[0]), 0.0)
        self.assertAlmostEqual(float(values[-1]), 1.0)
        self.assertTrue(np.all(np.diff(values) >= -1e-12))


class RevisionTests(unittest.TestCase):
    def test_publishes_a_sibling_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "pilot"
            home.mkdir()
            target = home / "07_rigged.glb"
            target.write_bytes(fixtures.character_glb(STATURE, pose="wide",
                                                      segments=12, bad_hands=True))
            original = target.read_bytes()

            first = repair_character(target)
            self.assertTrue(first["applied"], first["limitations"])
            published = Path(first["published"])
            self.assertTrue(published.is_dir())
            self.assertEqual(published.name, "pilot_repaired")
            self.assertTrue((published / revisions_mod.PROVENANCE).is_file())
            self.assertTrue((published / revisions_mod.REPORT_FILE).is_file())
            # The source must be untouched, byte for byte.
            self.assertEqual(target.read_bytes(), original)

            second = repair_character(target)
            self.assertEqual(Path(second["published"]).name, "pilot_repaired_2")
            self.assertEqual(target.read_bytes(), original)

            rows = revisions_mod.list_revisions(home)
            self.assertEqual([r["name"] for r in rows],
                             ["pilot_repaired", "pilot_repaired_2"])

    def test_provenance_marks_it_as_a_repair_not_a_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "pilot"
            home.mkdir()
            target = home / "07_rigged.glb"
            target.write_bytes(fixtures.character_glb(STATURE, pose="wide",
                                                      segments=12, bad_hands=True))
            result = repair_character(target)
            record = json.loads(
                (Path(result["published"]) / revisions_mod.PROVENANCE)
                .read_text(encoding="utf-8"))
        self.assertEqual(record["kind"], "repair")
        self.assertFalse(record["generation_completed"])
        self.assertIn("before", record)
        self.assertIn("after", record)
        self.assertEqual(record["report_version"], 1)

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "pilot"
            home.mkdir()
            target = home / "07_rigged.glb"
            target.write_bytes(fixtures.character_glb(STATURE, pose="wide",
                                                      segments=12, bad_hands=True))
            result = repair_character(target, dry_run=True)
            self.assertFalse(result["applied"])
            self.assertIsNone(result["published"])
            self.assertEqual([p.name for p in home.parent.iterdir()], ["pilot"])

    def test_clean_character_publishes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "pilot"
            home.mkdir()
            target = home / "07_rigged.glb"
            target.write_bytes(fixtures.character_glb(STATURE, pose="a",
                                                      segments=12))
            result = repair_character(target)
            self.assertFalse(result["applied"])
            self.assertIsNone(result["published"])

    def test_staging_is_removed_when_publishing_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "pilot"
            home.mkdir()
            clash = Path(tmp) / "taken"
            clash.mkdir()
            with revisions_mod.Staging(home) as staging:
                staged = Path(staging.path)
                (staged / "x.bin").write_bytes(b"x")
                with self.assertRaises(revisions_mod.RevisionError):
                    staging.publish(clash, {})
            self.assertFalse(staged.exists())


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "ai3d.character_qa.cli", *args],
            cwd=str(ROOT), capture_output=True, text=True, timeout=900)

    def test_inspect_reports_failure_with_exit_code_one(self):
        path = write_temp(fixtures.character_glb(STATURE, pose="wide", segments=12,
                                                 bad_hands=True))
        try:
            done = self.run_cli("inspect", str(path), "--json")
            self.assertEqual(done.returncode, 1, done.stderr)
            payload = json.loads(done.stdout)
            self.assertEqual(payload["report_version"], 1)
            self.assertIn("skin.leak.hand_lower_body", payload["summary"]["blocking"])
        finally:
            path.unlink(missing_ok=True)

    def test_inspect_is_read_only(self):
        path = write_temp(fixtures.character_glb(STATURE, pose="wide", segments=12,
                                                 bad_hands=True))
        try:
            before = path.read_bytes()
            self.run_cli("inspect", str(path))
            self.assertEqual(path.read_bytes(), before)
        finally:
            path.unlink(missing_ok=True)

    def test_unsupported_asset_exits_cleanly(self):
        path = write_temp(fixtures.unsupported_glb())
        try:
            done = self.run_cli("inspect", str(path))
            self.assertIn(done.returncode, (0, 1, 2), done.stderr)
            self.assertIn("subject.classification", done.stdout)
        finally:
            path.unlink(missing_ok=True)

    def test_missing_file_is_an_error_not_a_crash(self):
        done = self.run_cli("inspect", str(ROOT / "does-not-exist.glb"))
        self.assertEqual(done.returncode, 3)
        self.assertIn("error:", done.stderr)


@unittest.skipUnless(EXTERNAL, f"set {fixtures.EXTERNAL_ENV} to the handoff folder")
class ExternalRegressionTests(unittest.TestCase):
    """Opt-in comparisons against the private handoff models."""

    def path(self, *parts):
        return Path(EXTERNAL).joinpath(*parts)

    def test_v3_scores_better_than_v2_on_the_arm_and_torso_checks(self):
        v2 = inspect_character(self.path("reference", "earth_shuttle_attendant_v2.glb"))
        v3 = inspect_character(self.path("reference", "earth_shuttle_attendant_v3.glb"))
        fixed = {"rig.joints.placement", "skin.leak.hand_lower_body",
                 "anim.pose.torso_flare", "anim.pose.hand_leak"}
        for name in fixed:
            self.assertEqual(v2.find(name).status, FAIL, name)
            self.assertEqual(v3.find(name).status, PASS, name)
        self.assertGreater(v3.counts()[PASS], v2.counts()[PASS])

    def test_uv_overlap_is_identical_in_v2_and_v3(self):
        # V3 changed motion data only, so the atlas must be unchanged.
        v2 = inspect_character(self.path("reference", "earth_shuttle_attendant_v2.glb"))
        v3 = inspect_character(self.path("reference", "earth_shuttle_attendant_v3.glb"))
        self.assertEqual(v2.find("uv.overlap").measured["shared_texels"],
                         v3.find("uv.overlap").measured["shared_texels"])

    def test_v2_removed_the_documented_shared_texels(self):
        first = inspect_character(self.path("original", "07_rigged.glb"))
        second = inspect_character(self.path("reference",
                                            "earth_shuttle_attendant_v2.glb"))
        removed = (first.find("uv.overlap").measured["shared_texels"]
                   - second.find("uv.overlap").measured["shared_texels"])
        # The handoff measured 8,869 shared texels in the hand/trouser area.
        self.assertAlmostEqual(removed, 8869, delta=40)

    def test_repairing_the_original_reaches_v3_grade(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "attendant"
            home.mkdir()
            target = home / "07_rigged.glb"
            target.write_bytes(self.path("original", "07_rigged.glb").read_bytes())
            result = repair_character(target)
            self.assertTrue(result["applied"], result["limitations"])
            after = result["after"]
            v3 = inspect_character(self.path("reference",
                                            "earth_shuttle_attendant_v3.glb"))
            self.assertGreaterEqual(after.counts()[PASS], v3.counts()[PASS] - 1)
            for name in ("rig.joints.placement", "skin.leak.hand_lower_body",
                         "anim.pose.torso_flare"):
                self.assertEqual(after.find(name).status, PASS, name)


if __name__ == "__main__":
    unittest.main()
