import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest

from ai3d.industrial_install import compact_design, install_industrial, load_preview


class IndustrialInstallTests(unittest.TestCase):
    def test_matching_preview_installs_and_stale_design_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "territorial-claim.json"
            design = {"schema":"ai3d.industrial_design.v1","id":"territorial-claim","project_id":"spacenova","runtime_id":"territorial-claim","name":"Territorial Claim","kind":"territorial_claim","dimensions_m":[.65,1.25,.55],"interaction_m":[0,0,.85],"interaction_radius_m":.75,"color":"#607d8b"}
            raw = json.dumps(design, indent=2)
            path.write_text(raw)
            gltf = {"asset":{"version":"2.0"},"meshes":[{"primitives":[{"attributes":{"POSITION":0}}]}],"accessors":[{"count":3}]}
            payload = json.dumps(gltf).encode()
            payload += b" " * (-len(payload)%4)
            data = struct.pack("<4sIIII",b"glTF",2,20+len(payload),len(payload),0x4E4F534A)+payload
            path.with_suffix(".preview.glb").write_bytes(data)
            manifest = {"schema":"ai3d.industrial_preview.v1","project_id":"spacenova","design_id":"territorial-claim","runtime_id":"territorial-claim","facility_kind":"territorial_claim","design_sha256":hashlib.sha256(compact_design(raw)).hexdigest(),"glb_sha256":hashlib.sha256(data).hexdigest(),"glb_bytes":len(data),"collision_center_m":[0,.625,0],"collision_size_m":[.65,1.25,.55],"interaction_m":[0,0,.85],"interaction_radius_m":.75,"coordinate_convention":"metres; Y up; ground origin; front +Z","commissioned":False}
            path.with_suffix(".preview-manifest.json").write_text(json.dumps(manifest))
            marker = root / "clients/tauri/scripts/stage-client.mjs"
            marker.parent.mkdir(parents=True)
            marker.touch()
            dest = install_industrial(path,root)
            self.assertEqual((dest/"territorial-claim.glb").read_bytes(),data)
            design["name"]="Changed"
            path.write_text(json.dumps(design))
            with self.assertRaisesRegex(RuntimeError,"current saved design"):
                load_preview(path)
