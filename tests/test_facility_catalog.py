import unittest
from tools.unreal.facility_catalog import family, VERSION

class FacilityTests(unittest.TestCase):
    def test_family(self):
        self.assertEqual(family("CB_Graben_Ecolab_M_00_Ecolab029_Art_2.umap"),"ecolab029")
        self.assertEqual(family("CB_Graben_Ecolab_M_00_MiningGallery_01_Int.umap"),"mininggallery01")
        self.assertEqual(family("CB_TestingStation_12_Interior.umap"),"testingstation12")
        self.assertIsNone(family("CB_Graben_Ecolab_M_00_Foliage_NW.umap"))
        self.assertIsNone(family("CB_Graben_Ecolab_M_00_Art.umap"))
    def test_version(self):
        self.assertEqual(VERSION.fullmatch("m_Data[0].Versions[1][0].SubLevels[4][3].Level[0]")[1],"m_Data[0].Versions[1][0]")
