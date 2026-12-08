import unittest
from tools.unreal.assembly_local import compose,rotator,rotate

class AssemblyLocalTests(unittest.TestCase):
    def test_yaw_and_parent_scale(self):
        q=rotator(dict(pitch=0,yaw=90,roll=0))
        t,r,s=compose(([10,20,30],q,[2,2,2]),([5,0,0],[0,0,0,1],[1,1,1]))
        for a,b in zip(t,[10,30,30]):self.assertAlmostEqual(a,b)
        self.assertEqual(s,[2,2,2])
    def test_unreal_pitch(self):
        q=rotator(dict(pitch=90,yaw=0,roll=0))
        for a,b in zip(rotate(q,[1,0,0]),[0,0,1]):self.assertAlmostEqual(a,b)
    def test_shear_rejected(self):
        q=rotator(dict(pitch=0,yaw=45,roll=0))
        with self.assertRaises(ValueError):
            compose(([0,0,0],[0,0,0,1],[1,2,3]),([0,0,0],q,[1,1,1]))
