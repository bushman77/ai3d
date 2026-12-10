import unittest
from ai3d.studio_character_job import selected_stages, review_plan, validate_turnaround, STAGES

class CharacterJobTests(unittest.TestCase):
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
            review_plan(list(STAGES[:2]), "automatic", {"phase":"view_review"}, "front")
        with self.assertRaises(ValueError):
            review_plan(list(STAGES[:3]), "automatic", {"phase":"view_review"}, "left")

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
