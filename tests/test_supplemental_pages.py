import unittest
from tools.unreal.supplemental_pages import eligible
class SupplementalTests(unittest.TestCase):
    def test_selection(self):
        d=dict(primary_candidate=False,local_file="local_0001.json",placements=1,roles=["unclassified"])
        self.assertTrue(eligible(d))
        for override in (dict(primary_candidate=True),dict(local_file=None),dict(placements=0),dict(roles=["collision"]),dict(roles=["lod"]),dict(roles=["visual","collision"])):
            self.assertFalse(eligible(dict(d,**override)))
