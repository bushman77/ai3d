import unittest
from tools.unreal.visibility_preview import stitch,hidden_quads

class VisibilityPreviewTests(unittest.TestCase):
    def test_duplicate_edges(self):
        masks={(x,y):bytes([255]*4) for x in range(2) for y in range(2)}
        f=stitch(masks,2,1)
        self.assertEqual(f,bytes([255]*9))
        self.assertEqual(hidden_quads(f,3,[0,1,2]),[1,1,1,1])
        del masks[1,1]
        with self.assertRaises(ValueError):stitch(masks,2,1)
    def test_coverage(self):
        self.assertEqual(hidden_quads(bytes(9),3,[0,2]),[0])
        self.assertEqual(hidden_quads(bytes([255]*5+[0]*4),3,[0,2]),[1])
        self.assertEqual(hidden_quads(bytes([255]*4+[0]*5),3,[0,2]),[0])
    def test_no_allocation(self):
        self.assertEqual(stitch({},2,1),bytes(9))
