import base64
import copy
import json
import struct
import tempfile
import unittest
from pathlib import Path
from tools.unreal.nested_landscape_pages import build
from tools.unreal.facility_floor_audit import audit

def prop(v):return dict(decoded=True,value=v)

class NestedLandscapeTests(unittest.TestCase):
    def test_register_native_samples_inside_only_selected_facility(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);world=root/"old";world.mkdir()
            for kind in ("pages","meshes"):(world/kind).mkdir()
            package="SE_Ecolab_Geological_060_Art.umap"
            definition="/Game/CB_Ecolab_Geological_060.CB_Ecolab_Geological_060"
            transform=dict(position_m=[100,200,30],rotation_xyzw=[0,0,0,1],scale=[1,1,1])
            facility=dict(id="nested_geo_0002",actor="actor",definition=definition,root_position_m=transform["position_m"],nested_interior=True,page_ids=[])
            index=dict(schema="ai3d.world-preview-pages.v1",facilities=[facility,dict(id="other",page_ids=[])],pages={},meshes={"m00001":{}},summary={},cells=[])
            (world/"meshes/m00001.json").write_text("{}")
            (world/"index.json").write_text(json.dumps(index))
            row=dict(**transform,top_actor="top",actor="actor",definition=definition,chain=[],packages=[dict(package=package,roles=["visual"])])
            registration=dict(schema="ai3d.nested-world-registration.v1",records=[row])
            raw=base64.b64encode(struct.pack("<4H",*([32896]*4))).decode()
            comp=dict(component="landscape",transform=dict(attach_parent=prop(dict(path="r"))),visibility_name_candidates=0,sample_audit=dict(status="decoded",logical_side=2,min_local_height=1,max_local_height=1,min_encoded=32896,max_encoded=32896,samples_u16le_base64=raw))
            level=dict(package=package,roots=[dict(path="r",relative_location_cm=prop([100,200,-300]),relative_scale=prop([100,100,100]))],expected_components=1,section_checks=[dict(component="landscape",root="r",section_x=0,section_y=0,component_quads=1,section_status="provisional_zero_translation")],components=[comp],errors=[],neighbor_edge_checks=[])
            samples=dict(schema="ai3d.block-heightmap-audit.v1",engine="GAME_DuneAwakening",samples_included=True,summary=dict(height_data_decoded=True),levels=[level])
            masks=dict(schema="ai3d.block-visibility-component-candidates.v1",engine=samples["engine"],summary=dict(component_rectangles_resolved=True,decoded_component_masks=0),levels=[])
            for name,data in (("samples",samples),("masks",masks),("registration",registration)):
                (root/(name+".json")).write_text(json.dumps(data))
            out=root/"new"
            result=build(root/"samples.json",root/"masks.json",root/"registration.json",world,out,facility["id"])
            self.assertEqual(result["components"],1)
            self.assertEqual(result["triangles"],2)
            self.assertEqual(result["world_bounds_m"],[[101,202,28],[102,203,28]])
            after=json.loads((out/"index.json").read_text())
            self.assertEqual(after["facilities"][1]["page_ids"],[])
            self.assertEqual(after["cells"],[])
            self.assertEqual(len(after["facilities"][0]["page_ids"]),1)
            hit=audit(out,after,facility["id"],[101.25,202.25,30])
            self.assertEqual(hit["floor_candidate_count"],1)
            self.assertAlmostEqual(hit["floor_candidates"][0]["z_m"],28)
            self.assertEqual(json.loads((world/"index.json").read_text()),index)

            # A second placement of the same package must reuse mesh data,
            # but own distinct pages; an unrelated facility is reported skipped.
            multi=copy.deepcopy(index)
            other=copy.deepcopy(facility)
            other.update(id="nested_geo_0003",actor="actor2",root_position_m=[200,200,30])
            missing=copy.deepcopy(facility)
            missing.update(id="nested_geo_0004",actor="actor3",root_position_m=[300,200,30])
            multi["facilities"]=[facility,other,missing]
            (world/"index.json").write_text(json.dumps(multi))
            row2=dict(row,actor="actor2",position_m=[200,200,30])
            row3=dict(row,actor="actor3",position_m=[300,200,30],packages=[])
            registration["records"].extend([row2,row3])
            (root/"registration.json").write_text(json.dumps(registration))
            out2=root/"multi"
            result=build(root/"samples.json",root/"masks.json",root/"registration.json",world,out2,None)
            self.assertEqual(result["facilities"],2)
            self.assertEqual(result["components"],2)
            self.assertEqual(result["unique_components"],1)
            self.assertEqual(result["skipped"],[dict(facility_id="nested_geo_0004",reason="no_linked_landscape_report")])
            result_index=json.loads((out2/"index.json").read_text())
            a,b,c=result_index["facilities"]
            self.assertFalse(set(a["page_ids"])&set(b["page_ids"]))
            self.assertFalse(c["page_ids"])
            self.assertEqual(len(result_index["meshes"]),2)
            hit=audit(out2,result_index,b["id"],[201.25,202.25,30])
            self.assertAlmostEqual(hit["floor_candidates"][0]["z_m"],28)
