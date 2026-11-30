"""The two side views must land on opposite sides of the character.

A figure's silhouette from the left and from the right are near mirror
images, so an outline match cannot reliably tell them apart. Scoring each
side view on its own therefore lets both pick the same camera: one side of
the character is painted twice by two different pictures and the other gets
no side view at all, leaving the front and back images to stretch around
onto it, which puts facial features on the back of the head.
"""
import unittest

from ai3d.blender.project_sides import pair_sides


class PairSidesTests(unittest.TestCase):
    def assert_opposite(self, picked):
        self.assertEqual({picked["left"], picked["right"]}, {"+x", "-x"},
                         f"both side views landed on the same camera: {picked}")

    def test_clear_preference_is_followed(self):
        picked = pair_sides({"left": {"+x": 0.9, "-x": 0.4},
                             "right": {"+x": 0.4, "-x": 0.9}})
        self.assertEqual(picked, {"left": "+x", "right": "-x"})
        self.assert_opposite(picked)

    def test_a_mirrored_pair_is_swapped_as_a_pair(self):
        picked = pair_sides({"left": {"+x": 0.3, "-x": 0.95},
                             "right": {"+x": 0.95, "-x": 0.3}})
        self.assertEqual(picked, {"left": "-x", "right": "+x"})
        self.assert_opposite(picked)

    def test_both_favouring_one_side_still_get_opposite_cameras(self):
        # The real failure: both views score highest on +x, within noise of
        # each other. Chosen independently both take +x.
        scores = {"left": {"+x": 0.87, "-x": 0.86},
                  "right": {"+x": 0.865, "-x": 0.855}}
        independent = {k: max(v, key=v.get) for k, v in scores.items()}
        self.assertEqual(independent, {"left": "+x", "right": "+x"},
                         "fixture must reproduce the collision")
        self.assert_opposite(pair_sides(scores))

    def test_the_better_total_wins(self):
        # left is confident, right is not; the pair follows the confident one.
        picked = pair_sides({"left": {"+x": 0.95, "-x": 0.20},
                             "right": {"+x": 0.60, "-x": 0.58}})
        self.assertEqual(picked, {"left": "+x", "right": "-x"})

    def test_a_dead_heat_is_still_resolved(self):
        picked = pair_sides({"left": {"+x": 0.5, "-x": 0.5},
                             "right": {"+x": 0.5, "-x": 0.5}})
        self.assert_opposite(picked)


if __name__ == "__main__":
    unittest.main()
