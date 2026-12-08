import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1] / "examples" / "architecture"


class SealedFamilyTests(unittest.TestCase):
    def test_seals_preserve_original_door_and_glass_geometry(self):
        family = json.loads((ROOT / "continental_gateway_sealed_family.json").read_text())
        for entry in family["buildings"]:
            original = json.loads((ROOT / (entry["id"] + "_interactive.json")).read_text())
            sealed = json.loads((ROOT / entry["blueprint"]).read_text())
            self.assertEqual(sealed["parts"][:len(original["parts"])], original["parts"])
            extras = sealed["parts"][len(original["parts"]):]
            self.assertEqual(len({p["id"] for p in sealed["parts"]}), len(sealed["parts"]))
            eaves = [p for p in extras if p["id"].startswith("seal_eave_")]
            self.assertEqual(len(eaves), 4)
            roof = next(p for p in original["parts"] if p["id"] == "roof")
            for part in eaves:
                self.assertLess(part["position"][2], roof["position"][2])
                self.assertGreater(part["position"][2]+part["size"][2], roof["position"][2])
            opaque = [p for p in original["parts"] if p.get("module", "").startswith("sm_c_wall_x_")]
            self.assertEqual(len([p for p in extras if p["id"].startswith("seal_back_")]),len(opaque))
            self.assertTrue(all(p["kind"] == "box" and "slide" not in p for p in extras))
