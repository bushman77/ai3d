import unittest
from tools.unreal.terrain_coverage import coverage


class CoverageTest(unittest.TestCase):
    def test_existing_grid_and_candidates(self):
        native=dict(schema="ai3d.unreal-landscape-inspection.v1",engine="test",
            width=1,height=1,levels=[dict(package="Game/Content/Tiles/A.umap")])
        environment=dict(schema="ai3d.unreal-environment-inspection.v1",engine="test",packages=[
            dict(package="game/content/tiles/a.umap",export_types={"LandscapeComponent":4}),
            dict(package="Game/Content/VistaTiles/B.umap",export_types={"LandscapeComponent":4}),
            dict(package="Game/Content/VistaTiles/C.umap",mesh_components=[{}]),
            dict(package="Game/Content/Other/D.umap")])
        result=coverage(native,environment)
        self.assertEqual(result["original_packages"],1)
        self.assertEqual(result["vista_candidates"],2)
        self.assertEqual(result["candidate_counts"],{"mesh_candidate":1,"native_candidate":1})
        self.assertFalse(result["extent_resolved"])
