import unittest
from ai3d.studio_character_job import selected_stages, STAGES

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
