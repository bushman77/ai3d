import unittest
from tools.unreal.nested_interior_pages import groups, geometry_layer

class NestedInteriorTests(unittest.TestCase):
    def test_exact_duplicate_only(self):
        row=dict(top_actor="top",definition="/Game/CB_Ecolab_Geological_060.CB_Ecolab_Geological_060",
                 position_m=[1,2,3],rotation_xyzw=[0,0,0,1],scale=[1,1,1],packages=[],chain=["a"])
        rows=[row,dict(row,chain=["b"]),dict(row,definition=row["definition"].replace("060","142")),
              dict(row,position_m=[1,2,4])]
        result=groups({"records":rows})
        self.assertEqual(len(result),3)
        self.assertEqual(result[0]["provenance"],[["a"],["b"]])
    def test_layer_policy(self):
        for name in ["Art","Art_02","Art_2","Cave_01","Props_05","Foliage"]:
            self.assertTrue(geometry_layer("SE_Ecolab_Geological_060_"+name+".umap","060"))
        for name in ["Art_LOD1","Props_2_SandFlies","Gameplay","NPCs","Audio"]:
            self.assertFalse(geometry_layer("SE_Ecolab_Geological_060_"+name+".umap","060"))
