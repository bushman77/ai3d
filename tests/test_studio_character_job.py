import sys
import unittest
from ai3d.studio_character_job import selected_stages, review_plan, validate_turnaround, STAGES

class CharacterJobTests(unittest.TestCase):
    def test_studio_does_not_drop_approved_views(self):
        from ai3d.config import load_profile
        from ai3d.studio_character_job import check_studio_views
        check_studio_views(load_profile())
        for key, value in [("shape.model", "mini"), ("views.angles", ["left","back"]),
                           ("texture_views.upscale", False), ("retopo.enabled",False)]:
            cfg=load_profile()
            section, field=key.split(".")
            cfg[section][field]=value
            with self.assertRaisesRegex(RuntimeError, "multi-view"):
                check_studio_views(cfg)

    def test_manual(self):
        self.assertEqual(selected_stages([], "manual"), ["reference"])
        self.assertEqual(selected_stages(["reference"], "manual"), ["views"])
    def test_guided(self):
        self.assertEqual(selected_stages([], "guided"), ["reference"])
        self.assertEqual(selected_stages(list(STAGES[:2]), "guided"), ["cutout", "shape"])
        self.assertEqual(selected_stages(list(STAGES[:4]), "guided"), ["paint-mesh", "paint"])
    def test_automatic(self):
        self.assertEqual(selected_stages([], "automatic"), list(STAGES))
        self.assertEqual(selected_stages(list(STAGES[:9]), "automatic"), ["report"])
    def test_invalid_sequence(self):
        with self.assertRaises(ValueError):
            selected_stages(["shape"], "manual")

    def test_all_completed(self):
        for mode in ("manual", "guided", "automatic"):
            self.assertEqual(selected_stages(list(STAGES), mode), [])

    def test_automatic_stops_before_reconstruction_and_baking(self):
        self.assertEqual(review_plan([], "automatic", {}, "continue")[0], ["reference", "views"])
        self.assertEqual(review_plan(list(STAGES[:2]), "automatic", {}, "continue")[3], "views")
        stages, approvals, _, gate = review_plan(list(STAGES[:2]), "automatic", {"phase":"view_review"}, "approve")
        self.assertEqual(stages, list(STAGES[2:7]))
        self.assertEqual(approvals, ["views"])
        self.assertIsNone(gate)
        self.assertEqual(review_plan(list(STAGES[:7]), "automatic", {"review_approved":["views"]}, "continue")[3], "texture-views")

    def test_retry_only_reopens_last_stage(self):
        completed = list(STAGES[:2])
        stages, approvals, args, gate = review_plan(completed, "automatic", {"phase":"view_review"}, "back")
        self.assertEqual(completed, ["reference"])
        self.assertEqual(stages, ["views"])
        self.assertEqual(args, ["--redo-view", "back"])
        completed = list(STAGES[:7])
        self.assertEqual(review_plan(completed, "automatic", {"phase":"view_review","review_approved":["views"]}, "front")[2], ["--redo-hd-view", "front"])
        self.assertEqual(completed, list(STAGES[:6]))

    def test_no_approval_or_retry_outside_review(self):
        with self.assertRaises(ValueError):
            review_plan(list(STAGES[:2]), "automatic", {}, "approve")
        with self.assertRaises(ValueError):
            review_plan(list(STAGES[:2]), "automatic", {"phase":"view_review"}, "diagonal")
        with self.assertRaises(ValueError):
            review_plan(list(STAGES[:3]), "automatic", {"phase":"view_review"}, "left")

    def test_reference_retry_rebuilds_all_dependent_views(self):
        completed = list(STAGES[:2])
        stages, approvals, args, gate = review_plan(completed, "guided", {"phase":"view_review"}, "front")
        self.assertEqual(stages, ["reference", "views"])
        self.assertEqual(args, ["--redo-view", "front"])
        self.assertEqual(completed, [])
        self.assertFalse(approvals)
        self.assertIsNone(gate)

    def test_duplicate_turnaround_cannot_be_approved(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            filenames = ["01_reference.png", "01_view_left.png", "01_view_back.png", "01_view_right.png"]
            # Minimal framing fixtures; native preview decoding separately
            # requires valid image data in the real UI.
            for i, name in enumerate(filenames):
                (home / name).write_bytes(b"\x89PNG\r\n\x1a\n" + bytes([i]) + b"\x00\x00\x00\x00IEND\xaeB\x60\x82")
            validate_turnaround(home, "views")
            (home / filenames[3]).write_bytes((home / filenames[1]).read_bytes())
            with self.assertRaisesRegex(RuntimeError, "Exact duplicate views"):
                validate_turnaround(home, "views")


@unittest.skipUnless(sys.platform.startswith("linux"), "Studio generation uses Linux scopes")
class StudioTurnaroundTests(unittest.TestCase):
    """Exercise the actual job state machine without loading inference models."""

    def setUp(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from ai3d import studio_character_job as jobs
        self.jobs = jobs
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "outputs" / "crew"
        self.home.mkdir(parents=True)
        (self.home/jobs.STATE).write_text(json.dumps({"phase":"paused","completed":[]}))
        (self.home/"stats").mkdir()
        generation = dict(width=512,height=768,steps=16,cfg_scale=2.5,seed=42,
                          preview_mode="none",preview_interval=2)
        design = dict(name="crew",positive_prompt="pilot",negative_prompt="blur",generation=generation)
        (self.home/"character_design.json").write_text(json.dumps(design))
        for i, side in enumerate(jobs.ANGLES):
            for hd in (False, True):
                filename = ("01_hd_"+side if hd else "01_reference" if side=="front" else "01_view_"+side)
                # Use the same PNG framing contract as the checkpoint reader.
                data = b"\x89PNG\r\n\x1a\n"+bytes([i])+b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
                (self.home/(filename+".png")).write_bytes(data)
                name = "02_hd_cutout_"+side if hd else "02_cutout"+("" if side=="front" else "_"+side)
                (self.home/(name+".png")).write_bytes(data)
                (self.home/(name+".json")).write_text(json.dumps({"size":[512,768],"bbox":[40,27,450,741]}))
        self.calls = []
        for name, result in [("apply_stage_limits",{}), ("scope_usage",{}), ("read_registry",{})]:
            stub=patch.object(jobs,name,return_value=result)
            stub.start()
            self.addCleanup(stub.stop)
        # The stubbed generator writes real, valid character GLBs for the two
        # stages the quality gate inspects. Stub bytes would be rejected by the
        # gate, and rightly so: it must never treat unreadable evidence as a
        # pass. Writing proper assets also puts the gate itself under test.
        self.quality = "clean"
        def fake_generate(args):
            self.calls.append(args)
            stage = args[args.index("--stop-after")+1] if "--stop-after" in args else ""
            if stage in jobs.GATE_ASSETS:
                self.write_asset(stage)
        generate=patch.object(jobs,"generate",side_effect=fake_generate)
        generate.start()
        self.addCleanup(generate.stop)
        probe=patch.object(jobs.subprocess,"run")
        probe.start().return_value.stdout="--diffusion-model --backend"
        self.addCleanup(probe.stop)

    def write_asset(self, stage):
        import sys as _sys
        from pathlib import Path as _Path
        _sys.path.insert(0, str(_Path(__file__).resolve().parent))
        import character_qa_fixtures as fixtures
        defective = self.quality == "broken"
        data = fixtures.character_glb(
            1.8, pose="wide", segments=12,
            rigged=stage == "rig", bad_hands=defective and stage == "rig")
        (self.home/self.jobs.GATE_ASSETS[stage]).write_bytes(data)

    def job(self, action="continue"):
        import json
        self.jobs.run_job(self.root,"crew","automatic","unit",{}, {}, action)
        return json.loads((self.home/self.jobs.STATE).read_text())

    def test_front_seed_is_replaced_once(self):
        self.assertEqual(self.job()["phase"],"view_review")
        self.calls.clear()
        self.assertEqual(self.job("front")["stage"],"views")
        self.assertEqual([call[-1] for call in self.calls],["reference","views"])
        self.assertIn("--redo-view",self.calls[0])
        self.assertNotIn("--redo-view",self.calls[1])

    def test_cropped_or_empty_subject_stops_before_shape(self):
        import json
        self.job()
        bad=self.home/"02_cutout_right.json"
        for bbox in [None,[50,0,460,760]]:
            bad.write_text(json.dumps({"size":[512,768],"bbox":bbox}))
            state=self.job("approve")
            self.assertEqual(state["phase"],"view_review")
            self.assertEqual(state["completed"],["reference","views"])
            self.assertEqual(state["review_approved"],[])
            self.assertIn("right",state["message"])
            self.assertNotIn("shape",[call[-1] for call in self.calls])

    def test_hd_cutout_and_failed_projection_block_rigging_until_fixed(self):
        import json
        self.job()
        self.assertEqual(self.job("approve")["stage"],"texture-views")
        bad=self.home/"02_hd_cutout_left.json"
        old=bad.read_bytes()
        bad.unlink()
        self.assertIn("left",self.job("approve")["message"])
        bad.write_bytes(old)
        stats=self.home/"stats"/"game.json"
        projections=[dict(view=k,vertices_seen=.3) for k in self.jobs.ANGLES]
        stats.write_text(json.dumps({"projected_views":projections[:3]}))
        state=self.job("approve")
        self.assertEqual(state["review_approved"],["views"])
        self.assertEqual(state["phase"],"view_review")
        self.assertIn("right",state["message"])
        self.assertNotIn("rig",[call[-1] for call in self.calls])
        self.assertEqual(self.job("right")["stage"],"texture-views")
        stats.write_text(json.dumps({"projected_views":projections}))
        self.assertEqual(self.job("approve")["phase"],"completed")


class StudioQualityGateTests(StudioTurnaroundTests):
    """The gate runs on the stage's own output, before anything downstream."""

    def reach_rig(self):
        import json
        self.job()
        self.job("approve")
        stats = self.home/"stats"/"game.json"
        stats.write_text(json.dumps({"projected_views": [
            dict(view=k, vertices_seen=.3) for k in self.jobs.ANGLES]}))
        return self.job("approve")

    def test_clean_rig_passes_the_gate_and_writes_a_report(self):
        import json
        state = self.reach_rig()
        self.assertEqual(state["phase"], "completed")
        report = json.loads((self.home/self.jobs.QA_REPORT).read_text())
        self.assertEqual(report["report_version"], 1)
        self.assertEqual(state["quality"]["blocking"], [])

    def test_automatic_mode_repairs_a_broken_rig_and_keeps_the_original(self):
        import json
        self.quality = "broken"
        state = self.reach_rig()
        # Automatic mode is allowed to repair, so the run finishes -- but only
        # because the repaired asset passed the gate on re-inspection.
        self.assertEqual(state["phase"], "completed")
        self.assertEqual(state["quality"]["blocking"], [])
        kept = self.home/"07_rigged.pre-repair.glb"
        self.assertTrue(kept.is_file(), "the pre-repair asset must be retained")
        self.assertNotEqual(kept.read_bytes(),
                            (self.home/"07_rigged.glb").read_bytes())
        report = json.loads((self.home/self.jobs.QA_REPORT).read_text())
        self.assertNotIn("skin.leak.hand_lower_body", report["summary"]["blocking"])

    def test_a_broken_rig_without_auto_repair_never_reaches_report(self):
        from unittest.mock import patch
        import pipelines.image_to_3d as pipeline
        from ai3d.config import load_profile
        cfg = load_profile()
        cfg["quality"]["auto_repair"] = False
        self.quality = "broken"
        # run_job reads its settings through the pipeline module.
        with patch.object(pipeline, "settings", return_value=cfg):
            state = self.reach_rig()
        self.assertEqual(state["phase"], "failed")
        self.assertIn("skin.leak.hand_lower_body", state["quality"]["blocking"])
        # The failing stage stays incomplete so a resume rebuilds it, and
        # "report" is never reached, so the Rust completion check cannot pass.
        self.assertNotIn("rig", state["completed"])
        self.assertNotIn("report", state["completed"])
        self.assertIn("Inspect and Repair", state["message"])

    def test_a_missing_asset_is_not_treated_as_a_pass(self):
        from ai3d.config import load_profile
        blocking, note = self.jobs.quality_gate(
            self.home, "rig", load_profile(), "guided", log=lambda *a, **k: None)
        self.assertEqual(blocking, ["rig.output_missing"])

    def test_the_gate_can_be_turned_off_in_config(self):
        from ai3d.config import load_profile
        cfg = load_profile()
        cfg["quality"]["enabled"] = False
        blocking, note = self.jobs.quality_gate(
            self.home, "rig", cfg, "automatic", log=lambda *a, **k: None)
        self.assertEqual(blocking, [])
